# AI Code Reviewer: *Context Code Reviewer* for VS Code

AI code review for Python, inside VS Code. Two specialist agents review your code in parallel:

- a **security agent**
- a **project-patterns agent**

Each agent gets selective context from your own repository. You question the findings, decide which ones are real, and save the genuine bugs to a checklist.

**[Install from the VS Code Marketplace](https://marketplace.visualstudio.com/items?itemName=waleedsaeed.context-code-reviewer)** · [Download the .vsix](https://github.com/waleedsaeedma/ai-code-reviewer/releases/latest)

### ▶ Demo (73 seconds, no sound)

<!-- DEMO-VIDEO: replaced by the GitHub video link so it plays right here -->
[**Watch the demo video**](docs/media/context-code-reviewer-demo.mp4): install → API key → review → hover → lightbulb → chat → Submit.

| Findings in your code | The problem, the fix, the rule |
|---|---|
| ![Findings as colored lines and a sidebar list](docs/media/findings.png) | ![Hovering a finding](docs/media/hover.png) |
| **Decide with the lightbulb (`Ctrl+.`)** | **Ask the reviewer** |
| ![Lightbulb: genuine / not a bug / ask](docs/media/lightbulb.png) | ![The chat panel answers a question](docs/media/chat.png) |

It is based on the ideas in DeepLearning.AI's *AI Code Review* short course (with Qodo). The main idea is that **context matters more than the model**: a reviewer that sees your rules and the code around a change finds real bugs, and one that sees only the diff mostly makes noise.

## Use it in VS Code

Findings appear as colored lines in your code, in a sidebar list and in the Problems panel. You mark them with the lightbulb (`Ctrl+.`), ask questions in a chat panel, and submit the genuine bugs to `ai_review/BUGS.md`.

**Install:**
1. In VS Code, open the Extensions view (`Ctrl+Shift+X`), search **Context Code Reviewer**, and click **Install**.

   Or: download the `.vsix` from the [latest release](https://github.com/waleedsaeedma/ai-code-reviewer/releases/latest), click `…` → **Install from VSIX…** in the Extensions view, and pick the file.
2. Open a Python project (a git repository) and click the 🔍 icon in the left bar.

**First run:** you need Python 3.10+ and your own OpenAI API key.
- The key is stored in VS Code's secret storage.
- The extension builds its own private Python environment. This happens once and takes 5–20 minutes, depending on your internet connection.

**What you can review:**
- uncommitted work
- this branch compared with `main`
- a GitHub pull request (needs the `gh` CLI)
- one file
- the whole project

You always see the price before a review starts. Your code goes only to OpenAI, through a small server on your own computer that only accepts its own connections.

The extension's code is in [`extension/`](extension/) (TypeScript), and the server it talks to is [`doors/server.py`](doors/server.py) (FastAPI).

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
.venv\Scripts\python -m pytest                       # 113 tests, fake LLM + fake embeddings, no API cost
.venv\Scripts\python evals\planted_bugs.py           # real LLM, a few cents
cd extension && npm test                             # 28 extension tests (TypeScript, node:test)
node extension/scripts/integration.mjs               # the extension inside a real VS Code, ~1 cent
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

- **v2** (done): the VS Code extension *Context Code Reviewer*.
- **v2.x**:
  - tune the prompts with the eval (catch small lows without adding noise),
  - "Suggest skills": turn recurring bugs in `BUGS.md` into new skills,
  - a lighter vector store for a faster first setup,
  - optional auto-fix,
  - more specialist agents if the eval shows they help.
- **v3**: a browser extension that adds a review button to GitHub pull requests.

## Project layout

```
reviewer/   state, merge, context_engine, project_files, prompts, agents, nodes, graph
doors/      git_items (git → review items: uncommitted, branch, PR, file, project; cost),
            server (FastAPI, for the extension), app (Streamlit page)
extension/  the VS Code extension (TypeScript): src/, media/, test/, scripts/
evals/      planted_bugs.py
templates/  PROJECT_CONTEXT.md, skill.md
tests/      one test file per module
```
