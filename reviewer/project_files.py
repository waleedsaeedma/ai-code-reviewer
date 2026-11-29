"""Files the reviewer reads and writes INSIDE the reviewed project (all in its ai_review/ folder):

    ai_review/PROJECT_CONTEXT.md   what the project does, folders, rules, accepted choices
    ai_review/skills/*.md          deeper knowledge, used only when it matches the code
    ai_review/BUGS.md              genuine bugs you approved, as a checklist
"""

import re
from datetime import date
from pathlib import Path

from reviewer.merge import LINE_GAP
from reviewer.state import Finding, Skill

AI_REVIEW_DIR = "ai_review"
TEMPLATES = Path(__file__).resolve().parent.parent / "templates"
MAX_SKILLS_CHARS = 6000         # skills given to an agent: about 10 small skills (keep context small)
EMOJI = {"high": "🔴", "medium": "🟠", "low": "🟡"}
BUGS_HEADER = "# Bugs\n\nGenuine bugs found by AI_Code_Reviewer. Tick [x] when a bug is fixed.\n"


def review_dir(project_dir: str | Path) -> Path:
    return Path(project_dir) / AI_REVIEW_DIR


# ---------- PROJECT_CONTEXT.md ----------

def read_project_context(project_dir: str | Path) -> str | None:
    """The text of PROJECT_CONTEXT.md, or None if the project does not have one yet."""
    path = review_dir(project_dir) / "PROJECT_CONTEXT.md"
    return path.read_text(encoding="utf-8") if path.is_file() else None


def create_context_file(project_dir: str | Path) -> Path:
    """Copy the empty template into the project (only if there is no context file yet)."""
    path = review_dir(project_dir) / "PROJECT_CONTEXT.md"
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text((TEMPLATES / "PROJECT_CONTEXT.md").read_text(encoding="utf-8"), encoding="utf-8")
    return path


def add_accepted_choice(project_dir: str | Path, finding: Finding, reason: str,
                        today: date | None = None) -> None:
    """Add a line under '## Accepted choices', so the reviewer stops reporting it."""
    path = create_context_file(project_dir)
    first_sentence = finding.problem.split(". ")[0].rstrip(".")
    line = f"- {finding.file}: {first_sentence} — OK because: {reason.strip()} ({today or date.today()})"

    lines = path.read_text(encoding="utf-8").splitlines()
    if "## Accepted choices" not in lines:
        lines += ["", "## Accepted choices", ""]
    # insert at the END of the section = just before the next "## " heading (or the end of the file)
    start = lines.index("## Accepted choices") + 1
    end = next((i for i in range(start, len(lines)) if lines[i].startswith("## ")), len(lines))
    while end > start and not lines[end - 1].strip():          # not after trailing empty lines
        end -= 1
    lines.insert(end, line)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


# ---------- skills ----------

def parse_frontmatter(text: str) -> tuple[dict[str, str], str]:
    """'---\\nname: x\\n---\\nbody' → ({'name': 'x'}, 'body'). Hand-made: no extra library."""
    if not text.startswith("---"):
        return {}, text
    parts = text.split("---", 2)               # ["", "name: x\n...", "\nbody"]
    if len(parts) < 3:
        return {}, text
    meta = {}
    for line in parts[1].splitlines():
        if ":" in line:
            key, value = line.split(":", 1)    # split at the FIRST ":" only (values may contain ":")
            meta[key.strip()] = value.strip().strip('"')
    return meta, parts[2].strip()


def load_skills(project_dir: str | Path) -> list[Skill]:
    skills = []
    for path in sorted((review_dir(project_dir) / "skills").glob("*.md")):
        meta, body = parse_frontmatter(path.read_text(encoding="utf-8"))
        skills.append(Skill(name=meta.get("name") or path.stem,
                            when=meta.get("when", ""),
                            severity=meta.get("severity", "medium"),
                            body=body))
    return skills


def fit_skills(skills: list[Skill], max_chars: int = MAX_SKILLS_CHARS) -> list[Skill]:
    """The skills that fit in the agent's prompt. The AGENT decides which ones match the code.

    (We measured embedding matching on real Study Coach code: it picked a pure-code file for the
    LLM skill and missed an LLM file. The agent reads the code, so it decides much better.)
    """
    chosen, used = [], 0
    for skill in skills:
        size = len(skill.when) + len(skill.body)
        if used + size <= max_chars:
            chosen.append(skill)
            used += size
    return chosen


# ---------- BUGS.md ----------

ENTRY = re.compile(r"^## \[(?P<done>[ x])\] #(?P<number>\d+)", re.MULTILINE)
WHERE = re.compile(r"- \*\*File:\*\* (?P<file>.+), line (?P<line>\d+)\n- \*\*Category:\*\* (?P<category>\S+)")


def open_bugs(text: str) -> list[tuple[str, int, str]]:
    """(file, line, category) of every bug in BUGS.md that is NOT ticked yet."""
    bugs = []
    for block in re.split(r"(?=^## \[)", text, flags=re.MULTILINE):   # one block per entry
        entry, where = ENTRY.search(block), WHERE.search(block)
        if entry and where and entry["done"] == " ":
            bugs.append((where["file"], int(where["line"]), where["category"]))
    return bugs


def format_bug(number: int, f: Finding, mode: str, today: date) -> str:
    agents = " + ".join(f.agents) + (" (🤝 both agents)" if len(f.agents) > 1 else "")
    evidence = "\n".join("  " + line for line in f.evidence.strip().splitlines())   # indent inside the list
    lines = [f"## [ ] #{number} {EMOJI[f.severity]} {f.severity} — {f.problem.split('. ')[0].rstrip('.')}",
             f"- **File:** {f.file}, line {f.line}",
             f"- **Category:** {f.category}",
             f"- **Found by:** {agents}",
             f"- **Problem:** {f.problem}",
             f"- **Evidence:**\n  ```python\n{evidence}\n  ```",
             f"- **Suggested fix:** {f.fix}"]
    if f.rule:
        lines.append(f"- **Breaks rule:** {f.rule}")
    if f.skill:
        lines.append(f"- **Found with skill:** {f.skill}")
    lines.append(f"- **Found on:** {today} (review {mode})")
    return "\n".join(lines)


def save_bugs(project_dir: str | Path, findings: list[Finding], mode: str,
              today: date | None = None) -> int:
    """Add the genuine findings to BUGS.md. Skips bugs that are already open there. Returns how many were added."""
    path = review_dir(project_dir) / "BUGS.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    text = path.read_text(encoding="utf-8") if path.exists() else BUGS_HEADER
    already_open = open_bugs(text)
    next_number = len(ENTRY.findall(text)) + 1

    added = []
    for f in findings:
        duplicate = any(file == f.file and category == f.category and abs(line - f.line) <= LINE_GAP
                        for file, line, category in already_open)
        if duplicate:
            continue
        added.append(format_bug(next_number, f, mode, today or date.today()))
        already_open.append((f.file, f.line, f.category))      # also no duplicates within this batch
        next_number += 1

    if added:
        path.write_text(text.rstrip("\n") + "\n\n" + "\n\n".join(added) + "\n", encoding="utf-8")
    return len(added)
