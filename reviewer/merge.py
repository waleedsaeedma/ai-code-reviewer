"""Merge rules: turn all agents' findings into ONE clean, numbered list. Pure code, no LLM."""

from reviewer.state import Finding

SEVERITY_RANK = {"high": 0, "medium": 1, "low": 2}   # smaller number = more important
LINE_GAP = 3                                          # lines this close = the same place


def is_same_problem(a: Finding, b: Finding) -> bool:
    """Same file + lines at most LINE_GAP apart + (same category OR the same broken rule).

    The rule check was added after a real test: both agents found a printed API key, but one
    called it "secrets" and the other "project-rule" — same rule, so it is the same problem.
    """
    same_kind = a.category == b.category or (a.rule is not None and a.rule == b.rule)
    return a.file == b.file and abs(a.line - b.line) <= LINE_GAP and same_kind


def combine(a: Finding, b: Finding) -> Finding:
    """Two findings about the same problem → one. Keep the text of the more severe one."""
    keep, other = (a, b) if SEVERITY_RANK[a.severity] <= SEVERITY_RANK[b.severity] else (b, a)
    agents = sorted(set(keep.agents) | set(other.agents))       # union, no duplicates
    return keep.model_copy(update={
        "agents": agents,
        "rule": keep.rule or other.rule,      # keep a rule / skill name if only one of them had it
        "skill": keep.skill or other.skill,
    })


def merge_findings(raw: list[Finding]) -> list[Finding]:
    # 1. join duplicates
    merged: list[Finding] = []
    for finding in sorted(raw, key=lambda f: (f.file, f.line)):
        for i, existing in enumerate(merged):
            if is_same_problem(existing, finding):
                merged[i] = combine(existing, finding)
                break
        else:                                  # no break → nothing matched → a new problem
            merged.append(finding)

    # 2. minor = low severity found by only one agent (shown folded, not deleted)
    merged = [f.model_copy(update={"minor": f.severity == "low" and len(f.agents) == 1})
              for f in merged]

    # 3. sort: high → low, non-minor before minor, then by file and line
    merged.sort(key=lambda f: (SEVERITY_RANK[f.severity], f.minor, f.file, f.line))

    # 4. number them #1, #2, #3 ...
    return [f.model_copy(update={"id": number}) for number, f in enumerate(merged, start=1)]
