"""The Streamlit page — a DOOR around the reviewer brain.

Run from the project folder:   .venv\\Scripts\\streamlit run doors/app.py

Flow:  choose folder + mode → Prepare (files + price) → Start review → findings
       → ask questions (chat) → mark ✅ / ❌ → Submit (BUGS.md + Accepted choices)
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))            # Streamlit only adds doors/ to the path; we need the project root

import streamlit as st                                          # noqa: E402
from dotenv import load_dotenv                                  # noqa: E402
from langchain_core.messages import HumanMessage                # noqa: E402
from langgraph.types import Command                             # noqa: E402

from doors.git_items import GitError, estimate_cost, prepare_review     # noqa: E402
from reviewer.graph import build_graph, new_review_config               # noqa: E402
from reviewer.project_files import create_context_file, read_project_context   # noqa: E402

load_dotenv(ROOT / ".env")
st.set_page_config(page_title="AI Code Reviewer", page_icon="🔍", layout="wide")

EMOJI = {"high": "🔴", "medium": "🟠", "low": "🟡"}
VERDICTS = {"—": None, "✅ genuine": "genuine", "❌ not a bug": "not_bug"}


@st.cache_resource
def get_graph():
    """ONE graph for the whole app (its InMemorySaver keeps every review's paused state)."""
    return build_graph()


graph = get_graph()
ss = st.session_state
ss.setdefault("review", None)        # the prepared input (items, why, files) — before starting
ss.setdefault("config", None)        # the running review's thread — after starting
ss.setdefault("submitted", False)


def reset():
    ss.review, ss.config, ss.submitted = None, None, False


# ---------- sidebar: what to review ----------

with st.sidebar:
    st.title("🔍 AI Code Reviewer")
    folder = st.text_input("Project folder", key="folder", placeholder=r"C:\Users\...\Study_Coach")
    mode_label = st.radio("What to review", ["Review changes", "Review project"], key="mode",
                          help="Changes = everything not pushed yet (or not on main). "
                               "Project = every .py file.")
    mode = "changes" if mode_label == "Review changes" else "project"

    if ss.config is None:
        if st.button("Prepare review", type="primary", disabled=not folder.strip()):
            try:
                ss.review = prepare_review(folder.strip().strip('"'), mode)
            except GitError as error:
                ss.review = None
                st.error(str(error))
    elif st.button("New review"):
        reset()
        st.rerun()


# ---------- before the review: files + price ----------

def show_setup():
    if not ss.review:
        st.header("Review your code with specialist agents")
        st.markdown(
            "1. Type a **project folder** in the sidebar and choose **changes** or **whole project**.\n"
            "2. Check the files and the price, then **start** the review.\n"
            "3. Ask questions about the findings, mark each one ✅ genuine or ❌ not a bug, and **submit**.\n\n"
            "Genuine bugs go to `ai_review/BUGS.md`. A ❌ with a reason goes to the *Accepted choices* "
            "in `ai_review/PROJECT_CONTEXT.md`, so it is not reported again.")
        return

    review = ss.review
    project_dir, items = review["project_dir"], review["items"]

    if read_project_context(project_dir) is None:
        st.warning("This project has no `ai_review/PROJECT_CONTEXT.md` yet, so the reviewer does not "
                   "know your rules and only uses general best practices.")
        if st.button("Create it from the template"):
            path = create_context_file(project_dir)
            st.success(f"Created `{path}`. Fill in your rules, then prepare the review again.")

    if not items:
        st.info("Nothing to review: no changes since your last push (or since your branch left main)."
                if review["mode"] == "changes" else "No Python files found in this project.")
        return

    cost = estimate_cost(items)
    st.header("Ready to review")
    c1, c2, c3 = st.columns(3)
    c1.metric("Files", cost["files"])
    c2.metric("Agent tasks", cost["tasks"])
    c3.metric("Price", f"about ${cost['dollars']:.2f}")

    with st.expander(f"Files ({len(items)})"):
        for item in items:
            detail = f"{len(item.changed_lines)} changed lines" if item.kind == "diff" else "whole file"
            st.markdown(f"- `{item.file}` — {detail}")
    if review["why"]:
        with st.expander("Why (commit messages or README)"):
            st.text(review["why"])

    if st.button("Start review", type="primary"):
        ss.config = new_review_config()
        with st.spinner(f"Reviewing {cost['files']} files ({cost['tasks']} agent tasks, 5 at a time)..."):
            try:
                graph.invoke(review, ss.config)
            except Exception as error:                     # e.g. no internet, wrong API key
                ss.config = None
                st.error(f"The review failed: {error}")
                return
        st.rerun()


# ---------- after the review: findings, questions, verdicts ----------

def show_finding(f, key: str, locked: bool):
    with st.container(border=True):
        who = "🤝 both agents" if len(f.agents) > 1 else f"{(f.agents or ['?'])[0]} agent"
        st.markdown(f"**#{f.id} {EMOJI[f.severity]} {f.severity}** · `{f.category}` · "
                    f"`{f.file}:{f.line}` · {who}")
        st.markdown(f.problem)
        st.code(f.evidence, language="python")
        st.markdown(f"**Suggested fix:** {f.fix}")
        if f.rule:
            st.caption(f"Breaks rule: {f.rule}")
        if f.skill:
            st.caption(f"Found with skill: {f.skill}")
        choice = st.radio("Verdict", list(VERDICTS), key=f"{key}v{f.id}", horizontal=True,
                          label_visibility="collapsed", disabled=locked)
        if VERDICTS[choice] == "not_bug":
            st.text_input("Why is it OK? (optional — saved as an Accepted choice, so it is not reported again)",
                          key=f"{key}r{f.id}", disabled=locked)


def show_review():
    state = graph.get_state(ss.config)
    values = state.values
    findings = values.get("findings", [])
    key = ss.config["configurable"]["thread_id"][:8]       # widget keys are unique per review
    locked = ss.submitted

    for error in values.get("errors", []):
        st.warning(error)

    counts = {s: sum(1 for f in findings if f.severity == s) for s in EMOJI}
    minor = [f for f in findings if f.minor]
    main = [f for f in findings if not f.minor]
    st.header(f"{len(findings)} finding(s)")
    st.caption(" · ".join(f"{EMOJI[s]} {n} {s}" for s, n in counts.items())
               + (f" · {len(minor)} minor (folded)" if minor else ""))

    if not findings:
        st.success("No problems found. 🎉")

    for f in main:
        show_finding(f, key, locked)
    if minor:
        with st.expander(f"Minor ({len(minor)}) — low severity, found by only one agent"):
            for f in minor:
                show_finding(f, key, locked)

    # submit
    if findings and not ss.submitted:
        verdicts = {f.id: VERDICTS[ss.get(f"{key}v{f.id}", "—")] for f in findings}
        marked = {i: v for i, v in verdicts.items() if v}
        genuine = sum(1 for v in marked.values() if v == "genuine")
        st.divider()
        st.markdown(f"**{genuine} genuine · {len(marked) - genuine} not a bug · "
                    f"{len(findings) - len(marked)} not marked** (not marked = skipped)")
        if st.button("Submit", type="primary"):
            reasons = {i: ss.get(f"{key}r{i}", "") for i, v in marked.items() if v == "not_bug"}
            graph.invoke(Command(resume={"action": "submit", "verdicts": marked, "reasons": reasons}),
                         ss.config)
            ss.submitted = True
            st.rerun()

    # questions + answers (and the final summary after submit)
    messages = values.get("messages", [])
    if messages or not ss.submitted:
        st.divider()
        st.subheader("Ask the reviewer")
    for m in messages:
        with st.chat_message("user" if isinstance(m, HumanMessage) else "assistant"):
            st.markdown(m.content)
    if ss.submitted:
        st.success("Saved. Start a new review from the sidebar.")
    elif state.next == ("wait_for_you",):
        question = st.chat_input("Ask about a finding, e.g. “Why is #2 a problem?”")
        if question:
            with st.spinner("Thinking..."):
                graph.invoke(Command(resume={"action": "ask", "text": question}), ss.config)
            st.rerun()


if ss.config is None:
    show_setup()
else:
    show_review()
