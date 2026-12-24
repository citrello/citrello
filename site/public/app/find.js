// "Find another reference", the same in the web app and in Citrello for Word: the person's library first; when nothing
// there clearly supports the sentence, open-access papers, read in full (two rounds of searches, up to 12 papers).
// Paid once for all of it: the first papers Claude reads. `memo` remembers a search that was cut short, so trying
// again carries on without paying again.
//   o: { claim, exclude: [library keys or DOIs cited], memo: {}, post(path, body), postPdf(path, bytes, headers),
//        ai(path, body), bridge, step(text) }
//   -> { papers: [{ key | doi, open, label, title, verdict, quote, reason, full_text }], library, open, note }
window.citrelloFind = async function (o) {
  const memo = o.memo = o.memo || {};
  if (memo.none && Date.now() - memo.none.at < 30 * 60e3) return memo.none;  // searched just now: don't pay for the same answer
  if (memo.none) Object.keys(memo).forEach((k) => delete memo[k]);
  try {
    const r = await citrelloFindSteps(o);
    if (!r.note) Object.keys(memo).forEach((k) => delete memo[k]);          // finished: asking again is a new search
    if (!r.papers.length && r.library + r.open) memo.none = { ...r, at: Date.now() };
    return r;
  } catch (e) {
    if (e.code === "find_over") Object.keys(memo).forEach((k) => delete memo[k]);
    throw e;
  }
};
async function citrelloFindSteps(o) {
  const memo = o.memo, some = (n) => `${n} paper${n === 1 ? "" : "s"}`;
  memo.good = memo.good || []; memo.seen = memo.seen || []; memo.library = memo.library || 0; memo.open = memo.open || 0;
  const clear = () => memo.good.some((r) => r.verdict === "supports");
  async function judge(papers) {
    const r = await o.ai("/api/ai/judge", { kind: "library", ...(memo.find ? { find: memo.find } : {}),
      items: [{ id: "find", claim: o.claim, papers: papers.map(({ ref, title, passages }) => ({ ref, title, passages })) }] });
    if (r.find) memo.find = r.find;
    for (const x of r.results) {
      const p = papers.find((c) => c.ref === x.paper);
      if (p && (x.verdict === "supports" || x.verdict === "partly")) {
        memo.good.push({ key: p.key, doi: p.doi, open: !!p.open, label: p.label, title: p.title, full_text: p.full_text,
                         verdict: x.verdict, quote: x.quote, reason: x.reason });
      }
    }
  }
  const done = (note) => ({ library: memo.library, open: memo.open, note: note || "",
    papers: [...memo.good].sort((a, b) => (a.verdict === "supports" ? 0 : 1) - (b.verdict === "supports" ? 0 : 1)
      || (b.full_text ? 1 : 0) - (a.full_text ? 1 : 0)).slice(0, 4) });

  if (!memo.libraryDone) {
    o.step("Looking through your library…");
    const { papers } = await o.post("/api/sources/library-candidates", { claim: o.claim, exclude: o.exclude });
    if (papers.length) {
      o.step(`Claude is reading ${some(papers.length)} from your library…`);
      await judge(papers);
      memo.library = papers.length;
    }
    memo.libraryDone = true;
  }
  if (clear()) return done();

  try {
    o.step(memo.library ? "Nothing in your library clearly says this. Searching open-access papers…" : "Searching open-access papers…");
    if (!memo.queries) {
      try { memo.queries = (await o.ai("/api/ai/find-words", { claim: o.claim, find: memo.find })).queries; }
      catch (e) { if (e.code === "no_credits") throw e; memo.queries = []; }  // the sentence's own words will do
    }
    memo.round = memo.round || 0;
    for (; memo.round < 2 && !clear(); memo.round++) {
      if (memo.round) o.step("Not found yet. Searching with other words…");
      const queries = memo.round ? memo.queries.slice(2) : memo.queries.slice(0, 2);
      const { papers } = await o.post("/api/sources/open-candidates", { claim: o.claim, queries, exclude: o.exclude, seen: memo.seen });
      if (!papers.length) continue;
      const ready = await read(papers);
      memo.seen.push(...papers.map((p) => p.doi));
      if (!ready.length) continue;
      o.step(`Claude is reading ${some(ready.length)}…`);
      await judge(ready);
      memo.open += ready.length;
    }
  } catch (e) {
    if (!memo.good.length || e.code === "no_credits") throw e;
    return done(e.message);  // what the library gave is still worth showing
  }
  return done();

  // The papers' free copies, fetched side by side (most repositories only answer Citrello's server), then read one by
  // one: up to 6, those with their full text first. A site that is slow to answer isn't waited for.
  async function read(papers) {
    o.step(`Getting ${some(papers.length)}…`);
    const stop = new AbortController(), files = new Map();
    const all = Promise.all(papers.map(async (p) => {
      try {
        const r = await fetch(`${o.bridge}/api/oa-pdf?doi=${encodeURIComponent(p.doi)}`, { signal: stop.signal });
        if (r.ok) files.set(p.doi, await r.arrayBuffer());
      } catch {}
    }));
    const until = Date.now() + 25000;
    let over = false;
    all.then(() => { over = true; });
    while (!over && Date.now() < until && files.size < 6) await new Promise((f) => setTimeout(f, 150));
    stop.abort();
    const got = [], enough = Date.now() + 40000;  // someone is waiting: three papers in full are enough by then
    const order = [...papers.filter((p) => files.has(p.doi)), ...papers.filter((p) => !files.has(p.doi))];
    for (const [i, p] of order.entries()) {
      if (got.length >= 6 || (got.length >= 3 && Date.now() > enough)) break;
      o.step(`Reading ${i + 1} of ${some(order.length)}…`);
      const t = await o.postPdf("/api/sources/open-read", files.get(p.doi) || new ArrayBuffer(0),
        { "X-Doi": encodeURIComponent(p.doi), "X-Claim": encodeURIComponent(o.claim) }).catch(() => ({ passages: [] }));
      if (t.passages.length) got.push({ ...p, ref: p.doi, open: true, passages: t.passages, full_text: t.full_text });
    }
    return got;
  }
}
// What to say when no paper was found
window.citrelloFindNone = (r) => {
  const n = r.library + r.open;
  if (!n) return "No paper about this could be read, in your library or among open-access papers. No credits were used.";
  return `None of the ${n} papers Claude read clearly says this${r.library && r.open ? ` (${r.library} in your library, ${r.open} open access)` : r.open ? " (all open access)" : ""}. ` +
    "The sentence may need softer wording.";
};
