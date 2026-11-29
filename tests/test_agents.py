import pytest

from reviewer import agents
from reviewer.prompts import PATTERN_PROMPT, SECURITY_PROMPT
from reviewer.state import FindingDraft, ReviewItem

ITEM = ReviewItem(file="tutor/quiz.py", code="  42 +    print(key)", kind="diff", changed_lines=[42])
TASK = {"item": ITEM, "project_dir": "C:/fake/project", "project_context": "## Our rules\n- x",
        "skills": [], "why": "debug output"}


class FakeIndex:
    """Stands in for CodeIndex: remembers how it was called, returns fixed text."""
    def __init__(self, fail=False):
        self.fail, self.calls = fail, []

    def context_for(self, item, why="", similar=True):
        self.calls.append({"file": item.file, "why": why, "similar": similar})
        if self.fail:
            raise RuntimeError("index broken")
        return "## Functions this code calls\nfake context"


@pytest.fixture
def fake(monkeypatch):
    """Replace the index and the LLM. Returns what the fakes saw."""
    seen = {"index": FakeIndex(), "messages": []}

    def fake_llm(messages):
        seen["messages"].append(messages)
        return [FindingDraft(file="WRONG/path.py", line=42, severity="high", category="secrets",
                             problem="Key printed.", evidence="print(key)", fix="Remove it.",
                             rule=None, skill=None)]

    monkeypatch.setattr(agents, "get_index", lambda project_dir: seen["index"])
    monkeypatch.setattr(agents, "review_with_llm", fake_llm)
    return seen


def test_agent_name_is_added_by_code(fake):
    result = agents.security_agent(TASK)
    assert [f.agents for f in result["raw_findings"]] == [["security"]]
    assert result["errors"] == []


def test_file_path_comes_from_the_item_not_the_llm(fake):
    result = agents.pattern_agent(TASK)
    assert result["raw_findings"][0].file == "tutor/quiz.py"      # the LLM wrote "WRONG/path.py"


def test_each_agent_gets_its_own_prompt_and_context(fake):
    agents.security_agent(TASK)
    agents.pattern_agent(TASK)
    assert fake["messages"][0][0].content == SECURITY_PROMPT
    assert fake["messages"][1][0].content == PATTERN_PROMPT
    assert [c["similar"] for c in fake["index"].calls] == [False, True]   # only pattern: similar code
    assert "fake context" in fake["messages"][0][1].content


def test_llm_failure_is_reported_not_crashing(fake, monkeypatch):
    def broken_llm(messages):
        raise TimeoutError("OpenAI did not answer")
    monkeypatch.setattr(agents, "review_with_llm", broken_llm)
    result = agents.security_agent(TASK)
    assert "raw_findings" not in result
    assert "could not review tutor/quiz.py" in result["errors"][0]


def test_index_failure_still_reviews(fake):
    fake["index"].fail = True
    result = agents.pattern_agent(TASK)
    assert len(result["raw_findings"]) == 1                         # reviewed anyway
    assert "no related code" in result["errors"][0]                 # but you are told
