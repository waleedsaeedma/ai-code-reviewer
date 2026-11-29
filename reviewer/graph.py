"""The reviewer graph: all nodes and arrows in one place.

    START → load_project ─fan_out (Send)─→ security_agent ×N ┐
                                        └→ pattern_agent  ×N ┴→ merge_results → wait_for_you ⏸
    wait_for_you ⇄ answer_question          (your questions, as many as you want)
    wait_for_you → save_results → END       (when you press Submit)
"""

import uuid

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.graph import END, START, StateGraph
from langgraph.types import Send

from reviewer.agents import pattern_agent, security_agent
from reviewer.nodes import answer_question, load_project, merge_results, save_results, wait_for_you
from reviewer.state import ReviewState

AGENTS = {"security_agent": security_agent, "pattern_agent": pattern_agent}   # add a v2 agent here
MAX_CONCURRENCY = 5       # at most 5 LLM calls at the same time (OpenAI rejects floods of requests)

# our own classes that the checkpointer saves inside the state (same fix as Study Coach)
SAFE_TYPES = [("reviewer.state", name) for name in ("Finding", "ReviewItem", "Skill")]


def fan_out(state: ReviewState) -> list[Send] | str:
    """Map step: one task per (file × agent). 3 files + 2 agents = 6 tasks, all in parallel."""
    shared = {"project_dir": state["project_dir"],
              "project_context": state.get("project_context"),
              "skills": state.get("skills", []),
              "why": state.get("why", "")}
    tasks = [Send(agent, {"item": item, **shared})
             for item in state.get("items", [])
             for agent in AGENTS]
    return tasks or "merge_results"          # nothing to review → straight to the (empty) list


def build_graph(checkpointer=None):
    builder = StateGraph(ReviewState)

    builder.add_node("load_project", load_project)
    for name, agent in AGENTS.items():
        builder.add_node(name, agent)
    builder.add_node("merge_results", merge_results)
    builder.add_node("wait_for_you", wait_for_you)          # goes on by Command(goto=...)
    builder.add_node("answer_question", answer_question)
    builder.add_node("save_results", save_results)

    builder.add_edge(START, "load_project")
    builder.add_conditional_edges("load_project", fan_out, [*AGENTS, "merge_results"])
    for name in AGENTS:
        builder.add_edge(name, "merge_results")   # reduce step: waits for ALL tasks, then merges once
    builder.add_edge("merge_results", "wait_for_you")
    builder.add_edge("answer_question", "wait_for_you")
    builder.add_edge("save_results", END)

    if checkpointer is None:                      # the interrupt needs a checkpointer to pause
        checkpointer = InMemorySaver(serde=JsonPlusSerializer(allowed_msgpack_modules=SAFE_TYPES))
    return builder.compile(checkpointer=checkpointer)


def new_review_config() -> dict:
    """Every review gets its own thread (a fresh state), and a concurrency limit."""
    return {"configurable": {"thread_id": str(uuid.uuid4())}, "max_concurrency": MAX_CONCURRENCY}
