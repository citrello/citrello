// The extension's fetch page: visits the papers Citrello asked for in background tabs, with the person's own access,
// takes their text and hands it to the Citrello tab, which keeps only the text. Up to three at once, but never two
// from the same publisher, and each publisher gets a pause between its papers (publishers block fast downloading).
// It never stops to wait for the person: people start hundreds of papers and come back hours later. A site that asks
// "are you a person?" or where their library access isn't working has its papers set aside ("Needs you"); the rest go
// on, and at the end those papers are listed by site, each with "Open the site" and "Get these".
/* global grabPaper, pdfFrom, clickAndFollow, isChallenge */
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
// waiting: through a worker, whose timers the browser doesn't slow down when this page is in the background (ticker.js)
const ticker = (() => { try { return new Worker(chrome.runtime.getURL("ticker.js")); } catch (e) { return null; } })();
const waiting = new Map();
let tickN = 0;
if (ticker) ticker.onmessage = (e) => { const r = waiting.get(e.data.id); waiting.delete(e.data.id); if (r) r(); };
const sleep = (ms) => new Promise((r) => {
  if (!ticker) return setTimeout(r, ms);
  const id = ++tickN; waiting.set(id, r); ticker.postMessage({ id, ms });
});
const paperLimit = () => (job && job.testFast ? 50000 : 5 * 60 * 1000);  // one paper never holds its window longer
const PARALLEL = 3;
// The papers are read in windows of their own: one small window per paper being read at once, opened unfocused at the
// start, each with a single tab that goes from paper to paper (holder.html between them). A tab that is the only one
// in its window is never put to sleep (Edge's "sleeping tabs" freeze background tabs, and a frozen tab never answers),
// and as no tab is ever created or switched to there, the windows don't jump in front of the person's work.
const slots = [];                  // per worker: {win, tab}
const HOLDER = chrome.runtime.getURL("holder.html");
async function slotTab(n) {
  const s = slots[n];
  if (s && await chrome.tabs.get(s.tab).catch(() => null)) return s.tab;
  const w = await chrome.windows.create({ url: HOLDER, focused: false, type: "normal", width: 560, height: 640,
                                          left: 40 + 60 * n, top: 40 + 60 * n }).catch(() => null);
  if (!w) return null;
  const tab = w.tabs && w.tabs[0] ? w.tabs[0].id : (await chrome.tabs.query({ windowId: w.id }))[0].id;
  chrome.tabs.update(tab, { autoDiscardable: false }).catch(() => {});
  slots[n] = { win: w.id, tab };
  return tab;
}
// the slot's tab goes to a paper: wait until it has really left the page before (so settle() sees the new one)
async function goTo(tabId, url) {
  await chrome.tabs.update(tabId, { url });
  for (let k = 0; k < 40; k++) {
    const t = await chrome.tabs.get(tabId).catch(() => null);
    if (!t || t.status === "loading" || (t.url && !t.url.startsWith(HOLDER))) return;
    await sleep(100);
  }
}
function closePaperWindow() {
  for (const s of slots.splice(0)) if (s) chrome.windows.remove(s.win).catch(() => {});
}
// run a script in a paper's tab; a tab that doesn't answer (asleep, stuck) is given up on instead of waiting forever
async function exec(details, ms = 30000) {
  return Promise.race([chrome.scripting.executeScript(details),
    sleep(ms).then(() => { throw new Error("The page didn't answer (it may be asleep)."); })]);
}
let job = null, state = "idle", results = [], reports = [];
const checkTabs = {};               // paper index -> the tab showing its "are you human?" check
const slowHosts = new Set();        // sites that asked for a check: go slower there
const nextAt = {}, busy = new Set();  // per publisher: when its next paper may start, and whether one is running
const strikes = {};                 // publisher -> "are you a person?" checks met so far
const held = {};                    // publisher -> why its papers wait for the person: "check" or "signin"
const hostOf = {};                  // publisher -> the site it showed (for the "Needs you" list)
const STATUS = { ok: "Full text ✓", page: "Full text ✓", pdf: "Full text ✓ (PDF)", "no-access": "No access", captcha: "Needs you: check",
                 held: "Needs you: check", signin: "Needs you: sign in",
                 "not-paper": "Web page: nothing to read", "bad-doi": "DOI not found: check it",
                 book: "Book: add the chapters you cite as PDFs", "other-page": "Didn't reach the paper", failed: "Couldn't save",
                 error: "Didn't load", work: "Reading…", wait: "" };
// a publisher: the DOI's prefix (10.1016 = Elsevier, 10.1109 = IEEE…), or the site for a link
const pubOf = (p) => { if (p.doi) return p.doi.split("/")[0]; try { return new URL(p.url).hostname; } catch (e) { return "?"; } };

async function load() {
  ({ job } = await chrome.storage.local.get("job"));
  if (!job || !job.papers || !job.papers.length) {
    $("msg").innerHTML = `<div class="notice">Nothing to fetch. Start from Citrello: Full texts → Fetch the missing ones with my access.</div>`;
    $("start").disabled = true;
    return;
  }
  results = job.papers.map(() => "wait");
  render();
  if (job.auto) run();  // a claim being checked: no Start button to click
}

// tell Citrello which papers came through (so it stops waiting for the others), then close a quiet page
function finished(needsPerson) {
  const papers = job.papers.map((p, i) => ({ key: p.key, ok: results[i] === "page" || results[i] === "pdf" }));
  chrome.tabs.sendMessage(job.citrelloTab, { action: "fetch-done", papers }).catch(() => {});
  if (job.quiet && !needsPerson) setTimeout(() => window.close(), 1500);
  else if (job.quiet) chrome.tabs.getCurrent().then((t) => t && chrome.tabs.update(t.id, { active: true })).catch(() => {});
}

// titles without the markup some carry (Cs<sub>2</sub>…, or escaped as &lt;sub&gt;)
const plainTitle = (t) => { const d = document.createElement("textarea"); d.innerHTML = String(t || ""); d.innerHTML = d.value;
  return d.value.replace(/<[^>]*>/g, ""); };
const needsYou = (r) => r === "captcha" || r === "held" || r === "signin";

function render() {
  const n = job.papers.length, done = results.filter((r) => !["wait", "work"].includes(r)).length;
  const ok = results.filter((r) => r === "page" || r === "pdf").length, you = results.filter(needsYou).length;
  const togo = n - done;
  $("count").textContent = `${ok} full text${ok === 1 ? "" : "s"} added` + (you ? ` · ${you} need you` : "") + (togo ? ` · ${togo} to go` : "");
  $("bar").style.width = `${(100 * done) / n}%`;
  // when it's done, the papers that need the person come first
  const order = job.papers.map((p, i) => i);
  if (state !== "running") order.sort((a, b) => needsYou(results[b]) - needsYou(results[a]) || a - b);
  $("list").innerHTML = order.map((i) => {
    const p = job.papers[i], r = results[i], cls = r === "page" || r === "pdf" ? "ok" : r === "work" ? "work" : r === "wait" ? "" : needsYou(r) ? "you" : "no";
    return `<li class="${cls}"><span class="t">${esc(plainTitle(p.title) || p.doi || p.url)}</span><span class="s">${esc(STATUS[r] || "")}</span></li>`;
  }).join("");
}

function waitForLoad(tabId, timeout = 45000) {
  return new Promise((resolve) => {
    let over = false;
    const done = (ok) => { if (over) return; over = true; chrome.tabs.onUpdated.removeListener(listen); resolve(ok); };
    const listen = (id, info) => { if (id === tabId && info.status === "complete") done(true); };
    sleep(timeout).then(() => done(false));
    chrome.tabs.onUpdated.addListener(listen);
    chrome.tabs.get(tabId).then((tab) => { if (tab.status === "complete" && tab.url && !tab.url.startsWith("about:")) done(true); }).catch(() => done(false));
  });
}

// Loaded and staying put: redirects (doi.org → linkinghub.elsevier.com → ScienceDirect…) finished, and the address
// hasn't changed for a few seconds.
async function settle(tabId) {
  await waitForLoad(tabId);
  let last = null, stableSince = Date.now();
  for (const end = Date.now() + 25000; Date.now() < end;) {
    const t = await chrome.tabs.get(tabId).catch(() => null);
    if (!t) return;
    if (t.url !== last || t.status !== "complete") { last = t.url; stableSince = Date.now(); if (t.status !== "complete") await waitForLoad(tabId, 20000); }
    else if (Date.now() - stableSince > 2500) return;
    await sleep(500);
  }
}

// Security checks (Cloudflare's "Just a moment…") usually pass by themselves after some seconds and then reload the
// page; in a background tab the browser slows pages down, so give them up to a minute, following the reload. Only
// a check still there after that is a real "are you human?" for the person.
async function passCheck(tabId, limit = job && job.testFast ? 20000 : 60000) {
  const check = async () => {
    try { return (await exec({ target: { tabId }, func: isChallenge }))[0].result; }
    catch (e) { return true; }  // the page is reloading (the check passed): look again
  };
  if (!(await check())) return;
  for (const end = Date.now() + limit; Date.now() < end;) {
    await sleep(1500);
    if (!(await check())) { await settle(tabId); if (!(await check())) return; }
  }
}

// One paper: its page in a background tab (or the tab already open for an "are you human?" check), then the text:
// the article on the page, or a PDF it links to or its platform keeps (fetched here, with the extension's own access,
// when the page can't), or the PDF its button opens. A check page is left open for the person.
// DOIs to try: the DOI, then without a site's own number glued on (AIP's "10.1063/1.4812391/138579") or a
// trailing ".pdf" or "/full" (doi.org says "DOI not found" for those)
function doiCandidates(doi) {
  const out = [doi];
  let d = doi;
  for (let i = 0; i < 2; i++) {
    const t = d.replace(/\/(\d+|full|abstract|pdf|epdf)$/i, "").replace(/\.pdf$/i, "");
    if (t === d || !/^10\.\d{4,9}\/\S+$/.test(t)) break;
    out.push(t);
    d = t;
  }
  return out;
}
self.doiCandidates = doiCandidates;

// a DOI as a doi.org address: characters like # < > ; in old DOIs must be encoded, or the browser cuts the DOI short
const doiUrl = (d) => "https://doi.org/" + d.split("/").map((x, i) => (i ? encodeURIComponent(x) : x)).join("/");
self.doiUrl = doiUrl;

// PDFs known from the DOI alone, for when the publisher's page won't load (public report servers, arXiv)
function doiPdfUrls(doi) {
  const out = [];
  let m = /^10\.21236\/(\S+)$/i.exec(doi || "");          // DTIC technical reports
  if (m) out.push(`https://apps.dtic.mil/sti/pdfs/${m[1].toUpperCase()}.pdf`);
  m = /^10\.48550\/arxiv\.(\S+)$/i.exec(doi || "");       // arXiv
  if (m) out.push(`https://arxiv.org/pdf/${m[1]}`);
  return out;
}
self.doiPdfUrls = doiPdfUrls;

// Open a PDF link in the paper's tab, as a person clicking it would (some sites refuse PDF requests that don't come
// from a page visit), and read it there. A viewer page with the PDF inside is followed once.
async function openPdfInTab(tabId, url, depth = 0) {
  try {
    await chrome.tabs.update(tabId, { url });
    await settle(tabId);
    await passCheck(tabId);
    // where the visit ended up (ScienceDirect: a signed PDF address anyone holding it may fetch): fetch that
    const landed = (await chrome.tabs.get(tabId).catch(() => ({}))).url || "";
    if (landed && landed !== url) {
      const pdf = await pdfFrom(landed);
      if (pdf) return pdf;
    }
    let type = "";
    try {  // Chrome's PDF viewer may not let extensions look inside: then the address above is the way
      [{ result: type }] = await exec({ target: { tabId }, func: () => document.contentType });
    } catch (e) { return landed ? pdfFrom(landed) : null; }
    if (type === "application/pdf") {
      const [{ result }] = await exec({ target: { tabId }, func: grabPaper, args: ["", "", ""] });
      return result && result.pdf ? result.pdf : null;
    }
    if (depth) return null;
    const [{ result: inner }] = await exec({ target: { tabId }, func: () => {
      const el = document.querySelector('iframe[src*="pdf" i], embed[src*="pdf" i], object[data*="pdf" i], iframe#pdf, embed[type="application/pdf"]');
      return el ? new URL(el.getAttribute("src") || el.getAttribute("data"), location.href).href : "";
    } });
    return inner ? (await pdfFrom(inner)) || openPdfInTab(tabId, inner, 1) : null;
  } catch (e) {
    return null;
  }
}

async function fetchOne(p, existingTab = null, slot = 0) {
  let tabId = existingTab;
  if (!tabId) {
    const url = p.doi ? doiUrl(p.doi) : p.url;
    tabId = await slotTab(slot);
    if (tabId) await goTo(tabId, url);
    else tabId = (await chrome.tabs.create({ url, active: false })).id;  // windows not allowed: a background tab
  }
  const own = !existingTab && slots.some((x) => x && x.tab === tabId);
  try {
    await settle(tabId);
    if (p.doi && !existingTab) {  // doi.org didn't know this DOI: try it without a glued-on ending
      for (const d of doiCandidates(p.doi).slice(1)) {
        const t = await chrome.tabs.get(tabId).catch(() => null);
        if (!t || !/(^|\.)doi\.org$/.test(new URL(t.url || "https://x/").hostname)) break;
        await chrome.tabs.update(tabId, { url: doiUrl(d) });
        await settle(tabId);
      }
    }
    await passCheck(tabId);
    let g;
    try {
      g = (await exec({ target: { tabId }, func: grabPaper, args: [p.doi, p.type || "", p.title || ""] }, 60000))[0].result || { status: "error" };
    } catch (e) {
      g = { status: "error", error: String(e && e.message || e) };  // e.g. the site showed an error page
    }
    if (g.status === "captcha") return g;  // set aside for the person (its tab closes; "Open the site" reopens it)
    if (g.status === "error" || g.status === "bad-doi") {  // the page didn't load: PDFs known from the DOI alone
      for (const u of doiPdfUrls(p.doi)) {
        const pdf = (await pdfFrom(u)) || (await openPdfInTab(tabId, u));
        if (pdf) return { status: "ok", how: "pdf", pdf, host: new URL(u).hostname };
      }
      return g;
    }
    if (g.status !== "no-access") return g;
    for (const u of g.pdfLinks || []) {  // the page's PDF links and the platform's PDF address, with the extension's access
      const pdf = await pdfFrom(u);
      if (pdf) return { status: "ok", how: "pdf", pdf, host: g.host };
    }
    if (g.pdfButton) {                     // a PDF button that works with scripts: click it and follow it
      const u = await clickAndFollow(tabId);
      const pdf = u && ((await pdfFrom(u)) || (await openPdfInTab(tabId, u)));
      if (pdf) return { status: "ok", how: "pdf", pdf, host: g.host };
    }
    for (const u of (g.pdfLinks || []).slice(0, 3)) {  // refused when fetched: open it in the tab, as a person would
      const pdf = await openPdfInTab(tabId, u);
      if (pdf) return { status: "ok", how: "pdf", pdf, host: g.host };
    }
    return g;
  } catch (e) {
    return { status: "error", error: String(e && e.message || e) };
  } finally {
    if (own) chrome.tabs.update(tabId, { url: HOLDER }).catch(() => {});  // the slot's tab waits for the next paper
    else chrome.tabs.remove(tabId).catch(() => {});
  }
}

const pause = (html, label) => {
  if (state !== "running") return;
  state = label;
  $("msg").innerHTML = `<div class="notice">${html}</div>`;
};

// Set a publisher's papers aside for the person: these, and those not yet read
function hold(pub, why, host, these) {
  held[pub] = why;
  if (host) hostOf[pub] = host;
  for (const k of these) results[k] = why === "check" ? "captcha" : "signin";
  results.forEach((r, k) => { if (r === "wait" && pubOf(job.papers[k]) === pub) results[k] = why === "check" ? "held" : "signin"; });
  render();
  showWaiting();
}

// the papers that need the person, by site
function groups() {
  const g = {};
  results.forEach((r, k) => {
    if (!needsYou(r)) return;
    const pub = pubOf(job.papers[k]);
    (g[pub] = g[pub] || { pub, why: r === "signin" ? "signin" : "check", host: hostOf[pub] || pub, idx: [] }).idx.push(k);
  });
  return Object.values(g).sort((a, b) => b.idx.length - a.idx.length);
}

// while running: a quiet note (never a stop); at the end: the list with what to do
function showWaiting() {
  const gs = groups(), n = gs.reduce((a, g) => a + g.idx.length, 0);
  if (state === "running") {
    $("you").innerHTML = n ? `<div class="notice">${n} paper${n === 1 ? "" : "s"} on ${gs.length} site${gs.length === 1 ? "" : "s"}
      need you (a "are you a person?" check, or your library sign-in). Citrello carries on with the others and lists these
      here when it's done: you don't need to stay.</div>` : "";
    return;
  }
  $("you").innerHTML = !n ? "" : `<h2>${n} paper${n === 1 ? "" : "s"} need you</h2>
    <p class="small muted" style="margin:0 0 8px">These sites need a person once. Do one site at a time: <b>Open the site</b>,
      do what it asks in that tab, come back here and click <b>Get these</b>. Citrello never answers checks for you.</p>` +
    gs.map((g) => `<div class="group" data-pub="${esc(g.pub)}"><div><b>${esc(g.host)}</b> · ${g.idx.length} paper${g.idx.length === 1 ? "" : "s"}<div class="small muted">` +
      (g.why === "check" ? `The site wants to check that you're a person. Answer its check (tick the box or the puzzle).`
        : `Your library access didn't work here: sign in with "Access through your institution" (or your library's login).`) +
      `</div></div><div class="row"><button data-open="${esc(g.pub)}">Open the site</button>` +
      `<button class="primary" data-get="${esc(g.pub)}">Get these ${g.idx.length}</button></div></div>`).join("");
}

$("you").addEventListener("click", async (e) => {
  const open = e.target.dataset && e.target.dataset.open, get = e.target.dataset && e.target.dataset.get;
  if (open) {  // one of its papers, in front: the person answers the check or signs in there
    const k = groups().find((g) => g.pub === open).idx[0], p = job.papers[k];
    if (checkTabs[k]) chrome.tabs.remove(checkTabs[k]).catch(() => {});
    checkTabs[k] = (await chrome.tabs.create({ url: p.doi ? doiUrl(p.doi) : p.url, active: true })).id;
    e.target.textContent = "Opened: come back when done";
  }
  if (get && state !== "running") {  // try that site's papers again (the one opened first, in its tab)
    delete held[get];
    results.forEach((r, k) => { if (needsYou(r) && pubOf(job.papers[k]) === get) results[k] = "wait"; });
    nextAt[get] = 0;
    run();
  }
});

async function worker(noAccess, slot) {
  while (state === "running") {
    const now = Date.now();
    const i = results.findIndex((r, k) => r === "wait" && !busy.has(pubOf(job.papers[k])) && (nextAt[pubOf(job.papers[k])] || 0) <= now);
    if (i < 0) {
      if (!results.includes("wait")) return;
      await sleep(400);
      continue;
    }
    const p = job.papers[i], pub = pubOf(p);
    busy.add(pub);
    results[i] = "work"; render();
    // a paper that takes too long (a page or a download that never finishes) is given up on, and its window is
    // replaced, so this worker goes on with the next papers instead of stopping
    let over = false;
    const g = await Promise.race([fetchOne(p, checkTabs[i] || null, slot).finally(() => { over = true; }),
      sleep(paperLimit()).then(() => {
        if (over) return null;  // (finished in time: this timer has nothing to do)
        const s = slots[slot]; slots[slot] = null;
        if (s) chrome.windows.remove(s.win).catch(() => {});
        return { status: "error", error: "The page took too long." };
      })]);
    over = true;
    delete checkTabs[i];
    busy.delete(pub);
    const slow = slowHosts.has(g.host) ? 3 : 1;  // after a check on that site, three times slower
    nextAt[pub] = Date.now() + (job.testFast ? 300 : slow * (10000 + Math.random() * 10000));
    if (g.status === "captcha") {
      // a person has to answer it. Checks often go away after a while, so the first time only this paper waits for the
      // person and the publisher gets a 10-minute break; a second check there sets its other papers aside too.
      slowHosts.add(g.host);
      strikes[pub] = (strikes[pub] || 0) + 1;
      if (strikes[pub] >= 2) hold(pub, "check", g.host, [i]);
      else {
        hostOf[pub] = g.host || hostOf[pub];
        results[i] = "captcha";
        nextAt[pub] = Date.now() + (job.testFast ? 1500 : 10 * 60 * 1000);
        render(); showWaiting();
      }
      continue;
    }
    let r = g.status === "ok" ? g.how : g.status;
    if (g.status === "ok") {
      try {
        const saved = await Promise.race([chrome.tabs.sendMessage(job.citrelloTab, { action: "fulltext", key: p.key, how: g.how, text: g.text, pdf: g.pdf }),
          sleep(120000).then(() => ({ ok: false }))]);
        if (!saved || !saved.ok) r = "failed";
      } catch (e) {
        results[i] = "wait"; render();
        state = "running"; pause("Your Citrello tab was closed. Open Citrello again and start from there.", "stopped");
        return;
      }
      noAccess[pub] = [];
    } else {
      reports[i] = { title: p.title, id: p.doi || p.url, status: g.status, page: g.page || { error: g.error } };
      if (g.status === "no-access") (noAccess[pub] = noAccess[pub] || []).push(i);
    }
    results[i] = r; render();
    if ((noAccess[pub] || []).length >= 3) {  // probably not signed in there: set its papers aside, carry on
      hold(pub, "signin", g.host, noAccess[pub]);
      noAccess[pub] = [];
    }
  }
}

async function run() {
  // access to publishers' sites: asked once, now (not when the extension was installed)
  const origins = ["<all_urls>"];
  if (!job.testFast && !(await chrome.permissions.contains({ origins }))) {  // (a local test copy skips the prompt)
    if (!(await chrome.permissions.request({ origins }))) {
      $("msg").innerHTML = `<div class="notice">The extension needs to read publishers' pages to take the papers' text. Click Start again and allow it.</div>`;
      return;
    }
  }
  // neither this page nor the Citrello tab that keeps the texts may be put to sleep by the browser while it runs
  chrome.tabs.getCurrent().then((t) => t && chrome.tabs.update(t.id, { autoDiscardable: false })).catch(() => {});
  chrome.tabs.update(job.citrelloTab, { autoDiscardable: false }).catch(() => {});
  state = "running";
  $("start").classList.add("hidden"); $("pause").classList.remove("hidden"); $("stop").classList.remove("hidden");
  $("stop").textContent = "Stop"; document.title = "Citrello: full texts with your access";
  $("report").classList.add("hidden");
  $("msg").innerHTML = "";
  showWaiting();
  const noAccess = {};
  await Promise.all(Array.from({ length: PARALLEL }, (_, n) => worker(noAccess, n)));
  const left = results.filter((r) => r === "wait").length, you = results.filter(needsYou).length;
  if (!left && state === "running") {
    state = "done";
    const ok = results.filter((x) => x === "page" || x === "pdf").length, other = job.papers.length - ok - you;
    $("msg").innerHTML = `<div class="notice ok">Finished: ${ok} of ${job.papers.length} full texts added to Citrello.` +
      (you ? ` ${you} need you: see below.` : "") +
      (other > 0 ? ` ${other} had no access or no text; you can add their PDFs in Citrello.` : "") + `</div>`;
    $("pause").classList.add("hidden"); $("stop").classList.toggle("hidden", !you);
    $("stop").textContent = "Finish without these";
    render();
    document.title = you ? `${you} papers need you · Citrello` : "Done · Citrello";
    showWaiting();
    if (!you) chrome.storage.local.remove("job");
    closePaperWindow();
    finished(!!you);
  } else if (state === "paused") {
    $("start").textContent = "Resume";
    $("start").classList.remove("hidden"); $("pause").classList.add("hidden");
  }
  if (reports.some(Boolean)) $("report").classList.remove("hidden");
}

// "Copy a report": for the papers that didn't work, how their pages were built (site, title, headings, PDF links
// found), never their text or anything about the person, so Citrello can learn those sites.
function report() {
  const lines = [`Citrello extension ${chrome.runtime.getManifest().version}: papers it couldn't read (${navigator.userAgent.match(/(Firefox|Edg|Chrome)\/[\d.]+/)?.[0] || ""})`];
  reports.forEach((r, i) => {
    if (!r) return;
    const pg = r.page || {};
    lines.push(`${i + 1}. ${r.title} [${r.id}] -> ${STATUS[r.status] || r.status}`,
      `   site: ${pg.host || "?"}${pg.path || ""} | page title: ${pg.title || ""} | text on page: ${pg.chars ?? "?"} chars, article part: ${pg.articleChars ?? "?"}`,
      `   headings: ${(pg.headings || []).join(" / ")}`,
      `   PDF links found: ${(pg.pdfLinks || []).join(" , ") || "none"} | PDF button: ${pg.pdfButton ? "yes" : "no"}${pg.error ? " | error: " + pg.error : ""}`);
  });
  return lines.join("\n");
}

$("report").onclick = async () => {
  try { await navigator.clipboard.writeText(report()); $("report").textContent = "Copied: paste it to Citrello's team"; }
  catch (e) { prompt("Copy this report:", report()); }
};
$("start").onclick = () => run();
$("pause").onclick = () => { if (state !== "running") return; state = "paused"; $("start").textContent = "Resume"; $("start").classList.remove("hidden");
                              $("pause").classList.add("hidden"); $("msg").innerHTML = `<div class="notice">Pausing after the papers being read now.</div>`; };
$("stop").onclick = () => { state = "stopped"; closePaperWindow(); Object.values(checkTabs).forEach((t) => chrome.tabs.remove(t).catch(() => {})); $("you").innerHTML = "";
                             chrome.storage.local.remove("job"); $("pause").classList.add("hidden"); $("stop").classList.add("hidden");
                             if (job) finished();
                             $("msg").innerHTML = `<div class="notice">Stopped. What was fetched is in Citrello.</div>`;
                             if (reports.some(Boolean)) $("report").classList.remove("hidden"); };
load();
