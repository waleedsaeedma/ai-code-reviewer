"""Settings come from environment variables (the VS Code extension passes them), with defaults."""

import importlib
from pathlib import Path

import pytest

import reviewer


@pytest.fixture
def reload_reviewer(monkeypatch):
    """Re-run reviewer/__init__.py with the given env variables, and restore it afterwards."""
    def _reload(**env):
        for name in ("AI_REVIEW_MODEL", "AI_REVIEW_EMBED_MODEL", "AI_REVIEW_DATA_DIR"):
            monkeypatch.delenv(name, raising=False)
        for name, value in env.items():
            monkeypatch.setenv(name, value)
        return importlib.reload(reviewer)
    yield _reload
    monkeypatch.undo()
    importlib.reload(reviewer)               # back to the defaults for the other tests


def test_defaults_without_env(reload_reviewer):
    r = reload_reviewer()
    assert r.CHAT_MODEL == "gpt-6.1-terra"
    assert r.EMBED_MODEL == "text-embedding-3-large"
    assert r.DATA_DIR == Path(r.__file__).resolve().parent.parent / "data"


def test_env_overrides(reload_reviewer, tmp_path):
    r = reload_reviewer(AI_REVIEW_MODEL="gpt-6-luna", AI_REVIEW_DATA_DIR=str(tmp_path))
    assert r.CHAT_MODEL == "gpt-6-luna"
    assert r.DATA_DIR == tmp_path


def test_index_lives_inside_the_data_dir():
    from reviewer.context_engine import INDEX_DIR
    assert INDEX_DIR == reviewer.DATA_DIR / "index"
