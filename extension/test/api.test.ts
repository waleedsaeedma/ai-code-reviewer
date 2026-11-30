// The API client with a FAKE fetch: no server, no network, free.
import { strict as assert } from "node:assert";
import { test } from "node:test";
import { ApiClient, ApiError, friendly } from "../src/api";

type Call = { url: string; init: RequestInit };

/** A fake fetch that records every call and answers with the given status + body. */
function fakeFetch(status: number, body: unknown, calls: Call[] = []) {
  const fn = async (url: string | URL | Request, init?: RequestInit) => {
    calls.push({ url: String(url), init: init ?? {} });
    return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
  };
  return fn as typeof fetch;
}

test("every call sends the token and JSON", async () => {
  const calls: Call[] = [];
  const client = new ApiClient("http://127.0.0.1:9", "secret", fakeFetch(200, { review_id: "r1" }, calls));
  await client.prepare("C:/proj", { kind: "uncommitted" });
  const headers = calls[0].init.headers as Record<string, string>;
  assert.equal(calls[0].url, "http://127.0.0.1:9/prepare");
  assert.equal(calls[0].init.method, "POST");
  assert.equal(headers["X-Review-Token"], "secret");
  assert.deepEqual(JSON.parse(String(calls[0].init.body)), { project_dir: "C:/proj", target: { kind: "uncommitted" } });
});

test("the project folder is safely encoded in the URL", async () => {
  const calls: Call[] = [];
  const client = new ApiClient("http://x", "t", fakeFetch(200, [], calls));
  await client.pullRequests("C:\\My Projects\\app");
  assert.equal(calls[0].url, "http://x/prs?project_dir=C%3A%5CMy%20Projects%5Capp");
});

test("a server error keeps the server's readable message", async () => {
  const client = new ApiClient("http://x", "t", fakeFetch(400, { detail: "This folder is not a git repository." }));
  await assert.rejects(client.prepare("C:/x", { kind: "project" }),
    (e: ApiError) => e.status === 400 && e.message === "This folder is not a git repository.");
});

test("a wrong token becomes a clear sentence", () => {
  assert.match(friendly(401), /wrong token/);
});

test("no server at all becomes a clear sentence", async () => {
  const broken = (async () => { throw new TypeError("fetch failed"); }) as unknown as typeof fetch;
  const client = new ApiClient("http://x", "t", broken);
  await assert.rejects(client.health(), (e: ApiError) => e.status === 0 && /not answering/.test(e.message));
});
