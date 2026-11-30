// Your marks → exactly the JSON the server's /submit expects.
import { strict as assert } from "node:assert";
import { test } from "node:test";
import { markPrefix, Verdicts } from "../src/verdicts";

test("marks become the /submit JSON (keys as text, reasons only for not-a-bug)", () => {
  const v = new Verdicts();
  v.set(1, "genuine", "ignored for genuine");
  v.set(3, "not_bug", "  on purpose: API limit  ");
  v.set(4, "not_bug", "   ");                                    // empty reason = no reason
  assert.deepEqual(v.payload(), {
    verdicts: { "1": "genuine", "3": "not_bug", "4": "not_bug" },
    reasons: { "3": "on purpose: API limit" },
  });
});

test("changing your mind replaces or removes a mark", () => {
  const v = new Verdicts();
  v.set(2, "genuine");
  v.set(2, "not_bug", "fine");
  assert.equal(v.get(2)?.verdict, "not_bug");
  v.unset(2);
  assert.deepEqual(v.payload(), { verdicts: {}, reasons: {} });
});

test("the tally counts open findings too", () => {
  const v = new Verdicts();
  v.set(1, "genuine");
  v.set(2, "not_bug");
  v.set(99, "genuine");                                          // not in this review → not counted
  assert.deepEqual(v.tally([1, 2, 3, 4]), { genuine: 1, notBug: 1, open: 2 });
});

test("the sign in front of a finding", () => {
  assert.equal(markPrefix(undefined), "");
  assert.equal(markPrefix({ verdict: "genuine" }), "✅ ");
  assert.equal(markPrefix({ verdict: "not_bug" }), "❌ ");
});
