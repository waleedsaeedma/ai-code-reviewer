// Copies the Python brain INTO the extension before packaging, so the .vsix is complete:
//   reviewer/  doors/ (server + git, not the Streamlit page)  templates/  requirements-server.txt
// → extension/python/.   Run by:  npm run package   (then vsce builds the .vsix)

import * as fs from "node:fs";
import * as path from "node:path";
import { fileURLToPath } from "node:url";

const extension = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const repo = path.resolve(extension, "..");
const target = path.join(extension, "python");

const COPY = ["reviewer", "doors", "templates", "requirements-server.txt"];
const SKIP = new Set(["__pycache__", "app.py"]);       // app.py = the Streamlit page (needs Streamlit)

fs.rmSync(target, { recursive: true, force: true });  // start clean: no old files left behind
for (const name of COPY) {
  fs.cpSync(path.join(repo, name), path.join(target, name), {
    recursive: true,
    filter: (source) => !SKIP.has(path.basename(source)) && !source.endsWith(".pyc"),
  });
}
fs.copyFileSync(path.join(repo, "LICENSE"), path.join(extension, "LICENSE"));   // the store wants it here too

const count = (dir) => fs.readdirSync(dir, { recursive: true }).filter((f) => String(f).endsWith(".py")).length;
console.log(`copied the brain → extension/python (${count(target)} Python files) + LICENSE`);
