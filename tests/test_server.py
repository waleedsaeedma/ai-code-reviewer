"""The server, called by FastAPI's TestClient (fake LLM + fake index → free)."""

import subprocess
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from doors import server
from reviewer import agents, nodes
from reviewer.state import FindingDraft

HEADERS = {"X-Review-Token": "test-token"}


class FakeIndex:
    def update(self, files): pass
    def context_for(self, item, why="", similar=True): return ""


def fake_review(messages):
    return [FindingDraft(file="main.py", line=4, severity="high", category="secrets",
                         problem="The API key is printed.", evidence="print(os.getenv('KEY'))",
                         fix="Remove the print.", rule=None, skill=None)]


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(server, "TOKEN", "test-token")
    monkeypatch.setattr(agents, "review_with_llm", fake_review)
    monkeypatch.setattr(nodes, "answer_with_llm", lambda m: "Because the logs show it.")
    monkeypatch.setattr(agents, "get_index", lambda d: FakeIndex())
    monkeypatch.setattr(nodes, "get_index", lambda d: FakeIndex())
    server.REVIEWS.clear()
    return TestClient(server.app)


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "proj"
    root.mkdir()
    (root / "main.py").write_text("def f():\n    return 1\n", encoding="utf-8")
    for args in (["init", "-q", "-b", "main"], ["add", "."],
                 ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "first"]):
        subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)
    (root / "main.py").write_text("import os\n\ndef f():\n    print(os.getenv('KEY'))\n", encoding="utf-8")
    return root


def wait_until_not_running(client, review_id, timeout=30):
    end = time.time() + timeout
    while time.time() < end:
        body = client.get(f"/reviews/{review_id}", headers=HEADERS).json()
        if body["status"] != "running":
            return body
        time.sleep(0.1)
    raise AssertionError("review still running")


def prepare(client, repo, target=None):
    return client.post("/prepare", headers=HEADERS,
                       json={"project_dir": str(repo), "target": target or {"kind": "uncommitted"}})


def test_health_needs_no_token(client):
    body = client.get("/health").json()
    assert body["ok"] is True and body["version"] == server.VERSION and "ready" in body


def test_importing_the_server_does_not_load_the_brain():
    # the heavy part loads lazily, so /health can answer within ~2 seconds of starting
    import subprocess, sys
    code = "import sys, doors.server; print('reviewer.graph' in sys.modules)"
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "False"


def test_no_or_wrong_token_is_refused(client, repo):
    body = {"project_dir": str(repo), "target": {"kind": "uncommitted"}}
    assert client.post("/prepare", json=body).status_code == 401
    assert client.post("/prepare", json=body, headers={"X-Review-Token": "guess"}).status_code == 401


def test_full_flow(client, repo):
    prep = prepare(client, repo).json()
    # line 3 "def f():" was already there, so only 1, 2 and 4 changed
    assert prep["files"] == [{"file": "main.py", "kind": "diff", "changed_lines": [1, 2, 4]}]
    assert prep["tasks"] == 2 and prep["has_context"] is False

    rid = prep["review_id"]
    assert client.post(f"/reviews/{rid}/start", headers=HEADERS).json() == {"status": "running"}
    body = wait_until_not_running(client, rid)
    assert body["status"] == "waiting"
    assert body["done_tasks"] == body["total_tasks"] == 2                 # progress reached the end
    [finding] = body["findings"]
    assert finding["agents"] == ["pattern", "security"]                   # 🤝 merged
    assert Path(finding["abs_path"]) == repo.resolve() / "main.py"        # the extension opens this

    answer = client.post(f"/reviews/{rid}/ask", headers=HEADERS, json={"text": "Why is #1 bad?"}).json()
    assert answer == {"answer": "Because the logs show it."}

    result = client.post(f"/reviews/{rid}/submit", headers=HEADERS,
                         json={"verdicts": {"1": "genuine"}}).json()
    assert result["summary"].startswith("Saved 1 bug(s)")
    assert Path(result["bugs_file"]).exists()
    assert client.get(f"/reviews/{rid}", headers=HEADERS).json()["status"] == "done"


def test_cancel_saves_nothing(client, repo, monkeypatch):
    started = threading.Event()
    def slow_review(messages):
        started.set()
        time.sleep(1)
        return fake_review(messages)
    monkeypatch.setattr(agents, "review_with_llm", slow_review)
    rid = prepare(client, repo).json()["review_id"]
    client.post(f"/reviews/{rid}/start", headers=HEADERS)
    started.wait(5)
    assert client.post(f"/reviews/{rid}/cancel", headers=HEADERS).json() == {"status": "cancelled"}
    time.sleep(1.5)                                                         # let the thread finish
    assert client.get(f"/reviews/{rid}", headers=HEADERS).json()["status"] == "cancelled"
    assert client.post(f"/reviews/{rid}/submit", headers=HEADERS, json={"verdicts": {}}).status_code == 409
    assert not (repo / "ai_review").exists()


def test_a_crash_becomes_failed_with_a_reason(client, repo, monkeypatch):
    def broken(state):
        raise RuntimeError("merge exploded")
    monkeypatch.setattr(nodes, "merge_findings", broken)
    rid = prepare(client, repo).json()["review_id"]
    client.post(f"/reviews/{rid}/start", headers=HEADERS)
    body = wait_until_not_running(client, rid)
    assert body["status"] == "failed" and "merge exploded" in body["error"]


def test_wrong_order_and_unknown_review(client, repo):
    rid = prepare(client, repo).json()["review_id"]
    assert client.post(f"/reviews/{rid}/ask", headers=HEADERS, json={"text": "hi"}).status_code == 409
    assert client.get("/reviews/nope", headers=HEADERS).status_code == 404


def test_git_problem_is_a_clear_400(client, tmp_path):
    response = prepare(client, tmp_path)
    assert response.status_code == 400 and "not a git repository" in response.json()["detail"]


def test_create_context(client, repo):
    path = client.post("/context/create", headers=HEADERS, json={"project_dir": str(repo)}).json()["path"]
    assert Path(path) == repo / "ai_review" / "PROJECT_CONTEXT.md" and Path(path).exists()
