// Talking to the Python server over HTTP. No "vscode" import here on purpose:
// this file runs in plain Node too, so the tests can check it with a fake fetch.

import type { Finding, PrepareResult, PullRequest, ReviewStatus, SubmitResult, Target } from "./types";

/** A server answer that is not OK, turned into a sentence a person understands. */
export class ApiError extends Error {
  constructor(public readonly status: number, message: string) {
    super(message);
  }
}

type FetchFn = typeof fetch;

export class ApiClient {
  constructor(
    private readonly baseUrl: string,                 // e.g. http://127.0.0.1:8765
    private readonly token: string,
    private readonly fetchFn: FetchFn = fetch,        // tests pass a fake one
  ) {}

  health() { return this.request<{ ok: boolean; version: string }>("GET", "/health"); }
  pullRequests(projectDir: string) {
    return this.request<PullRequest[]>("GET", `/prs?project_dir=${encodeURIComponent(projectDir)}`);
  }
  prepare(projectDir: string, target: Target) {
    return this.request<PrepareResult>("POST", "/prepare", { project_dir: projectDir, target });
  }
  start(id: string) { return this.request<{ status: string }>("POST", `/reviews/${id}/start`); }
  status(id: string) { return this.request<ReviewStatus>("GET", `/reviews/${id}`); }
  cancel(id: string) { return this.request<{ status: string }>("POST", `/reviews/${id}/cancel`); }
  ask(id: string, text: string) { return this.request<{ answer: string }>("POST", `/reviews/${id}/ask`, { text }); }
  submit(id: string, verdicts: Record<string, string>, reasons: Record<string, string>) {
    return this.request<SubmitResult>("POST", `/reviews/${id}/submit`, { verdicts, reasons });
  }
  createContext(projectDir: string) {
    return this.request<{ path: string }>("POST", "/context/create", { project_dir: projectDir });
  }

  /** One HTTP call: token in the header, JSON in and out, clear errors. */
  private async request<T>(method: string, path: string, body?: unknown): Promise<T> {
    let response: Response;
    try {
      response = await this.fetchFn(this.baseUrl + path, {
        method,
        headers: { "Content-Type": "application/json", "X-Review-Token": this.token },
        body: body === undefined ? undefined : JSON.stringify(body),
      });
    } catch {
      throw new ApiError(0, "The reviewer's local server is not answering. Try again — it restarts by itself.");
    }
    const data: unknown = await response.json().catch(() => ({}));   // a broken answer → {}
    if (!response.ok) {
      const detail = (data as { detail?: string }).detail;             // errors MAY carry a "detail"
      throw new ApiError(response.status, friendly(response.status, detail));
    }
    return data as T;
  }
}

/** Server status codes → sentences. 400/409 already carry a readable detail from the server. */
export function friendly(status: number, detail?: string): string {
  if (status === 401) return "The extension could not log in to its own server (wrong token). Reload the window.";
  if (status === 404) return detail || "That review no longer exists. Start a new one.";
  if (detail) return detail;
  return `The reviewer's server answered with error ${status}.`;
}

export type { Finding };
