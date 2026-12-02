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

### 1. The big picture

![The VS Code extension talks to a local server; git_items turns your choice into review items for the brain, which talks to OpenAI, the code index and your project's ai_review folder](docs/media/how-it-works-1-overview.svg)

The brain never runs git and never draws a screen. The doors hand it `ReviewItem`s, and it hands back findings. That is why the VS Code extension could be added without changing anything inside the dashed box, and why a GitHub pull-request door can be added the same way later.

### 2. One review, through the graph

![load_project sends one task per file and agent in parallel; the reducer joins the findings; merge_results numbers them; wait_for_you pauses for your questions and Submit](docs/media/how-it-works-2-graph.svg)

**Map, then reduce.**
- `fan_out` sends one task per file and agent. At most 5 run at the same time.
- The `operator.add` reducer joins their lists, and `merge_results` runs once, when all tasks are done.
- `wait_for_you` uses `Command(goto=…)` to pick the next node from your reply.

### 3. Inside one agent task

![One agent task: the system message holds the agent's expertise, the human message holds the project context, skills, why, related code and the code under review last; one LLM call returns findings](docs/media/how-it-works-3-agent-task.svg)

**Facts come from code, judgment comes from the LLM.**
- The LLM never sees `id`, `agents` or `minor`, and its file path is replaced by the one our code knows.
- Only one function, `review_with_llm`, calls the model, so the tests swap it for a free fake.

### 4. One review, step by step

1. In VS Code you choose what to review:
   - uncommitted work
   - this branch
   - a pull request
   - one file
   - the whole project
2. The extension starts the local server. `git_items.py` turns your choice into review items, the list of `.py` files and the "why" (commit messages, PR text or README). You see the price.
3. `load_project` reads `ai_review/` and updates the code index. Unchanged files are skipped by their hash.
4. `fan_out` starts one task per file and agent, at most 5 at the same time, while the progress bar follows.
5. Each task finds its own context, builds the prompt and makes one LLM call.
6. `merge_results` joins duplicates (🤝), sorts by severity and numbers the findings. They appear as colored lines, in the sidebar and in the Problems panel.
7. `wait_for_you` pauses. You ask about any finding in the chat, and mark findings ✅ / ❌ with the lightbulb.
8. On Submit:
   - ✅ findings go to `ai_review/BUGS.md`,
   - ❌ findings with a reason go to *Accepted choices*.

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

## Files and their jobs

| File | Job |
|---|---|
| **The brain · `reviewer/`** | |
| `__init__.py` | The settings: models and data folder (from environment variables, with defaults) |
| `state.py` | `Finding`, `ReviewItem`, `Skill`, `ReviewState` |
| `merge.py` | Joins duplicates, marks 🤝 and minor, numbers the list |
| `context_engine.py` | AST chunks, the Chroma index, the 3-part context |
| `project_files.py` | Reads `PROJECT_CONTEXT.md` and skills, writes `BUGS.md` and Accepted choices |
| `prompts.py` | Security and pattern prompts, the answer prompt |
| `agents.py` | `security_agent` and `pattern_agent`: one file, one LLM call |
| `nodes.py` | `load_project`, `merge_results`, `wait_for_you`, `answer_question`, `save_results` |
| `graph.py` | Connects the nodes: `Send` fan-out, checkpointer |
| **The doors · `doors/`** | |
| `git_items.py` | Review items from git: uncommitted, branch, pull request (worktree), file, project; price |
| `server.py` | The local FastAPI server the extension talks to: token, progress, cancel, ask, submit |
| `app.py` | The Streamlit page (the first door, kept as a backup) |
| **The VS Code extension · `extension/src/`** | |
| `extension.ts` | The start point: commands, sidebar, lightbulb and chat, wired together |
| `server.ts` · `api.ts` | Starts the Python server with a secret token, and talks to it over HTTP |
| `pythonEnv.ts` | First run: finds Python, builds a private environment, installs the brain |
| `review.ts` | One review: the price, the progress bar with Cancel, the results |
| `findings.ts` · `diagnostics.ts` | Findings → colored lines and the Problems panel (line − 1!) |
| `sidebar.ts` · `codeActions.ts` | The findings list and the 💡 lightbulb actions |
| `session.ts` · `verdicts.ts` | The current review and your ✅ / ❌ marks, shared by every screen |
| `chatView.ts` · `markdown.ts` | The chat panel, with answers turned into safe HTML |
| **Support** | |
| `extension/scripts/` | Packaging, the store icon, the real-VS-Code test, the demo recording and video |
| `templates/` | Empty `PROJECT_CONTEXT.md` and `skill.md` to copy |
| `tests/` · `extension/test/` | 113 Python tests + 28 extension tests, with a fake LLM (no API cost) |
| `evals/planted_bugs.py` | 10 planted bugs: what does the reviewer really find? |
| `docs/media/` | The demo video, screenshots and the "How it works" diagrams |
