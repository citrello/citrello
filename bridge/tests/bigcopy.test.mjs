// node --test bridge/tests: a cloud copy too big for memory is read as it streams (src/bigcopy.js)
import test from "node:test";
import assert from "node:assert/strict";
import { gzipSync } from "node:zlib";
import { readBig } from "../src/bigcopy.js";

// small pieces, so that every boundary falls somewhere awkward
const streamOf = (text, size = 7) => { const gz = gzipSync(Buffer.from(text)); let i = 0;
  return new ReadableStream({ pull(c) { if (i >= gz.length) return c.close(); c.enqueue(new Uint8Array(gz.subarray(i, i += size))); } }); };
const LIB = { items: [{ id: "a", key: "Berg2011", csl: { title: "Braces } { and \"quotes\" \\ in a título" }, fulltext: { words: 3 } }, { id: "b", fulltext: { words: 1 } }], projects: ["P"] };
const TEXTS = { "a.txt": "First \"text\"\n\nwith a } brace, a \\ and an é", "x.txt": "not wanted {", "b.txt": "Second" };
const PY = `{"citrello_cloud": 1, "library": ${JSON.stringify(LIB)}, "fulltext": ${JSON.stringify(TEXTS)}}`;  // as Python writes it
const JS = JSON.stringify({ citrello_cloud: 1, library: LIB, fulltext: TEXTS });

test("the references, then only the texts asked for", async () => {
  for (const file of [PY, JS]) {
    const big = await readBig(streamOf(file)), got = {};
    assert.deepEqual(big.library, LIB);
    await big.texts(new Set(["a.txt", "b.txt", "gone.txt"]), (n, t) => { got[n] = t; });
    assert.deepEqual(got, { "a.txt": TEXTS["a.txt"], "b.txt": "Second" });
  }
});

test("no texts, another layout, or a list that is itself too big", async () => {
  const none = await readBig(streamOf(JSON.stringify({ citrello_cloud: 1, library: LIB, fulltext: {} })));
  await none.texts(new Set(["a.txt"]), () => assert.fail("no text"));
  const bare = await readBig(streamOf(JSON.stringify({ citrello_cloud: 1, library: LIB })));
  await bare.texts(new Set(["a.txt"]), () => assert.fail("no text"));
  await assert.rejects(readBig(streamOf('{"something": {"else": 1}}')));
  await assert.rejects(readBig(streamOf(JS), 50));
});

test("a file cut off in the middle doesn't hang", { timeout: 5000 }, async () => {
  await assert.rejects(readBig(streamOf(PY.slice(0, 60))));
});
