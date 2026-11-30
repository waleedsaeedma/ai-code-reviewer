"""The context engine: split code into chunks (AST), index them (Chroma), find related code.

Part 1: AST chunking           → Chunk, chunk_source, chunk_file
Part 2: the index + the recipe → CodeIndex (update, enclosing_chunks, find_by_names,
                                  search_similar, context_for), get_index
"""

import ast
import builtins
import hashlib
import json
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from langchain_chroma import Chroma
from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings
from langchain_openai import OpenAIEmbeddings

from reviewer import DATA_DIR, EMBED_MODEL
from reviewer.state import ReviewItem

BUILTINS = set(dir(builtins))     # print, len, open ... — not interesting as "called functions"
INDEX_DIR = DATA_DIR / "index"    # default: AI_Code_Reviewer/data/index (the extension uses its own folder)
MAX_EMBED_CHARS = 6000            # very long code is cut before embedding (model input limit)
MAX_CONTEXT_CHARS = 12000         # the context one agent gets for one file (≈ 3000 tokens)


@dataclass
class Chunk:
    """One searchable piece of code: a function, a method, a class header, or module-level code."""

    file: str                 # "tutor/quiz.py"
    name: str                 # "check_answer", "Grader.check", "Grader", "<module>"
    kind: str                 # "function" | "method" | "class" | "module"
    start: int                # first line (decorators included)
    end: int                  # last line
    code: str
    calls: list[str] = field(default_factory=list)   # functions this chunk calls
    spans: list[tuple[int, int]] = field(default_factory=list)   # exact line ranges it covers

    def __post_init__(self):
        if not self.spans:                 # a function covers one block: start..end
            self.spans = [(self.start, self.end)]

    def contains(self, line: int) -> bool:
        """Is this line really part of the chunk? (module code has gaps between functions)"""
        return any(s <= line <= e for s, e in self.spans)

    @property
    def id(self) -> str:
        """Unique name of the chunk, used as its id in the index."""
        return f"{self.file}::{self.name}::{self.start}"


def number_lines(code: str, start: int = 1) -> str:
    """Put a line number in front of every line, so the LLM can say WHERE a problem is."""
    return "\n".join(f"{n:>4}  {line}" for n, line in enumerate(code.splitlines(), start=start))


def find_calls(node: ast.AST) -> list[str]:
    """Names of all functions called inside this piece of code (without builtins)."""
    names = set()
    for child in ast.walk(node):                       # visit every node inside, at any depth
        if isinstance(child, ast.Call):
            func = child.func
            if isinstance(func, ast.Name):             # save(...)            → "save"
                names.add(func.id)
            elif isinstance(func, ast.Attribute):      # self.store.put(...)  → "put"
                names.add(func.attr)
    return sorted(names - BUILTINS)


def first_line(node) -> int:
    """A function's first line, including decorators above it (@lru_cache ...)."""
    return min([d.lineno for d in node.decorator_list] + [node.lineno])


def chunk_source(source: str, file: str) -> list[Chunk]:
    """Split one Python file into chunks. Never crashes: broken code = one big chunk."""
    lines = source.splitlines()

    def text(start: int, end: int) -> str:             # lines start..end (1-based, inclusive)
        return "\n".join(lines[start - 1:end])

    try:
        tree = ast.parse(source)
    except SyntaxError:
        return [Chunk(file, "<module>", "module", 1, max(len(lines), 1), source)]

    chunks: list[Chunk] = []
    module_parts: list[ast.stmt] = []                  # imports, constants, top-level code

    for node in tree.body:                              # only the TOP level of the file
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            start = first_line(node)
            chunks.append(Chunk(file, node.name, "function", start, node.end_lineno,
                                text(start, node.end_lineno), find_calls(node)))

        elif isinstance(node, ast.ClassDef):
            start = first_line(node)
            methods = [n for n in node.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
            # class header = from "class X:" until the first method (fields, docstring)
            header_end = first_line(methods[0]) - 1 if methods else node.end_lineno
            chunks.append(Chunk(file, node.name, "class", start, header_end, text(start, header_end)))
            for m in methods:                           # every method is its own chunk
                m_start = first_line(m)
                chunks.append(Chunk(file, f"{node.name}.{m.name}", "method", m_start, m.end_lineno,
                                    text(m_start, m.end_lineno), find_calls(m)))
        else:
            module_parts.append(node)

    if not tree.body:                                   # empty file (e.g. __init__.py): keep ONE empty
        return [Chunk(file, "<module>", "module", 1, 1, "")]   # chunk, so the index remembers its hash

    if module_parts:                                    # all top-level code together = one chunk
        spans = [(n.lineno, n.end_lineno) for n in module_parts]
        code = "\n".join(text(s, e) for s, e in spans)
        calls = sorted({c for n in module_parts for c in find_calls(n)})
        chunks.insert(0, Chunk(file, "<module>", "module", spans[0][0], spans[-1][1],
                               code, calls, spans))
    return chunks


def chunk_file(project_dir: str | Path, rel_path: str) -> list[Chunk]:
    """Read a file from the project and chunk it."""
    source = (Path(project_dir) / rel_path).read_text(encoding="utf-8", errors="replace")
    return chunk_source(source, rel_path)


# =====================================================================
# Part 2: the code index (Chroma) + the 3-part context recipe
# =====================================================================

def collection_name(project_dir: str | Path) -> str:
    """One Chroma collection per project, e.g. 'study-coach-1a2b3c4d'.

    The short hash of the full path keeps two projects with the same folder name apart.
    """
    path = Path(project_dir).resolve()
    slug = re.sub(r"[^a-z0-9]+", "-", path.name.lower()).strip("-")[:40] or "project"
    digest = hashlib.sha1(str(path).lower().encode()).hexdigest()[:8]
    return f"{slug}-{digest}"


def file_hash(path: Path) -> str:
    """A fingerprint of the file. Same content = same hash, one changed letter = new hash."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def to_document(chunk: Chunk, hash_: str) -> Document:
    """Chunk → what Chroma stores. Lists are saved as JSON text (metadata must be simple values)."""
    return Document(
        page_content=f"# {chunk.kind} {chunk.name} in {chunk.file}\n{chunk.code}"[:MAX_EMBED_CHARS],
        metadata={
            "file": chunk.file, "name": chunk.name, "kind": chunk.kind,
            "short_name": chunk.name.split(".")[-1],      # "Grader.check" → "check"
            "start": chunk.start, "end": chunk.end, "code": chunk.code,
            "calls": json.dumps(chunk.calls), "spans": json.dumps(chunk.spans),
            "hash": hash_,
        },
    )


def from_metadata(meta: dict) -> Chunk:
    """What Chroma stored → Chunk again."""
    return Chunk(meta["file"], meta["name"], meta["kind"], meta["start"], meta["end"], meta["code"],
                 json.loads(meta["calls"]), [tuple(s) for s in json.loads(meta["spans"])])


def show(chunk: Chunk) -> str:
    """How one chunk looks inside the agent's prompt."""
    return (f"# {chunk.kind} {chunk.name} — {chunk.file} (lines {chunk.start}-{chunk.end})\n"
            f"{number_lines(chunk.code, chunk.start) if chunk.kind != 'module' else chunk.code}")


class CodeIndex:
    """The searchable index of ONE project."""

    def __init__(self, project_dir: str | Path, embeddings: Embeddings | None = None,
                 index_dir: str | Path = INDEX_DIR):
        self.project_dir = Path(project_dir).resolve()
        self.store = Chroma(
            collection_name=collection_name(self.project_dir),
            embedding_function=embeddings or OpenAIEmbeddings(model=EMBED_MODEL),
            persist_directory=str(index_dir),
            collection_metadata={"hnsw:space": "cosine"},
        )

    # ---------- keep the index up to date ----------

    def update(self, files: list[str]) -> dict:
        """Index new and changed files, remove deleted ones. Unchanged files cost nothing."""
        stored = self.store.get(include=["metadatas"])
        old_hash: dict[str, str] = {}              # file → hash it had when indexed
        ids_of: dict[str, list[str]] = {}          # file → its chunk ids
        for chunk_id, meta in zip(stored["ids"], stored["metadatas"]):
            old_hash[meta["file"]] = meta["hash"]
            ids_of.setdefault(meta["file"], []).append(chunk_id)

        stats = {"added": 0, "changed": 0, "removed": 0, "unchanged": 0}
        new_docs, new_ids, stale_ids = [], [], []

        for rel in files:
            path = self.project_dir / rel
            if not path.is_file():
                continue
            hash_ = file_hash(path)
            if old_hash.get(rel) == hash_:
                stats["unchanged"] += 1
                continue
            stats["changed" if rel in old_hash else "added"] += 1
            stale_ids += ids_of.get(rel, [])                       # old chunks of a changed file
            for chunk in chunk_file(self.project_dir, rel):
                new_docs.append(to_document(chunk, hash_))
                new_ids.append(chunk.id)

        for rel in set(old_hash) - set(files):                     # file deleted from the project
            stale_ids += ids_of[rel]
            stats["removed"] += 1

        if stale_ids:
            self.store.delete(ids=stale_ids)
        if new_docs:
            self.store.add_documents(new_docs, ids=new_ids)
        return stats

    # ---------- the 3-part recipe ----------

    def chunks_of(self, file: str) -> list[Chunk]:
        found = self.store.get(where={"file": file}, include=["metadatas"])
        return sorted((from_metadata(m) for m in found["metadatas"]), key=lambda c: c.start)

    def enclosing_chunks(self, file: str, lines: list[int]) -> list[Chunk]:
        """Recipe part 1: the WHOLE function(s) around the changed lines."""
        return [c for c in self.chunks_of(file) if any(c.contains(n) for n in lines)]

    def find_by_names(self, names: list[str]) -> list[Chunk]:
        """Recipe part 2: the functions with these names, anywhere in the project."""
        if not names:
            return []
        found = self.store.get(where={"short_name": {"$in": list(names)}}, include=["metadatas"])
        return [from_metadata(m) for m in found["metadatas"]]

    def search_similar(self, text: str, k: int = 10) -> list[Chunk]:
        """Recipe part 3: code that LOOKS like this text (meaning, not exact words)."""
        docs = self.store.similarity_search(text[:MAX_EMBED_CHARS], k=k)
        return [from_metadata(d.metadata) for d in docs]

    def context_for(self, item: ReviewItem, why: str = "", similar: bool = True,
                    max_chars: int = MAX_CONTEXT_CHARS) -> str:
        """The selective context for ONE review item: parts 1 + 2 + 3, no duplicates, size-limited."""
        if item.kind == "diff":
            changed = self.enclosing_chunks(item.file, item.changed_lines)        # part 1
            skip_file = None
        else:
            changed = []                       # the whole file is already in the review
            skip_file = item.file              # → no chunks from that same file

        reviewed = changed or self.chunks_of(item.file)
        called_names = sorted({name for c in reviewed for name in c.calls})
        called = self.find_by_names(called_names)                                 # part 2
        similar_chunks = self.search_similar(f"{why}\n{item.code}") if similar else []   # part 3

        sections = [("The full function(s) around the changed lines", changed),
                    ("Functions this code calls", called),
                    ("Similar code in this project (how we usually do it)", similar_chunks)]

        seen = {c.id for c in changed}
        parts, used = [], 0
        for title, chunks in sections:
            texts = []
            for c in chunks:
                if c.file == skip_file or (c.id in seen and chunks is not changed):
                    continue
                block = show(c)
                if used + len(block) > max_chars:      # does not fit → skip it, a smaller one may fit
                    continue
                seen.add(c.id)
                texts.append(block)
                used += len(block)
            if texts:
                parts.append(f"## {title}\n\n" + "\n\n".join(texts))
        return "\n\n".join(parts)


@lru_cache(maxsize=8)
def get_index(project_dir: str) -> CodeIndex:
    """One CodeIndex per project, shared by all nodes (created once, then reused)."""
    return CodeIndex(project_dir)
