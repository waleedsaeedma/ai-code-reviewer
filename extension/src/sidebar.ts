// The findings list in the sidebar: high first, minor ones folded, your ✅/❌ in front.
// Click a finding → the file opens at its line. Inline buttons: genuine / not a bug / ask.

import * as vscode from "vscode";
import { agentsText, EMOJI, zeroBasedLine } from "./findings";
import type { Session } from "./session";
import type { Finding } from "./types";
import { markPrefix } from "./verdicts";

type Node = { kind: "finding"; finding: Finding } | { kind: "minor"; findings: Finding[] };

export class FindingsTree implements vscode.TreeDataProvider<Node> {
  private readonly changed = new vscode.EventEmitter<void>();
  readonly onDidChangeTreeData = this.changed.event;

  constructor(private readonly session: Session) {
    session.onChange(() => this.changed.fire());     // marks or a new review → redraw
  }

  getChildren(node?: Node): Node[] {
    const findings = this.session.review?.findings ?? [];
    if (!node) {                                      // the top level
      const main: Node[] = findings.filter((f) => !f.minor).map((f) => ({ kind: "finding", finding: f }));
      const minor = findings.filter((f) => f.minor);
      return minor.length ? [...main, { kind: "minor", findings: minor }] : main;
    }
    return node.kind === "minor" ? node.findings.map((f) => ({ kind: "finding", finding: f })) : [];
  }

  getTreeItem(node: Node): vscode.TreeItem {
    if (node.kind === "minor") {
      const item = new vscode.TreeItem(`Minor (${node.findings.length})`, vscode.TreeItemCollapsibleState.Collapsed);
      item.tooltip = "Low severity, found by only one agent";
      return item;
    }
    const f = node.finding;
    const mark = this.session.verdicts.get(f.id);
    const item = new vscode.TreeItem(`${markPrefix(mark)}#${f.id} ${f.file}:${f.line}`);
    item.description = f.problem;
    item.iconPath = new vscode.ThemeIcon(
      f.severity === "high" ? "error" : f.severity === "medium" ? "warning" : "info",
      new vscode.ThemeColor(f.severity === "high" ? "errorForeground"
        : f.severity === "medium" ? "editorWarning.foreground" : "editorInfo.foreground"));
    item.tooltip = new vscode.MarkdownString(
      `**${EMOJI[f.severity]} #${f.id} ${f.severity} · ${f.category}** (${agentsText(f)})\n\n${f.problem}\n\n` +
      `**Fix:** ${f.fix}` + (f.rule ? `\n\n**Breaks rule:** ${f.rule}` : "") +
      (mark?.reason ? `\n\n**Your reason:** ${mark.reason}` : ""));
    item.contextValue = "finding";                    // → the inline buttons in package.json
    item.command = { command: "aiReview.openFinding", title: "Open", arguments: [f.id] };
    return item;
  }

  /** The number of the finding behind a tree node (the inline buttons pass the node). */
  static idOf(node: Node | number | undefined): number | undefined {
    if (typeof node === "number") return node;
    return node?.kind === "finding" ? node.finding.id : undefined;
  }
}

/** Open the finding's file with the cursor on its line. */
export async function openFinding(finding: Finding): Promise<void> {
  const line = zeroBasedLine(finding);
  await vscode.window.showTextDocument(vscode.Uri.file(finding.abs_path), {
    selection: new vscode.Range(line, 0, line, 0),
    preview: true,
  });
}
