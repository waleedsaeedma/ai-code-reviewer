// Pure logic about findings — no "vscode" import, so the tests can check every rule in plain Node.

import type { Finding, ReviewStatus, Severity } from "./types";

export type Level = "error" | "warning" | "information" | "hint";

/** Our findings count lines from 1, VS Code counts from 0. Forget this → every mark is one line too low. */
export function zeroBasedLine(finding: Finding): number {
  return Math.max(0, finding.line - 1);
}

/** high = red error, medium = yellow warning, low = blue info. Minor (low + one agent) = quiet hint. */
export function level(finding: Finding): Level {
  if (finding.minor) return "hint";
  return ({ high: "error", medium: "warning", low: "information" } as const)[finding.severity];
}

export const EMOJI: Record<Severity, string> = { high: "🔴", medium: "🟠", low: "🟡" };

export function agentsText(finding: Finding): string {
  return finding.agents.length > 1 ? "🤝 both agents" : `${finding.agents[0] ?? "?"} agent`;
}

/** The text in the hover and the Problems panel (the first line is what the Problems list shows). */
export function message(finding: Finding): string {
  const lines = [`#${finding.id} ${finding.severity} · ${finding.category}: ${finding.problem}`,
                 `Fix: ${finding.fix}`];
  if (finding.rule) lines.push(`Breaks rule: ${finding.rule}`);
  if (finding.skill) lines.push(`Found with skill: ${finding.skill}`);
  lines.push(`(${agentsText(finding)})`);
  return lines.join("\n");
}

/** One list per file (the editor needs the findings of each file together). */
export function byFile(findings: Finding[]): Map<string, Finding[]> {
  const groups = new Map<string, Finding[]>();
  for (const finding of findings) {
    groups.set(finding.abs_path, [...(groups.get(finding.abs_path) ?? []), finding]);
  }
  return groups;
}

export function counts(findings: Finding[]): Record<Severity, number> {
  const result: Record<Severity, number> = { high: 0, medium: 0, low: 0 };
  for (const finding of findings) result[finding.severity] += 1;
  return result;
}

/** Status bar: "AI Review: 3 🔴 2 🟠 4 🟡" (only the severities that exist). */
export function statusBarText(findings: Finding[]): string {
  const c = counts(findings);
  const parts = (Object.keys(c) as Severity[]).filter((s) => c[s] > 0).map((s) => `${c[s]} ${EMOJI[s]}`);
  return `AI Review: ${parts.length ? parts.join(" ") : "no problems ✓"}`;
}

/** The result message after a review. */
export function summaryText(findings: Finding[]): string {
  if (findings.length === 0) return "No problems found. 🎉";
  const c = counts(findings);
  return `Found ${findings.length} finding(s): ${c.high} high, ${c.medium} medium, ${c.low} low.`;
}

/** Progress bar text + how far (0-100). */
export function progress(status: ReviewStatus): { text: string; percent: number } {
  const total = Math.max(1, status.total_tasks);
  return { text: `${status.done_tasks} / ${status.total_tasks} agent tasks`,
           percent: Math.min(100, Math.round((status.done_tasks / total) * 100)) };
}

/** A wrong or missing OpenAI key, recognised in the server's error text. */
export function isKeyProblem(error: string | null | undefined): boolean {
  return /authentication|api key|api_key|401|incorrect.*key/i.test(error ?? "");
}
