# AI Code Reviewer

An AI code reviewer for Python projects, built with LangGraph. Two specialist agents review your code in parallel, each with selective context from your own repository. You then question the findings, decide which ones are real, and save the genuine bugs to a checklist.

It is based on the ideas in DeepLearning.AI's *AI Code Review* short course. The main idea is that **context matters more than the model**: a reviewer that sees your rules and the code around a change finds real bugs, and one that sees only the diff mostly makes noise.

## What it does

1. **Review changes** (everything not pushed yet, or not on `main`) or **review a whole project**.
2. A **Security agent** and a **Pattern agent** review every file in parallel:
   - **Security agent**: secrets, injection, unsafe paths, auth, and LLM prompt injection.
   - **Pattern agent**: your project rules, consistency with your existing code, missing checks, and logic mistakes.
3. Their findings are merged into one list. A problem found by both agents shows once, marked 🤝. The list is sorted by severity, and low single-agent findings are folded into a "Minor" section.
4. You **ask questions** about any finding ("Why is #2 a problem?"), then mark each one ✅ genuine or ❌ not a bug.
5. **Submit**:
   - ✅ findings go to `ai_review/BUGS.md` as a checklist.
   - ❌ findings with a reason go to *Accepted choices* in `ai_review/PROJECT_CONTEXT.md`, so they are not reported again.

## How it works

```
doors/  (git + the page)                reviewer/  (the brain)
┌──────────────┐  items + why   ┌────────────────────────────────────────────────┐
│ git_items.py │ ─────────────▶ │ load_project ─Send─▶ security_agent × files    │
└──────────────┘                │                └───▶ pattern_agent  × files    │
┌──────────────┐  your reply    │        merge_results ◀── (reducer joins lists) │
│ app.py       │ ─────────────▶ │        wait_for_you ⏸ ⇄ answer_question        │
│ (Streamlit)  │ ◀───────────── │        save_results → BUGS.md / PROJECT_CONTEXT│
└──────────────┘    findings    └────────────────────────────────────────────────┘
```

- **The brain never runs git or draws a screen.** The doors give it `ReviewItem`s and it gives back findings, so a GitHub pull-request door can be added later without changing it.
- **Selective context, built per file** (`reviewer/context_engine.py`):
  1. the whole function around the changed lines (Python `ast`),
  2. the functions the change calls (`ast`, exact name lookup),
  3. similar code from a Chroma vector index (pattern agent only).

  The index is updated only for files whose hash changed.
- **Three kinds of context**:
  - code context (above),
  - task context (commit messages, or the README in project mode),
  - rules context (`ai_review/PROJECT_CONTEXT.md` plus `ai_review/skills/*.md`).
- **Facts come from code, judgment from the LLM.** The LLM fills a structured `FindingDraft`. Our code adds the finding number, the agent name and the real file path.

## Setup

```bash
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt      # Windows (use .venv/bin/ on macOS/Linux)
```

Create a `.env` file with your OpenAI key:

```
OPENAI_API_KEY=sk-...
```

The models are set in one place, `reviewer/__init__.py` (`gpt-6.1-terra` and `text-embedding-3-large`).

## Use

```bash
.venv\Scripts\streamlit run doors/app.py
```

In the sidebar:
1. Paste a project folder (it must be a git repository).
2. Choose a mode and click **Prepare review**. You see the files and the estimated price before anything is spent.
3. Click **Start review**.

### Teach the reviewer about your project

The reviewer reads an `ai_review/` folder inside the project you review:

```
your_project/
  ai_review/
    PROJECT_CONTEXT.md    what the project does, folders, your rules, accepted choices
    skills/*.md           deeper checks for one problem area (see templates/skill.md)
    BUGS.md               written by the reviewer: the genuine bugs you approved
```

The page offers to create `PROJECT_CONTEXT.md` from `templates/` when it is missing. Rules you write there are quoted in findings, for example "breaks rule: Never print or log API keys."

## Tests and evals

```bash
.venv\Scripts\python -m pytest                       # 88 tests, fake LLM + fake embeddings, no API cost
.venv\Scripts\python evals\planted_bugs.py           # real LLM, a few cents
```

`evals/planted_bugs.py` plants 10 bugs of known severity in a temporary copy of a project and checks what the reviewer finds. The copy is a sibling folder by default, or a path you pass. Results on the Study Coach project:

| | |
|---|---|
| Found | 8 / 10 (all high and medium bugs) |
| Ranking | the 3 high-severity bugs are #1–#3 |
| Severity as expected | 7 / 8 |
| False alarms | 0 |
| Missed | 2 low bugs (unused variable, leftover debug print) |

## Roadmap

- **v2**:
  - tune the prompts with the eval (catch small lows without adding noise),
  - "Suggest skills": turn recurring bugs in `BUGS.md` into new skills,
  - optional auto-fix,
  - more specialist agents if the eval shows they help.
- **v3**: a GitHub door that comments on pull requests.

## Project layout

```
reviewer/   state, merge, context_engine, project_files, prompts, agents, nodes, graph
doors/      git_items (git → review items, cost estimate), app (Streamlit page)
evals/      planted_bugs.py
templates/  PROJECT_CONTEXT.md, skill.md
tests/      one test file per module
```
