// First-run setup. Most tests use a FAKE runner (no real installs → fast); one makes a real venv.
import { strict as assert } from "node:assert";
import * as fs from "node:fs";
import * as os from "node:os";
import * as path from "node:path";
import { test } from "node:test";
import { ensureEnv, envReady, findPython, isNewEnough, parseVersion, run, Runner, venvPython } from "../src/pythonEnv";

test("versions are read and compared", () => {
  assert.deepEqual(parseVersion("3.14\n"), [3, 14]);
  assert.equal(parseVersion("Python 3.14"), undefined);
  assert.equal(isNewEnough([3, 10]), true);
  assert.equal(isNewEnough([3, 9]), false);
  assert.equal(isNewEnough([4, 0]), true);
});

test("findPython skips missing and too-old Pythons", async () => {
  const tried: string[] = [];
  const runner: Runner = async (command) => {
    tried.push(command);
    if (command === "py") throw new Error("ENOENT");                    // not installed
    if (command === "python3") return { code: 0, stdout: "3.8\n", stderr: "" };   // too old
    return { code: 0, stdout: "3.12\n", stderr: "" };
  };
  const found = await findPython(undefined, runner);
  assert.equal(found.command, "python");
  assert.ok(tried.includes("python3"));
});

test("no Python at all → a message with the download link", async () => {
  const runner: Runner = async () => { throw new Error("ENOENT"); };
  await assert.rejects(findPython(undefined, runner), /python\.org\/downloads/);
});

function tempSetup() {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "acr-env-"));
  const requirements = path.join(dir, "requirements-server.txt");
  fs.writeFileSync(requirements, "fastapi==0.142.2\n");
  return { storageDir: path.join(dir, "storage"), requirements };
}

/** A fake runner that "creates" the venv's python file and remembers every call. */
function fakeInstaller(calls: string[][], pipCode = 0): Runner {
  return async (command, args, onLine) => {
    calls.push([command, ...args]);
    if (args.includes("venv")) {
      const python = venvPython(args[args.length - 1]);
      fs.mkdirSync(path.dirname(python), { recursive: true });
      fs.writeFileSync(python, "");
      return { code: 0, stdout: "", stderr: "" };
    }
    if (args.includes("pip")) {
      onLine?.("Collecting fastapi==0.142.2");
      return { code: pipCode, stdout: "", stderr: pipCode ? "ERROR: no internet" : "" };
    }
    return { code: 0, stdout: "3.12\n", stderr: "" };                     // the version check
  };
}

test("first run creates the venv and installs; the second run does nothing", async () => {
  const setup = tempSetup();
  const calls: string[][] = [];
  const messages: string[] = [];
  const options = { ...setup, version: "2.0.0", onProgress: (m: string) => messages.push(m) };

  const python = await ensureEnv(options, fakeInstaller(calls));
  assert.equal(python, venvPython(path.join(setup.storageDir, "venv")));
  assert.ok(calls.some((c) => c.includes("venv")) && calls.some((c) => c.includes("pip")));
  assert.ok(messages.includes("Installing fastapi==0.142.2…"));
  assert.equal(envReady(options), true);

  const before = calls.length;
  await ensureEnv(options, fakeInstaller(calls));
  assert.equal(calls.length, before);                                    // nothing ran the 2nd time
});

test("an extension update installs again, without a new venv", async () => {
  const setup = tempSetup();
  const calls: string[][] = [];
  await ensureEnv({ ...setup, version: "2.0.0", onProgress: () => {} }, fakeInstaller(calls));
  calls.length = 0;
  await ensureEnv({ ...setup, version: "2.1.0", onProgress: () => {} }, fakeInstaller(calls));
  assert.ok(calls.some((c) => c.includes("pip")));
  assert.ok(!calls.some((c) => c.includes("venv")));
});

test("a failed install says why and is not marked as done", async () => {
  const setup = tempSetup();
  const options = { ...setup, version: "2.0.0", onProgress: () => {} };
  await assert.rejects(ensureEnv(options, fakeInstaller([], 1)), /Installing the reviewer failed:\nERROR: no internet/);
  assert.equal(envReady(options), false);                               // next click tries again
});

test("the real runner reports a missing program as an error", async () => {
  await assert.rejects(run("no-such-program-xyz", []));
});
