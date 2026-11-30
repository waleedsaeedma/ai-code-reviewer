// Starts a REAL VS Code with the extension and runs test/integration/index.ts inside it.
//   node scripts/integration.mjs
// Uses a temporary profile (your normal VS Code settings and extensions are not touched)
// and a small temporary git project with a printed API key as uncommitted work.

import { execFileSync, spawnSync } from "node:child_process";
import * as fs from "node:fs";
import * as os from "node:os";
import * as path from "node:path";
import { fileURLToPath } from "node:url";

const extension = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const temp = fs.mkdtempSync(path.join(os.tmpdir(), "acr-vscode-"));
const project = path.join(temp, "project");
const result = path.join(temp, "result.txt");

// the test project: committed clean, then an UNCOMMITTED change that prints the key
fs.mkdirSync(project);
const git = (...args) => execFileSync("git", args, { cwd: project, stdio: "ignore" });
fs.writeFileSync(path.join(project, "app.py"), "import os\n\n\ndef start():\n    return 1\n");
git("init", "-q", "-b", "main");
git("add", ".");
git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "clean");
fs.writeFileSync(path.join(project, "app.py"),
  'import os\n\n\ndef start():\n    key = os.getenv("OPENAI_API_KEY")\n    print("debug key:", key)\n    return 1\n');

// the VS Code program (next to the "code" command)
const codeCmd = execFileSync(process.platform === "win32" ? "where" : "which", ["code"]).toString().split(/\r?\n/)[0].trim();
const codeExe = process.platform === "win32" ? path.resolve(path.dirname(codeCmd), "..", "Code.exe") : codeCmd;

const run = spawnSync(codeExe, [
  `--extensionDevelopmentPath=${extension}`,
  `--extensionTestsPath=${path.join(extension, "out", "test", "integration", "index.js")}`,
  `--user-data-dir=${path.join(temp, "profile")}`,
  `--extensions-dir=${path.join(temp, "extensions")}`,
  "--disable-workspace-trust",
  "--skip-welcome", "--skip-release-notes",
  project,
], { env: { ...process.env, ACR_RESULT_FILE: result }, timeout: 600_000 });

console.log(fs.existsSync(result) ? fs.readFileSync(result, "utf8") : "(no result file — VS Code did not run the test)");
console.log(`VS Code (${codeExe}) exit code: ${run.status}${run.error ? `, error: ${run.error.message}` : ""}`);
const tail = (buffer) => (buffer ? buffer.toString().split(/\r?\n/).filter(Boolean).slice(-15).join("\n") : "");
if (run.status !== 0) console.log(`--- VS Code output ---\n${tail(run.stdout)}\n${tail(run.stderr)}`);
process.exit(run.status ?? 1);
