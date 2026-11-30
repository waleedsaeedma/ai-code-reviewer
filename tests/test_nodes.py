import pytest
from langchain_core.messages import HumanMessage

from reviewer import nodes
from reviewer.state import Finding

CODE = "\n".join(f"line_{n} = {n}" for n in range(1, 61))     # a 60-line file


def make(id, line, file="app/main.py", agents=("security",)):
    return Finding(file=file, line=line, severity="high", category="secrets",
                   problem=f"Problem {id}. More text.", evidence=f"line_{line} = {line}",
                   fix="Fix it.", rule=None, skill=None, id=id, agents=list(agents))


@pytest.fixture
def project(tmp_path):
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "main.py").write_text(CODE, encoding="utf-8")
    skills = tmp_path / "ai_review" / "skills"
    skills.mkdir(parents=True)
    (skills / "s.md").write_text("---\nname: llm-output\nwhen: LLM code\n---\nbody", encoding="utf-8")
    (tmp_path / "ai_review" / "PROJECT_CONTEXT.md").write_text(
        "# Ctx\n\n## Our rules\n- Never log keys.\n\n## Accepted choices\n", encoding="utf-8")
    return tmp_path


# ---------- load_project ----------

def test_load_project(project, monkeypatch):
    updated = []
    class FakeIndex:
        def update(self, files): updated.append(files)
    monkeypatch.setattr(nodes, "get_index", lambda d: FakeIndex())
    out = nodes.load_project({"project_dir": str(project), "project_files": ["app/main.py"]})
    assert "Never log keys." in out["project_context"]
    assert [s.name for s in out["skills"]] == ["llm-output"]
    assert updated == [["app/main.py"]] and out["errors"] == []


def test_load_project_index_failure_is_reported(project, monkeypatch):
    class BrokenIndex:
        def update(self, files): raise RuntimeError("no internet")
    monkeypatch.setattr(nodes, "get_index", lambda d: BrokenIndex())
    out = nodes.load_project({"project_dir": str(project), "project_files": []})
    assert "could not be updated" in out["errors"][0]
    assert out["project_context"] is not None                      # the rest still loaded


# ---------- wait_for_you (interrupt replaced by a fake that returns your reply) ----------

def resume_with(monkeypatch, reply):
    monkeypatch.setattr(nodes, "interrupt", lambda payload: reply)
    return nodes.wait_for_you({"findings": []})


def test_question_goes_to_answer(monkeypatch):
    cmd = resume_with(monkeypatch, {"action": "ask", "text": "  Why is #2 a problem? "})
    assert cmd.goto == "answer_question"
    assert cmd.update["messages"][0].content == "Why is #2 a problem?"


def test_submit_goes_to_save_and_fixes_keys(monkeypatch):
    cmd = resume_with(monkeypatch, {"action": "submit",
                                    "verdicts": {"1": "genuine", "3": "not_bug", "4": "maybe"},
                                    "reasons": {"3": "on purpose", "1": "  "}})
    assert cmd.goto == "save_results"
    assert cmd.update["verdicts"] == {1: "genuine", 3: "not_bug"}    # "maybe" dropped, keys → int
    assert cmd.update["reasons"] == {3: "on purpose"}                # empty reason dropped


def test_empty_question_waits_again(monkeypatch):
    assert resume_with(monkeypatch, {"action": "ask", "text": "   "}).goto == "wait_for_you"


# ---------- answer_question ----------

def test_answer_uses_code_of_the_asked_finding(project, monkeypatch):
    seen = []
    monkeypatch.setattr(nodes, "answer_with_llm", lambda messages: seen.append(messages) or "Because...")
    state = {"project_dir": str(project), "project_context": "ctx",
             "findings": [make(1, 5), make(2, 40)],
             "messages": [HumanMessage("Why is #2 a problem?")]}
    out = nodes.answer_question(state)
    system = seen[0][0].content
    assert "  40  line_40 = 40" in system                 # code around finding #2, numbered
    assert "   5  line_5 = 5" not in system                # NOT the numbered code around #1
    assert seen[0][-1].content == "Why is #2 a problem?"  # the question is the last message
    assert out["messages"][0].content == "Because..."


def test_question_without_number_shows_all(project):
    findings = [make(1, 5), make(2, 40)]
    assert nodes.asked_findings("Are these real?", findings) == findings


def test_code_around_edges(project):
    assert "(lines 1-13)" in nodes.code_around(str(project), "app/main.py", 1)
    assert "file not found" in nodes.code_around(str(project), "gone.py", 1)


# ---------- home_dir: code in one folder, ai_review/ in another (PR reviews) ----------

def test_load_project_reads_rules_from_home(project, tmp_path, monkeypatch):
    class FakeIndex:
        def update(self, files): pass
    monkeypatch.setattr(nodes, "get_index", lambda d: FakeIndex())
    worktree = tmp_path / "worktree"                                   # code only, no ai_review/
    worktree.mkdir()
    out = nodes.load_project({"project_dir": str(worktree), "home_dir": str(project), "project_files": []})
    assert "Never log keys." in out["project_context"]                 # read from YOUR project


def test_bugs_are_saved_in_home_not_in_the_worktree(project, tmp_path):
    worktree = tmp_path / "worktree"
    worktree.mkdir()
    nodes.save_results({"project_dir": str(worktree), "home_dir": str(project), "mode": "pr",
                        "findings": [make(1, 5)], "verdicts": {1: "genuine"}, "reasons": {}})
    assert (project / "ai_review" / "BUGS.md").exists()                 # in YOUR project ✅
    assert not (worktree / "ai_review").exists()                        # nothing in the temp folder


def test_without_home_dir_everything_stays_in_project_dir(project):
    nodes.save_results({"project_dir": str(project), "mode": "changes",
                        "findings": [make(1, 5)], "verdicts": {1: "genuine"}, "reasons": {}})
    assert (project / "ai_review" / "BUGS.md").exists()


# ---------- save_results ----------

def test_save_results(project):
    state = {"project_dir": str(project), "mode": "changes",
             "findings": [make(1, 5), make(2, 40), make(3, 50), make(4, 55)],
             "verdicts": {1: "genuine", 2: "not_bug", 3: "not_bug"},   # 4 = not marked
             "reasons": {2: "fake key in a test"}}                     # 3 has no reason
    out = nodes.save_results(state)
    bugs = (project / "ai_review" / "BUGS.md").read_text(encoding="utf-8")
    context = (project / "ai_review" / "PROJECT_CONTEXT.md").read_text(encoding="utf-8")
    assert "Problem 1" in bugs and "Problem 4" not in bugs
    assert "OK because: fake key in a test" in context and "Problem 3" not in context
    assert out["messages"][0].content.startswith("Saved 1 bug(s)")
