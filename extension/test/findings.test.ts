// The pure rules behind the colored lines, the status bar and the messages.
import { strict as assert } from "node:assert";
import { test } from "node:test";
import { byFile, isKeyProblem, level, message, progress, statusBarText, summaryText, zeroBasedLine } from "../src/findings";
import type { Finding } from "../src/types";

function finding(over: Partial<Finding> = {}): Finding {
  return { id: 1, file: "tutor/quiz.py", line: 42, severity: "high", category: "secrets",
           problem: "The API key is printed.", evidence: "print(key)", fix: "Remove the print.",
           rule: null, skill: null, agents: ["security"], minor: false,
           abs_path: "C:/p/tutor/quiz.py", ...over };
}

test("line 42 is VS Code line 41 (the Phase 2 trap)", () => {
  assert.equal(zeroBasedLine(finding({ line: 42 })), 41);
  assert.equal(zeroBasedLine(finding({ line: 1 })), 0);
  assert.equal(zeroBasedLine(finding({ line: 0 })), 0);          // never a negative line
});

test("severity → color, minor → quiet hint", () => {
  assert.equal(level(finding({ severity: "high" })), "error");
  assert.equal(level(finding({ severity: "medium" })), "warning");
  assert.equal(level(finding({ severity: "low" })), "information");
  assert.equal(level(finding({ severity: "low", minor: true })), "hint");
});

test("the message has the problem first, then fix, rule and agents", () => {
  const text = message(finding({ rule: "Never log keys.", agents: ["pattern", "security"] }));
  const lines = text.split("\n");
  assert.equal(lines[0], "#1 high · secrets: The API key is printed.");
  assert.ok(text.includes("Fix: Remove the print.") && text.includes("Breaks rule: Never log keys."));
  assert.equal(lines.at(-1), "(🤝 both agents)");
});

test("findings are grouped per file", () => {
  const groups = byFile([finding({ id: 1 }), finding({ id: 2, abs_path: "C:/p/b.py" }), finding({ id: 3 })]);
  assert.deepEqual([...groups.get("C:/p/tutor/quiz.py")!].map((f) => f.id), [1, 3]);
  assert.equal(groups.size, 2);
});

test("status bar and summary texts", () => {
  const list = [finding(), finding({ severity: "low" }), finding({ severity: "low" })];
  assert.equal(statusBarText(list), "AI Review: 1 🔴 2 🟡");
  assert.equal(statusBarText([]), "AI Review: no problems ✓");
  assert.equal(summaryText(list), "Found 3 finding(s): 1 high, 0 medium, 2 low.");
  assert.equal(summaryText([]), "No problems found. 🎉");
});

test("progress never divides by zero and never passes 100%", () => {
  assert.deepEqual(progress({ status: "running", done_tasks: 3, total_tasks: 12, error: null }),
                   { text: "3 / 12 agent tasks", percent: 25 });
  assert.equal(progress({ status: "running", done_tasks: 0, total_tasks: 0, error: null }).percent, 0);
});

test("a wrong key is recognised in the error text", () => {
  assert.equal(isKeyProblem("AuthenticationError: Error code: 401 - Incorrect API key provided"), true);
  assert.equal(isKeyProblem("RuntimeError: merge exploded"), false);
  assert.equal(isKeyProblem(null), false);
});
