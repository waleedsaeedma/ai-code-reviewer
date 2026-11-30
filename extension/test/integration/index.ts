// Runs INSIDE a real VS Code (started by scripts/integration.mjs): activates the extension, reviews a
// small file with a printed API key (real LLM, ~1 cent), and checks the colored line is on the right line.
// VS Code calls run(); a thrown error = the test failed. Results also go to a file for the terminal.

import * as fs from "node:fs";
import * as path from "node:path";
import * as vscode from "vscode";

const RESULT = process.env.ACR_RESULT_FILE ?? path.join(__dirname, "result.txt");
const lines: string[] = [];
const say = (line: string) => { lines.push(line); fs.writeFileSync(RESULT, lines.join("\n")); };

function check(ok: boolean, label: string): void {
  say(`${ok ? "PASS" : "FAIL"}  ${label}`);
  if (!ok) throw new Error(label);
}

export async function run(): Promise<void> {
  const project = vscode.workspace.workspaceFolders?.[0]?.uri.fsPath;
  check(project !== undefined, "a test project is open");

  const extension = vscode.extensions.getExtension("waleedsaeed.context-code-reviewer");
  check(extension !== undefined, "the extension is installed in this window");
  const api = (await extension!.activate()) as { testing: { review: Function } };

  const commands = await vscode.commands.getCommands(true);
  check(["aiReview.reviewUncommitted", "aiReview.reviewPullRequest", "aiReview.changeApiKey"]
          .every((c) => commands.includes(c)), "all commands are registered");

  const started = Date.now();
  const review = await api.testing.review(project!, { kind: "uncommitted" });
  say(`review took ${Math.round((Date.now() - started) / 1000)} s, findings: ${review?.findings.length}`);
  check(review !== undefined && review.findings.length > 0, "the review found something");

  const file = vscode.Uri.file(path.join(project!, "app.py"));
  const marks = vscode.languages.getDiagnostics(file).filter((d) => d.source === "Context Code Reviewer");
  for (const m of marks) say(`  mark on VS Code line ${m.range.start.line} (= line ${m.range.start.line + 1}): ${m.message.split("\n")[0]}`);
  // app.py line 6 is `print("debug key:", key)`  →  VS Code line 5
  const printMark = marks.find((m) => m.range.start.line === 5);
  check(printMark !== undefined, "a mark sits on the print line (line 6 → VS Code line 5)");
  check(printMark!.severity === vscode.DiagnosticSeverity.Error, "the printed key is a red (high) mark");
  check(/key|secret/i.test(printMark!.message), "the mark talks about the key");
  check(marks.every((m) => /^#\d+$/.test(String(m.code))), "every mark carries its finding number");
  say("ALL PASSED");
}
