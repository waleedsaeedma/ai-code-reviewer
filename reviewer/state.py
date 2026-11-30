"""Data shapes of the reviewer: what goes in, what comes out, and the graph's memory."""

import operator
from typing import Annotated, Literal, TypedDict

from langgraph.graph.message import add_messages
from pydantic import BaseModel, Field

# Only these values are allowed. With structured output the LLM cannot invent others.
Severity = Literal["high", "medium", "low"]
Category = Literal[
    "secrets",          # API keys, passwords, tokens in code or logs
    "injection",        # SQL / shell / path built from user input
    "auth",             # missing login or permission checks
    "input-check",      # user input or files used without checking
    "error-handling",   # errors swallowed, crashes on empty or None
    "llm-output",       # LLM output used without validation
    "project-rule",     # breaks a rule from PROJECT_CONTEXT.md
    "logic",            # code does not do what it should
    "other",
]


# ---------- 1. A finding: one problem the reviewer found ----------

class FindingDraft(BaseModel):
    """The part the LLM writes. Field descriptions are sent to the LLM as instructions."""

    file: str = Field(description="File path exactly as shown in the review, e.g. 'tutor/quiz.py'.")
    line: int = Field(description="Line number of the problem. Use the numbers shown at the start of each code line.")
    severity: Severity = Field(description="high = security hole, data loss or crash; medium = real bug in some cases; low = small risk or style.")
    category: Category
    problem: str = Field(description="What is wrong and why it matters, in 1-3 simple sentences.")
    evidence: str = Field(description="The exact code line(s) that show the problem, copied from the code.")
    fix: str = Field(description="A concrete suggested fix, short code if it helps.")
    rule: str | None = Field(description="The rule from the project context that this breaks, copied word for word. null if none.")
    skill: str | None = Field(description="Name of the skill that found this problem. null if no skill was used.")


class Finding(FindingDraft):
    """A full finding = the LLM's draft + facts that OUR CODE adds (the LLM never sees these fields)."""

    id: int = 0                                       # number in the final list: #1, #2 ...
    agents: list[str] = Field(default_factory=list)   # ["security"] or ["security", "pattern"] = 🤝
    minor: bool = False                               # low severity + only one agent → folded "Minor" section


class ReviewResult(BaseModel):
    """What one agent returns for one file (the structured output schema)."""

    findings: list[FindingDraft] = Field(description="All real problems found. Empty list if the code is fine.")


# ---------- 2. A review item: one piece of code to review ----------

class ReviewItem(BaseModel):
    """The input to the brain. It does not care if it came from git, all files, or (v3) a GitHub PR."""

    file: str                                               # "tutor/quiz.py"
    code: str                                               # the diff or the whole file, with line numbers
    kind: Literal["diff", "file"]
    changed_lines: list[int] = Field(default_factory=list)  # lines changed in the diff (empty for a whole file)


# ---------- 3. A skill: one file from ai_review/skills/ ----------

class Skill(BaseModel):
    name: str        # "llm-output-safety"
    when: str        # when the skill applies — used to pick matching skills
    severity: str    # default severity for problems this skill finds
    body: str        # the rest of the file: what to check, bad + good example


# ---------- 4. The graph's memory during one review ----------

class ReviewState(TypedDict, total=False):
    # input (from the door)
    mode: str                                  # "changes", "project", "pr", "file" … (shown in BUGS.md)
    project_dir: str                           # where the CODE is (for a PR: a temporary worktree)
    home_dir: str                              # the project YOU own: ai_review/ is read and written here
                                               # (missing = same as project_dir)
    items: list[ReviewItem]
    why: str                                   # commit messages, or the README in project mode
    project_files: list[str]                   # all .py files of the project → kept in the code index

    # context loaded once per review (code context is found per file, inside each agent)
    project_context: str | None                # text of ai_review/PROJECT_CONTEXT.md (None = missing)
    skills: list[Skill]

    # results
    raw_findings: Annotated[list[Finding], operator.add]   # reducer: parallel agents JOIN their lists
    findings: list[Finding]                                 # after merge: clean, numbered list
    errors: Annotated[list[str], operator.add]              # files an agent could not review (shown, never hidden)

    # you in the loop
    messages: Annotated[list, add_messages]                 # your questions + the answers
    verdicts: dict[int, Literal["genuine", "not_bug"]]      # {1: "genuine", 3: "not_bug"}
    reasons: dict[int, str]                                 # why a ❌ finding is OK → Accepted choices


class AgentInput(TypedDict):
    """What Send gives ONE agent task: one file + the shared context."""

    item: ReviewItem
    project_dir: str
    project_context: str | None
    skills: list[Skill]
    why: str
