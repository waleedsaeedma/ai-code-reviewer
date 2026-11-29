import operator

import pytest
from pydantic import ValidationError

from reviewer.state import Finding, FindingDraft, ReviewResult


def make_draft(**changes):
    data = dict(file="app/main.py", line=42, severity="high", category="secrets",
                problem="API key printed.", evidence="print(key)", fix="Remove the print.",
                rule=None, skill=None)
    data.update(changes)
    return FindingDraft(**data)


def test_llm_schema_has_no_code_fields():
    # the LLM must never see (or fill) id, agents, minor
    fields = ReviewResult.model_json_schema()["$defs"]["FindingDraft"]["properties"]
    assert "id" not in fields and "agents" not in fields and "minor" not in fields


def test_severity_only_allowed_values():
    with pytest.raises(ValidationError):
        make_draft(severity="very bad")


def test_finding_from_draft_adds_code_fields():
    finding = Finding(**make_draft().model_dump(), agents=["security"])
    assert finding.agents == ["security"] and finding.id == 0 and finding.minor is False


def test_reducer_joins_lists():
    # what LangGraph does with raw_findings when two agents return at the same time
    a, b = [make_draft(line=1)], [make_draft(line=2)]
    assert [f.line for f in operator.add(a, b)] == [1, 2]
