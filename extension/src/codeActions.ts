// The 💡 lightbulb on a reviewed line: "Mark #2 as genuine", "Mark #2 as not a bug…", "Ask about #2".
// It reads the finding number from the colored line's code ("#2") — set in diagnostics.ts.

import * as vscode from "vscode";

export class FindingActions implements vscode.CodeActionProvider {
  static readonly kinds = [vscode.CodeActionKind.QuickFix];

  provideCodeActions(_doc: vscode.TextDocument, _range: vscode.Range,
                     context: vscode.CodeActionContext): vscode.CodeAction[] {
    const actions: vscode.CodeAction[] = [];
    for (const mark of context.diagnostics) {
      if (mark.source !== "Context Code Reviewer") continue;        // not ours (e.g. Pylance)
      const id = Number(String(mark.code).replace("#", ""));
      if (!id) continue;
      actions.push(
        action(`✅ Mark #${id} as genuine (→ BUGS.md)`, "aiReview.markGenuine", id, mark),
        action(`❌ Mark #${id} as not a bug…`, "aiReview.markNotBug", id, mark),
        action(`💬 Ask about #${id}`, "aiReview.askAbout", id, mark),
      );
    }
    return actions;
  }
}

function action(title: string, command: string, id: number, mark: vscode.Diagnostic): vscode.CodeAction {
  const item = new vscode.CodeAction(title, vscode.CodeActionKind.QuickFix);
  item.command = { command, title, arguments: [id] };
  item.diagnostics = [mark];
  return item;
}
