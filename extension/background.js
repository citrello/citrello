// Citrello browser extension: background.
// - The toolbar panel (popup.html) asks Citrello to look up and keep papers ("citrello-api"): the desktop app
//   directly, or the web app through its open tab (opened in the background when there isn't one: the web app's
//   library lives in that tab, which also keeps ChatGPT and Claude connected).
// - "Fetch with my access" from Citrello: opens the extension's fetch page, which visits each paper in turn.

// grabPaper, pageInfo, pdfFrom: for the notice on a paper's page (Firefox loads them before this file instead)
if (typeof importScripts === "function" && typeof grabPaper === "undefined") importScripts("grab.js", "follow.js");

const WEB_APP = "https://citrello.app";
const DESKTOP = "http://localhost:8585";
const ready = new Map();  // tab id -> resolve(), when that Citrello tab's bridge says it's there

async function settings() {
  const { target, testAppBase } = await chrome.storage.local.get(["target", "testAppBase"]);
  return { desktop: target === "desktop", base: testAppBase || WEB_APP };
}

const isAppTab = (t, base) => t.url && t.url.startsWith(base + "/app/") && !/\/app\/(clip|mendeley)/.test(t.url);

// Citrello tabs that said "this is the one with the library" (kept across restarts of this background script)
async function knownTabs() {
  const { citrelloTabs } = await chrome.storage.session.get("citrelloTabs");
  return citrelloTabs || {};
}
async function rememberTab(id, url) {
  const tabs = await knownTabs();
  tabs[id] = url || "";
  await chrome.storage.session.set({ citrelloTabs: tabs });
}
async function forgetTab(id) {
  const tabs = await knownTabs();
  if (id in tabs) { delete tabs[id]; await chrome.storage.session.set({ citrelloTabs: tabs }); }
}

function waitReady(tabId, ms) {
  return new Promise((resolve) => {
    const t = setTimeout(() => { if (ready.delete(tabId)) resolve(false); }, ms);
    ready.set(tabId, () => { clearTimeout(t); resolve(true); });
  });
}

// The Citrello web app's tab: the one that holds the library; else one opened before the extension (it gets the
// extension's page script now); else a new one in the background, left open afterwards. Never a second one.
async function citrelloTab() {
  const { base } = await settings();
  for (const [id, url] of Object.entries(await knownTabs())) {
    if (!url.startsWith(base + "/app/")) continue;
    try { return await chrome.tabs.get(Number(id)); } catch (e) { await forgetTab(id); }
  }
  const open = (await chrome.tabs.query({ url: base + "/app/*" })).filter((t) => isAppTab(t, base));
  for (const t of open) {
    const wait = waitReady(t.id, 8000);
    await chrome.scripting.executeScript({ target: { tabId: t.id }, files: ["bridge.js"] }).catch(() => {});
    if (await wait) return t;  // a tab showing "already open in another tab" never says it's ready
  }
  if (open.length) throw new Error("Citrello is open in another window. Switch to it and try again.");
  const tab = await chrome.tabs.create({ url: base + "/app/", active: false });
  if (!(await waitReady(tab.id, 90000))) throw new Error("Citrello took too long to open. Try again.");
  return tab;
}

function bytes(b64) {
  const bin = atob(b64), out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
}

// The Citrello tab if one is open already (never opens one): for the notice, which mustn't open tabs by itself
async function openCitrelloTab() {
  const { base } = await settings();
  for (const [id, url] of Object.entries(await knownTabs())) {
    if (!url.startsWith(base + "/app/")) continue;
    try { return await chrome.tabs.get(Number(id)); } catch (e) { await forgetTab(id); }
  }
  return null;
}

async function citrelloApi(msg) {
  if (!String(msg.path || "").startsWith("/api/clip/")) return { error: "Not allowed" };
  const { desktop } = await settings();
  if (desktop) {  // Citrello for desktop answers on this computer
    try {
      const r = await fetch(DESKTOP + msg.path, { method: "POST", headers: msg.headers || {}, body: msg.pdf ? bytes(msg.pdf) : msg.body });
      return { status: r.status, data: await r.json().catch(() => ({})) };
    } catch (e) {
      return { error: "Citrello for desktop isn't running. Start it, or choose the web version in the extension's options." };
    }
  }
  const tab = msg.noOpen ? await openCitrelloTab() : await citrelloTab();
  if (!tab) return { error: "Citrello isn't open." };
  return chrome.tabs.sendMessage(tab.id, { action: "api", path: msg.path, body: msg.body || "", pdf: msg.pdf || "", headers: msg.headers || {} });
}

// ---------- the notice: a paper you open that's in your library without its text ----------
// With the extension allowed to read pages (asked the first time it fetches papers, or from its button), each page
// that finishes loading is compared with the list of library papers that have no text (by DOI, then title). That
// list comes from Citrello and stays in the extension; nothing about the pages you visit leaves this computer. On a
// match, the extension takes the paper's text from the page (or the PDF it links to, with the person's access) by
// itself, keeps it in Citrello and says so in a small box on the page; nothing to click. When it can't (no access on
// this page, a check), the box says why, with "Try again".
const normDoi = (d) => String(d || "").trim().toLowerCase().replace(/^https?:\/\/(dx\.)?doi\.org\//, "").replace(/^doi:\s*/, "");
const normTitle = (t) => String(t || "").normalize("NFKD").replace(/[\u0300-\u036f]/g, "").toLowerCase().replace(/[^0-9a-z]+/g, " ").trim().slice(0, 120);
async function watchList(force) {  // the list, refreshed from Citrello at most every 5 minutes (when it's open)
  const { watch } = await chrome.storage.local.get("watch");
  if (!force && watch && Date.now() - watch.at < 5 * 60 * 1000) return watch;
  const r = await citrelloApi({ path: "/api/clip/missing", body: "{}", headers: { "Content-Type": "application/json" }, noOpen: true }).catch(() => null);
  if (!r || r.error || !r.data || !Array.isArray(r.data.missing)) return watch || { at: 0, missing: [] };
  const fresh = { at: Date.now(), missing: r.data.missing };
  await chrome.storage.local.set({ watch: fresh });
  return fresh;
}
async function noticeOn(url) {  // on, unless turned off in the options, wherever the extension may read pages
  const { notice } = await chrome.storage.local.get("notice");
  return notice !== false && (await chrome.permissions.contains({ origins: [new URL(url).origin + "/*"] }).catch(() => false));
}
function pageDois(info) {  // the DOIs a page names: its citation tags, else its address
  const out = [];
  for (const k of ["citation_doi", "dc.identifier", "prism.doi", "bepress_citation_doi", "dc.identifier.doi"]) {
    for (const v of (info.meta && info.meta[k]) || []) if (/10\.\d{4,9}\//.test(v)) out.push(normDoi(v.slice(v.search(/10\.\d{4,9}\//))));
  }
  const m = /(10\.\d{4,9}\/[^?#\s]+)/.exec(decodeURIComponent(info.url || ""));
  if (m) out.push(normDoi(m[1].replace(/\/(full|abstract|pdf|epdf)$/i, "")));
  return out;
}
async function checkPage(tabId, url) {
  const { base } = await settings();
  if (!/^https?:/.test(url || "") || url.startsWith(base) || url.startsWith(WEB_APP) || url.startsWith(DESKTOP)) return;
  if (!(await noticeOn(url))) return;
  const watch = await watchList(false);
  if (!watch.missing.length) return;
  let info;
  try { [{ result: info }] = await chrome.scripting.executeScript({ target: { tabId }, func: pageInfo }); } catch (e) { return; }
  if (!info || info.isPdf) return;
  const dois = pageDois(info);
  const titles = [...((info.meta && info.meta.citation_title) || []), ...((info.meta && info.meta["dc.title"]) || [])].map(normTitle).filter((t) => t.length > 15);
  const hit = watch.missing.find((p) => (p.doi && dois.includes(p.doi)) || (p.title && titles.includes(p.title)));
  if (!hit || saving.has(tabId + " " + hit.key)) return;
  saving.add(tabId + " " + hit.key);
  try {
    chrome.action.setBadgeBackgroundColor({ color: "#b26b00", tabId }).catch(() => {});
    chrome.action.setBadgeText({ text: "…", tabId }).catch(() => {});
    chrome.action.setTitle({ title: "Citrello is saving this paper's full text", tabId }).catch(() => {});
    await chrome.scripting.executeScript({ target: { tabId }, func: showNotice, args: [hit.key] }).catch(() => {});
    await new Promise((r) => setTimeout(r, 2000));  // pages that draw the article with scripts: let them finish
    const r = await addTextHere(tabId, hit.key).catch((e) => ({ error: String(e && e.message || e) }));
    if (!r.ok) {
      chrome.action.setBadgeText({ text: "+", tabId }).catch(() => {});
      chrome.action.setTitle({ title: "This paper is in your Citrello library without its full text", tabId }).catch(() => {});
    }
    await chrome.scripting.executeScript({ target: { tabId }, func: noticeResult, args: [!!r.ok, r.error || ""] }).catch(() => {});
  } finally {
    saving.delete(tabId + " " + hit.key);
  }
}
const saving = new Set();  // tab + paper being saved now (a page can report "complete" more than once)
chrome.tabs.onUpdated.addListener((tabId, change, tab) => {
  if (change.status === "complete") checkPage(tabId, tab.url).catch(() => {});
});

// the box on the paper's page (in its own shadow root, so the page's styles don't touch it)
function showNotice(key) {
  if (document.getElementById("citrello-notice")) return;
  const host = document.createElement("div");
  host.id = "citrello-notice";
  host.style.cssText = "position:fixed;right:16px;bottom:16px;z-index:2147483647";
  const root = host.attachShadow({ mode: "open" });
  root.innerHTML = `<style>
    .box{font:14px/1.45 system-ui,-apple-system,"Segoe UI",sans-serif;background:#fff;color:#14213d;border:2px solid #1d3f8f;
      border-radius:14px;box-shadow:6px 6px 0 #f6d646;padding:12px 14px;max-width:320px}
    b{color:#1d3f8f} .row{display:flex;gap:8px;align-items:center;margin-top:8px}
    button{font:600 13px system-ui,sans-serif;border-radius:99px;padding:6px 14px;cursor:pointer;border:1px solid #d5def0;background:#fff;color:#14213d}
    button.go{background:#1d3f8f;border-color:#1d3f8f;color:#fff} .x{border:0;background:none;padding:2px 6px;font-size:16px;margin-left:auto}
    .ok{color:#2f6b40} .err{color:#b3261e}</style>
    <div class="box" role="status"><div class="row" style="margin:0"><b>Citrello</b><button class="x" title="Close">✕</button></div>
    <div id="msg">This paper is in your library without its full text: saving it to Citrello…</div>
    <div class="row"><button class="go" id="add" hidden>Try again</button></div></div>`;
  root.querySelector(".x").onclick = () => host.remove();
  root.getElementById("add").onclick = async () => {
    const b = root.getElementById("add"), msg = root.getElementById("msg");
    b.disabled = true; b.textContent = "Reading the paper…";
    const r = await chrome.runtime.sendMessage({ action: "add-text-here", key }).catch((e) => ({ error: String(e) }));
    if (r && r.ok) { msg.className = "ok"; msg.textContent = "Full text saved to Citrello ✓ Citrello can now check your citations of this paper."; b.remove(); }
    else { msg.className = "err"; msg.textContent = (r && r.error) || "It couldn't be added."; b.disabled = false; b.textContent = "Try again"; }
  };
  document.documentElement.appendChild(host);
}

// the box after saving: done (it goes away by itself), or why not, with "Try again"
function noticeResult(ok, error) {
  const host = document.getElementById("citrello-notice"), root = host && host.shadowRoot;
  if (!root) return;
  const msg = root.getElementById("msg"), b = root.getElementById("add");
  if (ok) {
    msg.className = "ok"; msg.textContent = "Full text saved to Citrello ✓ Citrello can now check your citations of this paper."; b.remove();
    setTimeout(() => host.remove(), 8000);
  } else {
    msg.className = "err"; msg.textContent = "This paper is in your library without its full text. " + (error || "It couldn't be saved from this page.");
    b.hidden = false; b.disabled = false; b.textContent = "Try again";
  }
}

// Saving the text (by itself on opening the page, or "Try again" on the box): the paper's text from this page (or a PDF it links to, with the person's access)
async function addTextHere(tabId, key) {
  let g = {};
  try { [{ result: g }] = await chrome.scripting.executeScript({ target: { tabId }, func: grabPaper, args: [""] }); } catch (e) { g = {}; }
  g = g || {};
  if (g.status === "no-access" || (g.status !== "ok" && (g.pdfLinks || []).length)) {
    for (const u of g.pdfLinks || []) { const pdf = await pdfFrom(u); if (pdf) { g = { status: "ok", pdf }; break; } }
  }
  if (g.status === "captcha") return { error: "The page wants to check that you're a person. Answer the check, then press Try again." };
  if (g.status !== "ok") return { error: "The full text isn't on this page. Open the paper's PDF, then click the Citrello button on it." };
  const r = await citrelloApi({ path: "/api/clip/fulltext", body: g.text ? JSON.stringify({ text: g.text }) : "", pdf: g.pdf || "",
                                headers: { "X-Key": encodeURIComponent(key), "X-Check-Title": "1" } });
  if (r.error) return { error: r.error };
  if (r.status >= 400) return { error: (r.data && r.data.error) || "Citrello couldn't keep the text." };
  const { watch } = await chrome.storage.local.get("watch");  // it has its text now
  if (watch) await chrome.storage.local.set({ watch: { ...watch, missing: watch.missing.filter((p) => p.key !== key) } });
  chrome.action.setBadgeBackgroundColor({ color: "#3e7b4f", tabId }).catch(() => {});
  chrome.action.setBadgeText({ text: "✓", tabId }).catch(() => {});
  return { ok: true };
}

// ---------- Cite in Overleaf (overleaf.js) ----------
// Turned on by the person (toolbar panel or options): that asks for access to overleaf.com only, then the script runs
// on Overleaf's editor pages. Off by default, so installing or updating the extension never asks for more access.
const OVERLEAF = ["https://www.overleaf.com/project/*", "https://*.overleaf.com/project/*"];
async function overleafMatches() {  // the tests' pretend Overleaf, on this computer
  const { testOverleaf } = await chrome.storage.local.get("testOverleaf");
  return testOverleaf ? [testOverleaf] : OVERLEAF;
}
async function overleafSync() {  // the script registered exactly when it's turned on (and allowed)
  const { overleaf } = await chrome.storage.local.get("overleaf");
  const matches = await overleafMatches();
  const allowed = await chrome.permissions.contains({ origins: matches }).catch(() => false);
  const had = (await chrome.scripting.getRegisteredContentScripts({ ids: ["overleaf"] }).catch(() => [])).length > 0;
  if (had) await chrome.scripting.unregisterContentScripts({ ids: ["overleaf"] }).catch(() => {});
  if (overleaf && allowed) {
    await chrome.scripting.registerContentScripts([{ id: "overleaf", matches, js: ["overleaf.js"], runAt: "document_idle" }]);
    return true;
  }
  return false;
}
chrome.runtime.onStartup && chrome.runtime.onStartup.addListener(() => { overleafSync().catch(() => {}); });
chrome.runtime.onInstalled && chrome.runtime.onInstalled.addListener(() => {
  overleafSync().catch(() => {});
  // Citrello tabs open from before the install or update: they get the page script now, so the first click works
  // without reloading them (a manifest's content scripts only reach pages opened afterwards)
  const pages = [...new Set((chrome.runtime.getManifest().content_scripts || []).flatMap((c) => c.matches || []))];
  chrome.tabs.query({ url: pages }).then((tabs) => {
    for (const t of tabs) chrome.scripting.executeScript({ target: { tabId: t.id }, files: ["bridge.js"] }).catch(() => {});
  }).catch(() => {});
});

// In the page's own world: the open .tex file's reference list. op "info": what it has (BibTeX or biblatex, its
// style, whether it reads citrello.bib). op "apply": add what's missing and set the style, only in the open file:
//   BibTeX:   \bibliographystyle{<style>} and \bibliography{citrello} above \end{document} (citrello added to an
//             existing \bibliography{...}; \usepackage{natbib} for the natbib styles)
//   biblatex: style=<style> in \usepackage[...]{biblatex}, \addbibresource{citrello.bib}, \printbibliography
// Commented-out lines don't count. A file mixing the two is left alone.
function overleafBib(op, style, kind) {
  const el = document.querySelector(".cm-content");
  const t = el && (el.cmTile || el.cmView);
  const view = t && ((t.root && t.root.view) || (t.rootView && t.rootView.view) || t.view);
  if (!view || !view.dispatch || !view.state) return { ok: false, error: "editor" };
  const doc = view.state.doc.toString();
  const live = (re) => {  // matches outside comments
    const g = new RegExp(re.source, "g"), out = [];
    let m;
    while ((m = g.exec(doc))) {
      const ls = doc.lastIndexOf("\n", m.index) + 1;
      if (!/(^|[^\\])%/.test(doc.slice(ls, m.index))) out.push(m);
    }
    return out;
  };
  const one = (re) => live(re)[0] || null;
  const begin = one(/\\begin\{document\}/), end = one(/\\end\{document\}/);
  const bst = one(/\\bibliographystyle\{([^}]*)\}/), bib = one(/\\bibliography\{([^}]*)\}/);
  const blx = one(/\\usepackage(\[[^\]]*\])?\{biblatex\}/), print = one(/\\printbibliography/);
  const res = live(/\\addbibresource(?:\[[^\]]*\])?\{([^}]*)\}/), natbib = one(/\\usepackage(\[[^\]]*\])?\{natbib\}/);
  const blxStyle = blx && blx[1] ? ((/(?:^|[,[\s])style\s*=\s*([\w-]+)/.exec(blx[1]) || [])[1] || "") : "";
  const info = {
    hasDoc: !!(begin && end), biblatex: !!blx, style: blx ? (blxStyle || "numeric") : (bst ? bst[1].trim() : ""),
    citrello: blx ? res.some((m) => /^\s*citrello(\.bib)?\s*$/.test(m[1]))
      : !!(bib && bib[1].split(",").map((s) => s.trim()).includes("citrello")),
    list: blx ? !!print : !!bib,
  };
  if (op !== "apply") return Object.assign({ ok: true }, info);
  if (!info.hasDoc) return { ok: false, error: "nodoc" };
  if ((kind === "biblatex") !== !!blx && (blx || bst || bib)) return { ok: false, error: "mixed", info };
  const changes = [], at = (pos, insert) => changes.push({ from: pos, to: pos, insert });
  const lineStart = (i) => doc.lastIndexOf("\n", i - 1) + 1;
  const pre = lineStart(begin.index), fin = lineStart(end.index);
  if (kind === "biblatex") {
    if (blx) {
      const opts = blx[1] ? blx[1].slice(1, -1) : "";
      const next = /(^|,)\s*style\s*=/.test(opts) ? opts.replace(/(^|,)(\s*)style\s*=\s*[\w-]+/, `$1$2style=${style}`)
        : (opts.trim() ? `style=${style},${opts}` : `style=${style}`);
      changes.push({ from: blx.index, to: blx.index + blx[0].length, insert: `\\usepackage[${next}]{biblatex}` });
    } else {
      at(pre, `\\usepackage[style=${style}]{biblatex}\n`);
    }
    if (!info.citrello) at(pre, "\\addbibresource{citrello.bib}\n");
    if (!print) at(fin, "\\printbibliography\n");
  } else {
    if (/nat$/.test(style) && !natbib) at(pre, "\\usepackage{natbib}\n");
    if (bst) changes.push({ from: bst.index, to: bst.index + bst[0].length, insert: `\\bibliographystyle{${style}}` });
    else at(bib ? lineStart(bib.index) : fin, `\\bibliographystyle{${style}}\n`);
    if (!bib) at(fin, "\\bibliography{citrello}\n");
    else if (!info.citrello) { const p = bib.index + bib[0].length - 1; at(p, bib[1].trim() ? ",citrello" : "citrello"); }
  }
  changes.sort((a, b) => a.from - b.from);
  view.dispatch({ changes, userEvent: "input" });
  return Object.assign({ ok: true, changed: changes.length }, overleafBib("info"));
}

// in the page's own world, where Overleaf's editor (CodeMirror 6) is: \cite{key} at the cursor, or only the key
// when the cursor is inside a \cite{...} already
function overleafInsert(key, cmd) {
  const el = document.querySelector(".cm-content");
  const t = el && (el.cmTile || el.cmView);
  const view = t && ((t.root && t.root.view) || (t.rootView && t.rootView.view) || t.view);
  if (!view || !view.dispatch || !view.state) return { ok: false };
  const st = view.state, sel = st.selection.main, line = st.doc.lineAt(sel.from);
  const before = st.doc.sliceString(line.from, sel.from), after = st.doc.sliceString(sel.to, line.to);
  const open = /\\[A-Za-z]*cite[A-Za-z]*\*?(\[[^\]]*\]){0,2}\{([^{}]*)$/.exec(before);
  const close = /^([^{}]*)\}/.exec(after);
  let text;
  if (open && close && sel.empty) {
    const inside = open[2], rest = close[1];
    if ((inside + "," + rest).split(",").map((k) => k.trim()).includes(key)) { view.focus(); return { ok: true, already: true }; }
    text = (!inside.trim() || /,\s*$/.test(inside) ? "" : ",") + key + (rest.trim() && !/^\s*,/.test(rest) ? "," : "");
  } else {
    text = `${cmd}{${key}}`;
  }
  view.dispatch(Object.assign(st.replaceSelection(text), { scrollIntoView: true, userEvent: "input" }));
  view.focus();
  return { ok: true, text };
}

chrome.runtime.onMessage.addListener((msg, sender, reply) => {
  if (!msg) return;
  if (msg.action === "citrello-api") {  // from the toolbar panel
    citrelloApi(msg).then(reply, (e) => reply({ error: String(e && e.message || e) }));
    return true;
  }
  if (msg.action === "overleaf-insert" && sender.tab && msg.key) {  // the Cite panel in Overleaf
    const cmd = /^\\[A-Za-z]+$/.test(msg.cmd || "") ? msg.cmd : "\\cite";
    chrome.scripting.executeScript({ target: { tabId: sender.tab.id, frameIds: [sender.frameId || 0] }, world: "MAIN",
                                     func: overleafInsert, args: [String(msg.key), cmd] })
      .then(([res]) => reply((res && res.result) || { ok: false }), () => reply({ ok: false }));
    return true;
  }
  if (msg.action === "overleaf-bib" && sender.tab) {  // the Cite panel's "Reference list"
    const style = /^[\w-]{1,40}$/.test(msg.style || "") ? msg.style : "plain";
    chrome.scripting.executeScript({ target: { tabId: sender.tab.id, frameIds: [sender.frameId || 0] }, world: "MAIN",
                                     func: overleafBib, args: [msg.op === "apply" ? "apply" : "info", style, msg.kind === "biblatex" ? "biblatex" : "bibtex"] })
      .then(([res]) => reply((res && res.result) || { ok: false }), () => reply({ ok: false }));
    return true;
  }
  if (msg.action === "overleaf-on") {  // the toolbar panel or the options turned Cite in Overleaf on or off
    chrome.storage.local.set({ overleaf: !!msg.on }).then(overleafSync).then(async (on) => {
      if (on && msg.tabId) await chrome.scripting.executeScript({ target: { tabId: msg.tabId }, files: ["overleaf.js"] }).catch(() => {});
      reply({ ok: true, on });
    }, (e) => reply({ ok: false, error: String(e && e.message || e) }));
    return true;
  }
  if (msg.action === "bridge-here" && sender.tab) {  // the Citrello tab with the library (or the desktop app) has loaded
    rememberTab(sender.tab.id, sender.url || sender.tab.url).then(() => {
      const done = ready.get(sender.tab.id);
      if (done) { ready.delete(sender.tab.id); done(); }
    });
    return;
  }
  if (msg.action === "add-text-here" && sender.tab && msg.key) {  // the notice's button, on a paper's page
    addTextHere(sender.tab.id, String(msg.key)).then(reply, (e) => reply({ error: String(e && e.message || e) }));
    return true;
  }
  if (msg.action === "notice-on") {  // the toolbar panel turned the notice on
    watchList(true).then(() => reply({ ok: true }), () => reply({ ok: false }));
    return true;
  }
  if (msg.action === "badge" && msg.tabId) {  // a ✓ on the icon for that page, for a few seconds
    chrome.action.setBadgeBackgroundColor({ color: "#3e7b4f", tabId: msg.tabId }).catch(() => {});
    chrome.action.setBadgeText({ text: "✓", tabId: msg.tabId }).catch(() => {});
    setTimeout(() => chrome.action.setBadgeText({ text: "", tabId: msg.tabId }).catch(() => {}), 5000);
    return;
  }
  if (msg.action === "open-citrello") {
    settings().then(async ({ desktop, base }) => {
      if (desktop) return chrome.tabs.create({ url: DESKTOP + "/" });
      try {
        const open = await citrelloTab();
        chrome.tabs.update(open.id, { active: true });
        chrome.windows.update(open.windowId, { focused: true });
      } catch (e) {
        chrome.tabs.create({ url: base + "/app/" });
      }
    });
    return;
  }
  if (msg.action === "fetch" && Array.isArray(msg.papers) && sender.tab) {  // Citrello: fetch these papers' texts with my access
    // only a local test copy of Citrello may ask to skip the pause between papers
    const testFast = !!msg.fast && /^http:\/\/(localhost|127\.0\.0\.1)(:\d+)?$/.test(msg.origin || "");
    startFetch(msg.papers, sender.tab, msg.origin || "", !!msg.quiet, testFast).then(reply);
    return true;
  }
  if (msg.action === "fetch-text" && Array.isArray(msg.papers)) {  // a paper just added (toolbar panel, Overleaf): its text
    textForNew(msg.papers).then(reply, (e) => reply({ ok: false, error: String(e && e.message || e) }));
    return true;
  }
});

// The fetch page for these papers. quiet (a claim being checked, a paper just added): with site access already
// allowed, the fetch page opens behind Citrello, starts by itself and closes when done; without it, it opens in front,
// as the access prompt needs a click there.
async function startFetch(list, citrello, origin, quiet, testFast) {
  const papers = list.filter((p) => p && p.key && (p.doi || p.url)).slice(0, 2000).map((p) => ({
    key: String(p.key), doi: String(p.doi || ""), url: String(p.url || ""), title: String(p.title || "").slice(0, 300),
    type: String(p.type || "") }));
  if (!papers.length) return { ok: false, n: 0 };
  const allowed = await chrome.permissions.contains({ origins: ["<all_urls>"] }).catch(() => false);
  const auto = quiet && (allowed || testFast);
  await chrome.storage.local.set({ job: { papers, citrelloTab: citrello.id, origin, testFast, quiet, auto, at: Date.now() } });
  await chrome.tabs.create({ url: chrome.runtime.getURL("fetch.html"), index: citrello.index + 1, active: !auto });
  return { ok: true, n: papers.length, auto };
}

// A paper added from the toolbar panel or Overleaf without its text: the extension fetches it right away, in the
// background, like "Fetch the missing ones" does (its page, its PDF, the person's access). The Citrello tab keeps it.
async function textForNew(papers) {
  const { desktop } = await settings();
  let tab;
  if (desktop) {  // the desktop app's page takes the text (it has the bridge too)
    tab = (await chrome.tabs.query({ url: [DESKTOP + "/*", "http://127.0.0.1:8585/*"] }))[0];
    if (!tab) {
      tab = await chrome.tabs.create({ url: DESKTOP + "/", active: false });
      if (!(await waitReady(tab.id, 30000))) return { ok: false, error: "Citrello for desktop didn't open." };
    }
  } else {
    tab = await citrelloTab();
  }
  const { testAppBase } = await chrome.storage.local.get("testAppBase");
  return startFetch(papers, tab, "", true, !!testAppBase);
}

chrome.tabs.onRemoved.addListener((id) => { ready.delete(id); forgetTab(String(id)); });
