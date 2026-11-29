from reviewer.merge import merge_findings
from reviewer.state import Finding


def make(agent="security", file="app/main.py", line=10, severity="high",
         category="secrets", rule=None):
    return Finding(file=file, line=line, severity=severity, category=category,
                   problem=f"{agent} problem", evidence="code", fix="fix",
                   rule=rule, skill=None, agents=[agent])


def test_same_problem_from_both_agents_becomes_one():
    result = merge_findings([make("security", line=41), make("pattern", line=43)])
    assert len(result) == 1
    assert result[0].agents == ["pattern", "security"]          # 🤝 both agents


def test_same_rule_different_category_becomes_one():
    # real case: security said "secrets", pattern said "project-rule", both quoted the same rule
    rule = "Never print or log API keys or other secrets."
    result = merge_findings([make("security", line=21, category="secrets", rule=rule),
                             make("pattern", line=21, category="project-rule", rule=rule)])
    assert len(result) == 1 and len(result[0].agents) == 2


def test_far_apart_lines_stay_two():
    assert len(merge_findings([make(line=10), make("pattern", line=80)])) == 2


def test_different_category_stays_two():
    result = merge_findings([make(category="secrets"), make("pattern", category="logic")])
    assert len(result) == 2


def test_merged_keeps_the_more_severe_text():
    result = merge_findings([make("security", severity="medium"),
                             make("pattern", severity="high", line=11)])
    assert result[0].severity == "high" and result[0].problem == "pattern problem"


def test_rule_is_carried_over():
    result = merge_findings([make("security"), make("pattern", line=12, rule="never log API keys")])
    assert result[0].rule == "never log API keys"


def test_sorted_high_to_low_and_numbered():
    result = merge_findings([make(line=10, severity="low"),
                             make(line=50, severity="high"),
                             make(line=90, severity="medium")])
    assert [f.severity for f in result] == ["high", "medium", "low"]
    assert [f.id for f in result] == [1, 2, 3]


def test_minor_only_when_low_and_one_agent():
    result = merge_findings([make("security", line=10, severity="low"),     # low, alone → minor
                             make("security", line=50, severity="low"),     # low, both agents
                             make("pattern", line=51, severity="low"),      #   → NOT minor
                             make("security", line=90, severity="high")])
    by_line = {f.line: f for f in result}
    assert by_line[10].minor is True
    assert by_line[50].minor is False
    assert by_line[90].minor is False
    assert result[-1].line == 10                                            # minor goes last


def test_input_is_not_changed():
    raw = [make(line=10), make("pattern", line=11)]
    merge_findings(raw)
    assert raw[0].agents == ["security"] and raw[0].id == 0


def test_empty_list():
    assert merge_findings([]) == []
