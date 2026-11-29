"""The Streamlit page, clicked by Streamlit's AppTest robot (fake LLM + fake index → free)."""

import subprocess
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from reviewer import agents, nodes
from reviewer.state import FindingDraft

APP = str(Path(__file__).resolve().parent.parent / "doors" / "app.py")


class FakeIndex:
    def update(self, files): pass
    def context_for(self, item, why="", similar=True): return ""


@pytest.fixture
def repo(tmp_path, monkeypatch):
    root = tmp_path / "proj"
    root.mkdir()
    (root / "main.py").write_text("def f():\n    return 1\n", encoding="utf-8")
    for args in (["init", "-q", "-b", "main"], ["add", "."],
                 ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "first"]):
        subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)
    (root / "main.py").write_text("import os\n\ndef f():\n    print(os.getenv('KEY'))\n", encoding="utf-8")

    def fake_review(messages):
        return [FindingDraft(file="main.py", line=4, severity="high", category="secrets",
                             problem="The API key is printed.", evidence="print(os.getenv('KEY'))",
                             fix="Remove the print.", rule=None, skill=None)]
    monkeypatch.setattr(agents, "review_with_llm", fake_review)
    monkeypatch.setattr(nodes, "answer_with_llm", lambda messages: "Because anyone with the logs sees it.")
    monkeypatch.setattr(agents, "get_index", lambda d: FakeIndex())
    monkeypatch.setattr(nodes, "get_index", lambda d: FakeIndex())
    return root


def button(at, label):
    return next(b for b in at.button if b.label == label)


def test_whole_flow_in_the_page(repo):
    at = AppTest.from_file(APP, default_timeout=60).run()
    at.text_input(key="folder").input(str(repo)).run()
    button(at, "Prepare review").click().run()
    assert at.metric[0].value == "1"                                   # 1 file
    assert any("no `ai_review/PROJECT_CONTEXT.md`" in w.value for w in at.warning)

    button(at, "Start review").click().run()
    assert any("#1 🔴 high" in m.value for m in at.markdown)          # the finding is shown
    assert any("🤝 both agents" in m.value for m in at.markdown)

    at.chat_input[0].set_value("Why is #1 a problem?").run()
    assert any("anyone with the logs" in m.value for m in at.markdown)

    verdict = next(r for r in at.radio if r.key and r.key.endswith("v1"))
    verdict.set_value("✅ genuine").run()
    button(at, "Submit").click().run()
    bugs = (repo / "ai_review" / "BUGS.md").read_text(encoding="utf-8")
    assert "The API key is printed" in bugs
    assert any("Saved 1 bug(s)" in m.value for m in at.markdown)


def test_not_a_git_repo_shows_a_clear_error(tmp_path):
    at = AppTest.from_file(APP, default_timeout=60).run()
    at.text_input(key="folder").input(str(tmp_path)).run()
    button(at, "Prepare review").click().run()
    assert "not a git repository" in at.error[0].value


def test_no_changes_says_nothing_to_review(repo):
    subprocess.run(["git", "checkout", "--", "."], cwd=repo, check=True, capture_output=True)
    at = AppTest.from_file(APP, default_timeout=60).run()
    at.text_input(key="folder").input(str(repo)).run()
    button(at, "Prepare review").click().run()
    assert any("Nothing to review" in i.value for i in at.info)
