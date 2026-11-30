"""The graph's other nodes (the agents are in agents.py):

    load_project → [agents] → merge_results → wait_for_you ⏸ ⇄ answer_question
                                                   └→ save_results → END
"""

import re
from functools import lru_cache
from pathlib import Path
from typing import Literal

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI
from langgraph.types import Command, interrupt

from reviewer import CHAT_MODEL
from reviewer.context_engine import get_index, number_lines
from reviewer.merge import merge_findings
from reviewer.project_files import (add_accepted_choice, load_skills, read_project_context,
                                    save_bugs)
from reviewer.prompts import ANSWER_PROMPT, format_findings
from reviewer.state import Finding, ReviewState

CODE_RADIUS = 12          # lines shown above and below a finding when you ask about it
MAX_CODE_FINDINGS = 5     # code of at most this many findings per question


# ---------- 1. load_project ----------

def home(state: ReviewState) -> str:
    """The folder with ai_review/ in it. Usually the code folder; for a PR review it is YOUR project."""
    return state.get("home_dir") or state["project_dir"]


def load_project(state: ReviewState) -> dict:
    """Read the project's ai_review/ files and bring the code index up to date."""
    errors = []
    try:
        get_index(state["project_dir"]).update(state.get("project_files", []))   # index the CODE
    except Exception as error:
        errors.append(f"The code index could not be updated, agents get less context ({error})")
    return {"project_context": read_project_context(home(state)),                # YOUR rules
            "skills": load_skills(home(state)),
            "errors": errors}


# ---------- 2. merge_results ----------

def merge_results(state: ReviewState) -> dict:
    return {"findings": merge_findings(state.get("raw_findings", []))}


# ---------- 3. wait_for_you ⏸ ----------

def wait_for_you(state: ReviewState) -> Command[Literal["answer_question", "save_results", "wait_for_you"]]:
    """Pause the graph. The page resumes it with your question or with your verdicts.

    Command(resume={"action": "ask", "text": "Why is #2 a problem?"})
    Command(resume={"action": "submit", "verdicts": {1: "genuine", 3: "not_bug"}, "reasons": {3: "..."}})
    """
    reply = interrupt({"waiting_for": "question or submit",
                       "findings": len(state.get("findings", []))})

    if reply.get("action") == "ask" and reply.get("text", "").strip():
        return Command(update={"messages": [HumanMessage(reply["text"].strip())]},
                       goto="answer_question")

    if reply.get("action") == "submit":
        # keys can arrive as text ("1") from a web page → make them numbers again
        verdicts = {int(k): v for k, v in reply.get("verdicts", {}).items() if v in ("genuine", "not_bug")}
        reasons = {int(k): v for k, v in reply.get("reasons", {}).items() if v.strip()}
        return Command(update={"verdicts": verdicts, "reasons": reasons}, goto="save_results")

    return Command(goto="wait_for_you")          # empty or unknown reply → just wait again


# ---------- 4. answer_question ----------

@lru_cache(maxsize=1)
def answer_llm():
    return ChatOpenAI(model=CHAT_MODEL, max_retries=3)


def answer_with_llm(messages: list) -> str:
    """The ONLY place answers come from. Tests replace this function with a fake."""
    return answer_llm().invoke(messages).content


def code_around(project_dir: str, file: str, line: int, radius: int = CODE_RADIUS) -> str:
    """The lines around a finding, with line numbers (so the answer can point at them)."""
    path = Path(project_dir) / file
    if not path.is_file():
        return f"# {file}: file not found"
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    start = max(1, line - radius)
    snippet = "\n".join(lines[start - 1:line + radius])
    return f"# {file} (lines {start}-{min(len(lines), line + radius)})\n{number_lines(snippet, start)}"


def asked_findings(question: str, findings: list[Finding]) -> list[Finding]:
    """The findings the question names (#2, #5 ...). No number → all of them (up to the limit)."""
    numbers = {int(n) for n in re.findall(r"#(\d+)", question)}
    chosen = [f for f in findings if f.id in numbers] or findings
    return chosen[:MAX_CODE_FINDINGS]


def answer_question(state: ReviewState) -> dict:
    question = state["messages"][-1].content
    findings = state.get("findings", [])
    code = "\n\n".join(code_around(state["project_dir"], f.file, f.line)
                       for f in asked_findings(question, findings))
    system = ANSWER_PROMPT.format(
        project_context=state.get("project_context") or "(No PROJECT_CONTEXT.md.)",
        findings=format_findings(findings),
        code=code or "(No code.)")
    # the whole chat so far, so follow-up questions ("and how do I fix it?") make sense
    answer = answer_with_llm([SystemMessage(system)] + state["messages"])
    return {"messages": [AIMessage(answer)]}


# ---------- 5. save_results ----------

def save_results(state: ReviewState) -> dict:
    """✅ genuine → BUGS.md.  ❌ not a bug + a reason → Accepted choices.  Unmarked → nothing.

    Written to home(state): for a PR review that is YOUR project, never the temporary worktree.
    """
    project_dir = home(state)
    by_id = {f.id: f for f in state.get("findings", [])}
    verdicts, reasons = state.get("verdicts", {}), state.get("reasons", {})

    genuine = [by_id[i] for i, v in sorted(verdicts.items()) if v == "genuine" and i in by_id]
    added = save_bugs(project_dir, genuine, state.get("mode", "changes"))

    accepted = 0
    for i, v in sorted(verdicts.items()):
        if v == "not_bug" and i in by_id and reasons.get(i):
            add_accepted_choice(project_dir, by_id[i], reasons[i])
            accepted += 1

    skipped = len(genuine) - added
    summary = (f"Saved {added} bug(s) to ai_review/BUGS.md"
               + (f" ({skipped} already there)" if skipped else "")
               + f" and {accepted} accepted choice(s) to ai_review/PROJECT_CONTEXT.md.")
    return {"messages": [AIMessage(summary)]}
