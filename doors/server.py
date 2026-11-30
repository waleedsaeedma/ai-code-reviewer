"""The HTTP server for the VS Code extension — a DOOR around the reviewer brain.

The extension starts it:   python -m doors.server --port 8765
with the settings as environment variables (OPENAI_API_KEY, AI_REVIEW_MODEL, AI_REVIEW_DATA_DIR,
AI_REVIEW_TOKEN). It only listens on this computer (127.0.0.1), and every request except /health
must send the secret token in the "X-Review-Token" header.

Reviews run in a background thread, so the extension can show progress and cancel:
    prepared ─start→ running ─→ waiting ⇄ (ask) ─submit→ done
                        ├─cancel→ cancelled
                        └─error──→ failed
"""

import argparse
import os
import secrets
import threading
import uuid
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")          # for running it by hand; never overrides what the extension passes

from types import SimpleNamespace                                 # noqa: E402

from fastapi import Depends, FastAPI, Header, HTTPException       # noqa: E402
from pydantic import BaseModel                                    # noqa: E402

VERSION = "2.0.0"
TOKEN = os.getenv("AI_REVIEW_TOKEN") or secrets.token_urlsafe(24)   # no token given → a random one

app = FastAPI(title="Context Code Reviewer — local server", version=VERSION)


@lru_cache(maxsize=1)
def brain() -> SimpleNamespace:
    """The heavy part (LangChain, LangGraph, Chroma: 10-30 s to load). Loaded ONCE, on first use —
    and right after start in the background (main), so /health can answer in ~2 seconds."""
    from langgraph.types import Command
    from doors import git_items
    from reviewer import graph as graph_module, project_files
    return SimpleNamespace(git=git_items, Command=Command, graph=graph_module, files=project_files)


@lru_cache(maxsize=1)
def graph():
    return brain().graph.build_graph()


# ---------- one review, remembered in memory ----------

@dataclass
class Review:
    id: str
    input: dict                                    # what prepare() returned = the graph's input
    config: dict = field(default_factory=lambda: brain().graph.new_review_config())
    status: str = "prepared"
    done_tasks: int = 0
    total_tasks: int = 0
    error: str | None = None
    cancel: threading.Event = field(default_factory=threading.Event)
    lock: threading.Lock = field(default_factory=threading.Lock)   # one ask / submit at a time


REVIEWS: dict[str, Review] = {}


def get_review(review_id: str) -> Review:
    if review_id not in REVIEWS:
        raise HTTPException(status_code=404, detail="Unknown review. Start a new one.")
    return REVIEWS[review_id]


def need_status(review: Review, *allowed: str) -> None:
    if review.status not in allowed:
        raise HTTPException(status_code=409, detail=f"The review is {review.status}, not {' or '.join(allowed)}.")


def check_token(x_review_token: str | None = Header(default=None)) -> None:
    """Runs before every protected endpoint. compare_digest = no timing tricks to guess the token."""
    if not secrets.compare_digest(x_review_token or "", TOKEN):
        raise HTTPException(status_code=401, detail="Missing or wrong token.")


def run_review(review: Review) -> None:
    """The background thread: run the graph, count finished agent tasks, stop on cancel."""
    try:
        for update in graph().stream(review.input, review.config, stream_mode="updates"):
            if review.cancel.is_set():
                review.status = "cancelled"
                return
            review.done_tasks += sum(1 for node in update if node in brain().graph.AGENTS)
        paused = graph().get_state(review.config).next == ("wait_for_you",)
        review.status = "waiting" if paused else "failed"
        if not paused:
            review.error = "The review stopped before the findings were ready."
    except Exception as error:                    # e.g. wrong API key, no internet
        review.status, review.error = "failed", f"{type(error).__name__}: {error}"


def finding_json(finding, project_dir: str) -> dict:
    """A finding for the extension: all fields + the full path of the file to open."""
    return finding.model_dump() | {"abs_path": str(Path(project_dir) / finding.file)}


# ---------- request bodies ----------

class PrepareRequest(BaseModel):
    project_dir: str
    target: dict          # {"kind": "uncommitted" | "branch" | "pr" | "file" | "project", ...}


class AskRequest(BaseModel):
    text: str


class SubmitRequest(BaseModel):
    verdicts: dict[str, str]                 # {"1": "genuine", "3": "not_bug"}
    reasons: dict[str, str] = {}


class ProjectRequest(BaseModel):
    project_dir: str


# ---------- endpoints ----------

@app.get("/health")
def health():
    """Answers at once. "ready" = the brain is loaded (until then, the first real call waits for it)."""
    return {"ok": True, "version": VERSION, "ready": brain.cache_info().currsize > 0}


@app.get("/prs", dependencies=[Depends(check_token)])
def prs(project_dir: str):
    git = brain().git
    try:
        return git.list_prs(project_dir)
    except git.GitError as error:
        raise HTTPException(status_code=400, detail=str(error))


@app.post("/prepare", dependencies=[Depends(check_token)])
def prepare_review(req: PrepareRequest):
    git = brain().git
    try:
        review_input = git.prepare(req.project_dir, req.target)
    except (git.GitError, KeyError, ValueError) as error:
        raise HTTPException(status_code=400, detail=str(error))
    cost = git.estimate_cost(review_input["items"])
    review = Review(id=uuid.uuid4().hex, input=review_input, total_tasks=cost["tasks"])
    REVIEWS[review.id] = review
    return {"review_id": review.id, "mode": review_input["mode"],
            "files": [{"file": i.file, "kind": i.kind, "changed_lines": i.changed_lines}
                      for i in review_input["items"]],
            "tasks": cost["tasks"], "dollars": cost["dollars"], "why": review_input["why"],
            "has_context": brain().files.read_project_context(review_input["home_dir"]) is not None}


@app.post("/reviews/{review_id}/start", dependencies=[Depends(check_token)])
def start(review_id: str):
    review = get_review(review_id)
    need_status(review, "prepared")
    review.status = "running"
    threading.Thread(target=run_review, args=(review,), daemon=True).start()
    return {"status": review.status}


@app.get("/reviews/{review_id}", dependencies=[Depends(check_token)])
def status(review_id: str):
    review = get_review(review_id)
    body = {"status": review.status, "done_tasks": review.done_tasks,
            "total_tasks": review.total_tasks, "error": review.error}
    if review.status in ("waiting", "done"):
        values = graph().get_state(review.config).values
        body["findings"] = [finding_json(f, review.input["project_dir"]) for f in values.get("findings", [])]
        body["errors"] = values.get("errors", [])
    return body


@app.post("/reviews/{review_id}/cancel", dependencies=[Depends(check_token)])
def cancel(review_id: str):
    review = get_review(review_id)
    need_status(review, "prepared", "running")
    review.cancel.set()
    review.status = "cancelled"
    return {"status": review.status}


@app.post("/reviews/{review_id}/ask", dependencies=[Depends(check_token)])
def ask(review_id: str, req: AskRequest):
    review = get_review(review_id)
    with review.lock:
        need_status(review, "waiting")
        if not req.text.strip():
            raise HTTPException(status_code=400, detail="Type a question first.")
        state = graph().invoke(brain().Command(resume={"action": "ask", "text": req.text}), review.config)
    return {"answer": state["messages"][-1].content}


@app.post("/reviews/{review_id}/submit", dependencies=[Depends(check_token)])
def submit(review_id: str, req: SubmitRequest):
    review = get_review(review_id)
    with review.lock:
        need_status(review, "waiting")
        state = graph().invoke(brain().Command(resume={"action": "submit", "verdicts": req.verdicts,
                                                       "reasons": req.reasons}), review.config)
        review.status = "done"
    home = review.input["home_dir"]
    return {"summary": state["messages"][-1].content,
            "bugs_file": str(Path(home) / "ai_review" / "BUGS.md")}


@app.post("/context/create", dependencies=[Depends(check_token)])
def create_context(req: ProjectRequest):
    return {"path": str(brain().files.create_context_file(req.project_dir))}


# ---------- run it ----------

def main():
    import uvicorn
    parser = argparse.ArgumentParser(description="Context Code Reviewer local server")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    threading.Thread(target=brain, daemon=True).start()       # load the heavy part while we wait
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")   # this computer only


if __name__ == "__main__":
    main()
