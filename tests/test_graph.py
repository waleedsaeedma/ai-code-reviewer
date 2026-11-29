"""Level 2: the WHOLE graph, start to end, with a fake LLM and a fake index (free)."""

import threading

import pytest
from langgraph.types import Command

from reviewer import agents, nodes
from reviewer.graph import build_graph, new_review_config
from reviewer.state import FindingDraft, ReviewItem


class FakeIndex:
    def update(self, files): pass
    def context_for(self, item, why="", similar=True): return "fake context"


@pytest.fixture
def fakes(monkeypatch, tmp_path):
    """Fake index + fake LLMs. Every agent finds the same printed key → merge must make ONE 🤝."""
    calls = []
    lock = threading.Lock()                       # agents run in parallel threads

    def fake_review(messages):
        with lock:
            calls.append(messages)
        file = messages[1].content.split("of ")[-1].split("\n")[0]
        return [FindingDraft(file=file, line=3, severity="high", category="secrets",
                             problem="API key printed.", evidence="print(key)", fix="Remove it.",
                             rule=None, skill=None)]

    monkeypatch.setattr(agents, "get_index", lambda d: FakeIndex())
    monkeypatch.setattr(nodes, "get_index", lambda d: FakeIndex())
    monkeypatch.setattr(agents, "review_with_llm", fake_review)
    monkeypatch.setattr(nodes, "answer_with_llm", lambda messages: "Because the key leaks.")
    (tmp_path / "a.py").write_text("x = 1\ny = 2\nprint(key)\n", encoding="utf-8")
    return {"calls": calls, "project": tmp_path}


def items(*files):
    return [ReviewItem(file=f, code="   3 + print(key)", kind="diff", changed_lines=[3]) for f in files]


def start(graph, config, project, files):
    return graph.invoke({"mode": "changes", "project_dir": str(project), "items": items(*files),
                         "why": "debug", "project_files": list(files)}, config)


def test_full_review_flow(fakes):
    graph, config = build_graph(), new_review_config()

    # 1. review: 2 files × 2 agents = 4 parallel tasks, then merge, then pause
    state = start(graph, config, fakes["project"], ["a.py", "b.py"])
    assert len(fakes["calls"]) == 4
    assert [(f.id, f.file, f.agents) for f in state["findings"]] == [
        (1, "a.py", ["pattern", "security"]), (2, "b.py", ["pattern", "security"])]   # 🤝 each
    assert graph.get_state(config).next == ("wait_for_you",)            # paused ⏸

    # 2. a question → an answer → paused again
    state = graph.invoke(Command(resume={"action": "ask", "text": "Why is #1 a problem?"}), config)
    assert state["messages"][-1].content == "Because the key leaks."
    assert graph.get_state(config).next == ("wait_for_you",)

    # 3. submit → BUGS.md written → the graph is finished
    state = graph.invoke(Command(resume={"action": "submit", "verdicts": {"1": "genuine"},
                                         "reasons": {}}), config)
    assert state["messages"][-1].content.startswith("Saved 1 bug(s)")
    assert (fakes["project"] / "ai_review" / "BUGS.md").exists()
    assert graph.get_state(config).next == ()                           # END


def test_nothing_to_review_goes_straight_to_waiting(fakes):
    graph, config = build_graph(), new_review_config()
    state = start(graph, config, fakes["project"], [])
    assert state["findings"] == [] and fakes["calls"] == []
    assert graph.get_state(config).next == ("wait_for_you",)


def test_a_failing_agent_does_not_stop_the_review(fakes, monkeypatch):
    def flaky(messages):
        if "SECURITY" in messages[0].content.upper() and "attacker" in messages[0].content:
            raise TimeoutError("OpenAI did not answer")
        return []
    monkeypatch.setattr(agents, "review_with_llm", flaky)
    graph, config = build_graph(), new_review_config()
    state = start(graph, config, fakes["project"], ["a.py"])
    assert len(state["errors"]) == 1 and "security agent could not review a.py" in state["errors"][0]


def test_two_reviews_do_not_mix(fakes):
    graph = build_graph()
    first, second = new_review_config(), new_review_config()
    start(graph, first, fakes["project"], ["a.py"])
    state = start(graph, second, fakes["project"], ["b.py"])
    assert [f.file for f in state["findings"]] == ["b.py"]              # fresh state per thread


def test_no_unregistered_type_message(fakes, caplog):
    # LangGraph LOGS this message (logging, not warnings) when SAFE_TYPES is missing
    graph, config = build_graph(), new_review_config()
    start(graph, config, fakes["project"], ["a.py"])
    graph.get_state(config)
    assert "unregistered type" not in caplog.text


def test_without_safe_types_the_message_appears(fakes, caplog):
    # proves the test above can fail: a plain InMemorySaver DOES log the message
    from langgraph.checkpoint.memory import InMemorySaver
    graph, config = build_graph(InMemorySaver()), new_review_config()
    start(graph, config, fakes["project"], ["a.py"])
    graph.get_state(config)
    assert "unregistered type" in caplog.text
