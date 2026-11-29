from datetime import date

from reviewer.project_files import (add_accepted_choice, create_context_file, fit_skills,
                                    load_skills, open_bugs, parse_frontmatter,
                                    read_project_context, save_bugs)
from reviewer.state import Finding, Skill

DAY = date(2026, 11, 29)


def make(line=42, category="secrets", file="tutor/quiz.py", agents=("security",)):
    return Finding(file=file, line=line, severity="high", category=category,
                   problem="API key printed in log. Anyone with the logs can use it.",
                   evidence='key = os.getenv("KEY")\nprint(key)', fix="Remove the print.",
                   rule="Never print or log API keys or other secrets.", skill=None,
                   agents=list(agents))


# ---------- PROJECT_CONTEXT.md ----------

def test_missing_context_is_none(tmp_path):
    assert read_project_context(tmp_path) is None


def test_template_is_created_once(tmp_path):
    path = create_context_file(tmp_path)
    path.write_text("my own text", encoding="utf-8")
    create_context_file(tmp_path)                       # must NOT overwrite my text
    assert read_project_context(tmp_path) == "my own text"


def test_accepted_choice_goes_in_its_section(tmp_path):
    path = create_context_file(tmp_path)
    path.write_text("# Ctx\n\n## Accepted choices\n\n- old one\n\n## Later section\ntext\n", encoding="utf-8")
    add_accepted_choice(tmp_path, make(), "it is a fake key in a test", today=DAY)
    lines = path.read_text(encoding="utf-8").splitlines()
    new = "- tutor/quiz.py: API key printed in log — OK because: it is a fake key in a test (2026-11-29)"
    assert lines.index(new) == lines.index("- old one") + 1          # right after the old one
    assert lines.index(new) < lines.index("## Later section")        # still inside the section


def test_accepted_choice_creates_section_if_missing(tmp_path):
    path = create_context_file(tmp_path)
    path.write_text("# Ctx\n", encoding="utf-8")
    add_accepted_choice(tmp_path, make(), "on purpose", today=DAY)
    assert "## Accepted choices" in path.read_text(encoding="utf-8")


# ---------- skills ----------

def test_parse_frontmatter():
    meta, body = parse_frontmatter('---\nname: llm-output\nwhen: "code: reads LLM output"\n---\n## Check\n- x')
    assert meta == {"name": "llm-output", "when": "code: reads LLM output"}   # ":" inside value is fine
    assert body == "## Check\n- x"


def test_no_frontmatter():
    assert parse_frontmatter("just text") == ({}, "just text")


def test_load_skills(tmp_path):
    folder = tmp_path / "ai_review" / "skills"
    folder.mkdir(parents=True)
    (folder / "a.md").write_text("---\nname: llm-output\nwhen: LLM code\nseverity: high\n---\nbody",
                                 encoding="utf-8")
    (folder / "b.md").write_text("no header here", encoding="utf-8")       # name falls back to file name
    skills = load_skills(tmp_path)
    assert [(s.name, s.severity) for s in skills] == [("llm-output", "high"), ("b", "medium")]


def test_fit_skills_keeps_what_fits():
    skills = [Skill(name=f"s{i}", when="w" * 10, severity="low", body="b" * 90) for i in range(5)]
    assert [s.name for s in fit_skills(skills, max_chars=250)] == ["s0", "s1"]   # 100 chars each
    assert fit_skills([], max_chars=250) == []


# ---------- BUGS.md ----------

def bugs_text(tmp_path):
    return (tmp_path / "ai_review" / "BUGS.md").read_text(encoding="utf-8")


def test_save_bugs_format(tmp_path):
    assert save_bugs(tmp_path, [make(agents=("pattern", "security"))], "changes", today=DAY) == 1
    text = bugs_text(tmp_path)
    assert "## [ ] #1 🔴 high — API key printed in log" in text
    assert "- **File:** tutor/quiz.py, line 42" in text
    assert "(🤝 both agents)" in text
    assert "- **Breaks rule:** Never print or log API keys" in text
    assert "  print(key)" in text                         # 2nd evidence line is indented too
    assert "- **Found on:** 2026-11-29 (review changes)" in text


def test_same_bug_twice_is_added_once(tmp_path):
    save_bugs(tmp_path, [make()], "changes", today=DAY)
    assert save_bugs(tmp_path, [make(line=43)], "changes", today=DAY) == 0    # 1 line away = same bug
    assert bugs_text(tmp_path).count("## [ ]") == 1


def test_fixed_bug_can_come_back(tmp_path):
    save_bugs(tmp_path, [make()], "changes", today=DAY)
    path = tmp_path / "ai_review" / "BUGS.md"
    path.write_text(bugs_text(tmp_path).replace("## [ ] #1", "## [x] #1"), encoding="utf-8")  # I fixed it
    assert save_bugs(tmp_path, [make()], "changes", today=DAY) == 1          # it is back → new entry #2
    assert "## [ ] #2" in bugs_text(tmp_path)


def test_old_entries_stay_and_numbers_continue(tmp_path):
    save_bugs(tmp_path, [make(line=10)], "changes", today=DAY)
    save_bugs(tmp_path, [make(line=90), make(line=200, category="logic")], "project", today=DAY)
    text = bugs_text(tmp_path)
    assert "#1 " in text and "#2 " in text and "#3 " in text
    assert len(open_bugs(text)) == 3
