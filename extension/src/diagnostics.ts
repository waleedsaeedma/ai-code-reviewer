// Findings → the colored lines in the editor AND the Problems panel.
// VS Code calls these "diagnostics": one collection feeds both places.

import * as vscode from "vscode";
import { byFile, level, message, zeroBasedLine } from "./findings";
import type { Finding } from "./types";
import { markPrefix, Verdicts } from "./verdicts";

const SEVERITY: Record<ReturnType<typeof level>, vscode.DiagnosticSeverity> = {
  error: vscode.DiagnosticSeverity.Error,            // red
  warning: vscode.DiagnosticSeverity.Warning,        // yellow
  information: vscode.DiagnosticSeverity.Information, // blue
  hint: vscode.DiagnosticSeverity.Hint,              // three small dots (minor findings)
};

export class FindingDiagnostics implements vscode.Disposable {
  private readonly collection = vscode.languages.createDiagnosticCollection("aiReview");

  show(findings: Finding[], verdicts?: Verdicts): void {
    this.collection.clear();
    for (const [file, list] of byFile(findings)) {
      const marks = list.map((finding) => {
        const line = zeroBasedLine(finding);
        // the whole line (VS Code cuts the end to the real line length)
        const range = new vscode.Range(line, 0, line, Number.MAX_SAFE_INTEGER);
        const yourMark = verdicts?.get(finding.id);
        // "not a bug" → quiet three dots, so your editor calms down as you go through the list
        const severity = yourMark?.verdict === "not_bug" ? vscode.DiagnosticSeverity.Hint : SEVERITY[level(finding)];
        const mark = new vscode.Diagnostic(range, markPrefix(yourMark) + message(finding), severity);
        mark.source = "Context Code Reviewer";
        mark.code = `#${finding.id}`;               // the lightbulb (step 8) finds the finding by this
        return mark;
      });
      this.collection.set(vscode.Uri.file(file), marks);
    }
  }

  clear(): void {
    this.collection.clear();
  }

  dispose(): void {
    this.collection.dispose();
  }
}
