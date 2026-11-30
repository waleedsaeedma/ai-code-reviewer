// First-run setup on a user's computer: find Python 3.10+, create a PRIVATE environment in the
// extension's storage folder, and install the reviewer's libraries there. Done once; a marker file
// remembers it, and an extension update (new version or new requirements) installs again.
// No "vscode" import: progress goes through a callback, so tests run this in plain Node.

import { spawn } from "node:child_process";
import { createHash } from "node:crypto";
import * as fs from "node:fs";
import * as path from "node:path";

export interface PythonCommand {
  command: string;          // "py", "python", "python3" or a full path
  args: string[];           // e.g. ["-3"] for the Windows "py" launcher
}

export interface RunResult {
  code: number | null;
  stdout: string;
  stderr: string;
}

export type Runner = (command: string, args: string[], onLine?: (line: string) => void) => Promise<RunResult>;

export const PYTHON_DOWNLOAD = "https://www.python.org/downloads/";
export const MIN_PYTHON: [number, number] = [3, 10];

/** Run a program and collect its output. A missing program rejects (spawn error). */
export const run: Runner = (command, args, onLine) =>
  new Promise((resolve, reject) => {
    const child = spawn(command, args, { windowsHide: true });
    let stdout = "";
    let stderr = "";
    const lines = (chunk: Buffer, add: (s: string) => void) => {
      const text = chunk.toString();
      add(text);
      text.split(/\r?\n/).filter(Boolean).forEach((line) => onLine?.(line));
    };
    child.stdout.on("data", (c: Buffer) => lines(c, (s) => (stdout += s)));
    child.stderr.on("data", (c: Buffer) => lines(c, (s) => (stderr += s)));
    child.on("error", reject);
    child.on("close", (code) => resolve({ code, stdout, stderr }));
  });

/** "3.14" → [3, 14]. Anything else → undefined. */
export function parseVersion(text: string): [number, number] | undefined {
  const match = text.trim().match(/^(\d+)\.(\d+)$/);
  return match ? [Number(match[1]), Number(match[2])] : undefined;
}

export function isNewEnough([major, minor]: [number, number]): boolean {
  return major > MIN_PYTHON[0] || (major === MIN_PYTHON[0] && minor >= MIN_PYTHON[1]);
}

/** Try the usual Python commands; return the first one that is 3.10 or newer. */
export async function findPython(preferred?: string, runner: Runner = run): Promise<PythonCommand> {
  const candidates: PythonCommand[] = [];
  if (preferred) candidates.push({ command: preferred, args: [] });
  if (process.platform === "win32") candidates.push({ command: "py", args: ["-3"] });
  candidates.push({ command: "python3", args: [] }, { command: "python", args: [] });

  for (const candidate of candidates) {
    try {
      const result = await runner(candidate.command,
        [...candidate.args, "-c", "import sys; print('%d.%d' % sys.version_info[:2])"]);
      const version = parseVersion(result.stdout);
      if (result.code === 0 && version && isNewEnough(version)) {
        return candidate;
      }
    } catch {
      // not installed → try the next one
    }
  }
  throw new Error(`Python ${MIN_PYTHON.join(".")} or newer was not found. ` +
                  `Install it from ${PYTHON_DOWNLOAD} (tick "Add python.exe to PATH"), then try again.`);
}

export function venvPython(venvDir: string): string {
  return process.platform === "win32"
    ? path.join(venvDir, "Scripts", "python.exe")
    : path.join(venvDir, "bin", "python");
}

function hashFile(file: string): string {
  return createHash("sha256").update(fs.readFileSync(file)).digest("hex").slice(0, 16);
}

export interface EnvOptions {
  storageDir: string;        // the extension's private folder (context.globalStorageUri)
  requirements: string;      // requirements-server.txt
  version: string;           // the extension's version
  preferredPython?: string;  // the aiReview.pythonPath setting
  onProgress: (message: string) => void;
}

/** Is the environment installed for THIS version and THIS requirements file? (no installing) */
export function envReady(options: Pick<EnvOptions, "storageDir" | "requirements" | "version">): boolean {
  const venvDir = path.join(options.storageDir, "venv");
  const marker = path.join(venvDir, "installed.json");
  if (!fs.existsSync(venvPython(venvDir)) || !fs.existsSync(marker)) return false;
  const saved = JSON.parse(fs.readFileSync(marker, "utf8"));
  return saved.version === options.version && saved.requirements === hashFile(options.requirements);
}

/** Make sure the private environment exists and is up to date. Returns its python. */
export async function ensureEnv(options: EnvOptions, runner: Runner = run): Promise<string> {
  const venvDir = path.join(options.storageDir, "venv");
  const python = venvPython(venvDir);
  if (envReady(options)) {
    return python;                                           // the usual case: nothing to do
  }

  if (!fs.existsSync(python)) {
    const base = await findPython(options.preferredPython, runner);
    options.onProgress("Creating a private Python environment…");
    fs.mkdirSync(options.storageDir, { recursive: true });
    const created = await runner(base.command, [...base.args, "-m", "venv", venvDir]);
    if (created.code !== 0) {
      throw new Error(`Could not create the Python environment:\n${created.stderr.slice(-500)}`);
    }
  }

  // measured on a slow connection: 110 packages, ~18 minutes (fast internet: a few minutes)
  options.onProgress("Installing the reviewer — first time only, can take 5–20 minutes…");
  const installed = await runner(python,
    ["-m", "pip", "install", "--disable-pip-version-check", "--no-input", "-r", options.requirements],
    (line) => {
      const name = line.match(/^Collecting (\S+)/)?.[1];
      if (name) options.onProgress(`Installing ${name}…`);
    });
  if (installed.code !== 0) {
    throw new Error(`Installing the reviewer failed:\n${installed.stderr.slice(-800)}`);
  }

  fs.writeFileSync(path.join(venvDir, "installed.json"),
    JSON.stringify({ version: options.version, requirements: hashFile(options.requirements) }));
  return python;
}
