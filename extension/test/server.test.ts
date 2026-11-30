// Starts the REAL Python server (from the repo's .venv), checks it answers, stops it. No LLM calls.
import { strict as assert } from "node:assert";
import { existsSync } from "node:fs";
import * as path from "node:path";
import { test } from "node:test";
import { freePort, ReviewServer } from "../src/server";

const repo = path.resolve(__dirname, "..", "..", "..");          // out/test → extension → repo
const python = process.platform === "win32"
  ? path.join(repo, ".venv", "Scripts", "python.exe")
  : path.join(repo, ".venv", "bin", "python");

test("freePort gives a usable port number", async () => {
  const port = await freePort();
  assert.ok(port > 0 && port < 65536);
});

test("the real Python server starts, answers with the token, and stops", { skip: !existsSync(python) }, async () => {
  const server = new ReviewServer();
  const lines: string[] = [];
  const started = Date.now();
  const client = await server.start({ python, cwd: repo, apiKey: "", model: "gpt-6.1-terra",
                                      dataDir: path.join(repo, "data"), log: (l) => lines.push(l) });
  const seconds = (Date.now() - started) / 1000;
  assert.ok(seconds < 20, `health should answer quickly (brain loads later), took ${seconds}s`);
  try {
    assert.equal((await client.health()).ok, true);
    assert.deepEqual(await client.pullRequests(path.join(repo, "..", "Study_Coach")).catch(() => []), []);
    assert.equal(await server.start({ python, cwd: repo, apiKey: "", model: "x", dataDir: "", log: () => {} }),
                 client);                                          // already running → reused
  } finally {
    server.stop();
  }
  assert.equal(server.running, false);
});

test("a broken python gives a clear error", async () => {
  const server = new ReviewServer();
  await assert.rejects(
    server.start({ python: "no-such-python", cwd: repo, apiKey: "", model: "", dataDir: "", log: () => {} }, 5_000),
    /Could not run Python \(no-such-python\)/);                     // a clear message, not a crash
});
