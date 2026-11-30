"""git_items in a TEMPORARY git repo (tmp_path) — your real projects are never touched."""

import subprocess
from pathlib import Path

import pytest

from doors.git_items import (GitError, changed_items, commit_messages, estimate_cost, parse_diff,
                             prepare_review, project_files, project_items)

APP = "def a():\n    return 1\n\n\ndef b():\n    return 2\n"


def run(cwd, *args):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


def commit(repo, message):
    run(repo, "add", ".")
    run(repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", message)


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "proj"
    (root / "app").mkdir(parents=True)
    (root / "data").mkdir()
    (root / "ai_review").mkdir()
    (root / "app" / "main.py").write_text(APP, encoding="utf-8")
    (root / "app" / "__init__.py").write_text("", encoding="utf-8")
    (root / "data" / "secret.py").write_text("x = 1\n", encoding="utf-8")       # ignored
    (root / "ai_review" / "helper.py").write_text("y = 2\n", encoding="utf-8")  # reviewer's folder
    (root / ".gitignore").write_text("data/\n", encoding="utf-8")
    (root / "README.md").write_text("# Demo\nA tiny demo project.\n", encoding="utf-8")
    run(root, "init", "-q", "-b", "main")
    commit(root, "first")
    return root


def test_project_files_skips_ignored_and_ai_review(repo):
    assert project_files(repo) == ["app/__init__.py", "app/main.py"]


def test_no_changes_nothing_to_review(repo):
    assert changed_items(repo) == []


def test_changed_line_numbers(repo):
    (repo / "app" / "main.py").write_text(APP.replace("return 2", "return 22"), encoding="utf-8")
    [item] = changed_items(repo)
    assert item.file == "app/main.py" and item.kind == "diff"
    assert item.changed_lines == [6]
    assert "   6 +     return 22" in item.code and "     -     return 2" in item.code


def test_new_untracked_file_is_reviewed_whole(repo):
    (repo / "app" / "new.py").write_text("import os\nprint(os.getenv('KEY'))\n", encoding="utf-8")
    [item] = changed_items(repo)
    assert item.file == "app/new.py" and item.changed_lines == [1, 2]


def test_deleted_file_is_not_reviewed(repo):
    (repo / "app" / "main.py").unlink()
    assert changed_items(repo) == []


def test_unpushed_commits_count_and_give_the_why(repo, tmp_path):
    remote = tmp_path / "remote.git"
    run(tmp_path, "init", "-q", "--bare", str(remote))
    run(repo, "remote", "add", "origin", str(remote))
    run(repo, "push", "-q", "-u", "origin", "main")
    (repo / "app" / "main.py").write_text(APP + "\n\ndef c():\n    return 3\n", encoding="utf-8")
    commit(repo, "Add c() for the quiz")                    # committed, NOT pushed
    [item] = changed_items(repo)
    assert item.changed_lines[-2:] == [9, 10]
    assert commit_messages(repo) == "- Add c() for the quiz"


def test_feature_branch_compares_with_main(repo):
    run(repo, "checkout", "-q", "-b", "feature")
    (repo / "app" / "main.py").write_text(APP.replace("return 1", "return 11"), encoding="utf-8")
    commit(repo, "Change a()")
    [item] = changed_items(repo)
    assert item.changed_lines == [2]


def test_parse_diff_numbers():
    diff = ("diff --git a/x.py b/x.py\n--- a/x.py\n+++ b/x.py\n"
            "@@ -10,3 +10,4 @@ def f():\n     keep = 1\n-    old = 2\n+    new = 2\n+    more = 3\n     end = 4\n"
            "diff --git a/notes.md b/notes.md\n--- a/notes.md\n+++ b/notes.md\n@@ -1 +1 @@\n-a\n+b\n")
    [item] = parse_diff(diff)                               # notes.md is not Python → skipped
    assert item.changed_lines == [11, 12]
    assert item.code.splitlines()[1:] == ["  10       keep = 1", "     -     old = 2",
                                          "  11 +     new = 2", "  12 +     more = 3",
                                          "  13       end = 4"]


def test_removed_line_that_looks_like_a_header():
    # removing the line "-- note" shows as "--- note" in the diff: it is code, not a header
    diff = ("diff --git a/x.py b/x.py\n--- a/x.py\n+++ b/x.py\n"
            "@@ -1,2 +1,2 @@\n--- note\n+x = 1\n keep = 2\n")
    [item] = parse_diff(diff)
    assert "     - -- note" in item.code and item.changed_lines == [1]


def test_project_items_whole_files(repo):
    items = project_items(repo)
    assert [i.file for i in items] == ["app/main.py"]       # empty __init__.py skipped
    assert items[0].kind == "file" and items[0].code.startswith("   1  def a():")


def test_prepare_review_project_uses_readme(repo):
    review = prepare_review(repo, "project")
    assert "tiny demo project" in review["why"]
    assert review["project_files"] == ["app/__init__.py", "app/main.py"]


def test_estimate_cost_grows_with_files(repo):
    one = estimate_cost(project_items(repo))
    assert one["files"] == 1 and one["tasks"] == 2          # 1 file × 2 agents
    assert 0 < one["dollars"] < 0.1


def test_not_a_git_repo(tmp_path):
    with pytest.raises(GitError, match="not a git repository"):
        changed_items(tmp_path)


# ---------- v2 targets: uncommitted / branch / file / pr ----------

from doors import git_items
from doors.git_items import list_prs, prepare


def with_remote(repo, tmp_path):
    """A fake GitHub: a bare repo as "origin", with main pushed."""
    remote = tmp_path / "remote.git"
    run(tmp_path, "init", "-q", "--bare", str(remote))
    run(repo, "remote", "add", "origin", str(remote))
    run(repo, "push", "-q", "-u", "origin", "main")
    return remote


def test_uncommitted_ignores_commits(repo, tmp_path):
    with_remote(repo, tmp_path)
    (repo / "app" / "main.py").write_text(APP + "\n\ndef c():\n    return 3\n", encoding="utf-8")
    commit(repo, "committed, not pushed")                    # a commit: must NOT count
    (repo / "app" / "extra.py").write_text("x = 1\n", encoding="utf-8")   # new, not committed
    review = prepare(repo, {"kind": "uncommitted"})
    assert [i.file for i in review["items"]] == ["app/extra.py"]
    assert review["home_dir"] == review["project_dir"]


def test_uncommitted_sees_staged_and_unstaged(repo):
    (repo / "app" / "main.py").write_text(APP.replace("return 1", "return 11"), encoding="utf-8")
    run(repo, "add", "app/main.py")                          # staged
    (repo / "app" / "main.py").write_text(APP.replace("return 1", "return 11").replace("return 2", "return 22"),
                                          encoding="utf-8")  # + a not-staged change
    [item] = prepare(repo, {"kind": "uncommitted"})["items"]
    assert item.changed_lines == [2, 6]


def test_branch_is_committed_changes_since_main(repo):
    run(repo, "checkout", "-q", "-b", "feature")
    (repo / "app" / "main.py").write_text(APP.replace("return 1", "return 11"), encoding="utf-8")
    commit(repo, "Make a() return 11")
    (repo / "app" / "main.py").write_text(APP.replace("return 1", "return 11").replace("return 2", "x"),
                                          encoding="utf-8")  # uncommitted: not part of a PR
    review = prepare(repo, {"kind": "branch"})
    [item] = review["items"]
    assert item.changed_lines == [2]
    assert review["why"] == "- Make a() return 11"


def test_branch_on_main_explains(repo):
    with pytest.raises(GitError, match="You are on main"):
        prepare(repo, {"kind": "branch"})


def test_one_file(repo):
    [item] = prepare(repo, {"kind": "file", "file": "app\main.py"})["items"]   # Windows slash is fine
    assert item.file == "app/main.py" and item.kind == "file"
    with pytest.raises(GitError, match="Only Python"):
        prepare(repo, {"kind": "file", "file": "README.md"})


def test_typed_why_wins(repo):
    (repo / "app" / "main.py").write_text(APP.replace("return 1", "return 11"), encoding="utf-8")
    assert prepare(repo, {"kind": "uncommitted", "why": "Fix a()"})["why"] == "Fix a()"


@pytest.fixture
def pr_repo(repo, tmp_path, monkeypatch):
    """main on the fake GitHub + PR #12 (branch 'feature' pushed as refs/pull/12/head)."""
    with_remote(repo, tmp_path)
    run(repo, "checkout", "-q", "-b", "feature")
    (repo / "app" / "main.py").write_text(APP + "\n\ndef c():\n    return 3\n", encoding="utf-8")
    commit(repo, "Add c()")
    run(repo, "push", "-q", "origin", "feature:refs/pull/12/head")
    run(repo, "checkout", "-q", "main")
    # you are back on main, with your OWN uncommitted work that must stay untouched
    (repo / "app" / "main.py").write_text(APP.replace("return 1", "return MINE"), encoding="utf-8")
    monkeypatch.setattr(git_items, "pr_info", lambda d, n: {
        "title": f"PR {n} title", "body": "Adds c() for the quiz.", "baseRefName": "main"})
    return repo


def test_pr_review_uses_a_worktree(pr_repo, tmp_path):
    data = tmp_path / "data"
    review = prepare(pr_repo, {"kind": "pr", "pr_number": 12}, data_dir=data)
    [item] = review["items"]
    assert item.changed_lines[-2:] == [9, 10]                        # the PR's lines (def c)
    assert review["why"].startswith("PR #12: PR 12 title")
    worktree = Path(review["project_dir"])
    assert worktree.parent == data / "worktrees"                      # code: in the worktree
    assert review["home_dir"] == str(pr_repo.resolve())               # ai_review/: YOUR project
    assert "def c()" in (worktree / "app" / "main.py").read_text(encoding="utf-8")
    assert "return MINE" in (pr_repo / "app" / "main.py").read_text(encoding="utf-8")   # untouched ✅
    assert review["project_files"] == ["app/__init__.py", "app/main.py"]


def test_next_pr_reuses_the_worktree(pr_repo, tmp_path):
    data = tmp_path / "data"
    first = prepare(pr_repo, {"kind": "pr", "pr_number": 12}, data_dir=data)
    run(pr_repo, "push", "-q", "origin", "main:refs/pull/13/head")    # PR 13 = no changes
    second = prepare(pr_repo, {"kind": "pr", "pr_number": 13}, data_dir=data)
    assert first["project_dir"] == second["project_dir"]              # same folder, reused
    assert second["items"] == []
    assert "def c()" not in (Path(second["project_dir"]) / "app" / "main.py").read_text(encoding="utf-8")


def test_list_prs(repo, monkeypatch):
    monkeypatch.setattr(git_items, "gh", lambda d, *a: '[{"number": 12, "title": "Add c", "headRefName": "feature"}]')
    assert list_prs(repo) == [{"number": 12, "title": "Add c", "branch": "feature"}]


def test_missing_gh_is_explained(repo, monkeypatch):
    monkeypatch.setattr(git_items.shutil, "which", lambda name: None)
    with pytest.raises(GitError, match="GitHub CLI"):
        list_prs(repo)
