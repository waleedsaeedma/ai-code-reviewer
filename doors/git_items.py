"""The ONLY file that talks to git (and to GitHub through the `gh` tool).

It turns "what do you want to review?" into the input the brain understands
(ReviewItems + why + the project's .py files). The five targets:

    {"kind": "uncommitted"}              what you changed but did not commit
    {"kind": "branch"}                   this branch since it left main (= what a PR would contain)
    {"kind": "pr", "pr_number": 12}      a GitHub pull request, in a separate worktree folder
    {"kind": "file", "file": "a/b.py"}   one whole file
    {"kind": "project"}                  every .py file
    ("changes" = the v1 mode: uncommitted + not pushed yet, still used by the Streamlit page)
"""

import json
import re
import shutil
import subprocess
from pathlib import Path

from reviewer import DATA_DIR
from reviewer.context_engine import collection_name, number_lines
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


# ---------- target: uncommitted work ----------

def has_commits(project_dir: str | Path) -> bool:
    try:
        git(project_dir, "rev-parse", "--verify", "HEAD")
        return True
    except GitError:
        return False


def uncommitted_items(project_dir: str | Path) -> list[ReviewItem]:
    """Only what is NOT committed yet (staged + not staged + new files). Commits never count."""
    check_repo(project_dir)
    if not has_commits(project_dir):                    # brand-new repo: every file is new work
        return [i for f in project_files(project_dir) if (i := new_file_item(project_dir, f))]
    items = parse_diff(git(project_dir, "diff", "-U3", "--no-color", "HEAD"))
    for rel in git(project_dir, "ls-files", "--others", "--exclude-standard").splitlines():
        if reviewable(rel) and (item := new_file_item(project_dir, rel)):
            items.append(item)
    return items


# ---------- target: this branch vs main ----------

def main_base(project_dir: str | Path) -> str:
    """Where this branch left main. On main itself there is no branch to review."""
    branch = git(project_dir, "rev-parse", "--abbrev-ref", "HEAD").strip()
    if branch in ("main", "master"):
        raise GitError(f"You are on {branch}. Switch to a branch, or review your uncommitted work.")
    for ref in ("origin/main", "main", "origin/master", "master"):
        try:
            return git(project_dir, "merge-base", "HEAD", ref).strip()
        except GitError:
            continue
    raise GitError("No main or master branch found to compare with.")


def branch_items(project_dir: str | Path) -> tuple[list[ReviewItem], str]:
    """The committed changes of this branch (what a pull request would contain) + their messages."""
    check_repo(project_dir)
    base = main_base(project_dir)
    items = parse_diff(git(project_dir, "diff", "-U3", "--no-color", base, "HEAD"))
    log = git(project_dir, "log", "--format=- %s%n%b", f"{base}..HEAD")
    why = "\n".join(line for line in log.splitlines() if line.strip())[:MAX_WHY_CHARS]
    return items, why


# ---------- target: one file ----------

def file_item(project_dir: str | Path, rel: str) -> ReviewItem:
    rel = rel.replace("\\", "/")
    path = Path(project_dir) / rel
    if not path.is_file():
        raise GitError(f"File not found: {rel}")
    if not rel.endswith(".py"):
        raise GitError("Only Python (.py) files can be reviewed.")
    return ReviewItem(file=rel, code=number_lines(path.read_text(encoding="utf-8", errors="replace")),
                      kind="file")


# ---------- target: a GitHub pull request ----------

def gh(project_dir: str | Path, *args: str) -> str:
    """Run the GitHub CLI. Missing or not logged in → a clear message, not a crash."""
    if shutil.which("gh") is None:
        raise GitError("Reviewing pull requests needs the GitHub CLI: install it from "
                       "https://cli.github.com and run `gh auth login`.")
    result = subprocess.run(["gh", *args], cwd=project_dir, capture_output=True, text=True,
                            encoding="utf-8", errors="replace")
    if result.returncode != 0:
        raise GitError(result.stderr.strip() or f"gh {' '.join(args)} failed")
    return result.stdout


def list_prs(project_dir: str | Path) -> list[dict]:
    """Open pull requests: [{"number": 12, "title": "...", "branch": "..."}]."""
    check_repo(project_dir)
    prs = json.loads(gh(project_dir, "pr", "list", "--state", "open", "--limit", "30",
                        "--json", "number,title,headRefName"))
    return [{"number": p["number"], "title": p["title"], "branch": p["headRefName"]} for p in prs]


def pr_info(project_dir: str | Path, number: int) -> dict:
    """Title, description and base branch of one PR (from GitHub)."""
    return json.loads(gh(project_dir, "pr", "view", str(number), "--json", "title,body,baseRefName"))


def fetch(project_dir: str | Path, ref: str) -> str:
    """Download a ref from GitHub WITHOUT changing your branches; returns its commit id."""
    git(project_dir, "fetch", "--quiet", "origin", ref)
    return git(project_dir, "rev-parse", "FETCH_HEAD").strip()


def worktree_for(project_dir: str | Path, commit: str, data_dir: Path) -> Path:
    """A second folder with the PR's code. Reused for the next PR, so the index stays cheap.

    Your own folder (and any uncommitted work in it) is never touched.
    """
    path = data_dir / "worktrees" / collection_name(project_dir)
    if path.is_dir() and (path / ".git").exists():
        try:
            git(path, "checkout", "--quiet", "--detach", "--force", commit)
            return path
        except GitError:
            pass                                           # broken worktree → make a new one
    git(project_dir, "worktree", "prune")
    if path.exists():
        shutil.rmtree(path, ignore_errors=True)
    path.parent.mkdir(parents=True, exist_ok=True)
    git(project_dir, "worktree", "add", "--quiet", "--detach", "--force", str(path), commit)
    return path


def pr_review(project_dir: str | Path, number: int, data_dir: Path) -> dict:
    """Everything for reviewing PR #number: items from GitHub's exact changes, code in the worktree."""
    check_repo(project_dir)
    info = pr_info(project_dir, number)
    head = fetch(project_dir, f"pull/{number}/head")
    base = fetch(project_dir, info["baseRefName"])
    start = git(project_dir, "merge-base", base, head).strip()       # where the PR left its base
    worktree = worktree_for(project_dir, head, data_dir)
    items = parse_diff(git(project_dir, "diff", "-U3", "--no-color", start, head))
    why = f"PR #{number}: {info['title']}\n\n{info.get('body') or ''}".strip()[:MAX_WHY_CHARS]
    return {"items": items, "why": why, "project_dir": str(worktree),
            "project_files": project_files(worktree)}


# ---------- everything the graph needs + the price ----------

def prepare(project_dir: str | Path, target: dict, data_dir: Path | None = None) -> dict:
    """The input for graph.invoke(...) for any target. home_dir = your project (ai_review/ lives there)."""
    home = str(Path(project_dir).resolve())
    kind = target.get("kind")
    review = {"mode": kind, "home_dir": home, "project_dir": home}

    if kind == "uncommitted":
        review |= {"items": uncommitted_items(home), "why": ""}
    elif kind == "branch":
        items, why = branch_items(home)
        review |= {"items": items, "why": why}
    elif kind == "pr":
        review |= pr_review(home, int(target["pr_number"]), Path(data_dir or DATA_DIR))
    elif kind == "file":
        check_repo(home)
        review |= {"items": [file_item(home, target["file"])], "why": ""}
    elif kind == "project":
        review |= {"items": project_items(home), "why": readme_why(home)}
    elif kind == "changes":                                   # the v1 mode (Streamlit page)
        review |= {"items": changed_items(home), "why": commit_messages(home)}
    else:
        raise GitError(f"Unknown review target: {kind!r}")

    review.setdefault("project_files", project_files(home))
    if target.get("why"):                                      # a line the user typed wins
        review["why"] = target["why"]
    return review


def prepare_review(project_dir: str | Path, mode: str) -> dict:
    """v1 shortcut: mode "changes" or "project" (used by the Streamlit page and the eval)."""
    return prepare(project_dir, {"kind": mode})


def estimate_cost(items: list[ReviewItem]) -> dict:
    """About how much a review costs: every file is reviewed by every agent."""
    tasks = len(items) * len(AGENTS)
    input_tokens = sum((len(item.code) + PROMPT_CHARS) / 4 for item in items) * len(AGENTS)
    output_tokens = tasks * OUTPUT_TOKENS
    dollars = input_tokens / 1e6 * PRICE_IN + output_tokens / 1e6 * PRICE_OUT
    return {"files": len(items), "tasks": tasks, "dollars": round(dollars, 2)}
