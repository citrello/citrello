// Citrello for Word: the add-in's panel (citrello.app/word/taskpane).
// Citrello's own Python runs here (the web app's engine, /app/worker.js?mode=word, with its own storage), so
// formatting citations in any of ~10,900 styles works exactly as in the app. The library comes from the person's
// Citrello cloud copy (signed in); the add-in only reads it.
//
// In the document, each citation is a content control tagged CITRELLO_CITATION_v1_<base64 JSON> holding the papers'
// details (like Mendeley Cite), so the document keeps working on any computer and Citrello's "Check and fix" reads
// it. The reference list is a content control tagged CITRELLO_BIBLIOGRAPHY. The style is a document setting.
(function () {
  "use strict";
  const TAG = "CITRELLO_CITATION_v1_";
  const BIB = "CITRELLO_BIBLIOGRAPHY";
  const params = new URLSearchParams(location.search);
  const LOCAL = ["localhost", "127.0.0.1"].includes(location.hostname);
  const bridgeParam = LOCAL ? params.get("bridge") : null;
  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
  const show = (id, on) => $(id).classList.toggle("hidden", !on);
  let sayTimer = null;
  const say = (text) => {  // a short message at the bottom, gone by itself
    clearTimeout(sayTimer);
    $("status").textContent = text || "";
    if (text) sayTimer = setTimeout(() => { $("status").textContent = ""; }, 4000 + text.length * 50);
  };
  $("status").onclick = () => say("");
  // titles come with CsPbI <sub>3</sub>: shown as such; anything else in them stays text
  const titleHtml = (t) => esc(String(t || "").replace(/<\/?(?:scp|span|inf)[^>]*>/gi, "").replace(/\s+(<su[bp]>)/gi, "$1"))
    .replace(/&lt;(sub|sup|i|b|em|strong)&gt;(.*?)&lt;\/\1&gt;/gi, "<$1>$2</$1>");
  const titleText = (t) => String(t || "").replace(/\s*<(?:sub|sup)>/gi, "").replace(/<[^>]+>/g, "");

  // ---------- the panel's pages: your papers (home), the citation clicked, the document, settings, plans ----------
  const TITLES = { cite: "This citation", doc: "This document", settings: "Settings", plans: "Plans" };
  let stayHome = false;  // the next look at the cursor doesn't open its citation: something at home comes first
  let page = "home", before = "home", leftCitation = null;  // leftCitation: Back was pressed while in that citation
  function go(to) {
    if (to === "plans" && page !== "plans") before = page;
    const moved = to !== page;
    page = to;
    for (const [id, name] of [["pgHome", "home"], ["pgCite", "cite"], ["pgDoc", "doc"], ["pgSettings", "settings"], ["pgPlans", "plans"]]) show(id, name === to);
    $("top").classList.toggle("home", to === "home");
    show("back", to !== "home"); show("pageTitle", to !== "home"); show("logo", to === "home");
    $("pageTitle").textContent = TITLES[to] || "";
    show("refresh", to === "home"); show("gear", to === "home");
    drawCredits();
    if (to === "home" || to === "cite") {
      const slot = $(to === "home" ? "homeFind" : "citeFind");
      if ($("find").parentNode !== slot) {  // the same search box serves both
        slot.append($("find"));
        $("q").value = "";
        $("q").placeholder = to === "home" ? "Search your library" : "Add another paper to it";
        show("aboveList", to === "home");
        search();
      }
      show("homeFind", !["found", "busy"].includes(opening));
    }
    if (moved) window.scrollTo(0, 0);
  }
  const papersPage = () => (current && current.payload.citationID !== leftCitation ? "cite" : "home");
  $("back").onclick = () => {
    if (page === "plans") return go(before);
    if (page === "cite" && current) leftCitation = current.payload.citationID;
    go(papersPage());
  };
  $("gear").onclick = () => go("settings");
  $("openDoc").onclick = () => go("doc");

  // ---------- the engine ----------
  let worker, nextId = 0;
  const pending = new Map();
  let readyResolve, readyReject;
  const ready = new Promise((res, rej) => { readyResolve = res; readyReject = rej; });
  ready.catch(() => {});
  function startEngine() {
    const q = new URLSearchParams({ mode: "word" });
    if (bridgeParam) q.set("bridge", bridgeParam);
    worker = new Worker("/app/worker.js?" + q);
    worker.onmessage = (ev) => {
      const m = ev.data;
      if (m.type === "status") $("loadingText").textContent = m.text;
      else if (m.type === "ready") readyResolve();
      else if (m.type === "error") { $("loadingText").textContent = m.text; readyReject(new Error(m.text)); }
      else if (m.type === "response" && pending.has(m.id)) { pending.get(m.id)(m); pending.delete(m.id); }
      else if (m.type === "progress" && m.body) onProgress(m.path, m.body);
    };
    worker.onerror = (e) => { $("loadingText").textContent = "Citrello couldn't start: " + (e.message || "unknown error"); readyReject(e); };
  }
  async function api(method, path, body, extraHeaders) {
    await ready;
    const raw = body === undefined ? null : body instanceof ArrayBuffer ? new Uint8Array(body)
      : new TextEncoder().encode(JSON.stringify(body));
    const m = await new Promise((resolve) => {
      const id = ++nextId;
      pending.set(id, resolve);
      const headers = raw && !(body instanceof ArrayBuffer) ? { "Content-Type": "application/json" } : {};
      worker.postMessage({ type: "request", id, method, path, headers: { ...headers, ...(extraHeaders || {}) }, body: raw });
    });
    const text = new TextDecoder().decode(m.body);
    let data = text;
    if ((m.ctype || "").includes("json")) { try { data = JSON.parse(text); } catch { data = {}; } }
    if (m.status >= 400) throw new Error((data && data.error) || `Citrello couldn't do that (${m.status}).`);
    return data;
  }
  async function apiRaw(method, path) {  // the answer's bytes and headers (the cloud copy)
    await ready;
    return new Promise((resolve) => {
      const id = ++nextId;
      pending.set(id, resolve);
      worker.postMessage({ type: "request", id, method, path, headers: {}, body: null });
    });
  }
  const get = (path) => api("GET", path);
  const post = (path, body) => api("POST", path, body ?? {});
  // anonymous feature counts (usage.py, in the panel's own worker): only the feature's name; off in Citrello's Settings
  const track = (name) => { post("/api/usage/feature", { name }).catch(() => {}); };

  // ---------- signing in, and the library from the cloud copy ----------
  let session = null;
  async function bridgeCall(path) {
    return fetch(session.bridge + path, { headers: { Authorization: "Bearer " + session.token } });
  }
  async function pullLibrary(quiet) {
    session = await get("/api/ai/session");
    if (!session.signed_in) return false;
    try {
      const r = await bridgeCall("/api/cloud");
      const info = await r.json().catch(() => ({}));
      const st = await get("/api/web/state");
      if (!r.ok || !info.ready) libInfo(st.items, "Your library couldn't be fetched from Citrello right now.");
      else if (!info.exists) libInfo(st.items, "No cloud copy yet: open Citrello signed in (citrello.app/app) and your library comes here.");
      else if (!st.items || info.saved_at > (st.cloud_at || 0)) {
        if (!quiet) say("Getting your library…");
        const d = await bridgeCall("/api/cloud/data");
        if (!d.ok) throw new Error("Your library couldn't be downloaded.");
        const res = await post("/api/web/cloud-restore", await d.arrayBuffer());
        libInfo(res.items);
        if (!quiet) say("");
        search();
      } else libInfo(st.items);
    } catch (e) {
      say(e.message);
    }
    return true;
  }
  let libNote = "";
  function libInfo(n, note) {
    libNote = note || "";
    $("acctEmail").textContent = (session && session.email) || "";
    $("libInfo").textContent = `${(n || 0).toLocaleString("en-GB")} reference${n === 1 ? "" : "s"} in your library` + (note ? `. ${note}` : "");
  }
  async function signOut() {
    try { await post("/api/account/signout"); } catch {}
    demo = false; quota = null;
    signInPage();
  }
  function signInPage() { show("main", false); show("top", false); show("signin", true); }
  $("signout").onclick = () => (demo ? signInFromDemo() : signOut());
  function siMsg(text, kind) { $("siMsg").innerHTML = text ? `<div class="notice ${kind || "err"}">${esc(text)}</div>` : ""; }
  $("siSend").onclick = async () => {
    const email = $("siEmail").value.trim();
    if (!/^\S+@\S+\.\S+$/.test(email)) return siMsg("Type your email address.");
    $("siSend").disabled = true; siMsg("");
    try {
      await post("/api/account/start", { email });
      $("siSent").textContent = `We emailed a code to ${email}. Type it here (check spam if it doesn't arrive).`;
      show("siStep1", false); show("siStep2", true); $("siCode").focus();
    } catch (e) { siMsg(e.message); } finally { $("siSend").disabled = false; }
  };
  $("siBack").onclick = () => { show("siStep2", false); show("siStep1", true); siMsg(""); };
  $("siVerify").onclick = async () => {
    $("siVerify").disabled = true; siMsg("");
    try {
      await post("/api/account/verify", { email: $("siEmail").value.trim(), code: $("siCode").value.trim(), from: "word" });
      if (demo) { await post("/api/web/restore", { items: [], projects: [] }); demo = false; }  // the samples go
      await openMain();
    } catch (e) { siMsg(e.message); } finally { $("siVerify").disabled = false; }
  };
  $("siCode").addEventListener("keydown", (e) => { if (e.key === "Enter") $("siVerify").click(); });
  $("siEmail").addEventListener("keydown", (e) => { if (e.key === "Enter") $("siSend").click(); });

  let fromClaim = false;  // signing in was asked for by a claim check
  let demo = false, pulling = null;  // demo: trying the add-in with sample papers, without an account
  async function openMain() {
    show("signin", false); show("main", true); show("top", true);
    if (fromClaim && current) { leftCitation = null; claimShown = null; claimSay(""); go("cite"); renderCurrent(); }  // back to the citation being checked
    else go("home");
    fromClaim = false;
    $("signout").textContent = demo ? "Sign in" : "Sign out";
    await loadStyles();
    if (demo) {
      const d = await get("/api/library?project=*");
      $("acctEmail").textContent = "Trying Citrello";
      $("libInfo").textContent = `${d.total} sample papers (not your library)`;
    } else await pullLibrary();
    drawCredits();
    await readDocument().catch(() => {});
    search();
    openDocument();
    if (!demo) loadQuota();
    if (!demo && !pulling) pulling = setInterval(() => pullLibrary(true), 5 * 60 * 1000);  // new references arrive by themselves
  }
  // Try it with sample papers: six real papers in this Word engine's library (only while it has none of its own)
  $("tryDemo").onclick = async () => {
    $("tryDemo").disabled = true;
    try {
      const st = await get("/api/web/state");
      if (!st.items) {
        const r = await fetch("samples.json");
        await api("POST", "/api/library/import", await r.arrayBuffer(), { "X-Filename": "samples.json" });
      }
      demo = true;
      await openMain();
    } catch (e) { siMsg(e.message); } finally { $("tryDemo").disabled = false; }
  };
  function signInFromDemo() {
    signInPage();
    $("siEmail").focus();
  }
  $("demoSignIn").onclick = signInFromDemo;
  function needAccount(what) {  // the Claude features need an account
    claimSay(`<div class="notice">${esc(what)} needs a free Citrello account (100 free credits to start). <button class="link" id="needSignIn">Sign in</button></div>`);
    $("needSignIn").onclick = () => { fromClaim = true; signInFromDemo(); };
  }

  // ---------- style (stored in the document) ----------
  const settings = () => Office.context.document.settings;
  let style = "apa";
  async function loadStyles() {
    const d = await get("/api/styles");
    style = settings().get("citrelloStyle") || d.default || "apa";
    const sel = $("style");
    const opts = d.styles.map((s) => [s.id, s.title]);
    if (!opts.some(([id]) => id === style)) opts.unshift([style, style]);
    sel.innerHTML = opts.map(([id, t]) => `<option value="${esc(id)}">${esc(t)}</option>`).join("") +
      '<option value="__other">Another style…</option>';
    sel.value = style;
    show("styleFind", false);
    sel.onchange = async () => {
      if (sel.value !== "__other") { show("styleFind", false); return useStyle(sel.value); }
      show("styleFind", true); $("styleQ").value = ""; $("styleHits").innerHTML = ""; $("styleQ").focus();
    };
  }
  async function useStyle(id, title) {
    const sel = $("style");
    if (![...sel.options].some((o) => o.value === id)) sel.insertAdjacentHTML("afterbegin", `<option value="${esc(id)}">${esc(title || id)}</option>`);
    sel.value = style = id;
    settings().set("citrelloStyle", style);
    settings().saveAsync(() => {});
    await refresh(true);
  }
  // any of ~10,900 styles, by name (Word has no pop-up to type in, so it's a box here)
  let styleTimer = null;
  $("styleQ").addEventListener("input", () => { clearTimeout(styleTimer); styleTimer = setTimeout(() => findStyle().catch((e) => say(e.message)), 250); });
  async function findStyle() {
    const q = $("styleQ").value.trim();
    if (q.length < 2) { $("styleHits").innerHTML = ""; return; }
    const hits = ((await get("/api/styles/search?q=" + encodeURIComponent(q))).styles || []).slice(0, 6);
    if ($("styleQ").value.trim() !== q) return;
    $("styleHits").innerHTML = hits.map((h) => `<li><button data-style="${esc(h.id)}">${esc(h.title)}</button></li>`).join("") ||
      `<li class="small muted">No style found for “${esc(q)}”.</li>`;
    $("styleHits").querySelectorAll("[data-style]").forEach((b) => { b.onclick = () => { show("styleFind", false); useStyle(b.dataset.style, b.textContent); }; });
  }

  // ---------- searching the library ----------
  let lastResults = [];
  let searchTimer = null;
  $("q").addEventListener("input", () => { clearTimeout(searchTimer); searchTimer = setTimeout(search, 200); });
  async function search() {
    if (!demo && (!session || !session.signed_in)) return;
    const q = $("q").value.trim();
    if (page === "cite" && !q) { lastResults = []; $("results").innerHTML = ""; $("empty").textContent = ""; return; }  // the citation has the room
    const d = await get("/api/library?project=*&q=" + encodeURIComponent(q));
    if ($("q").value.trim() !== q) return;  // typed on: the newer search answers
    lastResults = d.items.slice(0, 40);
    drawPapers();
    $("empty").textContent = !d.total ? libNote || "Your library is empty. Add references in Citrello (citrello.app/app) and they appear here."
      : !d.items.length ? `Nothing in your library matches “${q}”.` : d.items.length > 40 ? `Showing 40 of ${d.items.length.toLocaleString("en-GB")}. Type more to narrow it down.` : "";
  }
  // nothing typed: the papers this document cites come first (people cite the same ones again), then the library
  function drawPapers() {
    const top = page === "home" && !$("q").value.trim() ? docPapers.slice(0, 5) : [];
    const keys = new Set(top.map((it) => it.key));
    show("docPapers", !!top.length);
    renderResults($("docList"), top);
    renderResults($("results"), lastResults.filter((it) => !keys.has(it.key)));
  }
  function who(it) { return `${esc(it.authors || "No author")}${it.year ? " (" + esc(it.year) + ")" : ""}`; }
  function renderResults(ul, items, opts = {}, note = null) {  // opts: how to cite, or a function giving it for each paper
    const verb = current && !current.foreign ? "Add" : "Cite";
    ul.innerHTML = items.map((it) => `<li title="${esc(titleText(it.title))}"><div><span class="who">${who(it)}</span><span class="t">${titleHtml(it.title)}</span>` +
      `${note && note(it) ? `<span class="t">${esc(note(it))}</span>` : ""}</div>` +
      `<button data-key="${esc(it.key)}" title="${verb === "Add" ? "Add this paper to the citation you're in" : "Insert a citation at the cursor"}">${verb}</button></li>`).join("");
    ul.querySelectorAll("button[data-key]").forEach((b, i) => { b.onclick = () => cite([b.dataset.key], typeof opts === "function" ? opts(items[i]) : opts); });
  }

  // the papers cited in the document, the last one cited first; and whether it has a reference list
  let docPapers = [], docCsl = new Map(), docCount = 0, docHasList = false, citedNow = false;
  const justCited = [];
  function noteCitations(cits, bibs) {
    docCount = cits.length; docHasList = !!bibs.length;
    docCsl = new Map();
    cits.forEach(({ p }) => p.citationItems.forEach((ci) => { docCsl.delete(ci.id); docCsl.set(ci.id, ci.itemData || {}); }));
    const order = [...docCsl.keys()].reverse().sort((a, b) => justCited.indexOf(b) - justCited.indexOf(a));
    docPapers = order.map((key) => ({ key, title: docCsl.get(key).title || "", ...nameYear(docCsl.get(key)) }));
    drawTip();
  }
  function nameYear(c) {
    const a = (c.author || []).map((x) => x.family || x.literal).filter(Boolean);
    return { authors: a.length > 2 ? a[0] + " et al." : a.join(" & "), year: (((c.issued || {})["date-parts"] || [[]])[0] || [])[0] || "" };
  }
  async function readDocument() {
    await Word.run(async (ctx) => { const { cits, bibs } = await readCitations(ctx); noteCitations(cits, bibs); });
  }

  // ---------- one thin line above the papers: the most useful next step, or nothing ----------
  const hiddenTips = new Set();
  let tipNow = null;
  function drawTip() {
    show("demoBar", demo);
    $("demoText").textContent = citedNow ? "Like it? Sign in free to cite your own papers" : "Sample papers. Sign in to use your own";
    const n = opening === "done" ? docIssues.filter((i) => !i.un).length : docProblems, p = docPlan;
    const tips = [
      citedNow && docCount && !docHasList && { id: "list", text: "Add the reference list at the end", run: addList },
      p && !opening && fixesNow().n && { id: "fix", warn: true, text: `Citrello can fix ${many(fixesNow().n, "thing")} in this document`, run: askFix },
      n && !["result", "found", "done"].includes(opening) && { id: "problems", warn: true, text: `${many(n, "thing")} to check in this document`, run: () => go("doc") },
    ];
    tipNow = tips.find((t) => t && !hiddenTips.has(t.id)) || null;
    show("tip", !!tipNow && $("suggest").classList.contains("hidden"));
    if (!tipNow) return;
    $("tip").classList.toggle("calm", !tipNow.warn);
    $("tipText").textContent = tipNow.text;
  }
  $("tipGo").onclick = () => tipNow && tipNow.run();
  $("tipX").onclick = () => { if (tipNow) hiddenTips.add(tipNow.id); drawTip(); };
  async function addList() {
    track("word_bibliography");
    try {
      await Word.run((ctx) => ensureBibliography(ctx));
      await refresh();
      say("Reference list added at the end. It updates as you cite.");
    } catch (e) { say("Couldn't add the reference list: " + e.message); }
  }

  // ---------- citations in the document ----------
  const b64 = (obj) => { const bytes = new TextEncoder().encode(JSON.stringify(obj)); let s = ""; bytes.forEach((x) => { s += String.fromCharCode(x); }); return btoa(s); };
  const unb64 = (s) => { try { return JSON.parse(new TextDecoder().decode(Uint8Array.from(atob(s), (c) => c.charCodeAt(0)))); } catch { return null; } };
  const newId = () => Math.random().toString(36).slice(2, 10);
  const payloadOf = (tag) => (tag && tag.startsWith(TAG) ? unb64(tag.slice(TAG.length)) : null);

  async function itemsFor(keys) { return (await post("/api/word-addin/items", { keys })).items; }

  // Insert a citation at the cursor, or add the papers to the citation the cursor is in
  async function cite(keys, opts = {}) {
    say("");
    if (current && current.foreign && current.strict) return say("The cursor is inside a citation that isn't Citrello's. Click next to it first, or make this document's citations editable here.");
    let placed = null;
    const items = await itemsFor(keys);
    keys.forEach((k) => {  // cited here, or just found among open-access papers: not in the library
      const csl = (openKept.get(k) || {}).csl || docCsl.get(k);
      if (csl && !items.some((it) => it.key === k)) items.push({ key: k, csl });
    });
    if (!items.length) return say("That reference isn't in your library any more.");
    track("word_cite");
    try {
      await Word.run(async (ctx) => {
        const sel = ctx.document.getSelection();
        const inside = sel.parentContentControlOrNullObject;
        inside.load("tag");
        sel.load("text");
        await ctx.sync();
        const p = !inside.isNullObject && payloadOf(inside.tag);
        if (p) {  // add to this citation (no duplicates)
          const have = new Set(p.citationItems.map((ci) => ci.id));
          items.filter((it) => !have.has(it.key)).forEach((it) => p.citationItems.push({ id: it.key, itemData: it.csl }));
          inside.tag = TAG + b64(p);
        } else {
          // text that is selected stays, unless it's the typed citation this paper is for ("Find it")
          placed = fixing && (sel.text || "").trim() === fixing.text ? fixing : null;
          let at = placed ? sel : sel.getRange("End");
          const upToCursor = () => {  // read again here: Word doesn't take a range from an earlier run
            const s = ctx.document.getSelection();
            return s.paragraphs.getFirst().getRange("Start").expandTo(s.getRange("Start"));
          };
          for (const [typed, name] of (opts.names || { pairs: [] }).pairs) {  // "Tophm" -> "Topham"
            if (!typed || !name) continue;
            const hits = upToCursor().search(typed, { matchCase: true });
            hits.load("items");
            await ctx.sync();
            const second = opts.names.pairs[1][0], k = typed !== second && second.includes(typed) ? 2 : 1;  // "Wan and Wang": not inside Wang
            if (hits.items.length < k) continue;
            const put = hits.items[hits.items.length - k].insertText(name, "Replace");
            await ctx.sync();
            // the cursor was right after the name: the citation goes after the new one
            at = (opts.names.after.endsWith(typed) ? put : ctx.document.getSelection()).getRange("End");
          }
          if (opts.replaceTail) {  // "Wang et al. (" typed: the citation takes the "(" and what follows
            const hits = upToCursor().search("(", { matchCase: true });
            hits.load("items");
            await ctx.sync();
            if (hits.items.length) at = hits.items[hits.items.length - 1].expandTo(ctx.document.getSelection().getRange("Start"));
          }
          const payload = { citationID: newId(), citationItems: items.map((it) => ({ id: it.key, itemData: it.csl,
            ...(opts.narrative ? { "suppress-author": true } : {}) })), properties: { noteIndex: 0 } };
          if (opts.space) at = at.insertText(" ", opts.replaceTail ? "Replace" : "End");
          const target = opts.space ? at.getRange("End") : at;
          const cc = target.insertContentControl();
          cc.tag = TAG + b64(payload);
          cc.title = "Citrello citation";
          cc.appearance = "BoundingBox";
          cc.insertText("[citation]", "Replace");
          cc.getRange("After").select();  // keep writing after it
        }
        await ctx.sync();
      });
      items.forEach((it) => { const i = justCited.indexOf(it.key); if (i >= 0) justCited.splice(i, 1); justCited.push(it.key); });
      citedNow = true;
      if (placed) { docPlan.unmatched = docPlan.unmatched.filter((u) => u !== placed); docIssues = docIssues.filter((i) => i.un !== placed); }
      fixing = null;
      if (opening === "result" || (opening === "done" && !docPlan.unmatched.length)) opening = null;  // seen: the papers get the room (what's left stays one line)
      drawOpening();
      $("q").value = "";  // the next paper is another search
      await refresh();
      await updateContext();
      await search();
    } catch (e) { say("Couldn't insert the citation: " + e.message); }
  }

  // Every Citrello citation in the document, in order
  async function readCitations(ctx) {
    const ccs = ctx.document.contentControls;
    ccs.load("items/tag,items/text,items/id");
    await ctx.sync();
    const cits = [], bibs = [];
    for (const cc of ccs.items) {
      if (cc.tag === BIB) bibs.push(cc);
      else { const p = payloadOf(cc.tag); if (p) cits.push({ cc, p }); }
    }
    return { cits, bibs };
  }

  // HTML from Citrello's formatter -> runs of text with italic/bold/superscript, written into the control so the
  // text keeps the document's own font and size
  function runsOf(html) {
    const doc = new DOMParser().parseFromString(`<div>${html}</div>`, "text/html");
    const out = [];
    (function walk(node, f) {
      for (const n of node.childNodes) {
        if (n.nodeType === 3) { if (n.nodeValue) out.push({ t: n.nodeValue, ...f }); continue; }
        if (n.nodeType !== 1) continue;
        const tag = n.tagName.toLowerCase(), st = (n.getAttribute("style") || "").toLowerCase();
        walk(n, { i: f.i || tag === "i" || tag === "em" || /font-style:\s*italic/.test(st),
                  b: f.b || tag === "b" || tag === "strong" || /font-weight:\s*bold/.test(st),
                  sup: f.sup || tag === "sup", sub: f.sub || tag === "sub",
                  sc: f.sc || /small-caps/.test(st) });
      }
    })(doc.body.firstChild, {});
    return out;
  }
  const plain = (runs) => runs.map((r) => r.t).join("");
  const sameText = (a, b) => a.replace(/\r/g, "\n").trim() === b.replace(/\r/g, "\n").trim();
  function writeRuns(cc, runs) {
    cc.clear();
    for (const r of runs) {
      const rg = cc.insertText(r.t, "End");
      rg.font.italic = !!r.i; rg.font.bold = !!r.b; rg.font.superscript = !!r.sup; rg.font.subscript = !!r.sub;
      if (r.sc) rg.font.smallCaps = true;
    }
  }

  // Re-format every citation (numbers change when citations move) and the reference list
  let refreshing = null;
  async function refresh(all) {
    if (refreshing) return refreshing;
    $("refresh").classList.add("busy");
    refreshing = (async () => {
      try {
        await Word.run(async (ctx) => {
          const { cits, bibs } = await readCitations(ctx);
          noteCitations(cits, bibs);
          if (!cits.length && !bibs.length) { if (all) say("No Citrello citations in this document yet."); return; }
          const citations = cits.map(({ p }) => ({ items: p.citationItems.map((ci) => ({ key: ci.id, csl: ci.itemData,
            suppress: !!ci["suppress-author"], locator: ci.locator || "", label: ci.label || "page" })) }));
          const out = await post("/api/word-addin/render", { style, citations });
          let changed = 0;
          cits.forEach(({ cc }, i) => {
            const runs = runsOf(out.citations[i] || "");
            if (all || !sameText(cc.text, plain(runs))) { writeRuns(cc, runs.length ? runs : [{ t: "[no reference]" }]); changed++; }
          });
          const bibRuns = [];
          out.bibliography.forEach((h, i) => { if (i) bibRuns.push({ t: "\n" }); bibRuns.push(...runsOf(h)); });
          for (const cc of bibs) {
            if (all || !sameText(cc.text, plain(bibRuns))) writeRuns(cc, bibRuns.length ? bibRuns : [{ t: "(No citations yet: the reference list fills in as you cite.)" }]);
          }
          await ctx.sync();
          if (all) say(`${cits.length} citation${cits.length === 1 ? "" : "s"} in ${out.style && out.style.title || style}.`);
        });
      } catch (e) { say("Couldn't update the citations: " + e.message); }
      finally { refreshing = null; $("refresh").classList.remove("busy"); }
    })();
    return refreshing;
  }
  $("refresh").onclick = () => refresh(true);

  $("bib").onclick = async () => {
    track("word_bibliography");
    try {
      await Word.run(async (ctx) => {
        const { bibs } = await readCitations(ctx);
        if (bibs.length) { bibs[0].select(); await ctx.sync(); say("The reference list is already in the document: it's updated."); return; }
        const cc = ctx.document.getSelection().insertContentControl();
        cc.tag = BIB;
        cc.title = "Citrello reference list";
        cc.insertText("[reference list]", "Replace");
        await ctx.sync();
        say("Reference list inserted. It updates as you cite.");
      });
      await refresh();
    } catch (e) { say("Couldn't insert the reference list: " + e.message); }
  };

  // ---------- what's at the cursor: the citation you're in, or the author you just typed ----------
  let current = null;  // { tag, payload } of the citation the cursor is in
  const SMALL = "(?:(?:[Vv]an|[Vv]on|[Dd]en|[Dd]er|[Dd]ella|[Dd]el|[Dd]e|[Dd]i|[Dd]a|[Dd]os|[Dd]u|[Ll]a|[Ll]e|[Tt]en|[Tt]er|[Ee]l|[Bb]in|[Ii]bn)\\s+){0,3}";  // "van der Berg"
  const NAME = SMALL + "\\p{Lu}[\\p{L}'’-]+";
  const AUTHOR_RE = new RegExp(`(?:^|[^\\p{L}])(${NAME})(?:(\\s+et\\s+al\\.?(?:['’]s)?)|\\s+(?:and|&)\\s+(${NAME}))?(\\s*\\(\\s*(\\d{4})?\\s*)?$`, "u");
  const NOT_NAMES = /^(January|February|March|April|May|June|July|August|September|October|November|December|Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday|North|South|East|West|\p{Lu}+)$/u;
  function typedAuthor(textBefore) {
    const t = textBefore.slice(-90).replace(/\s+$/, (sp) => (sp.length ? " " : ""));
    const m = AUTHOR_RE.exec(t.replace(/\s+$/, ""));
    if (!m) return null;
    const own = (s) => (s || "").replace(/['’]s?$/, "");  // "Topham's" is Topham
    const [whole, , etal, , paren, year] = m, first = own(m[1]), second = own(m[3]);
    const before = t.slice(0, t.length - whole.length + (whole.startsWith(m[1]) ? 0 : 1)).replace(/\s+$/, "");
    // a lone capitalised word only counts mid-sentence ("as shown by Wang"), not "The" at a sentence's start
    if (!etal && !second && !paren && (!before || /[.!?:]$/.test(before))) return null;
    if (/^(The|This|These|That|Those|In|On|At|We|It|Our|Table|Figure|Fig|Section|Chapter|Equation)$/.test(first)) return null;
    const endsWithSpace = /\s$/.test(textBefore);
    return { first, second, year: year || "", paren: !!paren, label: whole.trim().replace(/\s*\($/, ""), endsWithSpace,
      typing: !etal && !paren && !endsWithSpace && own(m[3] || m[1]) === (m[3] || m[1]),  // the cursor is still on the name
      guess: !!(etal || second || !NOT_NAMES.test(first)) };
  }

  async function updateContext() {
    let ctxInfo = null;
    try {
      await Word.run(async (ctx) => {
        const sel = ctx.document.getSelection();
        const inside = sel.parentContentControlOrNullObject;
        inside.load("tag");
        const para = sel.paragraphs.getFirst();
        const before = para.getRange("Start").expandTo(sel.getRange("Start"));
        before.load("text"); para.load("text"); sel.load("text");
        await ctx.sync();
        ctxInfo = { tag: inside.isNullObject ? null : inside.tag, before: before.text || "" };
        const own = ctxInfo.tag && payloadOf(ctxInfo.tag), at = (before.text || "").length;
        const other = own ? null : foreignAt(ctxInfo.tag || "", para.text || "", at, !!(sel.text || "").trim());
        const p = own || (other && other.payload);
        const same = current && p && current.payload.citationID === p.citationID;
        current = p ? { tag: ctxInfo.tag, payload: p, paragraph: para.text || "", at, ...(other ? { foreign: true, strict: other.strict } : {}) } : null;
        if (!same) claimShown = null;
      });
    } catch { current = null; }
    if (stayHome && current) leftCitation = current.payload.citationID;
    stayHome = false;
    if (!current || current.payload.citationID !== leftCitation) leftCitation = null;
    if (opening !== "busy" && (page === "home" || page === "cite")) go(papersPage());  // settings and the document page stay until Back
    renderCurrent();
    drawPapers();
    if (!current && ctxInfo) await suggest(ctxInfo);
    else show("suggest", false);
    drawTip();
  }

  // A citation that isn't Citrello's, at the cursor: the last check of the document says where they are and what they
  // cite (docconvert.py). Its papers are shown and can be checked; editing it needs them made Citrello's first.
  function foreignAt(tag, text, at, selected) {
    const mine = (c, strict) => ({ strict, payload: { citationID: `other:${c.s}:${c.text}`, citationItems: c.items.map((ci) =>
      ({ ...ci, itemData: ((docPlan.papers || {})[ci.id] || {}).csl || {} })) } });
    if (docPlan && docPlan.paragraphs.length && text) {
      const sig = sigOf(text), here = docPlan.paragraphs.filter((t) => t.sig === sig);
      const known = here.length ? here.slice(0, 1) : docPlan.paragraphs;  // edited since the check: by the citation's own text
      for (const c of known.flatMap((t) => t.cites || [])) {
        const n = c.text.length;
        if (!n || (!here.length && n < 4)) continue;
        let seen = false;
        for (let i = text.indexOf(c.text); i >= 0; i = text.indexOf(c.text, i + 1)) {
          if (here.length && sigOf(text.slice(0, i)).length !== c.s) continue;  // the same words elsewhere in it
          seen = true;
          const strict = i < at && at < i + n;
          if (strict || (n < 3 && at >= i && at <= i + n) || (selected && at >= i && at < i + n)) return mine(c, strict);
        }
        const pos = sigOf(text.slice(0, at)).length;
        if (here.length && !seen && c.s < pos && pos < c.e) return mine(c, true);
      }
    }
    const m = /^MENDELEY_CITATION(?:_v\d+)?_(.+)$/i.exec(tag);  // these carry their papers' details themselves
    const p = m && unb64(m[1]), items = ((p && p.citationItems) || []).filter((ci) => ci.itemData);
    return items.length ? { strict: true, payload: { citationID: "other:" + (p.citationID || tag.slice(-24)), citationItems: items.map((ci) =>
      ({ id: String(ci.id || ci.itemData.id || ""), itemData: ci.itemData, ...(ci.locator ? { locator: ci.locator } : {}) })) } } : null;
  }

  async function renderCurrent() {
    if (!current) return;
    renderClaim();
    const its = current.payload.citationItems, foreign = !!current.foreign;
    show("foreignBadge", foreign); show("citeFind", !foreign);
    show("foreignBox", foreign && !!(docPlan && docPlan.citations));
    drawMissing();
    $("claimCost").textContent = `${its.length * ((quota && quota.costs && quota.costs.claim) || 3)} credits`;  // 3 for each paper
    $("curList").innerHTML = its.map((ci, i) => {
      const c = ci.itemData || {}, ny = nameYear(c);
      const link = c.DOI ? "https://doi.org/" + c.DOI : /^https?:/.test(c.URL || "") ? c.URL : "";
      return `<li><div><span class="who">${who(ny)}</span><span class="t">${titleHtml(c.title)}</span>` +
        `<div class="links">` + inLibraryHtml(ci.id) + (foreign ? "" : `<button class="link" data-rm="${i}" title="Remove this paper from the citation">Remove</button>`) +
        `${link ? `<a href="${esc(link)}" target="_blank" rel="noopener">Open paper</a>` : ""}</div>` +
        "</div></li>";
    }).join("");
    $("curList").querySelectorAll("[data-lib]").forEach((b) => { b.onclick = () => { b.disabled = true; addPapers([b.dataset.lib]).then(() => { say("Added to your library."); renderCurrent(); }).catch((e) => { b.disabled = false; say(e.message); }); }; });
    $("curList").querySelectorAll("[data-open]").forEach((b) => { b.onclick = async () => {
      b.disabled = true;
      try { await pullLibrary(true); await keepOpen(openKept.get(b.dataset.open).doi, true); say("Added to your library."); search(); renderCurrent(); }
      catch (e) { b.disabled = false; say(e.message); }
    }; });
    $("curList").querySelectorAll("[data-rm]").forEach((b) => { b.onclick = () => editCurrent((p) => p.citationItems.splice(+b.dataset.rm, 1)); });
  }

  // Change the citation the cursor is in (no papers left: the citation goes)
  async function editCurrent(change) {
    if (!current) return;
    try {
      await Word.run(async (ctx) => {
        const sel = ctx.document.getSelection();
        const cc = sel.parentContentControlOrNullObject;
        cc.load("tag");
        await ctx.sync();
        const p = !cc.isNullObject && payloadOf(cc.tag);
        if (!p) return;
        change(p);
        if (!p.citationItems.length) { cc.getRange("After").select(); cc.delete(false); current = null; }
        else cc.tag = TAG + b64(p);
        await ctx.sync();
      });
      await refresh();
      await updateContext();
    } catch (e) { say("Couldn't change the citation: " + e.message); }
  }

  function inLibraryHtml(key) {
    const p = docPlan && (docPlan.papers || {})[key];
    if (demo) return "";
    if (openKept.has(key)) return `<button class="link" data-open="${esc(key)}">Add to my library</button>`;
    if (!p) return "";
    return p.lib ? '<span class="muted">In your library</span>' : `<button class="link" data-lib="${esc(key)}">Add to my library</button>`;
  }
  // papers of the citation clicked that the check didn't find online: what to do about them
  const missingIn = () => (current ? current.payload.citationItems.filter((ci) => ((docPlan && docPlan.papers || {})[ci.id] || {}).missing) : []);
  function drawMissing() {
    const m = missingIn();
    show("missingBox", m.length > 0); show("findAnother", !m.length);
    if (!m.length) return;
    const names = m.map((ci) => { const y = nameYear(ci.itemData || {}); return who(y); }).join(", ");
    const q = encodeURIComponent((m[0].itemData || {}).title || "");
    $("missingBox").innerHTML = `<b><span class="alert" aria-hidden="true">⚠</span> ${names} ${m.length === 1 ? "wasn't" : "weren't"} found online</b>` +
      `<p class="small">It may be a thesis, a book, or a paper that doesn't exist. Make sure it's real, or cite another one.</p>` +
      `<button id="missingFind">Find another reference <span class="cost">${findCost()} credits</span></button>` +
      (q ? `<a class="small" href="https://scholar.google.com/scholar?q=${q}" target="_blank" rel="noopener">Look for it on Google Scholar</a>` : "");
    $("missingFind").onclick = () => $("findAnother").onclick();
  }
  const findCost = () => (quota && quota.costs && quota.costs.library) || 8;
  $("foreignIn").onclick = askFix;

  let lastSuggestFor = "";
  async function suggest(info) {
    const a = typedAuthor(info.before);
    if (!a || page !== "home") { show("suggest", false); lastSuggestFor = ""; return; }
    const sig = [a.first, a.second, a.year, a.typing, a.paren, a.endsWithSpace].join("|");
    if (sig === lastSuggestFor && !$("suggest").classList.contains("hidden")) return;
    lastSuggestFor = sig;
    const d = await get(`/api/word-addin/suggest?first=${encodeURIComponent(a.first)}&second=${encodeURIComponent(a.second)}&year=${encodeURIComponent(a.year)}` +
      `&typing=${a.typing ? 1 : 0}&guess=${a.guess ? 1 : 0}`);
    if (sig !== lastSuggestFor) return;  // the writer has gone on
    const close = d.close.slice(0, Math.max(2, 6 - d.items.length));
    if (!d.items.length && !close.length) { show("suggest", false); return; }
    $("sugTitle").textContent = d.items.length ? `You wrote “${a.label}”: cite ${d.items.length === 1 ? "this paper" : "one of these"}?` : "";
    $("sugCloseTitle").textContent = close.length ? (d.items.length ? "Close matches" : `Close to “${a.label}”`) : "";
    // "Wang et al." then Cite gives "Wang et al. (2020)": the name is already in the sentence
    const how = { narrative: true, replaceTail: a.paren, space: !a.paren && !a.endsWithSpace };
    renderResults($("sugList"), d.items.slice(0, 6), how);
    // a misspelt or half-typed name is put right in the sentence; a co-author's paper is cited with its authors' names
    renderResults($("sugClose"), close, (it) => (it.coauthor ? { ...how, narrative: false }
      : { ...how, names: { after: info.before, pairs: [[a.first, it.correct[0]], [a.second, it.correct[1]]] } }),
      (it) => (it.coauthor ? `${a.first} is a co-author` : ""));
    show("suggest", true);
  }

  let selTimer = null;
  function onSelection() { clearTimeout(selTimer); selTimer = setTimeout(() => updateContext().catch(() => {}), 350); }

  // ---------- this document: other citations become Citrello's, and its references are checked ----------
  // Word gives the panel a copy of the file; Citrello's "Check and fix" reads every kind of citation in it (Zotero,
  // Mendeley, EndNote, Word's own, typed, the web app's) and checks the references online. Converting keeps the
  // text: each citation is wrapped in Citrello's content control (docconvert.py), then the whole document is
  // formatted in the chosen style with Track Changes on, so every change can be accepted or rejected.
  let docProblems = 0;  // how many things to check, for the line above the papers
  let docCheck = null, docPlan = null, docReport = null, docBusy = false, docFixes = null, docNotes = [];
  const sigOf = (t) => String(t || "").normalize("NFKD").replace(/[̀-ͯ]/g, "").toLowerCase().replace(/[^0-9a-z]+/g, "");
  function docSay(html, kind) {
    $("docBody").innerHTML = kind ? `<div class="notice ${kind}">${html}</div>` : html;
  }
  function onProgress(path, body) {
    if (!docBusy || path !== "/api/doccheck/" + docCheck) return;
    try {
      const st = JSON.parse(body);
      if (st.step) drawReading(st);
      if (st.step) docSay(`<p class="small"><span class="spinner"></span>${esc(st.step)}${st.n ? ` (${st.i} of ${st.n})` : ""}…</p>`);
    } catch {}
  }
  function readFile() {  // the document as a .docx, from Word
    return new Promise((resolve, reject) => {
      Office.context.document.getFileAsync(Office.FileType.Compressed, { sliceSize: 4194304 }, (r) => {
        if (r.status !== "succeeded") return reject(new Error("Word didn't give Citrello a copy of the document."));
        const f = r.value, parts = [];
        const next = (i) => f.getSliceAsync(i, (sl) => {
          if (sl.status !== "succeeded") { f.closeAsync(); return reject(new Error("Word didn't give Citrello a copy of the document.")); }
          parts.push(new Uint8Array(sl.value.data));
          if (i + 1 < f.sliceCount) return next(i + 1);
          f.closeAsync();
          const out = new Uint8Array(parts.reduce((n, p) => n + p.length, 0));
          let at = 0;
          parts.forEach((p) => { out.set(p, at); at += p.length; });
          resolve(out.buffer);
        });
        next(0);
      });
    });
  }
  function wireAgain() { $("docAgain").onclick = () => checkDocument().catch((e) => docSay(esc(e.message), "err")); }
  // ----- opening a document whose citations aren't Citrello's (another program's, or typed by hand) -----
  // "reading" (the check runs; citing already works), "result" (what was found, what they can do), "found" (before the
  // text changes: what will happen), "busy", "done" (what still needs the writer), "failed", or null (closed).
  let opening = null, broughtIn = null, fixing = null;
  const many = (n, one, more) => `${n.toLocaleString("en-GB")} ${n === 1 ? one : more || one + "s"}`;
  async function openDocument() {
    opening = "reading"; readAt = null; broughtIn = fixing = texts = null;  // said from the first moment, on every document
    drawOpening();
    try { await checkDocument(true); }
    catch (e) { docBusy = false; docSay(esc(e.message), "err"); opening = "failed"; drawOpening(); }
    updateContext().catch(() => {});  // the cursor may be in one of them already
  }
  let readAt = null;  // the check's last step, as the server says it: { step, i, n }
  function drawReading(st) {
    if (st) readAt = st;
    if (opening !== "reading") return;
    const s = readAt, online = !!(s && /^Checking references/.test(s.step)), last = online && s.i >= s.n;
    const rows = [["Reading the citations", online ? 2 : 1, ""],
                  ["Checking each reference online", last ? 2 : online ? 1 : 0, online ? `${s.i} of ${s.n}` : ""],
                  ["Looking for duplicates and mistakes", last ? 1 : 0, ""]];
    const name = docName(), pc = last ? 97 : online ? 6 + Math.round(88 * s.i / s.n) : 4;
    if (!$("opBar")) $("opening").innerHTML = '<div class="dcard"><h2>Checking your document</h2>' + (name ? `<p class="nm">${esc(name)}</p>` : "") +
      '<div class="bar"><i id="opBar"></i></div><ul class="steps" id="opStep"></ul><p class="small">You can cite while it checks.</p></div>';
    $("opBar").style.width = pc + "%";
    $("opStep").innerHTML = rows.map(([t, k, n]) => `<li class="${["", "on", "ok"][k]}"><i>${k === 2 ? "✓" : k ? '<span class="spinner"></span>' : "○"}</i><span>${t}</span><span class="n">${n}</span></li>`).join("");
  }
  // The same card once the check has run: what was found, by kind, each with its place in the text; one line when all is well
  // Every problem is one of these kinds, the most serious first: [id, colour, what the check says, one, several]
  const KINDS = [
    ["notfound", "red", /may not exist|does not exist, and|Not found online/i, "reference not found online", "references not found online"],
    ["retracted", "red", /RETRACTED|retraction\/withdrawal/, "retracted paper", "retracted papers"],
    ["doi", "red", /DOI (points|seems to point)|DOI .* (was not found|does not exist)/, "wrong DOI", "wrong DOIs"],
    ["nocite", "orange", /^Cited but not|NOT CONVERTED|^Citation |Markers for|couldn't be (read|matched)/, "citation with no matching paper", "citations with no matching paper"],
    ["differs", "yellow", /(Title|Authors|Year) differs?|Found online by title/, "different from the publisher's record", "different from the publisher's record"],
    ["details", "yellow", /No date|No author|could not be read|look like a name/, "reference with details missing", "references with details missing"],
    ["erratum", "blue", /correction\/erratum/, "paper with a published correction", "papers with a published correction"],
    ["preprint", "blue", /^.*Preprint:/, "preprint: is it published by now?", "preprints: are they published by now?"],
    ["web", "grey", /Web page \/ grey/, "web page or report: check its link", "web pages or reports: check their links"],
    ["unchecked", "grey", /[Cc]ould not be checked/, "reference that couldn't be checked online", "references that couldn't be checked online"],
    ["uncited", "grey", /never cited/, "list of references never cited", "lists of references never cited"],
    ["list", "grey", /list/i, "problem in the reference list", "problems in the reference list"],
    ["other", "grey", /^/, "other thing", "other things"]];
  const WARNED = ["notfound", "retracted"];
  const kindOf = (text) => KINDS.find((k) => k[2].test(text))[0];
  // the problems by kind: [{ k (from KINDS), at: [index in docIssues] }], leaving out what `skip` says
  const byKind = (skip) => KINDS.map((k) => ({ k, at: docIssues.map((x, i) => i).filter((i) => docIssues[i].kind === k[0] && !(skip && skip(docIssues[i]))) })).filter((g) => g.at.length);
  const kindHead = (g) => `<span class="n">${g.at.length}</span><span>${WARNED.includes(g.k[0]) ? '<span class="alert" role="img" aria-label="Warning">⚠</span> ' : ""}${g.at.length === 1 ? g.k[3] : g.k[4]}</span>`;
  const kindsHtml = (groups) => '<ul class="kinds">' + groups.map((g, i) => `<li class="k-${g.k[1]}"><div>${kindHead(g)}</div>` +
    `${g.at.some((j) => docIssues[j].at) ? `<button class="link" data-kind="${i}">Show me</button>` : ""}</li>`).join("") + "</ul>";
  // "Show me" again goes to the next one of its kind. One not found online opens the citation: what to do is there.
  function wireKinds(box, groups) {
    box.querySelectorAll("[data-kind]").forEach((b) => { let at = 0; const g = groups[+b.dataset.kind], places = g.at.map((j) => docIssues[j]).filter((x) => x.at);
      b.onclick = () => { const it = places[at++ % places.length];
        (g.k[0] === "notfound" ? openIssue(it) : (stayHome = true, showIssue(it))).catch(() => say("Word couldn't go to it."));
        if (places.length > 1) b.textContent = `Next (${at % places.length + 1} of ${places.length})`; }; });
  }
  async function openIssue(it, find) {  // the citation of a reference, on its own page; find: look for another paper at once
    if (page !== "home") go("home");
    stayHome = false; leftCitation = null;
    if (!await showIssue(it)) return;
    await updateContext();
    if (!current) return say("No citation uses it: it's only in the reference list.");
    if (find) $("findAnother").onclick();
  }
  const paperOf = (number) => Object.entries((docPlan && docPlan.papers) || {}).find(([, x]) => (x.numbers || []).includes(number));
  const fixesNow = () => {  // what a click on Fix changes: papers corrected, duplicates merged, the reference list
    const f = docFixes || {}, o = f.others || {}, corrected = (f.corrected || 0) + (o.corrected || 0), merged = (f.merged || 0) + (o.merged || 0);
    return { corrected, merged, n: corrected + merged || (docListFix ? 1 : 0),
      did: [corrected && `${many(corrected, "reference")} corrected from the publisher's record`, merged && `${many(merged, "duplicate")} merged`,
        !corrected && !merged && docListFix && "Reference list rebuilt"].filter(Boolean),
      todo: [corrected && `Correct ${many(corrected, "reference")} from the publisher's record`, merged && `${corrected ? "merge" : "Merge"} ${many(merged, "duplicate")}`,
        !corrected && !merged && docListFix && "Rebuild the reference list"].filter(Boolean).join(", ") };
  };
  // the document's papers that could go to the library: one not found online is never added with the others
  const newKeys = () => (demo || !docPlan ? [] : Object.entries(docPlan.papers || {}).filter(([, x]) => !x.lib && !x.missing).map(([k]) => k));
  const leftOut = () => { const n = Object.values((docPlan && docPlan.papers) || {}).filter((x) => !x.lib && x.missing).length; return n ? `. ${n} not found online ${n === 1 ? "is" : "are"} left out` : ""; };
  // only this button adds the document's references to the library, all at once (one by one: on each citation)
  const addAllHtml = (id) => { const n = newKeys().length;
    return n ? `<div class="line"><div><b>Add all references to my library</b><span class="small">${n} ${n === 1 ? "isn't" : "aren't"} in it yet${leftOut()}</span></div><button id="${id}">Add all</button></div>` : ""; };
  // What the scan found and what the person can do, for whoever opened it: its author, a co-author, a reviewer. Looking,
  // checking claims and "Show me" change nothing; the text, and the library, each change only with their own button.
  function drawResult() {
    const n = docIssues.length, refs = docReport ? docReport.references : 0, online = docReport && docReport.online;
    const p = docPlan || {}, fix = fixesNow();
    const x = '<button class="x" id="opClose" title="Close" aria-label="Close">✕</button>';
    const act = (id, title, sub, button) => `<div class="line"><div><b>${title}</b><span class="small">${sub}</span></div><button id="${id}">${button}</button></div>`;
    const checked = `${many(refs, "reference")}${online ? " checked online" : "; not checked online (no internet?)"}`;
    const groups = byKind();
    $("opening").innerHTML = `<div class="dcard${n || fix.n ? " warnb" : ""}">${x}<h2>${n || fix.n ? "What Citrello found" : '<span class="v">✓</span> No problems found'}</h2><p class="nm">${checked}</p>` +
      (fix.n ? `<div class="canfix"><div><b>Citrello can fix ${fix.n}</b>${(docFixes.list || []).length ? `<button class="link small" id="opFixSee">See ${fix.n === 1 ? "it" : "them"}</button>` : `<span class="small">${fix.todo}</span>`}</div><button class="primary" id="opFix">${fix.n === 1 ? "Fix it" : "Fix them"}</button></div>` : "") +
      (n ? `<h3>${n} to check</h3>${kindsHtml(groups)}<button class="link small" id="opAll">See ${n === 1 ? "the details" : `all ${n}`}</button>` : "") +
      '<div class="also">' +
      act("opClaim", "Check a claim", "Click any citation", "Show me") +
      (p.citations && !fix.n ? act("opEdit", "Edit the citations here", "Change the style, add or remove papers", "Set up") : "") +
      addAllHtml("opSave") + '</div><div id="opTexts"></div></div>';
    drawTexts();
    if ($("opAll")) $("opAll").onclick = () => go("doc");
    if ($("opFixSee")) $("opFixSee").onclick = () => go("doc");
    if ($("opFix")) $("opFix").onclick = askFix;
    if ($("opEdit")) $("opEdit").onclick = askFix;
    if ($("opSave")) $("opSave").onclick = saveItsPapers;
    $("opClaim").onclick = () => showFirstCitation().catch(() => say("Click a citation in your text."));
    wireKinds($("opening"), groups);
    $("opClose").onclick = () => { opening = null; drawOpening(); drawTip(); };
  }
  async function saveItsPapers(ev) {
    const b = ev.currentTarget; b.disabled = true; b.textContent = "Adding…";
    try {
      const added = await addPapers(newKeys(), docName());
      say(`${many(added, "paper")} added to your library.`);
      drawOpening(); renderDoc();
      getTexts().catch(() => {});
    } catch (e) { b.disabled = false; b.textContent = "Add all"; say(e.message); }
  }
  async function showFirstCitation() {  // selects it: the panel shows its papers and Check the claim
    let found = false;
    await Word.run(async (ctx) => {
      const { cits } = await readCitations(ctx);
      if (cits.length) { cits[0].cc.getRange("Content").select(); found = true; }
      else for (const c of docPlan.paragraphs.flatMap((t) => t.cites || []).slice(0, 5)) {
        const hits = ctx.document.body.search(c.text.slice(0, 250), { matchCase: true });
        hits.load("items");
        await ctx.sync();
        if (hits.items.length) { hits.items[0].select(); found = true; break; }
      }
      await ctx.sync();
    });
    if (!found) say("Click a citation in your text.");
    else await updateContext();
  }
  function drawOpening() {
    const box = $("opening"), p = docPlan;
    show("opening", !!opening);
    show("homeFind", !["found", "busy"].includes(opening));
    box.className = "op" + (opening === "done" ? " done" : opening ? "" : " hidden");
    if (opening === "reading") { box.innerHTML = ""; return drawReading(); }
    if (opening === "failed") {
      box.innerHTML = '<div class="notice warn">Citrello couldn\'t read this document. You can still cite. <button class="link" id="opRetry">Try again</button></div>';
      $("opRetry").onclick = openDocument;
      return;
    }
    if (opening === "found") return drawFound(p);
    if (opening === "result") return drawResult();
    if (opening === "done") return drawDone(p);
    box.innerHTML = "";
  }
  // Before the text changes: what will happen, and to whom it matters
  function drawFound(p) {
    const fix = fixesNow(), other = p.citations, tick = canTrackChanges(), fresh = newKeys().length, project = docName();
    $("opening").innerHTML = `<div class="dcard"><h2>${fix.n ? `Fix ${fix.n === 1 ? "it" : `${fix.n} things`} in this document` : "Edit the citations here"}</h2>` +
      '<ul class="will">' + (fix.n ? `<li>${fix.todo}</li>` : "") +
      (other ? `<li>${other === 1 ? "The citation becomes a Citrello citation" : `${other} citations become Citrello citations`}, so you can edit ${other === 1 ? "it" : "them"} and change the style here</li>` : "") +
      `<li>${docHasList || p.bibliography ? "The reference list is updated" : "The reference list is made from the citations"}</li></ul>` +
      (tick ? '<label class="tick"><input type="checkbox" id="opTrack" checked><span><b>Track the changes</b><span class="small">Accept or reject them in Word\'s Review tab</span></span></label>' : "") +
      (fresh ? `<label class="tick"><input type="checkbox" id="opLib"><span><b>Also add its papers to my library</b><span class="small">${many(fresh, "paper")}${project ? `, in the project “${esc(project)}”` : ""}${leftOut()}</span></span></label>` : "") +
      (other ? '<p class="small">Does someone else edit it with another reference manager? Their program won\'t recognise these citations any more. Work on a copy, or go back.</p>' : "") +
      `<div class="wide"><button class="primary" id="opGo">${fix.n ? (fix.n === 1 ? "Fix it" : "Fix them") : "Make them editable"}</button><button id="opLater">Back</button></div></div>`;
    $("opGo").onclick = () => bringIn(!!($("opTrack") && $("opTrack").checked), !!($("opLib") && $("opLib").checked));
    $("opLater").onclick = () => { opening = "result"; drawOpening(); drawTip(); };
  }
  const canTrackChanges = () => !!(Office.context.requirements && Office.context.requirements.isSetSupported("WordApi", "1.4"));
  function askFix() {
    if (current) leftCitation = current.payload.citationID;
    opening = "found"; drawOpening(); drawTip(); go("home");
  }
  function docName() {  // the document's file name: the project its papers go to
    let u = "";
    try { u = Office.context.document.url || ""; } catch {}
    u = u.split(/[?#]/)[0].split(/[\\/]/).pop();
    try { u = decodeURIComponent(u); } catch {}
    return /\.do[ct]x?m?$/i.test(u) ? u.replace(/\.\w+$/, "").trim().slice(0, 120) : "";
  }
  async function addPapers(keys, project) {
    if (!demo) await pullLibrary(true);  // the newest library first: this one goes back to the cloud copy
    const r = await post("/api/word-addin/add-papers", { id: docCheck, ...(keys ? { keys } : {}), project: project || "" });
    for (const [old, key] of Object.entries(r.keys)) {  // in the library by now, under another key
      docPlan.papers[key] = docPlan.papers[old]; delete docPlan.papers[old];
      docPlan.paragraphs.forEach((t) => t.cites.forEach((c) => c.items.forEach((ci) => { if (ci.id === old) ci.id = key; })));
      if (keys) keys = keys.map((k) => (k === old ? key : k));
    }
    Object.entries(docPlan.papers).forEach(([k, x]) => { if (!keys || keys.includes(k)) x.lib = true; });
    libChanged = true;
    pushLibrary().catch(() => { libChanged = true; });
    search();
    return r.added;
  }
  async function bringIn(tracked, lib) {  // this document; its papers go to the library only when that was ticked
    const fix = fixesNow(), other = docPlan.citations;
    opening = "busy"; drawOpening(); say("");
    $("opening").innerHTML = `<h2>${fix.n ? "Fixing your document" : "Making the citations editable"}</h2><div id="opStep"></div>`;
    const step = (t) => { $("opStep").innerHTML = spin(t); };
    let stopTour = () => {};
    if (other) try { stopTour = window.citrelloTour($("opening")); } catch { /* the work goes on without it */ }
    const out = { done: 0, missing: 0, fix };
    try {
      if (lib) { step("Adding the papers to your library…"); out.added = await addPapers(newKeys(), docName()); }
      if (other) Object.assign(out, await convertDoc(tracked, step));
      if (!other || Object.keys((docFixes || {}).changes || {}).length) {
        step("Correcting the references…");
        const r = await fixDoc(tracked);
        out.addedList = out.addedList || r.addedList; out.tracked = out.tracked || r.tracked;
      } else docFixes = { changes: {} };
      broughtIn = out; opening = "done";
    } catch (e) {
      docBusy = false; opening = "found";
      say("Couldn't finish: " + e.message);
    }
    stopTour();
    renderDoc(); drawOpening(); drawTip();
    stayHome = true;  // the result shows, also when the cursor is in a citation
    await updateContext().catch(() => {});
    if (opening === "done") getTexts().catch(() => {});  // on its own time: citing goes on meanwhile
  }
  function drawDone(p) {
    const r = broughtIn || {}, left = p.unmatched || [], groups = byKind((i) => i.un), need = groups.reduce((a, g) => a + g.at.length, 0);
    const did = [...((r.fix && r.fix.did) || []), r.done && `${many(r.done, "citation")} can now be edited here`, r.added && `${many(r.added, "paper")} added to your library`,
      r.addedList && "Reference list added at the end", r.tracked && "Changes tracked: accept or reject them in Word's Review tab"].filter(Boolean);
    $("opening").innerHTML = '<button class="x" id="opClose" title="Close" aria-label="Close">✕</button>' +
      `<h2>${r.fix && r.fix.n ? "Fixed" : "Ready to edit here"}</h2><ul class="will">${did.map((t) => `<li>${t}</li>`).join("")}</ul>` +
      (r.missing ? `<div class="notice warn"><b>${many(r.missing, "citation wasn't", "citations weren't")} changed.</b> Citrello couldn't match ${r.missing === 1 ? "it" : "them"} to the text in Word. ` +
        `Your text is as it was, but a paper cited only there is missing from the reference list. <button class="link" id="opAgain">Try again</button></div>` +
        (r.lost || []).map((u, i) => `<div class="line"><div><b>${esc(u.text)}</b><span class="small">…${esc(u.before.slice(-45))}</span></div><button data-lost="${i}">Show me</button></div>`).join("") : "") +
      (left.length ? `<h3>${many(left.length, "citation needs", "citations need")} you</h3>` + left.map((u, i) =>
        `<div class="line"><div><b>${esc(u.text)}</b><span class="small">${esc(u.why)}</span></div><button data-need="${i}">${/;/.test(u.text) ? "Show me" : "Find it"}</button></div>`).join("") : "") +
      (need ? `<h3>${need} ${left.length ? "more " : ""}to check</h3>${kindsHtml(groups)}<button class="link small" id="opSee">See ${need === 1 ? "the details" : `all ${docIssues.length}`}</button>` : "") +
      addAllHtml("opSave") + '<div id="opTexts"></div>';
    drawTexts();
    if ($("opSave")) $("opSave").onclick = saveItsPapers;
    wireKinds($("opening"), groups);
    if ($("opSee")) $("opSee").onclick = () => go("doc");
    $("opClose").onclick = () => { opening = null; fixing = null; drawOpening(); drawTip(); };
    if ($("opAgain")) $("opAgain").onclick = openDocument;
    $("opening").querySelectorAll("[data-lost]").forEach((b) => { b.onclick = () => showLost(r.lost[+b.dataset.lost]).catch(() => say("Word couldn't go to it.")); });
    $("opening").querySelectorAll("[data-need]").forEach((b) => { b.onclick = () => findFor(left[+b.dataset.need]).catch(() => say("Word couldn't go to it.")); });
  }
  // The papers' full texts, which claim checks read: free copies are looked for one paper at a time, in the background;
  // the rest open in the person's browser, with their own access (the web app and the extension), and come back here.
  let texts = null;  // { state: "looking" | "ready" | "waiting", at, all, have, left: [keys] }
  async function getTexts() {
    if (demo || !session || !session.signed_in) return;
    const job = docCheck, keys = Object.keys(docPlan.papers).filter((k) => docPlan.papers[k].lib);
    if (!keys.length) return;
    texts = { state: "looking", at: 0, all: keys.length, have: 0, left: [] };
    for (const key of keys) {
      while (claimBusy) await new Promise((r) => setTimeout(r, 1000));  // a claim being checked goes first
      if (job !== docCheck || !docPlan) return;  // another check of the document started
      texts.at++; drawTexts();
      let status = "none";
      try {
        const t = await post("/api/word-addin/paper-text", { key, csl: docPlan.papers[key].csl });
        if (t.changed) libChanged = true;
        status = t.status;
      } catch {}
      if (status === "text") texts.have++; else texts.left.push(key);
    }
    texts.state = "ready";
    drawTexts();
    if (libChanged) await pushLibrary().catch(() => { libChanged = true; });
  }
  function textsLine() {  // [what's there, the button]
    const n = texts.left.length;
    if (texts.state === "looking") return [`Looking for free copies: ${texts.at} of ${texts.all}`, ""];
    if (texts.state === "waiting") return [`Waiting for ${many(n, "paper")} from your browser`, "Stop"];
    return n ? [`${n} of ${many(texts.all, "paper")} ${n === 1 ? "has" : "have"} none yet. Get ${n === 1 ? "it" : "them"} with your access`, "Get"] : ["✓ Every paper has one", ""];
  }
  function drawTexts() {
    const box = $("opTexts");
    if (!box || !texts) return;
    const [text, button] = textsLine();
    box.innerHTML = `<div class="line"><div><b>Full texts for claim checks</b><span class="small">${text}</span></div>${button ? `<button id="opTextsGo">${button}</button>` : ""}</div>`;
    if (button) $("opTextsGo").onclick = () => {
      if (texts.state === "waiting") { texts.state = "ready"; return drawTexts(); }
      textsWithAccess().catch((e) => { texts.state = "ready"; drawTexts(); say(e.message); });
    };
  }
  async function textsWithAccess() {
    const mine = texts, until = Date.now() + 30 * 60 * 1000;
    mine.state = "waiting"; drawTexts();
    libChanged = true;
    await pushLibrary();  // the web app finds the papers in the cloud copy
    openOutside(fetchUrl(mine.left));
    while (mine === texts && mine.state === "waiting" && mine.left.length && Date.now() < until) {
      await new Promise((r) => setTimeout(r, 8000));
      if (mine !== texts || mine.state !== "waiting") return;
      await pullLibrary(true);
      const left = [];
      for (const key of mine.left) if ((await post("/api/word-addin/paper-text", { key, csl: {}, search: false })).status !== "text") left.push(key);
      mine.have += mine.left.length - left.length; mine.left = left;
      drawTexts();
    }
    if (mine.state === "waiting") mine.state = "ready";
    drawTexts();
  }
  const fetchUrl = (keys) => `${location.origin}/app/?word_fetch=${encodeURIComponent(keys.join(","))}` + (bridgeParam ? `&bridge=${encodeURIComponent(bridgeParam)}` : "");

  // a typed citation Citrello couldn't match: it's selected in the text, and the paper picked in the search takes its place
  async function showLost(u) {
    await Word.run(async (ctx) => {
      const all = [u.before.slice(-40).trim(), u.text].filter(Boolean).map((t) => { const h = ctx.document.body.search(t.slice(0, 250), { matchCase: true }); h.load("items"); return h; });
      await ctx.sync();
      const hit = all.map((h) => h.items[0]).find(Boolean);
      if (hit) hit.select(); else say("Word couldn't find it. Search your document for " + u.text + ".");
      await ctx.sync();
    });
  }
  async function findFor(u) {
    let there = false;
    await Word.run(async (ctx) => {
      const hits = ctx.document.body.search(u.text.slice(0, 250), { matchCase: true });
      hits.load("items");
      await ctx.sync();
      if (hits.items.length) { hits.items[0].select(); there = true; }
      await ctx.sync();
    });
    if (!there) return say("Citrello couldn't find it in the text. Was the document edited since?");
    if (/;/.test(u.text)) return;
    fixing = u;
    $("q").value = u.q || "";
    await search();
    say(`Pick the paper: it takes the place of ${u.text}.`);
  }

  async function checkDocument(opened) {
    if (docBusy) return;
    docBusy = true; docPlan = docReport = null; docProblems = 0;
    drawTip();
    docSay('<p class="small"><span class="spinner"></span>Reading this document…</p>');
    try {
      const file = await readFile();
      const started = await api("POST", "/api/doccheck", file, { "X-Filename": "document.docx", "X-Look": "1" });
      docCheck = started.id;
      let st = await get("/api/doccheck/" + docCheck);  // answered once the check has run
      while (st.state === "checking") { await new Promise((r) => setTimeout(r, 1000)); st = await get("/api/doccheck/" + docCheck); }
      if (st.state === "error") {
        docBusy = false;
        if (opening === "reading") { opening = /No references found/.test(st.error || "") ? null : "failed"; drawOpening(); }
        if (/No references found/.test(st.error || "")) return void (docSay('<p class="small muted">No citations in this document yet. Cite from your library, or press Check again after adding some.</p><div class="row"><button class="link" id="docAgain">Check again</button></div>'), wireAgain());
        return docSay(esc(st.error), "err");
      }
      docReport = st.report;
      docPlan = await post("/api/word-addin/plan", { id: docCheck });
      docFixes = await post("/api/word-addin/fixes", { id: docCheck });   // for citations that are Citrello's already
      docNotes = (await post("/api/word-addin/notes", { id: docCheck })).notes;  // what only the writer can fix
    } finally { docBusy = false; }
    renderDoc();
    if (opened) { opening = "result"; drawOpening(); drawTip(); }
  }
  // what converting fixes by itself: duplicates become one reference, the reference list is rebuilt from the citations
  const FIXED_BY_CONVERTING = /listed more than once|reference list has \d+ entries|Refresh the bibliography|No reference list|Listed twice|^Title differs|^Authors differ|^Year differs|was not found; the paper was found by its title/i;
  let docIssues = [], docListFix = false;
  function noteAt(text) {  // where a citation mistake is in the text (docconvert.notes says), when known
    const n = docNotes.find((x) => x.text.includes(text));
    if (n && n.at.kind === "search") return n.at;
    const m = /\[@([^\]]+)\]/.exec(text);
    return m ? { kind: "search", text: "[@" + m[1] } : null;
  }
  async function showIssue(issue) {  // selects it in the document: the citation, else the reference's entry in the list
    let found = false;
    await Word.run(async (ctx) => {
      const at = issue.at;
      let range = null;
      if (at.ref) {
        const { cits } = await readCitations(ctx);
        const key = (paperOf(at.number) || [])[0];
        const hit = cits.find(({ p }) => p.citationItems.some((ci) => (at.id && ci.id === at.id) || (key && ci.id === key) ||
          (at.doi && String((ci.itemData || {}).DOI || "").toLowerCase() === at.doi.toLowerCase())));
        if (hit) range = hit.cc.getRange("Content");
        const c = !hit && key && docPlan.paragraphs.flatMap((t) => t.cites || []).find((x) => x.items.some((ci) => ci.id === key));
        if (c) {  // a citation that isn't Citrello's: by its text
          const hits = ctx.document.body.search(c.text.slice(0, 250), { matchCase: true });
          hits.load("items");
          await ctx.sync();
          range = hits.items[0] || null;
        }
      }
      const text = at.ref ? at.raw.replace(/^\s*\[?\d+[\].]?\s*/, "").slice(0, 60).trim() : at.text.slice(0, 200);
      if (!range && text) {
        const hits = ctx.document.body.search(text, { matchCase: true });
        hits.load("items");
        await ctx.sync();
        range = hits.items[0] || null;
      }
      if (range) { range.select(); found = true; }
      await ctx.sync();
    });
    if (!found) say("Citrello couldn't find it in the text. Was the document edited since the check?");
    return found;
  }
  const cutTitle = (t) => { t = titleText(t || ""); return t.length > 45 ? t.slice(0, 44).trim() + "…" : t; };
  function problemsHtml() {
    const r = docReport, converted = docPlan && docPlan.converted;
    docListFix = false;
    const keep = (text) => {  // what a click on Fix takes care of isn't the person's job (before it: "Citrello can fix")
      if (!FIXED_BY_CONVERTING.test(text)) return true;
      if (!converted && /reference list|bibliography/i.test(text)) docListFix = true;
      return false;
    };
    const markers = (docPlan.unmatched || []).filter((u) => u.text.startsWith("[@"));  // one line each, not one for all
    const issues = markers.map((u) => ({ level: "problem", kind: "nocite", text: `${u.text}: ${u.why}`, un: u, at: { kind: "search", text: u.text } }));
    issues.push(...r.citation_issues.filter((i) => i.level !== "info" && keep(i.text) && !(markers.length && i.text.startsWith("Markers for"))).map((i) => {
      const un = /^(NOT CONVERTED|Citation )/.test(i.text) && (docPlan.unmatched || []).find((u) => i.text.includes(u.text));  // typed, no paper matched
      const text = un ? `${un.text}: ${un.why}` : i.text.replace(/Refresh the bibliography in .*$/, "Update the reference list.");
      return { level: i.level, kind: un ? "nocite" : kindOf(i.text), text, un: un || null, at: un ? { kind: "search", text: un.text } : noteAt(i.text) };
    }));
    for (const ref of r.refs) {
      if (ref.reliability !== "problem" && ref.reliability !== "check") continue;
      const left = (ref.checks || []).filter((c) => keep(c.text) && !/^(Web page \/ grey|No DOI$)/.test(c.text) && (r.online || !/^Could not be checked online/.test(c.text))
        && !(ref.web_page && /^No (date|author)/.test(c.text)));  // (nothing to do about that: it was looked for)
      if (!left.length && (ref.checks || []).length) continue;
      const what = left.map((c) => c.text.replace(/([^.!?)])$/, "$1.")).join(" ");
      const web = (ref.checks || []).some((c) => /^Web page/.test(c.text)) && !/may not exist/.test(what);  // no publisher's record to find
      issues.push({ level: ref.reliability, kind: web && kindOf(what) === "notfound" ? "web" : kindOf(what), number: ref.number, cited: ref.cited !== false, text: `[${ref.number}] ${ref.authors || cutTitle(ref.title)}${ref.year ? " (" + ref.year + ")" : ""}: ${what || titleText(ref.title)}`,
        at: { ref: true, number: ref.number, id: ref.manager_id, doi: (ref.csl || {}).DOI || ref.doi || "", raw: ref.raw || "" } });
    }
    const online = r.online ? "" : '<p class="small muted">Couldn\'t check the references online (no internet?): only the document itself was checked.</p>';
    docProblems = issues.length; docIssues = issues;
    if (!issues.length && !converted && fixesNow().n) return online;
    if (!issues.length) return `<p class="small" style="color:var(--ok)">✓ No problems found in the ${r.references} references${r.online ? " (checked online)" : ""}.</p>` + online;
    const n = issues.length;
    return `<p class="big"><b>${many(n, "thing")} to check</b></p>` + byKind().map((g) =>
      `<details class="kg k-${g.k[1]}" ${n <= 6 || g.k[0] === "notfound" ? "open" : ""}><summary>${kindHead(g)}</summary>` +
      (g.k[0] === "notfound" ? '<p class="small muted">Each may be a thesis, a book, or a paper that doesn\'t exist. Make sure it\'s real, or cite another one.</p>' : "") +
      `<ul class="issues">` + g.at.map((k) => { const i = issues[k];
        return `<li>${esc(i.text)}<span class="acts">${i.at ? `<button class="link" data-where="${k}">Show me</button>` : ""}${g.k[0] === "notfound" && i.cited && !demo ? `<button class="link" data-find="${k}">Find another (${findCost()} credits)</button>` : ""}</span></li>`; }).join("") + "</ul></details>").join("") + online;
  }
  function renderDoc(done) {
    const p = docPlan;
    if (!p) return;
    let html = "";
    if (done) html += `<div class="notice ok">${done}</div>`;
    const issuesHtml = problemsHtml(), fix = p.converted ? { n: 0 } : fixesNow();  // (reads what is fixable first)
    if (fix.n) {
      html += `<p class="big"><b>Citrello can fix ${many(fix.n, "thing")}.</b> ${fix.todo}.</p><div class="row"><button class="primary" id="docFix">${fix.n === 1 ? "Fix it" : "Fix them"}</button></div>` +
        ((docFixes.list || []).length ? `<ul class="fixlist">${docFixes.list.map((x) => `<li><b>${esc(x.paper)}</b><span class="small">${esc(x.what)}</span></li>`).join("")}</ul>` : "");
    } else if (p.citations) {
      html += `<p class="big"><b>${p.citations === 1 ? "1 citation" : `${p.citations} citations`} can't be edited here yet.</b> Checking ${p.citations === 1 ? "it" : "them"} works already.</p>` +
        `<div class="row"><button class="primary" id="docConvert">Make ${p.citations === 1 ? "it" : "them"} editable</button></div>`;
    } else if (p.already) {
      html += `<p class="small">All ${p.already} citation${p.already === 1 ? "" : "s"} can be edited here.</p>`;
    }
    html += addAllHtml("docSave") + issuesHtml;
    if (docNotes.length && !p.citations) html += `<div class="row"><button id="docNotes">Add them as Word comments</button></div>`;
    html += '<div class="row"><button class="link" id="docAgain">Check again</button></div>';
    docSay(html);
    if ($("docConvert")) $("docConvert").onclick = askFix;
    wireAgain();
    $("docBody").querySelectorAll("[data-where]").forEach((b) => { b.onclick = () => showIssue(docIssues[+b.dataset.where]).catch(() => say("Word couldn't go to it.")); });
    $("docBody").querySelectorAll("[data-find]").forEach((b) => { b.onclick = () => openIssue(docIssues[+b.dataset.find], true).catch(() => say("Word couldn't go to it.")); });
    if (opening === "result") drawOpening();  // fixed, or checked again: the card says what is left
    drawTip();
    if ($("docFix")) $("docFix").onclick = askFix;
    if ($("docSave")) $("docSave").onclick = saveItsPapers;
    if ($("docNotes")) $("docNotes").onclick = () => notesDoc().catch((e) => { docBusy = false; renderDoc(); say("Couldn't add the comments: " + e.message); });
  }

  // No reference list in the document: one at the end, under a "References" heading (as a tracked change when on)
  async function ensureBibliography(ctx) {
    const { cits, bibs } = await readCitations(ctx);
    if (bibs.length || !cits.length) return false;
    const body = ctx.document.body;
    const h = body.insertParagraph("References", "End");
    h.styleBuiltIn = "Heading1";
    const cc = body.insertParagraph("", "End").insertContentControl();
    cc.tag = BIB;
    cc.title = "Citrello reference list";
    cc.insertText("[reference list]", "Replace");
    await ctx.sync();
    return true;
  }

  // Fix them (citations that are Citrello's already): each citation's papers get the details checked online, the same
  // paper listed twice becomes one, then everything is restyled (and the list rebuilt) with Track Changes on
  async function fixDoc(track) {
    if (docBusy || !docFixes) throw new Error("Citrello is still reading the document.");
    docBusy = true;
    const canTrack = canTrackChanges();
    const changes = docFixes.changes || {};
    let original = null, citations = 0, addedList = false;
    docSay('<p class="small"><span class="spinner"></span>Fixing…</p>');
    try {
      await Word.run(async (ctx) => {
        const doc = ctx.document;
        if (canTrack) { doc.load("changeTrackingMode"); await ctx.sync(); original = doc.changeTrackingMode; }
        const { cits } = await readCitations(ctx);
        for (const { cc, p } of cits) {
          let changed = false;
          const seen = new Set(), items = [];
          for (const ci of p.citationItems) {
            const ch = changes[ci.id];
            const next = ch ? { ...ci, id: ch.into, itemData: ch.csl } : ci;
            if (ch) changed = true;
            if (seen.has(next.id)) { changed = true; continue; }  // merged into a paper already in this citation
            seen.add(next.id); items.push(next);
          }
          if (changed) { p.citationItems = items; cc.tag = TAG + b64(p); citations++; }
        }
        if (canTrack && track) doc.changeTrackingMode = "TrackAll";
        await ctx.sync();
        addedList = await ensureBibliography(ctx);
      });
      await refresh();  // the visible changes: citations and the reference list, tracked
    } finally {
      if (canTrack && original !== null) await Word.run(async (ctx) => { ctx.document.changeTrackingMode = original; await ctx.sync(); }).catch(() => {});
      docBusy = false;
    }
    docFixes = { changes: {} };
    docPlan = { ...docPlan, converted: true };
    return { citations, addedList, tracked: canTrack && track };
  }

  // What only the writer can fix, as Word comments next to each problem (a retracted paper on its citations, a typed
  // [7] with no reference 7, a paper missing from the library...), so they're easy to find in the text
  async function notesDoc() {
    if (docBusy || !docNotes.length) return;
    if (!(Office.context.requirements && Office.context.requirements.isSetSupported("WordApi", "1.4"))) {
      return say("This version of Word can't add comments from add-ins. Update Word, or see the list above.");
    }
    docBusy = true;
    let added = 0, unplaced = 0, already = 0;
    try {
      await Word.run(async (ctx) => {
        const body = ctx.document.body;
        const existing = body.getComments();
        existing.load("items/content");
        const { cits, bibs } = await readCitations(ctx);
        const have = new Set(existing.items.map((c) => (c.content || "").trim()));
        for (const n of docNotes) {
          if (have.has(n.text.trim())) { already++; continue; }
          let ranges = [];
          if (n.at.kind === "citation") ranges = cits.filter(({ p }) => p.citationItems.some((ci) => ci.id === n.at.key)).map(({ cc }) => cc.getRange("Whole"));
          else if (n.at.kind === "bibliography") ranges = bibs.slice(0, 1).map((cc) => cc.getRange("Whole"));
          else if (n.at.kind === "search" && n.at.text) {
            const hits = body.search(n.at.text.slice(0, 250), { matchCase: true });
            hits.load("items");
            await ctx.sync();
            ranges = hits.items.slice(0, 3);
          }
          if (!ranges.length) { unplaced++; continue; }
          ranges.forEach((r) => r.insertComment(n.text));
          added++;
        }
        await ctx.sync();
      });
    } finally { docBusy = false; }
    renderDoc(`${added ? `Added ${added} comment${added === 1 ? "" : "s"} in the text: in Word, Review → Next goes through them.` : "No new comments."}` +
      (already ? ` ${already} ${already === 1 ? "was" : "were"} there already.` : "") +
      (unplaced ? ` ${unplaced} couldn't be placed in the text (see the list).` : ""));
  }

  async function convertDoc(tracked, step) {
    if (docBusy || !docPlan) throw new Error("Citrello is still reading the document.");
    docBusy = true;
    track("word_convert");
    const canTrack = !!(Office.context.requirements && Office.context.requirements.isSetSupported("WordApi", "1.4"));
    let original = null, done = 0, missing = 0, addedList = false;
    const lost = [];  // the citations left as they were: {text, before}
    step("Making the citations Citrello's…");
    try {
      await Word.run(async (ctx) => {
        const doc = ctx.document;
        if (canTrack) {  // the conversion itself changes no text: not tracked
          doc.load("changeTrackingMode"); await ctx.sync();
          original = doc.changeTrackingMode;
          doc.changeTrackingMode = "Off"; await ctx.sync();
        }
        const paras = doc.body.paragraphs;
        paras.load("items/text"); await ctx.sync();
        const bySig = new Map();
        paras.items.forEach((p) => { const k = sigOf(p.text); if (!bySig.has(k)) bySig.set(k, []); bySig.get(k).push(p); });
        const exact = (t) => t && (bySig.get(t.sig) || [])[t.nth];
        // Word's text of a paragraph can differ from the file's (an equation, a tracked deletion...): then the words
        // next to one of its citations say which one it is, when only one paragraph has them
        const taken = new Set(docPlan.paragraphs.map(exact).filter(Boolean));
        const free = paras.items.filter((p) => !taken.has(p)).map((p) => ({ p, sig: sigOf(p.text) }));
        const byWords = (t) => {
          for (const w of [60, 40, 25]) for (const c of t.cites || []) for (const words of [t.sig.slice(Math.max(0, c.s - w), c.s), t.sig.slice(c.e, c.e + w)]) {
            if (words.length < w) continue;
            const hits = free.filter((f) => f.sig.includes(words));
            if (hits.length === 1) { free.splice(free.indexOf(hits[0]), 1); return hits[0].p; }
          }
        };
        const find = (t) => exact(t) || (t && t.cites ? byWords(t) : undefined);
        const bib = docPlan.bibliography;  // the reference list: wrapped as it is, rewritten in the style below
        if (bib && bib.kind === "paragraphs") {
          const a = find(bib.first), b = find(bib.last);
          if (a && b) { const cc = a.getRange("Whole").expandTo(b.getRange("Whole")).insertContentControl(); cc.tag = BIB; cc.title = "Citrello reference list"; }
        } else if (bib && bib.kind === "cc") {
          const ccs = doc.contentControls; ccs.load("items/tag"); await ctx.sync();
          ccs.items.filter((c) => (c.tag || "").toUpperCase().startsWith(bib.tag)).forEach((c) => { c.tag = BIB; c.title = "Citrello reference list"; });
        }
        await ctx.sync();
        // Each wait for Word takes long, so paragraphs go in groups. A group Word refuses (too large) goes one by one.
        const written = new Set();
        const together = async (list, fn) => {
          try { const out = list.map(fn); await ctx.sync(); return out; } catch (e) {
            if (list.length === 1) throw e;
            const out = [];
            for (const x of list) { out.push(fn(x)); await ctx.sync(); written.add(x); }
            return out;
          }
        };
        const todo = [];
        for (const t of docPlan.paragraphs) { const p = find(t); if (p) todo.push({ p, t }); else { missing += t.count; lost.push(...(t.cites || [])); } }
        for (let i = 0; i < todo.length; i += 10) {
          const group = todo.slice(i, i + 10), read = await together(group, (x) => x.p.getOoxml());
          let put = [], size = 0;
          const write = async () => {
            const into = (x) => x.p.getRange("Content").insertOoxml(x.ooxml, "Replace");
            try { if (put.length) await together(put, into); done += put.reduce((n, x) => n + x.count, 0); } catch {
              // Word refused one: the others still go in (it used to stop here, with half the citations changed)
              for (const x of put) {
                if (written.has(x)) { done += x.count; continue; }
                try { into(x); await ctx.sync(); done += x.count; } catch { missing += x.count; lost.push(...(x.t.cites || [])); }
              }
            }
            put = []; size = 0;
            step(`Making the citations Citrello's… ${done} of ${docPlan.citations}`);
          };
          for (let j = 0; j < group.length; j++) {
            const r = await post("/api/word-addin/convert", { id: docCheck, ooxml: read[j].value });
            if (r.count < group[j].t.count) {  // some of its citations look different in Word
              missing += group[j].t.count - r.count;
              if (!r.count) lost.push(...(group[j].t.cites || []));
            }
            if (!r.count) continue;
            if (size && size + r.ooxml.length > 2e6) await write();  // Word on the web takes 5 MB at a time
            put.push({ p: group[j].p, t: group[j].t, ooxml: r.ooxml, count: r.count }); size += r.ooxml.length;
          }
          await write();
        }
        step("Updating the citations and the reference list…");
        if (canTrack && tracked) { doc.changeTrackingMode = "TrackAll"; await ctx.sync(); }
        if (done) addedList = await ensureBibliography(ctx);
      });
      await refresh();  // every citation and the list in the chosen style: these are the visible (tracked) changes
    } finally {
      if (canTrack && original !== null) await Word.run(async (ctx) => { ctx.document.changeTrackingMode = original; await ctx.sync(); }).catch(() => {});
      docBusy = false;
    }
    docPlan = { ...docPlan, citations: 0, already: (docPlan.already || 0) + done, paragraphs: [], converted: true };
    return { done, missing, lost, addedList, tracked: canTrack && tracked && done > 0 };
  }

  // ---------- Claude checks the citation clicked, and finds another (credits: src/credits.js in the bridge) ----------
  // The papers' text comes from the library; when a paper has none, Citrello looks for a free copy online (it's kept
  // in the library, and the library goes back to the cloud copy so the web app has it too). Without a free copy the
  // writer can add the PDF. Claude reads the passages of each paper that matter for the sentence.
  let quota = null, claimShown = null, claimBusy = false, libChanged = false;
  const VERDICT = { supports: "✓ Supports it", partly: "≈ Partly supports it", contradicts: "✗ Says something different",
                    not_found: "? Doesn't seem to say it" };
  const cacheKey = (claim, keys) => "citrelloClaim:" + claim + "|" + keys.join(",");
  const cacheGet = (k) => { try { return JSON.parse(localStorage.getItem(k) || "null"); } catch { return null; } };
  const cacheSet = (k, v) => { try { localStorage.setItem(k, JSON.stringify(v)); } catch {} };
  async function bridgeAi(method, path, body) {
    if (!session || !session.signed_in) session = await get("/api/ai/session");
    const r = await fetch(session.bridge + path, { method, headers: { Authorization: "Bearer " + session.token,
      ...(body ? { "Content-Type": "application/json" } : {}) }, body: body ? JSON.stringify(body) : undefined });
    const d = await r.json().catch(() => ({}));
    if (d.quota) { quota = d.quota; showQuota(); }
    if (!r.ok) { const e = new Error(d.error_description || d.error || "Claude couldn't check this right now."); e.code = d.error; throw e; }
    return d;
  }
  async function loadQuota() { try { quota = await bridgeAi("GET", "/api/ai/quota"); showQuota(); } catch {} }
  function drawCredits() {
    const known = demo || !!quota;
    show("credits", known && (page === "home" || page === "cite"));
    const n = quota ? quota.credits || 0 : 0;
    const count = demo ? "100" : n.toLocaleString("en-GB");  // next to the logo there's room for the number only
    $("creditsText").textContent = page === "home" ? count : demo ? "100 free credits" : `${count} credit${n === 1 ? "" : "s"}`;
    $("credits").title = `${count} ${demo ? "free " : ""}credits for Claude's checks: see your plan`;
    $("credits").setAttribute("aria-label", `${count} credits. See your plan`);
    $("credits").classList.toggle("low", !demo && !!quota && n < 8);
    $("planName").textContent = !demo && quota && quota.plan ? `${quota.plan.name} plan` : "Free plan";
    $("planLeft").textContent = demo ? "100 free credits when you sign in" : quota ? `${n.toLocaleString("en-GB")} credits left` : "";
    $("quotaPro").textContent = demo ? "Sign in" : quota && quota.plan ? "Manage plan" : "Upgrade";
  }
  function showQuota() { if (quota) drawCredits(); }
  $("quotaPro").onclick = $("credits").onclick = () => (demo ? signInFromDemo() : showPro());
  // ----- plans: Student and Researcher, monthly or yearly, paid on Stripe's page in the browser -----
  let billing = null;
  const money = (p) => p ? (p.amount / 100).toLocaleString("en-GB", { style: "currency", currency: (p.currency || "gbp").toUpperCase(),
    minimumFractionDigits: p.amount % 100 ? 2 : 0 }) : "";
  function openOutside(url) {
    try {
      if (Office.context.ui && Office.context.ui.openBrowserWindow) Office.context.ui.openBrowserWindow(url);
      else window.open(url, "_blank", "noopener");
    } catch { window.open(url, "_blank", "noopener"); }
  }
  function drawPlans() {
    const every = (document.querySelector('input[name="planEvery"]:checked') || {}).value || "month";
    const b = billing || {};
    show("planEvery", !b.plan);
    if (b.plan) {
      const renew = new Date(b.plan.renews_at * 1000).toLocaleDateString("en-GB", { day: "numeric", month: "long" });
      $("planList").innerHTML = `<div class="plan"><b>${esc(b.plan.name)} plan</b> (${b.plan.interval === "year" ? "yearly" : "monthly"})<br>
        <span class="small">${b.plan.left.toLocaleString()} of ${b.plan.per_month.toLocaleString()} credits left this month · new credits on ${renew}</span></div>
        <div class="row"><button class="primary" id="planManage">Manage plan</button></div>
        <p class="small muted">Switch plan, change your card or cancel on Stripe's page.</p>`;
      $("planManage").onclick = () => manage().catch((e) => { $("planNote").textContent = e.message; });
      return;
    }
    const plans = b.plans || [];
    if (!b.billing || !plans.some((p) => p.prices && p.prices[every])) {
      $("planList").innerHTML = '<p class="small">Plans open soon. Until then, write to <a href="mailto:hello@citrello.app">hello@citrello.app</a> for more credits.</p>';
      return;
    }
    const who = { student: "For PhD and Master's students", researcher: "For researchers and supervisors who check more papers" };
    $("planList").innerHTML = plans.map((p) => {
      const price = p.prices[every];
      if (!price) return "";
      return `<div class="plan"><span class="price">${money(price)}<span class="small muted">/${every === "year" ? "year" : "month"}</span></span>
        <b>${esc(p.name)}</b><br><span class="small">${who[p.id] || ""}: ${p.credits_per_month.toLocaleString()} credits a month
        (about ${Math.floor(p.credits_per_month / 3).toLocaleString()} claim checks)</span>
        <div class="row"><button class="primary" data-plan="${esc(p.id)}">Choose ${esc(p.name)}</button></div></div>`;
    }).join("");
    $("planList").querySelectorAll("[data-plan]").forEach((x) => { x.onclick = () => buy(x.dataset.plan, every).catch((e) => { $("planNote").textContent = e.message; }); });
  }
  document.querySelectorAll('input[name="planEvery"]').forEach((r) => { r.onchange = drawPlans; });
  async function loadPlans() {
    try { billing = await bridgeAi("GET", "/api/billing"); } catch (e) { billing = { billing: false }; }
    drawPlans();
  }
  let planWatch = null;
  function watchBalance() {  // after Stripe's page: the new plan shows up by itself
    clearInterval(planWatch);
    const was = JSON.stringify(quota && quota.plan), until = Date.now() + 15 * 60 * 1000;
    planWatch = setInterval(async () => {
      if (Date.now() > until) return clearInterval(planWatch);
      await loadQuota();
      if (quota && JSON.stringify(quota.plan) !== was) {
        clearInterval(planWatch);
        if (page === "plans") loadPlans();
      }
    }, 5000);
  }
  async function buy(plan, interval) {
    $("planNote").textContent = "Opening Stripe's payment page…";
    const r = await bridgeAi("POST", "/api/billing/checkout", { plan, interval });
    openOutside(r.url);
    $("planNote").textContent = "Finish paying in your browser: your credits appear here by themselves.";
    watchBalance();
  }
  async function manage() {
    const r = await bridgeAi("POST", "/api/billing/portal");
    openOutside(r.url);
    $("planNote").textContent = "Changes you make on Stripe's page show up here by themselves.";
    watchBalance();
  }
  function showPro(lead) {
    $("proLead").textContent = lead || "Make sure every source says what you wrote.";
    $("planNote").textContent = 'Payment on Stripe\'s secure page (shown as "Sold through Link"). Cancel any time.';
    go("plans");
    $("planList").innerHTML = '<p class="small muted">Loading the plans…</p>';
    loadPlans();
  }
  const openSettings = (which) => openOutside(`${location.origin}/app/?connect=${which}`);
  $("connClaude").onclick = () => openSettings("claude");
  $("connChatgpt").onclick = () => openSettings("chatgpt");
  $("proLater").onclick = () => go(before);
  const claimSay = (html) => { $("claimOut").innerHTML = html; };
  const spin = (t) => `<p class="small"><span class="spinner"></span>${esc(t)}</p>`;
  const labelOf = (c) => {
    const a = (c.author || []).map((x) => x.family || x.literal).filter(Boolean);
    const y = (((c.issued || {})["date-parts"] || [[]])[0] || [])[0] || "";
    return `${a.length > 2 ? a[0] + " et al." : a.join(" & ") || (c.title || "").slice(0, 40)}${y ? " (" + y + ")" : ""}`;
  };

  let claimFor = null;  // the citation whose results are on screen (they stay while the cursor stays in it)
  function renderClaim() {
    showQuota();
    if (claimBusy) return;
    if (claimFor === current.payload.citationID) return;
    claimFor = current.payload.citationID;
    if (!claimShown) {  // checked before? (kept in this browser)
      const keys = current.payload.citationItems.map((ci) => ci.id);
      const hit = cacheGet(cacheKey(current.paragraph.slice(0, 400) + "@" + current.at, keys));
      claimShown = hit || null;
    }
    claimSay(claimShown ? claimHtml(claimShown) : "");
    wireClaim();
  }
  function claimHtml(r) {
    const missing = r.papers.filter((p) => p.status !== "text" && (p.doi || p.status === "abstract"));
    const access = missing.length ? `<div class="notice">${missing.length === 1 ? "One paper has" : `${missing.length} papers have`} no full text here.` +
      ` Citrello can open ${missing.length === 1 ? "it" : "them"} in your browser with your university or library access, then carry on here by itself.` +
      `<div class="row"><button class="primary" id="getAccess">Get ${missing.length === 1 ? "it" : "them"} with my access</button></div></div>` : "";
    return (r.claim ? `<p class="small muted">Checked: “${esc(r.claim)}”</p>` : "") + access + r.papers.map((p) => {
      const v = p.result;
      if (!v) {
        const why = p.status === "none" ? "No full text found online, so Claude can't check it." : "Not checked.";
        return `<div class="verdict none"><b>${esc(p.label)}: ${why}</b>` +
          `<div class="row"><button data-pdf="${esc(p.key)}">Add its PDF</button>${p.doi ? `<a class="small" href="https://doi.org/${esc(p.doi)}" target="_blank" rel="noopener">Open the paper</a>` : ""}</div></div>`;
      }
      return `<div class="verdict ${esc(v.verdict)}"><b>${esc(p.label)}: ${VERDICT[v.verdict] || esc(v.verdict)}</b>${esc(v.reason)}` +
        `${v.quote ? `<details><summary>More details</summary><q>${esc(v.quote)}</q><span class="small muted">From the paper's ${p.status === "abstract" ? "abstract" : "full text"}.</span></details>` : ""}</div>`;
    }).join("");
  }
  function wireClaim() {
    if ($("getAccess")) $("getAccess").onclick = () => getWithAccess().catch(claimFail);
    $("claimOut").querySelectorAll("[data-pdf]").forEach((b) => { b.onclick = () => pickPdf(b.dataset.pdf); });
    $("claimOut").querySelectorAll("[data-add]").forEach((b) => { b.onclick = () => { b.disabled = true; useFound(+b.dataset.add, b.dataset.how === "replace").catch(claimFail); }; });
  }

  $("claimCheck").onclick = () => checkClaim().catch((e) => { claimBusy = false; claimFail(e); });
  function claimFail(e) {
    if (e.code === "no_credits") { claimSay(`<div class="notice warn">${esc(e.message)}</div>`); showPro(e.message); }
    else claimSay(`<div class="notice err">${esc(e.message)}</div>`);
  }
  async function checkClaim() {
    if (!current || claimBusy) return;
    if (!session || !session.signed_in) return needAccount("Checking a claim with Claude");
    claimBusy = true;
    track("word_claim_check");
    const cit = current, items = cit.payload.citationItems;
    const need = items.length * ((quota && quota.costs && quota.costs.claim) || 3);
    if (quota && quota.credits < need) {
      claimBusy = false;
      return showPro(`Checking this citation needs ${need} credits and ${quota.credits} are left. Choose a plan to keep checking.`);
    }
    await pullLibrary(true);  // the newest library first (papers' text added elsewhere)
    const papers = [];
    for (let i = 0; i < items.length; i++) {  // one paper at a time: its text, found online if needed
      const ci = items[i], label = labelOf(ci.itemData || {});
      claimSay(spin(`Getting the text of ${label}${items.length > 1 ? ` (${i + 1} of ${items.length})` : ""}…`));
      const t = await post("/api/word-addin/paper-text", { key: ci.id, csl: ci.itemData });
      if (t.changed) libChanged = true;
      papers.push({ key: t.key, label, status: t.status, doi: t.doi });
    }
    const readable = papers.filter((p) => p.status !== "none");
    let claim = "";
    if (readable.length) {
      claimSay(spin("Claude is reading the papers…"));
      const ci = await post("/api/word-addin/claim-item", { paragraph: cit.paragraph, at: cit.at, keys: readable.map((p) => p.key) });
      claim = ci.claim;
      if (ci.item) {
        const res = await bridgeAi("POST", "/api/ai/judge", { items: [ci.item] });
        for (const r of res.results) { const p = papers.find((x) => x.key === r.paper); if (p) p.result = r; }
      }
    }
    claimShown = { claim, papers };
    cacheSet(cacheKey(cit.paragraph.slice(0, 400) + "@" + cit.at, items.map((x) => x.id)), claimShown);
    claimBusy = false;
    if (current && current.payload.citationID === cit.payload.citationID) { claimSay(claimHtml(claimShown)); wireClaim(); }
    if (libChanged) pushLibrary().catch(() => {});
  }

  // papers behind a paywall: the web app, in the person's own browser, opens them with the Citrello extension and
  // their access; the texts come back through the cloud copy, and the check carries on here by itself
  let waiting = null;
  async function getWithAccess() {  // the papers of the citation clicked
    const cit = current, r = claimShown;
    if (!cit || !r) return;
    const keys = r.papers.filter((p) => p.status !== "text").map((p) => p.key);
    await viaBrowser(keys, cit, () => { claimShown = null; return checkClaim(); });
  }
  // Open the web app in the person's browser for `keys`; when all their texts have come back through the cloud copy,
  // run `then` (only if the writer is still in citation `cit`). Shows the waiting message meanwhile.
  async function viaBrowser(keys, cit, then) {
    claimSay(spin("Saving the papers to your cloud copy…"));
    libChanged = true;
    await pushLibrary();  // the web app finds the papers in the cloud copy
    const url = fetchUrl(keys);
    try {
      if (Office.context.ui && Office.context.ui.openBrowserWindow) Office.context.ui.openBrowserWindow(url);
      else window.open(url, "_blank", "noopener");
    } catch { window.open(url, "_blank", "noopener"); }
    const started = Date.now(), here = () => current && current.payload.citationID === cit.payload.citationID;
    const me = waiting = { id: cit.payload.citationID, keys: [...keys] };
    const tick = async () => {
      if (waiting !== me) return;
      const left = me.keys.length;
      if (here()) claimSay(spin(`Waiting for ${left === 1 ? "1 paper" : `${left} papers`} from your browser…`) +
        `<p class="small muted">Citrello opened the web app in your browser: follow it there (sign in, the extension). This carries on by itself.` +
        ` <a href="${esc(url)}" target="_blank" rel="noopener">Open it again</a> · <button class="link" id="stopWait">Stop waiting</button></p>`);
      if ($("stopWait")) $("stopWait").onclick = () => { waiting = null; claimFor = null; renderClaim(); };
      await pullLibrary(true);
      const got = [];
      for (const key of me.keys) {
        const t = await post("/api/word-addin/paper-text", { key, csl: {}, search: false });
        if (t.status === "text") got.push(key);
      }
      me.keys = me.keys.filter((k) => !got.includes(k));
      if (!me.keys.length) { waiting = null; if (here()) await then(); return; }
      if (Date.now() - started > 20 * 60 * 1000) { waiting = null; claimFor = null; renderClaim(); return; }
      setTimeout(() => tick().catch(() => {}), 8000);
    };
    setTimeout(() => tick().catch(() => {}), 4000);
  }

  // a PDF from the writer's computer, for a paper Citrello couldn't find a free copy of
  let pdfFor = null;
  function pickPdf(key) { pdfFor = key; $("pdfPick").value = ""; $("pdfPick").click(); }
  $("pdfPick").onchange = async () => {
    const f = $("pdfPick").files[0];
    if (!f || !pdfFor) return;
    claimSay(spin("Reading the PDF…"));
    try {
      await api("POST", "/api/fulltext/attach", await f.arrayBuffer(), { "X-Key": encodeURIComponent(pdfFor) });
      libChanged = true;
      pushLibrary().catch(() => {});
      claimShown = null;
      await checkClaim();
    } catch (e) { claimBusy = false; claimFail(e); }
  };

  // ----- find another reference: the library first, then open-access papers read in full (/app/find.js) -----
  // (Never from a web search's snippets: every paper shown was read, and its exact words are quoted.)
  let found = { papers: [] };
  const foundFor = new Map();  // the sentence → what was found: asked again (say, after making the citations editable), it isn't paid twice
  const findMemo = new Map();  // the sentence → a search that was cut short: trying again carries on, without paying again
  const openKept = new Map();  // key → { doi, csl } of the open-access papers cited from here that aren't in the library
  $("findAnother").onclick = async () => {
    if (!session || !session.signed_in) return needAccount("Finding another reference with Claude");
    if (current && foundFor.size) {
      const claim = await claimOfCurrent().catch(() => ""), had = foundFor.get(claim);
      if (had) { foundFor.delete(claim); found = had; return drawFoundPapers(); }  // (asked once more: a new search)
    }
    const need = findCost();
    if (!quota || quota.credits < need) await loadQuota();  // just bought a plan?
    if (quota && quota.credits < need) return showPro(`Finding another reference needs ${need} credits and ${quota.credits} are left. Choose a plan to keep going.`);
    findPapers().catch(claimFail);
  };
  async function claimOfCurrent() {
    return (await post("/api/word-addin/claim-item", { paragraph: current.paragraph, at: current.at, keys: [] })).claim;
  }
  async function findPapers() {
    const cit = current, here = () => current && current.payload.citationID === cit.payload.citationID;
    const step = (t) => { if (here()) claimSay(spin(esc(t))); };
    step("Looking through your library…");
    const claim = await claimOfCurrent();
    if (!findMemo.has(claim)) findMemo.set(claim, {});
    const r = await window.citrelloFind({ claim, memo: findMemo.get(claim), post, bridge: session.bridge, step,
      exclude: cit.payload.citationItems.flatMap((c) => [c.id, (c.itemData || {}).DOI]).filter(Boolean),
      postPdf: (path, bytes, headers) => api("POST", path, bytes, headers), ai: (path, body) => bridgeAi("POST", path, body) });
    if (r.papers.length) foundFor.set(claim, r);
    if (!here()) return;
    if (!r.papers.length) return claimSay(`<div class="notice">${window.citrelloFindNone(r)}</div>`);
    found = r;
    drawFoundPapers();
  }
  function drawFoundPapers() {
    const out = missingIn(), several = current && current.payload.citationItems.length > 1;
    const instead = out.length && several ? `Use instead of ${out.map((ci) => who(nameYear(ci.itemData || {}))).join(", ")}` : "Use instead";
    claimSay(found.papers.map((r, i) => `<div class="verdict ${r.verdict}"><b>${esc(r.label)}: ${VERDICT[r.verdict]}</b>${titleHtml(r.title)}<br>${esc(r.reason)}` +
      `${r.quote ? `<q>${esc(r.quote)}</q>` : ""}<span class="small muted">${r.open ? "Open access" : "In your library"}, from the ${r.full_text ? "full text" : "abstract only"}` +
      `${r.open ? ` · <a href="https://doi.org/${esc(r.doi)}" target="_blank" rel="noopener">Open paper</a>` : ""}</span>` +
      (current && current.foreign ? "" : `<div class="row"><button data-add="${i}">Add to this citation</button><button data-add="${i}" data-how="replace">${instead}</button></div>`) + "</div>").join("") +
      (found.note ? `<p class="small muted">${esc(found.note)}</p>` : "") +
      (current && current.foreign ? '<p class="small muted">To use one of these here, make this document\'s citations editable first. What was found is kept: you won\'t pay again.</p><button id="foundEdit">Make them editable</button>' : ""));
    if ($("foundEdit")) $("foundEdit").onclick = askFix;
    wireClaim();
  }
  async function keepOpen(doi, library) {  // an open-access paper that was chosen: cited, or added to the library
    const r = await post("/api/sources/open-keep", { doi, library: !!library });
    if (r.in_library) openKept.delete(r.key); else openKept.set(r.key, { doi, csl: r.csl });
    libChanged = true;
    pushLibrary().catch(() => { libChanged = true; });
    return r.key;
  }
  async function useFound(i, replace) {
    const p = found.papers[i], key = p.open ? await keepOpen(p.doi) : p.key;
    const out = replace ? missingIn().map((ci) => ci.id) : [], card = opening;
    if (replace) await editCurrent((p) => { p.citationItems = p.citationItems.filter((ci) => out.length && !out.includes(ci.id)); });
    await citeHere([key], replace);
    if (!out.length) return;
    const gone = out.flatMap((k) => docPlan.papers[k].numbers || []);  // not in the document any more: nothing to check about it
    docReport.refs = docReport.refs.filter((x) => !gone.includes(x.number));
    docNotes = docNotes.filter((x) => !out.includes(x.at.key));
    if (card) opening = card;
    renderDoc(); drawOpening();
  }
  // add papers to the citation the cursor is in (or, when it was emptied to replace, a new one in its place)
  async function citeHere(keys) {
    await cite(keys);
    claimShown = null;
    claimSay('<div class="notice ok">Done. Press Check the claim to check the citation now.</div>');
  }

  // the library goes back to the cloud copy after the add-in changed it (papers' text, papers added)
  async function pushLibrary() {
    if (!libChanged || !session || !session.signed_in) return;
    libChanged = false;
    const b = await apiRaw("GET", "/api/web/cloud-bundle");
    const st = await get("/api/web/state");
    const r = await fetch(session.bridge + "/api/cloud", { method: "PUT", body: b.body, headers: {
      Authorization: "Bearer " + session.token, "Content-Type": "application/gzip", "X-Items": b.headers["X-Items"] || "0",
      "X-Texts": b.headers["X-Texts"] || "0", "X-Device": st.cloud_device } });
    if (!r.ok) { libChanged = true; return; }
    await post("/api/web/cloud-saved", { stamp: b.headers["X-Stamp"] });
  }

  // ---------- start ----------
  Office.onReady(async (info) => {
    if (info.host && info.host !== Office.HostType.Word) {
      $("loadingText").textContent = "Citrello's add-in works in Word."; return;
    }
    startEngine();
    try { await ready; } catch { return; }
    show("loading", false);
    track("word_open");
    get("/api/status").then((st) => { $("usageStats").checked = !!st.usage_stats; }).catch(() => {});
    $("usageStats").onchange = () => post("/api/config", { usage_stats: $("usageStats").checked ? "on" : "off" }).catch(() => {});
    Office.context.document.addHandlerAsync(Office.EventType.DocumentSelectionChanged, onSelection);
    session = await get("/api/ai/session");
    if (session.signed_in) await openMain();
    else show("signin", true);
  });
})();
