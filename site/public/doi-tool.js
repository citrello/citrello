// citrello.app/doi-checker and /retraction-checker: look up DOIs on Crossref, in the browser.
// For each line: the paper its DOI opens, whether that paper was retracted or corrected, and (when the line holds the
// whole reference) whether the DOI opens the same paper as the reference. Same rules as citrello_core.py.
(function () {
  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
  const norm = (s) => String(s || "").normalize("NFKD").replace(/[\u0300-\u036f]/g, "").toLowerCase().replace(/<[^>]+>/g, " ")
    .replace(/[^a-z0-9]+/g, " ").trim();
  const words = (s) => new Set(norm(s).split(" ").filter((w) => w.length > 3));
  const MAX = 60;

  function findDoi(line) {
    const m = line.match(/10\.\d{4,9}\/[^\s"<>]+/i);
    return m ? m[0].replace(/[.,;:)\]}>]+$/, "") : "";
  }
  // the DOI's record is clearly another paper: few title words in common and a different first author,
  // or hardly any title words in common at all
  function pointsElsewhere(rec, line) {
    const rest = line.replace(/https?:\/\/(dx\.)?doi\.org\/|doi:\s*/gi, "").replace(findDoi(line), "");
    if (words(rest).size < 3) return null;  // only a DOI: nothing to compare
    const rw = words(rec.title);
    if (!rw.size) return null;
    const lw = words(rest);
    const overlap = [...rw].filter((w) => lw.has(w)).length / rw.size;
    const fam = norm(((rec.author || [])[0] || {}).family || "").split(" ").pop();
    const authorOk = !fam || (" " + norm(rest) + " ").includes(" " + fam + " ");
    return (overlap < 0.5 && !authorOk) || (overlap < 0.25 && rw.size >= 3);
  }
  async function lookup(doi) {
    const r = await fetch("https://api.crossref.org/works/" + encodeURIComponent(doi));
    if (r.status === 404) return null;
    if (!r.ok) throw new Error("Crossref answered " + r.status);
    return (await r.json()).message;
  }
  function describe(m) {
    const first = (v) => (Array.isArray(v) ? v[0] : v) || "";
    const au = (m.author || []).map((a) => a.family || a.name || "").filter(Boolean);
    const year = ((m.issued || {})["date-parts"] || [[]])[0][0] || "";
    const ups = (m["updated-by"] || []).map((u) => (u.type || "").toLowerCase());
    const title = first(m.title).replace(/<[^>]+>/g, "");
    return {
      title, author: m.author || [], year, journal: first(m["container-title"]),
      authors: au.length > 3 ? au.slice(0, 3).join(", ") + " et al." : au.join(", "),
      retracted: ups.some((u) => u.includes("retraction")) || /^\s*retracted\b/i.test(title),
      notice: (m["update-to"] || []).some((u) => (u.type || "").toLowerCase().includes("retraction"))
        || /^\s*(retraction|withdrawal)( notice)?\s*[:\-]/i.test(title),
      corrected: ups.some((u) => ["correction", "erratum", "corrigendum"].includes(u)),
    };
  }
  async function checkLine(line) {
    const doi = findDoi(line);
    if (!doi) return {line, level: "info", text: "No DOI found on this line."};
    let m;
    try { m = await lookup(doi); } catch (e) {
      return {line, doi, level: "check", text: "Couldn't reach Crossref just now. Try again in a minute."};
    }
    if (!m) return {line, doi, level: "check", text: "This DOI isn't on Crossref. It may be registered elsewhere (DataCite lists many datasets and preprints), or it may not exist. Open it to see."};
    const d = describe(m), out = {line, doi, rec: d, flags: []};
    if (d.notice) out.flags.push(["problem", "The DOI opens a retraction notice, not a paper."]);
    if (d.retracted) out.flags.push(["problem", "This paper was retracted."]);
    if (d.corrected) out.flags.push(["check", "This paper has a correction. Check that what you cite still holds."]);
    const away = pointsElsewhere(d, line);
    if (away === true) out.flags.push(["problem", "The DOI opens a different paper from the one in your reference."]);
    if (away === false) out.flags.push(["ok", "The DOI opens the paper in your reference."]);
    if (!out.flags.some((f) => f[0] !== "ok")) out.flags.push(["ok", d.retracted === false ? "No retraction found on Crossref." : ""]);
    out.level = out.flags.some((f) => f[0] === "problem") ? "problem" : out.flags.some((f) => f[0] === "check") ? "check" : "ok";
    return out;
  }
  function render(r) {
    const link = r.doi ? `<a href="https://doi.org/${esc(r.doi)}" target="_blank" rel="noopener">${esc(r.doi)}</a>` : "";
    let h = `<li class="${r.level}"><div class="src">${esc(r.line.length > 160 ? r.line.slice(0, 160) + "…" : r.line)}</div>`;
    if (r.rec) h += `<div class="rec">Opens: <b>${esc(r.rec.title || "(no title)")}</b>${r.rec.authors ? " · " + esc(r.rec.authors) : ""}${r.rec.year ? " (" + esc(r.rec.year) + ")" : ""}${r.rec.journal ? " · <i>" + esc(r.rec.journal) + "</i>" : ""} · ${link}</div>`;
    else if (link) h += `<div class="rec">${link}</div>`;
    const flags = r.flags ? r.flags.filter((f) => f[1]) : [[r.level, r.text]];
    h += flags.map((f) => `<div class="flag ${f[0]}">${esc(f[1])}</div>`).join("");
    return h + "</li>";
  }
  async function run() {
    const lines = $("doiInput").value.split(/\n+/).map((s) => s.trim()).filter(Boolean);
    if (!lines.length) { $("doiStatus").textContent = "Paste at least one DOI or reference."; return; }
    const todo = lines.slice(0, MAX), results = new Array(todo.length);
    $("doiRun").disabled = true; $("doiOut").innerHTML = "";
    let done = 0, next = 0;
    const status = () => { $("doiStatus").textContent = `Checking: ${done} of ${todo.length}`
      + (lines.length > MAX ? ` (the first ${MAX}; check a whole paper at /check)` : ""); };
    status();
    async function lane() {
      while (next < todo.length) {
        const i = next++;
        results[i] = await checkLine(todo[i]);
        done++; status();
        $("doiOut").innerHTML = results.filter(Boolean).map(render).join("");
      }
    }
    await Promise.all([lane(), lane(), lane(), lane()]);
    const bad = results.filter((r) => r.level === "problem").length, look = results.filter((r) => r.level === "check").length;
    $("doiStatus").textContent = `Checked ${todo.length}: ${bad} with problems, ${look} to look at.`;
    $("doiOut").innerHTML = results.map(render).join("");
    $("doiRun").disabled = false;
  }
  if ($("doiRun")) $("doiRun").addEventListener("click", run);
  window.citrelloDoiTool = {findDoi, pointsElsewhere, describe};  // for tests
})();
