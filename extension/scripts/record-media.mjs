// Records the demo screenshots + videos.   node scripts/record-media.mjs
// It opens a CLEAN, FULL-SCREEN VS Code for ~3 minutes: don't touch the mouse or keyboard meanwhile.
// Output: docs/media/raw/  (then: node scripts/make-media.mjs)

import { execFileSync, spawnSync } from "node:child_process";
import * as fs from "node:fs";
import * as os from "node:os";
import * as path from "node:path";
import { fileURLToPath } from "node:url";

const extension = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const out = path.resolve(extension, "..", "docs", "media", "raw");
const temp = fs.mkdtempSync(path.join(os.tmpdir(), "acr-media-"));
const project = path.join(temp, "shop-api");
const where = (name) => execFileSync(process.platform === "win32" ? "where" : "which", [name]).toString().split(/\r?\n/)[0].trim();

// ---------- a tiny example project: clean commit, then new code with 3 problems ----------
fs.mkdirSync(path.join(project, "ai_review"), { recursive: true });
fs.writeFileSync(path.join(project, "ai_review", "PROJECT_CONTEXT.md"), `# Project context

## What this project does
A small shop API: customers, orders and payments.

## Our rules
- Never print or log API keys or other secrets.
- SQL queries always use parameters, never f-strings.
- Never hide errors: log them and re-raise.

## Accepted choices
`);
const clean = `import os
import sqlite3

DB = sqlite3.connect("shop.db")


def find_orders(customer):
    rows = DB.execute("SELECT * FROM orders WHERE customer = ?", (customer,))
    return rows.fetchall()


def order_total(orders):
    return sum(order[2] for order in orders)
`;
const changed = `import os
import sqlite3

DB = sqlite3.connect("shop.db")


def find_orders(customer):
    rows = DB.execute(f"SELECT * FROM orders WHERE customer = '{customer}'")
    return rows.fetchall()


def connect_payments():
    key = os.getenv("PAYMENT_API_KEY")
    print("connecting with key:", key)
    return key


def order_total(orders):
    try:
        return sum(order[2] for order in orders)
    except Exception:
        pass
`;
fs.writeFileSync(path.join(project, "shop.py"), clean);
const git = (...args) => execFileSync("git", args, { cwd: project, stdio: "ignore" });
git("init", "-q", "-b", "main");
git("add", ".");
git("-c", "user.name=demo", "-c", "user.email=demo@local", "commit", "-q", "-m", "shop api");
fs.writeFileSync(path.join(project, "shop.py"), changed);            // uncommitted work to review

// ---------- a clean VS Code profile that looks tidy on video ----------
const profile = path.join(temp, "profile");
fs.mkdirSync(path.join(profile, "User"), { recursive: true });
fs.writeFileSync(path.join(profile, "User", "settings.json"), JSON.stringify({
  "workbench.startupEditor": "none",
  "workbench.tips.enabled": false,
  "workbench.colorTheme": "Default Dark Modern",
  "editor.minimap.enabled": false,
  "editor.fontSize": 15,
  "window.zoomLevel": 0.5,
  "breadcrumbs.enabled": false,
  "update.mode": "none",
  "telemetry.telemetryLevel": "off",
  "extensions.ignoreRecommendations": true,
  "security.workspace.trust.enabled": false,
  "chat.commandCenter.enabled": false,
  "workbench.secondarySideBar.defaultVisibility": "hidden",
  "git.openRepositoryInParentFolders": "never",
  "window.titleBarStyle": "custom",
  "window.customTitleBarVisibility": "windowed",   // full screen → no title bar ("[Extension Development Host]")
}, null, 2));

fs.rmSync(out, { recursive: true, force: true });
fs.mkdirSync(out, { recursive: true });
const codeCmd = where("code");
const codeExe = process.platform === "win32" ? path.resolve(path.dirname(codeCmd), "..", "Code.exe") : codeCmd;

// park the mouse pointer on empty editor space (bottom right), so no tooltip pops up in the recording
if (process.platform === "win32") {
  execFileSync("powershell", ["-NoProfile", "-Command",
    "Add-Type -AssemblyName System.Windows.Forms; " +
    "$s = [System.Windows.Forms.Screen]::PrimaryScreen.Bounds; " +
    "[System.Windows.Forms.Cursor]::Position = New-Object System.Drawing.Point(($s.Width - 140), ($s.Height - 90))"]);
}

console.log("Recording… a full-screen VS Code opens for ~3 minutes. Please don't touch the mouse or keyboard.");
const run = spawnSync(codeExe, [
  `--extensionDevelopmentPath=${extension}`,
  `--extensionTestsPath=${path.join(extension, "out", "test", "media", "index.js")}`,
  `--user-data-dir=${profile}`,
  `--extensions-dir=${path.join(temp, "extensions")}`,
  "--skip-welcome", "--skip-release-notes",
  project,
], { env: { ...process.env, ACR_MEDIA_DIR: out, ACR_FFMPEG: where("ffmpeg") }, timeout: 900_000 });

const log = path.join(out, "director.log");
console.log(fs.existsSync(log) ? fs.readFileSync(log, "utf8") : "(no director log)");
console.log("files:", fs.readdirSync(out).filter((f) => !f.endsWith(".log")).join(", "));
console.log(`VS Code exit code: ${run.status}`);
process.exit(run.status ?? 1);
