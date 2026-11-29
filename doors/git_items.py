"""The ONLY file that talks to git. It turns "review my changes" or "review my project"
into the input the brain understands (ReviewItems + why + the project's .py files).
"""

import re
import subprocess
from pathlib import Path

from reviewer.context_engine import number_lines
from reviewer.graph import AGENTS
from reviewer.project_files import AI_REVIEW_DIR
from reviewer.state import ReviewItem

# gpt-6.1-terra prices per 1M tokens (OpenAI price list, 2026-11-29) — for the cost estimate only
PRICE_IN, PRICE_OUT = 1.00, 5.00
PROMPT_CHARS = 17_000        # agent prompt + project context + related code, per task (about)
OUTPUT_TOKENS = 700          # findings written per task (about)
MAX_WHY_CHARS = 2000         # README / commit messages given as the "why"


class GitError(Exception):
    """A git problem explained in plain words (shown on the page)."""


def git(project_dir: str | Path, *args: str) -> str:
    result = subprocess.run(["git", "-c", "core.quotepath=false", *args], cwd=project_dir,
                            capture_output=True, text=True, encoding="utf-8", errors="replace")
    if result.returncode != 0:
        raise GitError(result.stderr.strip() or f"git {' '.join(args)} failed")
    return result.stdout


def check_repo(project_dir: str | Path) -> None:
    if not Path(project_dir).is_dir():
        raise GitError(f"Folder not found: {project_dir}")
    try:
        git(project_dir, "rev-parse", "--is-inside-work-tree")
    except GitError:
        raise GitError("This folder is not a git repository. Run `git init` in it first.") from None


def reviewable(path: str) -> bool:
    """Python files only, and never the reviewer's own ai_review/ folder."""
    return path.endswith(".py") and not path.startswith(f"{AI_REVIEW_DIR}/")


def project_files(project_dir: str | Path) -> list[str]:
    """All .py files git knows or would add (tracked + new), without what .gitignore skips."""
    out = git(project_dir, "ls-files", "--cached", "--others", "--exclude-standard")
    return sorted(f for f in out.splitlines()
                  if reviewable(f) and (Path(project_dir) / f).is_file())   # deleted files are gone


# ---------- review changes ----------

def base_commit(project_dir: str | Path) -> str:
    """What "my changes" are compared with:
    on a feature branch → where it left main;  else → what is on GitHub (unpushed commits count);
    no GitHub, no branch → the last commit (only uncommitted changes count).
    """
    branch = git(project_dir, "rev-parse", "--abbrev-ref", "HEAD").strip()
    candidates = []
    if branch not in ("main", "master"):
        candidates += ["origin/main", "main", "origin/master", "master"]
    candidates.append("@{upstream}")
    for ref in candidates:
        try:
            return git(project_dir, "merge-base", "HEAD", ref).strip()
        except GitError:
            continue
    return "HEAD"


def parse_diff(diff: str) -> list[ReviewItem]:
    """`git diff` text → one ReviewItem per changed .py file.

    Every kept line shows its NEW line number; "+" = new/changed, "-" = removed (no number).
    """
    items: list[ReviewItem] = []
    file, code, changed, line_no = None, [], [], 0

    def flush():
        if file and reviewable(file) and changed:
            items.append(ReviewItem(file=file, code="\n".join(code), kind="diff", changed_lines=changed))

    for line in diff.splitlines():
        if line.startswith("diff --git"):
            flush()
            file, code, changed = None, [], []
        elif line.startswith("+++ "):
            file = None if line == "+++ /dev/null" else line[6:]          # /dev/null = file deleted
        elif line.startswith("@@"):
            line_no = int(re.match(r"@@ -\d+(?:,\d+)? \+(\d+)", line).group(1))
            code.append("     ...")
        elif file is None or line.startswith("\\"):    # header lines come BEFORE "+++" (file is None);
            continue                                    # "\ No newline at end of file" → skip
        elif line.startswith("+"):
            code.append(f"{line_no:>4} + {line[1:]}")
            changed.append(line_no)
            line_no += 1
        elif line.startswith("-"):
            code.append(f"     - {line[1:]}")
        elif line.startswith(" "):
            code.append(f"{line_no:>4}   {line[1:]}")
            line_no += 1
    flush()
    return items


def new_file_item(project_dir: str | Path, rel: str) -> ReviewItem | None:
    """A brand-new file git does not track yet: every line is a "+" line."""
    lines = (Path(project_dir) / rel).read_text(encoding="utf-8", errors="replace").splitlines()
    if not lines:
        return None
    code = "\n".join(f"{n:>4} + {text}" for n, text in enumerate(lines, 1))
    return ReviewItem(file=rel, code=code, kind="diff", changed_lines=list(range(1, len(lines) + 1)))


def changed_items(project_dir: str | Path) -> list[ReviewItem]:
    """Everything not on GitHub / main yet: committed-but-not-pushed + uncommitted + new files."""
    check_repo(project_dir)
    items = parse_diff(git(project_dir, "diff", "-U3", "--no-color", base_commit(project_dir)))
    untracked = git(project_dir, "ls-files", "--others", "--exclude-standard").splitlines()
    for rel in untracked:
        if reviewable(rel) and (item := new_file_item(project_dir, rel)):
            items.append(item)
    return items


def commit_messages(project_dir: str | Path) -> str:
    """The "why": messages of the commits that are part of the changes."""
    base = base_commit(project_dir)
    if base == "HEAD":
        return ""
    log = git(project_dir, "log", "--format=- %s%n%b", f"{base}..HEAD")
    return "\n".join(line for line in log.splitlines() if line.strip())[:MAX_WHY_CHARS]


# ---------- review project ----------

def project_items(project_dir: str | Path) -> list[ReviewItem]:
    """Every .py file, whole, with line numbers. Empty files are skipped (nothing to review)."""
    check_repo(project_dir)
    items = []
    for rel in project_files(project_dir):
        text = (Path(project_dir) / rel).read_text(encoding="utf-8", errors="replace")
        if text.strip():
            items.append(ReviewItem(file=rel, code=number_lines(text), kind="file"))
    return items


def readme_why(project_dir: str | Path) -> str:
    for name in ("README.md", "README.rst", "README.txt", "README"):
        path = Path(project_dir) / name
        if path.is_file():
            return path.read_text(encoding="utf-8", errors="replace")[:MAX_WHY_CHARS]
    return ""


# ---------- everything the graph needs + the price ----------

def prepare_review(project_dir: str | Path, mode: str) -> dict:
    """The input for graph.invoke(...) for mode "changes" or "project"."""
    project_dir = str(Path(project_dir).resolve())
    if mode == "changes":
        items, why = changed_items(project_dir), commit_messages(project_dir)
    else:
        items, why = project_items(project_dir), readme_why(project_dir)
    return {"mode": mode, "project_dir": project_dir, "items": items, "why": why,
            "project_files": project_files(project_dir)}


def estimate_cost(items: list[ReviewItem]) -> dict:
    """About how much a review costs: every file is reviewed by every agent."""
    tasks = len(items) * len(AGENTS)
    input_tokens = sum((len(item.code) + PROMPT_CHARS) / 4 for item in items) * len(AGENTS)
    output_tokens = tasks * OUTPUT_TOKENS
    dollars = input_tokens / 1e6 * PRICE_IN + output_tokens / 1e6 * PRICE_OUT
    return {"files": len(items), "tasks": tasks, "dollars": round(dollars, 2)}
