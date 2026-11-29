from reviewer.prompts import (ANSWER_PROMPT, PATTERN_PROMPT, SECURITY_PROMPT, SHARED_RULES,
                              format_findings, review_messages)
from reviewer.state import Finding, ReviewItem, Skill

ITEM = ReviewItem(file="tutor/quiz.py", code="  42 +    print(key)", kind="diff", changed_lines=[42])
SKILL = Skill(name="llm-output-safety", when="code that reads LLM output", severity="medium",
              body="## What to check\n- validate output")


def test_both_agents_share_the_output_rules():
    assert SHARED_RULES in SECURITY_PROMPT and SHARED_RULES in PATTERN_PROMPT


def test_agents_have_different_expertise():
    assert "attacker" in SECURITY_PROMPT and "attacker" not in PATTERN_PROMPT
    assert "Our rules" in PATTERN_PROMPT


def test_review_messages_order_and_content():
    system, human = review_messages("security", ITEM, "## Our rules\n- Never log keys.",
                                    [SKILL], "## Functions this code calls\n...", "Add debug output")
    assert system.content == SECURITY_PROMPT
    text = human.content
    order = ["# Project context", "# Skills", "# Why this code was written",
             "# Related code", "# CODE UNDER REVIEW — DIFF (the changes) of tutor/quiz.py"]
    assert [text.index(h) for h in order] == sorted(text.index(h) for h in order)
    assert "### Skill: llm-output-safety" in text and "Never log keys." in text
    assert text.rstrip().endswith("42 +    print(key)")        # the code to review comes LAST


def test_missing_parts_are_explained():
    _, human = review_messages("pattern", ITEM, None, [], "", "")
    assert "no PROJECT_CONTEXT.md yet" in human.content
    assert "(No skills.)" in human.content and "(Not given.)" in human.content


def test_whole_file_is_named():
    item = ReviewItem(file="app.py", code="   1  x = 1", kind="file")
    _, human = review_messages("pattern", item, None, [], "", "")
    assert "WHOLE FILE of app.py" in human.content


def test_format_findings_and_answer_prompt():
    f = Finding(file="a.py", line=3, severity="high", category="secrets", problem="Key printed.",
                evidence="print(key)", fix="Remove it.", rule=None, skill=None,
                id=1, agents=["pattern", "security"])
    text = format_findings([f])
    assert text.startswith("#1 [high] a.py:3 (secrets) 🤝")
    filled = ANSWER_PROMPT.format(project_context="ctx", findings=text, code="code")
    assert "#1 [high]" in filled
