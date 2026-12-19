// citrello.app's citation generators: a DOI or a title in, a formatted reference out, in the browser.
// Titles are found on Crossref; references are formatted by the DOI system's citation service (CSL styles),
// through doi.org content negotiation, or citation.doi.org when that fails.
(function () {
  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
  const findDoi = (s) => { const m = s.match(/10\.\d{4,9}\/[^\s"<>]+/i); return m ? m[0].replace(/[.,;:)\]}>]+$/, "") : ""; };
  const good = (t) => t && !/^\s*(unknown style|doi not found|<)/i.test(t);
  const wait = (ms) => new Promise((r) => setTimeout(r, ms));

  async function format(doi, style, lang) {
    try {
      const r = await fetch("https://doi.org/" + doi, {headers: {Accept: `text/x-bibliography; style=${style}; locale=${lang}`}});
      const t = r.ok ? (await r.text()).trim() : "";
      if (good(t)) return t;
      if (r.status === 404) throw new Error("notfound");
    } catch (e) { if (e.message === "notfound") throw e; }
    for (let i = 0; i < 3; i++) {  // the second service sometimes needs a moment to load a style
      const r = await fetch(`https://citation.doi.org/format?doi=${encodeURIComponent(doi)}&style=${style}&lang=${lang}`);
      if (r.status === 404) throw new Error("notfound");
      const t = r.ok ? (await r.text()).trim() : "";
      if (good(t)) return t;
      await wait(800 * (i + 1));
    }
    throw new Error("failed");
  }
  async function search(q) {
    const r = await fetch("https://api.crossref.org/works?rows=5&select=DOI,title,author,issued,container-title&query.bibliographic="
      + encodeURIComponent(q));
    if (!r.ok) throw new Error("search");
    return (await r.json()).message.items || [];
  }
  function show(html) { $("citeOut").innerHTML = html; }
  async function make(doi) {
    const opt = $("citeStyle").selectedOptions[0];
    show(`<p class="muted">Formatting in ${esc(opt.textContent)}…</p>`);
    try {
      let text = await format(doi, opt.value, opt.dataset.lang || "en-US");
      text = text.replace(/^(\[1\]|1\.)\s+/, "");  // one reference: no list number
      if (opt.value === "modern-language-association") text = text.replace(/\s*Crossref,(?= https?:)/, "");  // not a database the reader used
      show(`<div class="ref" id="citeRef">${esc(text)}</div>
        <div class="row"><button class="btn" id="citeCopy" type="button">Copy</button>
        <a class="btn ghost" href="/app/">Keep it in your free Citrello library</a></div>
        <p class="muted small">Before you paste it in: put the journal name (and in APA the volume) in italics, and check capital letters, which come from the publisher&#39;s record.</p>`);
      $("citeCopy").addEventListener("click", async () => {
        try { await navigator.clipboard.writeText(text); $("citeCopy").textContent = "Copied"; } catch (e) {
          const range = document.createRange(); range.selectNodeContents($("citeRef"));
          getSelection().removeAllRanges(); getSelection().addRange(range); }
      });
    } catch (e) {
      show(e.message === "notfound"
        ? `<div class="notice err">That DOI wasn't found. Check it for typos, or search by the paper's title instead.</div>`
        : `<div class="notice err">The citation service didn't answer just now. Try again in a minute, or use Citrello, which formats references on your computer.</div>`);
    }
  }
  async function go() {
    const q = $("citeInput").value.trim();
    if (!q) { show(`<div class="notice warn">Paste a DOI, a DOI link or a paper's title.</div>`); return; }
    const doi = findDoi(q);
    if (doi) return make(doi);
    show(`<p class="muted">Searching Crossref…</p>`);
    try {
      const items = (await search(q)).filter((x) => x.title && x.title[0]);
      if (!items.length) { show(`<div class="notice warn">No paper found with that title. Try fewer words, or paste the DOI.</div>`); return; }
      show(`<p><b>Which paper?</b></p><ul class="picks">${items.map((x, i) => {
        const au = (x.author || []).map((a) => a.family || a.name).filter(Boolean);
        const y = ((x.issued || {})["date-parts"] || [[]])[0][0] || "";
        return `<li><button type="button" data-i="${i}">${esc(x.title[0])}</button><span>${esc(au.slice(0, 3).join(", "))}${au.length > 3 ? " et al." : ""}${y ? " (" + y + ")" : ""}${x["container-title"] && x["container-title"][0] ? " · " + esc(x["container-title"][0]) : ""}</span></li>`;
      }).join("")}</ul>`);
      $("citeOut").querySelectorAll(".picks button").forEach((b) => b.addEventListener("click", () => make(items[+b.dataset.i].DOI)));
    } catch (e) {
      show(`<div class="notice err">Crossref didn't answer just now. Try again in a minute, or paste the DOI.</div>`);
    }
  }
  if ($("citeGo")) {
    $("citeGo").addEventListener("click", go);
    $("citeInput").addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); go(); } });
  }
})();
