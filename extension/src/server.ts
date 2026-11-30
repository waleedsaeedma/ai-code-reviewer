// Starting and stopping the Python server (doors/server.py) as a child process.
// No "vscode" import: logging goes through a function we are given, so tests can run it in Node.

import { ChildProcess, spawn } from "node:child_process";
import { randomBytes } from "node:crypto";
import { createServer } from "node:net";
import { ApiClient } from "./api";

export interface ServerOptions {
  python: string;        // the python.exe to use
  cwd: string;           // the folder that contains reviewer/ and doors/
  apiKey: string;        // the user's OpenAI key (from VS Code's secret storage)
  model: string;         // the aiReview.model setting
  dataDir: string;       // where the code index + PR worktrees live
  log: (line: string) => void;
}

/** Ask the operating system for a free port: listen on port 0, read the port it chose, close. */
export function freePort(): Promise<number> {
  return new Promise((resolve, reject) => {
    const probe = createServer();
    probe.unref();
    probe.on("error", reject);
    probe.listen(0, "127.0.0.1", () => {
      const address = probe.address();
      const port = typeof address === "object" && address ? address.port : 0;
      probe.close(() => resolve(port));
    });
  });
}

const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

export class ReviewServer {
  private process?: ChildProcess;
  private lastErrorLines: string[] = [];
  private spawnError?: Error;                   // e.g. python.exe not found
  private starting?: Promise<ApiClient>;        // two clicks at once → ONE start
  client?: ApiClient;

  get running(): boolean {
    return this.process !== undefined && this.process.exitCode === null && !this.spawnError;
  }

  /** Start the server and wait until /health answers. Reuses it when it runs or is starting. */
  start(options: ServerOptions, timeoutMs = 90_000): Promise<ApiClient> {
    if (this.running && this.client) {
      return Promise.resolve(this.client);
    }
    if (!this.starting) {
      this.starting = this.startNow(options, timeoutMs).finally(() => { this.starting = undefined; });
    }
    return this.starting;
  }

  private async startNow(options: ServerOptions, timeoutMs: number): Promise<ApiClient> {
    const port = await freePort();
    const token = randomBytes(24).toString("base64url");     // a new secret for every start
    this.lastErrorLines = [];
    this.spawnError = undefined;

    this.process = spawn(options.python, ["-m", "doors.server", "--port", String(port)], {
      cwd: options.cwd,
      env: {
        ...process.env,                                     // keep PATH (git, gh) etc.
        ...(options.apiKey ? { OPENAI_API_KEY: options.apiKey } : {}),   // empty → the server's .env (development)
        AI_REVIEW_MODEL: options.model,
        AI_REVIEW_DATA_DIR: options.dataDir,
        AI_REVIEW_TOKEN: token,
        PYTHONUNBUFFERED: "1",                              // logs arrive right away
        PYTHONUTF8: "1",
      },
      windowsHide: true,                                    // no black console window
    });
    this.process.stderr?.on("data", (chunk: Buffer) => {
      for (const line of chunk.toString().split(/\r?\n/).filter(Boolean)) {
        options.log(line);
        this.lastErrorLines = [...this.lastErrorLines, line].slice(-5);
      }
    });
    this.process.on("exit", (code) => options.log(`server stopped (exit code ${code})`));
    this.process.on("error", (error) => {          // without this listener, a missing python CRASHES us
      this.spawnError = error;
      options.log(`could not run ${options.python}: ${error.message}`);
    });

    const client = new ApiClient(`http://127.0.0.1:${port}`, token);
    const deadline = Date.now() + timeoutMs;
    while (Date.now() < deadline) {
      const spawnError = this.spawnError as Error | undefined;   // set later by the "error" callback
      if (spawnError) {
        throw new Error(`Could not run Python (${options.python}): ${spawnError.message}`);
      }
      if (!this.running) {
        throw new Error(`The reviewer's Python server could not start:\n${this.lastErrorLines.join("\n")}`);
      }
      try {
        await client.health();
        options.log(`server ready on port ${port}`);
        this.client = client;
        return client;
      } catch {
        await sleep(500);                                   // not ready yet, ask again
      }
    }
    this.stop();
    throw new Error(`The reviewer's Python server did not start within ${timeoutMs / 1000} seconds.`);
  }

  stop(): void {
    this.process?.kill();
    this.process = undefined;
    this.client = undefined;
  }
}
