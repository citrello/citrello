// A cloud copy too big to hold in memory (hundreds of papers' full texts): read as it streams. The file is
// {"citrello_cloud": 1, "library": {...}, "fulltext": {"<id>.txt": "...", ...}} (webapp.cloud_bundle), so the
// references come first and the texts after them, one at a time.
const LIBRARY_MAX = 40 * 1024 * 1024;
const QUOTE = 34, BACKSLASH = 92, OPEN = 123, CLOSE = 125;

// `stream`: the gzip file. -> { library, texts(want, fn), close() }; texts() calls fn(name, text) for each text in the
// Set `want`, once. Throws when the file isn't laid out like that or its reference list alone is too big.
export async function readBig(stream, libraryMax = LIBRARY_MAX) {
  const reader = stream.pipeThrough(new DecompressionStream("gzip")).getReader();
  let chunk = new Uint8Array(0), at = 0;
  const close = () => reader.cancel().catch(() => {});
  // the bytes up to and including the one for which done(byte) is true (null: the file ended first)
  async function upTo(done, keep, max = Infinity) {
    const parts = []; let size = 0;
    for (;;) {
      let i = at, end = false;
      while (i < chunk.length && !(end = done(chunk[i]))) i++;
      if (end) i++;
      if (keep && i > at) { parts.push(chunk.slice(at, i)); size += i - at; }
      at = i;
      if (size > max) throw new Error("too big");
      if (end) return keep ? new TextDecoder().decode(await new Blob(parts).arrayBuffer()) : "";
      const next = await reader.read();
      if (next.done) return null;
      chunk = next.value; at = 0;
    }
  }
  const inString = () => { let open = false, esc = false; return (b) => {  // done at the closing quote
    if (!open) { open = b === QUOTE; return false; }
    if (esc) { esc = false; return false; }
    if (b === BACKSLASH) { esc = true; return false; }
    return b === QUOTE; }; };
  const outside = (fn) => { let open = false, esc = false; return (b) => {  // fn(byte) for the bytes outside strings
    if (open) { if (esc) esc = false; else if (b === BACKSLASH) esc = true; else if (b === QUOTE) open = false; return false; }
    if (b === QUOTE) { open = true; return false; }
    return fn(b); }; };
  try {
    let depth = 0;
    const head = await upTo(outside((b) => {
      if (b === OPEN) depth++;
      return b === CLOSE && --depth === 1; }), true, libraryMax);
    const top = head && JSON.parse(head + "}");
    if (!top || top.citrello_cloud !== 1 || !top.library) throw new Error("not a cloud copy");
    async function texts(want, fn) {
      try {
        let left = want.size, last = 0;
        if (!left || await upTo(outside((b) => (last = b) === OPEN || b === CLOSE), false) === null || last !== OPEN) return;
        while (left) {
          let first = 0;
          if (await upTo((b) => (first = b) === QUOTE || b === CLOSE, false) === null || first !== QUOTE) return;
          at--;  // back on the quote (always in this chunk: it was just read)
          const name = JSON.parse(await upTo(inString(), true)), wanted = want.has(name);
          const text = await upTo(inString(), wanted);
          if (text === null) return;
          if (wanted) { left--; await fn(name, JSON.parse(text.slice(text.indexOf('"')))); }
        }
      } finally { await close(); }
    }
    return { library: top.library, texts, close };
  } catch (e) { await close(); throw e; }
}
