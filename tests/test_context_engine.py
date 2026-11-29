from reviewer.context_engine import chunk_source, number_lines

SAMPLE = '''\
import os
from functools import lru_cache

MAX_ITEMS = 10


@lru_cache
def load_key():
    return os.getenv("KEY")


def save_profile(store, profile):
    data = clean(profile)
    store.put("profiles", data)
    print("saved")


class Grader:
    """Grades answers."""
    limit = 3

    def check(self, answer):
        return self.compare(answer)

    async def compare(self, answer):
        return answer == "42"
'''


def by_name(chunks):
    return {c.name: c for c in chunks}


def test_chunks_found():
    chunks = by_name(chunk_source(SAMPLE, "app/main.py"))
    assert set(chunks) == {"<module>", "load_key", "save_profile",
                           "Grader", "Grader.check", "Grader.compare"}
    assert chunks["save_profile"].kind == "function"
    assert chunks["Grader"].kind == "class"
    assert chunks["Grader.compare"].kind == "method"        # async methods work too


def test_line_numbers():
    chunks = by_name(chunk_source(SAMPLE, "app/main.py"))
    assert (chunks["save_profile"].start, chunks["save_profile"].end) == (12, 15)
    assert chunks["load_key"].start == 7                    # starts at the @lru_cache line
    assert chunks["load_key"].code.startswith("@lru_cache")


def test_class_header_stops_before_first_method():
    header = by_name(chunk_source(SAMPLE, "app/main.py"))["Grader"]
    assert "limit = 3" in header.code
    assert "def check" not in header.code


def test_calls_without_builtins():
    chunks = by_name(chunk_source(SAMPLE, "app/main.py"))
    assert chunks["save_profile"].calls == ["clean", "put"]      # print is a builtin → skipped
    assert chunks["Grader.check"].calls == ["compare"]           # self.compare(...) → "compare"


def test_module_chunk_has_imports_and_constants():
    module = by_name(chunk_source(SAMPLE, "app/main.py"))["<module>"]
    assert "import os" in module.code and "MAX_ITEMS = 10" in module.code
    assert "def " not in module.code


def test_module_chunk_does_not_contain_function_lines():
    chunks = by_name(chunk_source(SAMPLE, "app/main.py"))
    assert chunks["<module>"].contains(4)                   # MAX_ITEMS = 10
    assert not chunks["<module>"].contains(13)              # inside save_profile
    assert chunks["save_profile"].contains(13)


def test_broken_code_does_not_crash():
    chunks = chunk_source("def broken(:\n    pass\n", "bad.py")
    assert len(chunks) == 1 and chunks[0].kind == "module"


def test_chunk_id_is_unique_name():
    chunk = by_name(chunk_source(SAMPLE, "app/main.py"))["save_profile"]
    assert chunk.id == "app/main.py::save_profile::12"


def test_number_lines():
    assert number_lines("a = 1\nb = 2", start=9) == "   9  a = 1\n  10  b = 2"


# ---------- Part 2: the index + the recipe (fake embeddings → free) ----------

import pytest
from langchain_core.embeddings import DeterministicFakeEmbedding

from reviewer.context_engine import CodeIndex, collection_name
from reviewer.state import ReviewItem

HELPERS = '''\
def clean(profile):
    return profile.strip()


def unused():
    return 1
'''


@pytest.fixture
def project(tmp_path):
    """A tiny fake project with two files."""
    root = tmp_path / "project"
    (root / "app").mkdir(parents=True)
    (root / "app" / "main.py").write_text(SAMPLE, encoding="utf-8")
    (root / "app" / "helpers.py").write_text(HELPERS, encoding="utf-8")
    return root


@pytest.fixture
def index(project, tmp_path):
    idx = CodeIndex(project, embeddings=DeterministicFakeEmbedding(size=64),
                    index_dir=tmp_path / "index")
    idx.update(["app/main.py", "app/helpers.py"])
    return idx


FILES = ["app/main.py", "app/helpers.py"]


def test_second_update_costs_nothing(index):
    assert index.update(FILES) == {"added": 0, "changed": 0, "removed": 0, "unchanged": 2}


def test_changed_file_is_reindexed(index, project):
    (project / "app" / "helpers.py").write_text("def clean(p):\n    return p\n", encoding="utf-8")
    assert index.update(FILES)["changed"] == 1
    assert [c.name for c in index.chunks_of("app/helpers.py")] == ["clean"]   # "unused" is gone


def test_deleted_file_is_removed(index):
    assert index.update(["app/main.py"])["removed"] == 1
    assert index.chunks_of("app/helpers.py") == []


def test_enclosing_chunks(index):
    assert [c.name for c in index.enclosing_chunks("app/main.py", [13])] == ["save_profile"]
    assert [c.name for c in index.enclosing_chunks("app/main.py", [4])] == ["<module>"]


def test_find_by_names(index):
    assert [c.name for c in index.find_by_names(["clean"])] == ["clean"]       # found in another file
    assert [c.name for c in index.find_by_names(["check"])] == ["Grader.check"]  # method by short name
    assert index.find_by_names(["append"]) == []                                # not in the project


def test_context_for_diff_has_all_parts(index):
    item = ReviewItem(file="app/main.py", code="+    data = clean(profile)", kind="diff",
                      changed_lines=[13])
    context = index.context_for(item)
    assert "## The full function(s) around the changed lines" in context
    assert "save_profile" in context
    assert "## Functions this code calls" in context and "def clean" in context
    assert context.count("# function save_profile") == 1                        # no duplicates


def test_context_for_whole_file_skips_same_file(index):
    item = ReviewItem(file="app/main.py", code=SAMPLE, kind="file")
    context = index.context_for(item)
    assert "around the changed lines" not in context
    assert "app/main.py" not in context                                         # already in the review
    assert "def clean" in context


def test_context_is_size_limited(index):
    item = ReviewItem(file="app/main.py", code="x", kind="diff", changed_lines=[13])
    assert len(index.context_for(item, max_chars=300)) < 400


def test_empty_file_is_remembered(index, project):
    (project / "app" / "__init__.py").write_text("", encoding="utf-8")
    files = FILES + ["app/__init__.py"]
    assert index.update(files)["added"] == 1
    assert index.update(files)["added"] == 0                 # bug found on Study Coach: was 1 again


def test_big_chunk_is_skipped_not_the_rest(index):
    item = ReviewItem(file="app/helpers.py", code="x", kind="diff", changed_lines=[2])
    small = index.context_for(item, max_chars=10_000)
    assert "def clean" in small
    # a limit too small for the big chunks still keeps the small ones (continue, not break)
    tiny = index.context_for(item, max_chars=120)
    assert "def clean" in tiny


def test_collection_name_is_valid():
    name = collection_name(r"C:\Users\Me\Study Coach")
    assert name.startswith("study-coach-") and len(name) == len("study-coach-") + 8
