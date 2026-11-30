// The data shapes the Python server sends and receives — the TypeScript twins of
// reviewer/state.py (Finding) and doors/server.py (the endpoints). JSON is the shared language.

export type Severity = "high" | "medium" | "low";            // like Python's Literal[...]

export interface Finding {
  id: number;
  file: string;
  line: number;            // 1-based, like the Python side (VS Code counts from 0!)
  severity: Severity;
  category: string;
  problem: string;
  evidence: string;
  fix: string;
  rule: string | null;
  skill: string | null;
  agents: string[];
  minor: boolean;
  abs_path: string;        // the file to open (for a PR: the PR's version, in the worktree)
}

export type Target =
  | { kind: "uncommitted" }
  | { kind: "branch" }
  | { kind: "pr"; pr_number: number }
  | { kind: "file"; file: string }
  | { kind: "project" };

export interface PrepareResult {
  review_id: string;
  mode: string;
  files: { file: string; kind: "diff" | "file"; changed_lines: number[] }[];
  tasks: number;
  dollars: number;
  why: string;
  has_context: boolean;
}

export type Status = "prepared" | "running" | "waiting" | "done" | "cancelled" | "failed";

export interface ReviewStatus {
  status: Status;
  done_tasks: number;
  total_tasks: number;
  error: string | null;
  findings?: Finding[];    // only when waiting or done
  errors?: string[];
}

export interface PullRequest {
  number: number;
  title: string;
  branch: string;
}

export interface SubmitResult {
  summary: string;
  bugs_file: string;
}
