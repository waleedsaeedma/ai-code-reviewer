// The start point of the extension. VS Code calls activate() the first time it is needed
// (when you open the AI Review panel or run one of its commands) and deactivate() on close.

import * as path from "node:path";
import * as vscode from "vscode";
import { ApiClient, ApiError } from "./api";
import { ChatView } from "./chatView";
import { FindingActions } from "./codeActions";
import { FindingDiagnostics } from "./diagnostics";
import { statusBarText } from "./findings";
import { ensureEnv, envReady, venvPython } from "./pythonEnv";
import { ActiveReview, ReviewUi, runReview } from "./review";
import { ReviewServer, ServerOptions } from "./server";
import { Session } from "./session";
import { FindingsTree, openFinding } from "./sidebar";
import type { Target } from "./types";

const KEY_SECRET = "aiReview.openaiKey";        // the name of the key in VS Code's secret storage
let output: vscode.OutputChannel;
let ui: ReviewUi;
let session: Session;                           // the review you work on now + your marks
let chat: ChatView;                             // the "Ask the reviewer" panel
const server = new ReviewServer();

// ("target", not "kind": a quick-pick item's "kind" already means "separator or not" in VS Code)
const TARGETS: { label: string; target: Target["kind"] }[] = [
  { label: "$(git-commit) Uncommitted work", target: "uncommitted" },
  { label: "$(git-branch) This branch (vs main)", target: "branch" },
  { label: "$(git-pull-request) A pull request", target: "pr" },
  { label: "$(file-code) This file", target: "file" },
  { label: "$(folder) Whole project", target: "project" },
];

// ---------- the OpenAI key ----------

/** Ask for the key in a password box and keep it in VS Code's secret storage (never in a file). */
async function askForKey(context: vscode.ExtensionContext): Promise<string | undefined> {
  const key = await vscode.window.showInputBox({
    title: "Context Code Reviewer: your OpenAI API key",
    prompt: "Reviews use YOUR key, so you pay OpenAI directly. It is stored in VS Code's secret storage.",
    placeHolder: "sk-...",
    password: true,
    ignoreFocusOut: true,                          // clicking elsewhere does not close the box
    validateInput: (value) => (value.trim().startsWith("sk-") && value.trim().length > 20)
      ? undefined : "An OpenAI key starts with sk- and is longer than this.",
  });
  if (key) {
    await context.secrets.store(KEY_SECRET, key.trim());
    server.stop();                                 // the next review starts with the new key
  }
  return key?.trim();
}

async function getKey(context: vscode.ExtensionContext, interactive: boolean): Promise<string | undefined> {
  const saved = await context.secrets.get(KEY_SECRET);
  if (saved || !interactive) return saved;
  return askForKey(context);
}

// ---------- where Python and the brain are ----------

interface Layout { pythonDir: string; requirements: string; storage: string; dev: boolean }

/** Development (F5): the repo itself. Installed: the copy inside the extension + its own storage. */
function layout(context: vscode.ExtensionContext): Layout {
  // F5 (Development) and the automatic test (Test) both run from the repo; only installed copies don't
  const dev = context.extensionMode !== vscode.ExtensionMode.Production;
  const pythonDir = dev ? path.resolve(context.extensionPath, "..") : path.join(context.extensionPath, "python");
  return { pythonDir, requirements: path.join(pythonDir, "requirements-server.txt"),
           storage: context.globalStorageUri.fsPath, dev };
}

/** Everything the server needs. interactive=false → never asks or installs (for the early start). */
async function serverOptions(context: vscode.ExtensionContext, interactive: boolean): Promise<ServerOptions | undefined> {
  const where = layout(context);
  const model = vscode.workspace.getConfiguration("aiReview").get("model", "gpt-6.1-terra");
  const log = (line: string) => output.appendLine(line);

  if (where.dev) {                                 // F5: the repo's .venv, the key from .env (or secrets)
    const python = venvPython(path.join(where.pythonDir, ".venv"));
    const apiKey = (await context.secrets.get(KEY_SECRET)) ?? "";
    return { python, cwd: where.pythonDir, apiKey, model, dataDir: path.join(where.pythonDir, "data"), log };
  }

  const apiKey = await getKey(context, interactive);
  if (!apiKey) return undefined;                   // no key (or the box was closed)
  const envOptions = { storageDir: where.storage, requirements: where.requirements,
                       version: String(context.extension.packageJSON.version) };
  let python: string;
  if (envReady(envOptions)) {
    python = venvPython(path.join(where.storage, "venv"));
  } else if (!interactive) {
    return undefined;                              // first setup only after a click (it shows progress)
  } else {
    python = await vscode.window.withProgress(
      { location: vscode.ProgressLocation.Notification, title: "Context Code Reviewer setup" },
      (progress) => ensureEnv({
        ...envOptions,
        preferredPython: vscode.workspace.getConfiguration("aiReview").get<string>("pythonPath") || undefined,
        onProgress: (message) => { progress.report({ message }); log(message); },
      }),
    );
  }
  return { python, cwd: where.pythonDir, apiKey, model, dataDir: path.join(where.storage, "data"), log };
}

/** Start the Python server (or reuse it), asking for the key / installing on first use. */
async function ensureServer(context: vscode.ExtensionContext): Promise<ApiClient | undefined> {
  const options = await serverOptions(context, true);
  if (!options) return undefined;
  return vscode.window.withProgress(
    { location: vscode.ProgressLocation.Notification, title: "Starting the reviewer…" },
    () => server.start(options));
}

/** Early start in the background, only when nothing has to be asked or installed. */
async function ensureServerQuietly(context: vscode.ExtensionContext): Promise<void> {
  try {
    const options = await serverOptions(context, false);
    if (options) await server.start(options);
  } catch (error) {
    output.appendLine(`early start failed: ${(error as Error).message}`);
  }
}

// ---------- the review commands ----------

function projectFolder(): string | undefined {
  return vscode.workspace.workspaceFolders?.[0]?.uri.fsPath;
}

/** Ask the user which pull request (a list from GitHub). */
async function pickPullRequest(client: ApiClient, project: string): Promise<Target | undefined> {
  const prs = await client.pullRequests(project);
  if (prs.length === 0) {
    vscode.window.showInformationMessage("This repository has no open pull requests.");
    return undefined;
  }
  const choice = await vscode.window.showQuickPick(
    prs.map((pr) => ({ label: `#${pr.number} ${pr.title}`, description: pr.branch, number: pr.number })),
    { placeHolder: "Which pull request do you want to review?" },
  );
  return choice ? { kind: "pr", pr_number: choice.number } : undefined;
}

/** Turn a command into a target ("what to review"). */
async function chooseTarget(kind: Target["kind"], client: ApiClient, project: string,
                            fileUri?: vscode.Uri): Promise<Target | undefined> {
  if (kind === "pr") {
    return pickPullRequest(client, project);
  }
  if (kind === "file") {
    const uri = fileUri ?? vscode.window.activeTextEditor?.document.uri;
    if (!uri) {
      vscode.window.showInformationMessage("Open a Python file first, or right-click one in the Explorer.");
      return undefined;
    }
    return { kind: "file", file: vscode.workspace.asRelativePath(uri, false) };
  }
  return { kind } as Target;
}

async function review(context: vscode.ExtensionContext, kind: Target["kind"], fileUri?: vscode.Uri) {
  const project = projectFolder();
  if (!project) {
    vscode.window.showInformationMessage("Open your project folder first (File → Open Folder).");
    return;
  }
  try {
    const client = await ensureServer(context);
    if (!client) return;                           // no key given
    const target = await chooseTarget(kind, client, project, fileUri);
    if (!target) {
      return;
    }
    const prep = await vscode.window.withProgress(
      { location: vscode.ProgressLocation.Notification, title: "Reading the changes…" },
      () => client.prepare(project, target));
    if (prep.files.length === 0) {
      vscode.window.showInformationMessage("Nothing to review here.");
      return;
    }
    await runReview(client, project, prep, ui);         // → ui.onFindings → session
  } catch (error) {
    const message = error instanceof ApiError || error instanceof Error ? error.message : String(error);
    const action = /python/i.test(message) && /not found/i.test(message) ? "Download Python" : undefined;
    const choice = await vscode.window.showErrorMessage(`Context Code Reviewer: ${message}`,
                                                        ...(action ? [action] : []));
    if (choice === "Download Python") {
      vscode.env.openExternal(vscode.Uri.parse("https://www.python.org/downloads/"));
    }
  }
}

// ---------- your verdicts, questions and Submit ----------

function errorText(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}

function markGenuine(arg: unknown): void {
  const id = FindingsTree.idOf(arg as never);
  if (id === undefined) return;
  const already = session.verdicts.get(id)?.verdict === "genuine";
  session.mark(id, already ? undefined : "genuine");       // clicking again removes the mark
}

async function markNotBug(arg: unknown): Promise<void> {
  const id = FindingsTree.idOf(arg as never);
  if (id === undefined) return;
  const reason = await vscode.window.showInputBox({
    title: `#${id} is not a bug`,
    prompt: "Why is it OK? (optional) With a reason, it is saved as an Accepted choice and not reported again.",
    placeHolder: "e.g. on purpose: the speech API limit is 4,096 characters",
    ignoreFocusOut: true,
  });
  if (reason === undefined) return;                          // Esc = changed your mind
  session.mark(id, "not_bug", reason);
}

/** 💬 from the list or the lightbulb: open the chat with "About #2: " already typed. */
async function askAbout(arg: unknown): Promise<void> {
  if (!session.review) return;
  const id = FindingsTree.idOf(arg as never);
  await chat.prefill(id ? `About #${id}: ` : "");
}

async function submit(confirmFirst = true): Promise<void> {
  const review = session.review;
  if (!review) return;
  const t = session.verdicts.tally(review.findings.map((f) => f.id));
  if (t.genuine + t.notBug === 0) {
    vscode.window.showInformationMessage("Mark findings first: ✅ genuine or ❌ not a bug (💡 on the line, or the buttons in the list).");
    return;
  }
  if (confirmFirst) {
    const choice = await vscode.window.showInformationMessage(
      `Submit: ${t.genuine} genuine → BUGS.md, ${t.notBug} not a bug.`,
      { modal: true, detail: t.open ? `${t.open} finding(s) are not marked: they are skipped.` : undefined },
      "Submit");
    if (choice !== "Submit") return;
  }
  try {
    const { verdicts, reasons } = session.verdicts.payload();
    const result = await review.client.submit(review.id, verdicts, reasons);
    session.start(undefined);                                // lines, list and status bar go away
    chat.note(result.summary);
    vscode.window.showInformationMessage(result.summary);
    if (t.genuine > 0) {
      await vscode.window.showTextDocument(vscode.Uri.file(result.bugs_file), { preview: false });
    }
  } catch (error) {
    vscode.window.showErrorMessage(`Context Code Reviewer: ${errorText(error)}`);
  }
}

async function clearReview(): Promise<void> {
  const choice = await vscode.window.showWarningMessage(
    "Clear these findings? Nothing is saved.", { modal: true }, "Clear");
  if (choice === "Clear") session.start(undefined);
}

async function newReview(context: vscode.ExtensionContext): Promise<void> {
  const choice = await vscode.window.showQuickPick(TARGETS, { placeHolder: "What do you want to review?" });
  if (choice) await review(context, choice.target);
}

/** Returned by activate() — ONLY for the automatic test and the demo recording (no dialogs to click). */
export interface TestingApi {
  review(project: string, target: Target): Promise<ActiveReview | undefined>;
  mark(id: number, verdict: "genuine" | "not_bug" | undefined, reason?: string): void;
  ask(question: string): Promise<void>;
  submit(): Promise<void>;
}

export function activate(context: vscode.ExtensionContext): { testing: TestingApi } {
  output = vscode.window.createOutputChannel("Context Code Reviewer");
  const diagnostics = new FindingDiagnostics();
  const statusBar = vscode.window.createStatusBarItem(vscode.StatusBarAlignment.Left, 50);
  statusBar.command = "workbench.actions.view.problems";      // click → the Problems panel
  statusBar.tooltip = "Context Code Reviewer findings — click to open the Problems panel";
  session = new Session();
  ui = {
    diagnostics,
    statusBar,
    log: (line) => output.appendLine(line),
    onFindings: (review) => session.start(review),
  };
  // whenever the review or a mark changes: redraw the colored lines + the status bar
  session.onChange(() => {
    const review = session.review;
    if (!review) {
      diagnostics.clear();
      statusBar.hide();
      return;
    }
    diagnostics.show(review.findings, session.verdicts);
    const t = session.verdicts.tally(review.findings.map((f) => f.id));
    statusBar.text = statusBarText(review.findings) + (t.genuine + t.notBug ? ` · ${t.open} to mark` : "");
    statusBar.show();
  });
  const tree = new FindingsTree(session);
  chat = new ChatView(session, vscode.Uri.joinPath(context.extensionUri, "media"));
  context.subscriptions.push(
    vscode.window.registerWebviewViewProvider(ChatView.id, chat, {
      webviewOptions: { retainContextWhenHidden: true },     // keep the chat when you switch panels
    }),
    output,
    diagnostics,
    statusBar,
    session,
    vscode.window.createTreeView("aiReview.findings", { treeDataProvider: tree }),
    vscode.languages.registerCodeActionsProvider({ scheme: "file" }, new FindingActions(),
                                                 { providedCodeActionKinds: FindingActions.kinds }),
    vscode.commands.registerCommand("aiReview.changeApiKey", () => askForKey(context)),
    vscode.commands.registerCommand("aiReview.showLog", () => output.show()),
    vscode.commands.registerCommand("aiReview.openFinding", (id: number) => {
      const finding = session.finding(id);
      if (finding) return openFinding(finding);
    }),
    vscode.commands.registerCommand("aiReview.markGenuine", markGenuine),
    vscode.commands.registerCommand("aiReview.markNotBug", markNotBug),
    vscode.commands.registerCommand("aiReview.askAbout", askAbout),
    vscode.commands.registerCommand("aiReview.submit", () => submit()),
    vscode.commands.registerCommand("aiReview.clearReview", clearReview),
    vscode.commands.registerCommand("aiReview.newReview", () => newReview(context)),
    // a new model only works after a restart of the server (it reads the setting when it starts)
    vscode.workspace.onDidChangeConfiguration((event) => {
      if (event.affectsConfiguration("aiReview")) server.stop();
    }),
  );

  const commands: [string, Target["kind"]][] = [
    ["aiReview.reviewUncommitted", "uncommitted"],
    ["aiReview.reviewBranch", "branch"],
    ["aiReview.reviewPullRequest", "pr"],
    ["aiReview.reviewFile", "file"],
    ["aiReview.reviewProject", "project"],
  ];
  for (const [command, kind] of commands) {
    context.subscriptions.push(
      vscode.commands.registerCommand(command, (fileUri?: vscode.Uri) => review(context, kind, fileUri)),
    );
  }

  // Start the server NOW, in the background (loading the AI libraries takes a while), so it is
  // usually ready before the first click. Never asks or installs anything; problems only go to the log.
  void ensureServerQuietly(context);

  return {
    testing: {
      async review(project, target) {
        const client = await ensureServer(context);
        if (!client) return undefined;
        const prep = await client.prepare(project, target);
        return runReview(client, project, prep, ui, { confirm: false });
      },
      mark: (id, verdict, reason) => session.mark(id, verdict, reason),
      ask: (question) => chat.ask(question),
      submit: () => submit(false),
    },
  };
}

export function deactivate(): void {
  server.stop();                                  // never leave a Python program running
}
