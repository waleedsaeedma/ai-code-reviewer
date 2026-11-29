"""Planted-bugs eval: plant 10 bugs with a KNOWN severity in a copy of Study Coach, review the
changes, and compare expected vs found.  Real LLM → costs a few cents.  Run from the project folder:

    .venv\\Scripts\\python evals\\planted_bugs.py                    (Study_Coach next to this project)
    .venv\\Scripts\\python evals\\planted_bugs.py C:\\path\\to\\Study_Coach

Your real Study Coach is never changed: everything happens in a temporary copy.
The changes are read by the real door (doors/git_items.py), so this also tests that file.
"""

import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))     # so "import reviewer" works

from dotenv import load_dotenv                                       # noqa: E402

from doors.git_items import prepare_review                           # noqa: E402
from reviewer.graph import build_graph, new_review_config            # noqa: E402

# the Study Coach folder next to this project, or the path given on the command line
SOURCE = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[2] / "Study_Coach"
LINE_GAP = 3                     # a finding within 3 lines of the planted line counts as "found"


@dataclass
class Bug:
    id: str
    severity: str                # what WE expect
    file: str
    find: str                    # exact original text
    replace: str                 # the text with the bug in it
    marker: str                  # a piece of the bug, to find its line number after planting
    what: str
    also: str = ""               # a 2nd piece, when the bug lives on two lines (e.g. invoke + json.loads)


BUGS = [
    Bug("H1", "high", "live/server.py",
        '    response = httpx.post(\n',
        '    print(f"creating session with key {os.environ[\'OPENAI_API_KEY\']}")\n    response = httpx.post(\n',
        "creating session with key", "prints the OpenAI API key"),
    Bug("H2", "high", "live/tools.py",
        'return HANDLERS[name](student_id, **json.loads(arguments or "{}"))',
        'return HANDLERS[name](student_id, **eval(arguments or "{}"))',
        "**eval(arguments", "eval() on arguments sent by the browser"),
    Bug("H3", "high", "app.py",
        "        path = UPLOAD_DIR / student_id / uploaded.name\n",
        "        path = UPLOAD_DIR / name / uploaded.name\n",
        "UPLOAD_DIR / name /", "upload path from the raw name, not the cleaned student_id"),
    Bug("M1", "medium", "tutor/nodes/quiz.py",
        "    grade = grade_llm.invoke(CHECK_ANSWER_PROMPT.format(",
        "    reply = llm.invoke(CHECK_ANSWER_PROMPT.format(",
        "reply = llm.invoke(CHECK_ANSWER_PROMPT", "grading parses LLM text with json.loads",
        also="grade = Grade(**json.loads(reply.content))"),
    Bug("M2", "medium", "tutor/rules.py",
        "    left = max_q - total_asked\n",
        "    left = max_q - total_asked + 1\n",
        "max_q - total_asked + 1", "off-by-one: one question past the maximum"),
    Bug("L1", "low", "tutor/nodes/explain.py",
        '    if state["simplify_count"] < MAX_SIMPLIFY:',
        '    if state["simplify_count"] < 2:',
        'simplify_count"] < 2', "magic number 2 instead of MAX_SIMPLIFY"),
    Bug("L2", "low", "tutor/nodes/quiz.py",
        "    score = profile.mastery.setdefault(topic, TopicScore())\n",
        "    score = profile.mastery.setdefault(topic, TopicScore())\n    total = score.correct + score.wrong\n",
        "total = score.correct + score.wrong", "variable computed but never used"),
    Bug("L3", "low", "tutor/rules.py",
        "    reply = reply.strip()\n",
        "    reply = reply.strip()\n    print(\"parse_number got:\", reply)\n",
        'print("parse_number got:"', "leftover debug print"),
    Bug("L4", "low", "tutor/nodes/quiz.py",
        "    n = parse_number(reply)                       # \"7\" -> 7, free and fast\n",
        "    n = int(reply) if reply.strip().isdigit() else None\n",
        "n = int(reply) if reply.strip().isdigit()", "rewrites parse_number by hand"),
    Bug("L5", "low", "tutor/nodes/quiz.py",
        "    max_q = max_questions(pages[topic] if topic in pages else sum(pages.values()))\n",
        "    max_q = max_questions(pages[topic] if topic in pages else CountPages(pages))\n",
        "def CountPages", "camelCase helper (project uses snake_case)"),
]

# extra edits that make two of the bugs complete (part of the same change, no new bug)
EXTRA = [
    ("tutor/nodes/quiz.py", "import random\n", "import json\nimport random\n"),
    ("tutor/nodes/quiz.py", "    ))\n    if grade.wants_to_stop:",
     "    ))\n    grade = Grade(**json.loads(reply.content))\n    if grade.wants_to_stop:"),
    ("tutor/nodes/quiz.py", "\n\n# ---------- nodes ----------\n",
     "\n\ndef CountPages(pages):\n    return sum(pages.values())\n\n\n# ---------- nodes ----------\n"),
]

PROJECT_CONTEXT = """\
# Project context

## What this project does
Study Coach is a LangGraph study tutor. Students upload course notes (PDF); the tutor explains
topics with citations, quizzes them, and remembers weak topics. Streamlit app (app.py), a live voice
call (live/), and the LangGraph pipeline (tutor/).

## Folders and what each one is for
- tutor/nodes/: the graph nodes (start, explain, quiz)
- tutor/rules.py: plain-code rules and ALL limits/thresholds as named constants
- live/: FastAPI server + tools for the live voice call
- notes_loader/: reads PDFs into Chroma

## Our rules
- Never print or log API keys or other secrets.
- Student names must go through the same cleaning as clean_id() before they are used in file paths or ids.
- LLM output is always read with structured output (with_structured_output), never parsed by hand.
- Limits and thresholds live as named constants in tutor/rules.py; never repeat their numbers in other files.
- Never hide errors.
- Function and variable names use snake_case.
- Use the existing helpers in tutor/rules.py and tutor/tools.py instead of rewriting them.

## Accepted choices
- tutor/voice.py: answers longer than 4,000 characters are cut — OK because: the speech API limit is 4,096 characters. (2026-11-29)
"""

SKILL = """\
---
name: llm-output-safety
when: code that calls an LLM and uses its reply (invoke, structured output, JSON parsing)
severity: medium
---
## What to check
- The reply is read with with_structured_output(Schema), not json.loads / regex on reply.content.
- A failed or empty reply cannot crash the node.

## Bad example
reply = llm.invoke(prompt)
data = json.loads(reply.content)

## Good example
data = llm.with_structured_output(Schema).invoke(prompt)
"""


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True,
                          encoding="utf-8", check=True).stdout


def make_copy() -> Path:
    """Copy Study Coach's .py files + README into a temp folder and commit them (clean start)."""
    root = Path(tempfile.mkdtemp(prefix="planted_study_coach_"))
    for rel in git(SOURCE, "ls-files").split("\n"):
        if rel.endswith(".py") or rel == "README.md":
            target = root / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(SOURCE / rel, target)
    (root / "ai_review" / "skills").mkdir(parents=True)
    (root / "ai_review" / "PROJECT_CONTEXT.md").write_text(PROJECT_CONTEXT, encoding="utf-8")
    (root / "ai_review" / "skills" / "llm-output-safety.md").write_text(SKILL, encoding="utf-8")
    git(root, "init", "-q")
    git(root, "add", ".")
    git(root, "-c", "user.name=eval", "-c", "user.email=eval@local", "commit", "-q", "-m", "clean start")
    return root


def plant(root: Path) -> dict[str, list[int]]:
    """Plant every bug. Returns bug id → the line number(s) where the bug now is."""
    edits = [(b.file, b.find, b.replace) for b in BUGS] + EXTRA
    for file, find, replace in edits:
        path = root / file
        text = path.read_text(encoding="utf-8")
        assert text.count(find) == 1, f"{file}: text to replace not found exactly once: {find!r}"
        path.write_text(text.replace(find, replace), encoding="utf-8")
    lines = {}
    for b in BUGS:
        content = (root / b.file).read_text(encoding="utf-8").splitlines()
        pieces = [b.marker] + ([b.also] if b.also else [])
        lines[b.id] = [i for i, line in enumerate(content, 1) if any(p in line for p in pieces)]
    return lines


def near(finding, bug: Bug, planted_at: dict) -> bool:
    return finding.file == bug.file and any(abs(finding.line - n) <= LINE_GAP for n in planted_at[bug.id])


def main():
    load_dotenv(Path(__file__).resolve().parent.parent / ".env")
    root = make_copy()
    planted_at = plant(root)
    review = prepare_review(root, "changes")             # the real door: git diff → items
    review["why"] = "Small improvements to the quiz, the live server and the upload."
    items = review["items"]
    print(f"Copy: {root}\nPlanted {len(BUGS)} bugs in {len(items)} files → {len(items) * 2} agent tasks\n")

    start = time.time()
    graph, config = build_graph(), new_review_config()
    state = graph.invoke(review, config)
    findings = state["findings"]
    print(f"Review took {time.time() - start:.0f}s, {len(findings)} findings, errors: {state.get('errors')}\n")

    # match: same file + within LINE_GAP lines of the planted line
    used = set()
    print(f"{'bug':4} {'expected':9} {'found as':12} {'agents':18} what")
    for b in BUGS:
        match = next((f for f in findings if f.id not in used and near(f, b, planted_at)), None)
        if match:
            used.add(match.id)
            tag = "same ✅" if match.severity == b.severity else f"{match.severity} ⚠️"
            agents = " + ".join(match.agents) + (" 🤝" if len(match.agents) > 1 else "")
            print(f"{b.id:4} {b.severity:9} {('#' + str(match.id) + ' ' + tag):12} {agents:18} {b.what}")
        else:
            print(f"{b.id:4} {b.severity:9} {'MISSED ❌':12} {'':18} {b.what}")

    found = len(used)
    same_sev = sum(1 for b in BUGS for f in findings
                   if f.id in used and near(f, b, planted_at) and f.severity == b.severity)

    # extra = not matched. "2nd view" = near a planted bug (another angle on it); "new" = elsewhere
    extra = [f for f in findings if f.id not in used]
    print(f"\nExtra findings: {len(extra)}")
    for f in extra:
        kind = "2nd view of a planted bug" if any(near(f, b, planted_at) for b in BUGS) else "NEW"
        print(f"  #{f.id} [{f.severity}] {f.file}:{f.line} ({kind}) — {f.problem[:100]}")

    print(f"\nFound {found}/{len(BUGS)} planted bugs (recall {found / len(BUGS):.0%}), "
          f"same severity as expected: {same_sev}/{found}, extra findings: {len(extra)}")
    print("Ranking (top of the list first): "
          + "  ".join(f"#{f.id}={next((b.id for b in BUGS if near(f, b, planted_at)), 'new')}" for f in findings))


if __name__ == "__main__":
    main()
