// The DEMO DIRECTOR: runs inside a clean, full-screen VS Code (started by scripts/record-media.mjs),
// plays every scene slowly by itself, and lets ffmpeg record the screen + take screenshots.
// Output: docs/media/raw/*.mp4 and *.png  →  scripts/make-media.mjs turns them into GIFs + a video.

import { ChildProcess, spawn } from "node:child_process";
import * as fs from "node:fs";
import * as path from "node:path";
import * as vscode from "vscode";

const OUT = process.env.ACR_MEDIA_DIR!;
const FFMPEG = process.env.ACR_FFMPEG!;
const LOG = path.join(OUT, "director.log");
const wait = (seconds: number) => new Promise((resolve) => setTimeout(resolve, seconds * 1000));
const log = (line: string) => fs.appendFileSync(LOG, `${new Date().toISOString()} ${line}\n`);
const cmd = (command: string, ...args: unknown[]) => vscode.commands.executeCommand(command, ...args);

let recorder: ChildProcess | undefined;

/** ffmpeg "gdigrab" records the whole screen (VS Code is full screen) at 15 frames per second. */
function startRecording(name: string): void {
  void cmd("notifications.clearAll");                    // e.g. the slow-start warning of a test window
  log(`record ${name}`);
  recorder = spawn(FFMPEG, ["-y", "-loglevel", "error", "-f", "gdigrab", "-framerate", "15", "-draw_mouse", "0",
    "-i", "desktop", "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-pix_fmt", "yuv420p",
    path.join(OUT, `${name}.mp4`)], { windowsHide: true });
}

async function stopRecording(): Promise<void> {
  const ffmpeg = recorder;
  if (!ffmpeg) return;
  recorder = undefined;
  await new Promise<void>((resolve) => {
    ffmpeg.on("exit", () => resolve());
    ffmpeg.stdin?.write("q");                           // "q" = finish the file properly
  });
}

async function screenshot(name: string): Promise<void> {
  await cmd("notifications.clearAll");
  await wait(0.3);
  log(`screenshot ${name}`);
  return new Promise((resolve) => {
    spawn(FFMPEG, ["-y", "-loglevel", "error", "-f", "gdigrab", "-draw_mouse", "0", "-i", "desktop",
                   "-frames:v", "1", path.join(OUT, `${name}.png`)], { windowsHide: true })
      .on("exit", () => resolve());
  });
}

async function cursorTo(editor: vscode.TextEditor, line: number): Promise<void> {
  const position = new vscode.Position(line, 4);
  editor.selection = new vscode.Selection(position, position);
  editor.revealRange(new vscode.Range(position, position), vscode.TextEditorRevealType.InCenter);
  await wait(0.5);
}

export async function run_(): Promise<void> {
  fs.mkdirSync(OUT, { recursive: true });
  const project = vscode.workspace.workspaceFolders![0].uri.fsPath;
  const api = (await vscode.extensions.getExtension("waleedsaeed.context-code-reviewer")!.activate()).testing;

  await cmd("workbench.action.toggleFullScreen");
  await cmd("workbench.action.closeAllEditors");
  await wait(12);                                         // let the slow-start warning appear …
  await cmd("notifications.clearAll");                    // … and clear it before anything is recorded
  await wait(1);

  // 1. INSTALL — the extension in the Extensions view + its store page
  await cmd("workbench.view.extensions");
  startRecording("01-install");
  await wait(1.5);
  await cmd("workbench.extensions.search", "Context Code Reviewer");
  await wait(5);
  await cmd("extension.open", "waleedsaeed.context-code-reviewer");
  await wait(6);
  await screenshot("store-page");
  await stopRecording();
  await cmd("workbench.action.closeAllEditors");

  // 2. API KEY — the password box on first use (closed again: the demo uses the developer key)
  await cmd("workbench.view.extension.aiReview");
  await wait(2);
  startRecording("02-api-key");
  await wait(1.5);
  void cmd("aiReview.changeApiKey");                     // not awaited: it waits for input
  await wait(4);
  await screenshot("api-key");
  await cmd("workbench.action.closeQuickOpen");
  await wait(1);
  await stopRecording();

  // 3. REVIEW — the buttons, progress, and the colored lines
  startRecording("03-review");
  await wait(2.5);                                        // the welcome view with the 5 buttons
  const review = await api.review(project, { kind: "uncommitted" });
  const findings = review?.findings ?? [];
  log(`findings: ${findings.map((f: { id: number; file: string; line: number }) => `#${f.id} ${f.file}:${f.line}`).join(", ")}`);
  const first = findings[0];
  const doc = await vscode.workspace.openTextDocument(path.join(project, first.file));
  const editor = await vscode.window.showTextDocument(doc, { preview: false });
  await cursorTo(editor, first.line - 1);
  await wait(4);
  await screenshot("findings");
  await stopRecording();

  // 4. DETAILS — hover a line, then the Problems panel
  startRecording("04-hover");
  await cursorTo(editor, first.line - 1);
  await cmd("editor.action.showHover");
  await wait(5);
  await screenshot("hover");
  await cmd("workbench.actions.view.problems");
  await wait(4);
  await stopRecording();
  await cmd("workbench.action.closePanel");

  // 5. DECIDE — the lightbulb menu, then ✅ genuine and ❌ not a bug
  startRecording("05-decide");
  await cursorTo(editor, first.line - 1);
  await cmd("editor.action.quickFix");
  await wait(4);
  await screenshot("lightbulb");
  await cmd("hideCodeActionWidget");
  await wait(1);
  api.mark(first.id, "genuine");
  await wait(2.5);
  const second = findings[1];
  if (second) {
    await cursorTo(editor, second.line - 1);
    api.mark(second.id, "not_bug", "on purpose for this demo");
    await wait(3);
  }
  await stopRecording();

  // 6. ASK — the chat panel answers a question about a finding
  const asked = findings[2] ?? first;
  startRecording("06-ask");
  await cmd("aiReview.askAbout", asked.id);
  await wait(2);
  await api.ask(`About #${asked.id}: why is this a problem? Answer in 2 sentences.`);
  await wait(5);
  await screenshot("chat");
  await stopRecording();

  // 7. SUBMIT — genuine bugs go to ai_review/BUGS.md
  startRecording("07-submit");
  await wait(1.5);
  await api.submit();
  await wait(5);
  await screenshot("bugs-md");
  await stopRecording();

  log("DONE");
}

// VS Code calls run(); any error is written to the log so the launcher can show it
export async function run(): Promise<void> {
  try {
    await run_();
  } catch (error) {
    log(`FAILED: ${(error as Error).stack}`);
    await stopRecording();
    throw error;
  }
}
