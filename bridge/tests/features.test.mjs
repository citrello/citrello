import { test } from "node:test";
import assert from "node:assert/strict";
import { noteFeatures, FEATURES } from "../src/features.js";

function fakeDb() {
  const rows = [];
  return { rows, DB: {
    prepare: () => ({ bind: (...a) => ({ a }) }),
    batch: async (stmts) => { rows.push(...stmts.map((s) => s.a)); },
  } };
}

test("only known features are counted, capped, with the place", async () => {
  const env = fakeDb();
  const n = await noteFeatures(env, { where: "word", install_id: "x".repeat(32),
    features: { word_cite: 3, claim_check: 5000, nonsense: 2, doc_check: -4, app_open: "2" } });
  assert.equal(n, 3);
  const got = Object.fromEntries(env.rows.map(([, f, place, v]) => [f, [place, v]]));
  assert.deepEqual(got, { word_cite: ["word", 3], claim_check: ["word", 1000], app_open: ["word", 2] });
  assert.ok(!JSON.stringify(env.rows).includes("xxxx"));  // the install ID is never stored
});

test("an unknown place counts as desktop, and an empty request writes nothing", async () => {
  const env = fakeDb();
  await noteFeatures(env, { where: "mars", features: { doc_check: 1 } });
  assert.equal(env.rows[0][2], "desktop");
  assert.equal(await noteFeatures(env, {}), 0);
  assert.ok(FEATURES.has("app_open") && FEATURES.size > 30);
});
