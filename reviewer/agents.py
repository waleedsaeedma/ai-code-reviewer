"""The specialist agents. Each Send task = ONE file reviewed by ONE agent.

Flow of one task:  find context (per file) → build messages → ONE LLM call → findings
"""

from functools import lru_cache

from langchain_openai import ChatOpenAI

from reviewer import CHAT_MODEL
from reviewer.context_engine import get_index
from reviewer.project_files import fit_skills
from reviewer.prompts import review_messages
from reviewer.state import AgentInput, Finding, FindingDraft, ReviewResult


@lru_cache(maxsize=1)
def reviewer_llm():
    """Created on first use (not on import), so tests never need an API key."""
    return ChatOpenAI(model=CHAT_MODEL, max_retries=3).with_structured_output(ReviewResult)


def review_with_llm(messages: list) -> list[FindingDraft]:
    """The ONLY place an agent talks to the LLM. Tests replace this one function with a fake."""
    return reviewer_llm().invoke(messages).findings


def run_agent(agent: str, task: AgentInput) -> dict:
    item = task["item"]
    errors = []

    # 1. selective context for THIS file (security does not need "similar code", pattern does)
    try:
        context = get_index(task["project_dir"]).context_for(
            item, why=task["why"], similar=(agent == "pattern"))
    except Exception as error:               # no context is bad, but still better than no review
        context = ""
        errors.append(f"{agent} agent: no related code for {item.file} ({error})")

    # 2. one LLM call
    messages = review_messages(agent, item, task["project_context"], fit_skills(task["skills"]),
                               context, task["why"])
    try:
        drafts = review_with_llm(messages)
    except Exception as error:
        return {"errors": errors + [f"{agent} agent could not review {item.file}: {error}"]}

    # 3. our code adds the facts it knows for sure
    findings = [Finding(**d.model_dump() | {"file": item.file}, agents=[agent]) for d in drafts]
    return {"raw_findings": findings, "errors": errors}


# The two graph nodes. Send gives each one an AgentInput (one file + shared context).

def security_agent(task: AgentInput) -> dict:
    return run_agent("security", task)


def pattern_agent(task: AgentInput) -> dict:
    return run_agent("pattern", task)
