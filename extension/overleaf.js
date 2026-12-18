// Runs on Overleaf's editor (overleaf.com/project/...), once the person turns it on from the toolbar panel or the
// options. A "Cite" button: search the Citrello library (or paste a DOI / a reference to add one), click, and the
// citation goes where the cursor is: \cite{key}, or just the key when the cursor is already inside a \cite{...}.
// The references reach Overleaf through the .bib link (citrello.bib, a file Overleaf refreshes from Citrello).
// Nothing about the Overleaf project leaves the browser: Citrello only gets the words typed in the search box.
(function () {
  if (window.__citrelloOverleaf) return;
  window.__citrelloOverleaf = true;
  if (!/\/project\/[0-9a-f]{6,}/i.test(location.pathname)) return;

  const COMMANDS = ["\\cite", "\\citep", "\\citet", "\\parencite", "\\textcite", "\\autocite"];
  // reference-list styles that come with Overleaf (TeX Live): BibTeX .bst files, and biblatex styles
  const STYLES = [
    ["bibtex", "unsrt", "Numbers, in citing order"], ["bibtex", "plain", "Numbers, sorted by author"],
    ["bibtex", "abbrv", "Numbers, short first names"], ["bibtex", "IEEEtran", "IEEE"], ["bibtex", "acm", "ACM"],
    ["bibtex", "elsarticle-num", "Elsevier, numbers"], ["bibtex", "apalike", "Author and year"],
    ["bibtex", "plainnat", "Author and year, with natbib"], ["bibtex", "unsrtnat", "Numbers, with natbib"],
    ["biblatex", "numeric-comp", "biblatex: numbers"], ["biblatex", "authoryear", "biblatex: author and year"],
    ["biblatex", "apa", "biblatex: APA"], ["biblatex", "nature", "biblatex: Nature"], ["biblatex", "ieee", "biblatex: IEEE"],
  ];
  const styleName = (id) => { const s = STYLES.find((x) => x[1] === id); return s ? `${s[2]} (${id})` : id; };
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const looksAddable = (q) => /10\.\d{4,9}\/\S+/.test(q) || /^https?:\/\//.test(q) || (q.length > 60 && /\d{4}/.test(q));

  async function call(path, body) {
    const r = await chrome.runtime.sendMessage({ action: "citrello-api", path, body: JSON.stringify(body || {}),
                                                 headers: { "Content-Type": "application/json" } });
    if (!r) throw new Error("Citrello didn't answer. Try again.");
    if (r.error) throw new Error(r.error);
    if (r.status >= 400) throw new Error((r.data && r.data.error) || `Citrello couldn't do that (${r.status}).`);
    return r.data || {};
  }

  // is citrello.bib in the project's file list? true / false, or null when the list isn't on screen
  function hasCitrelloBib() {
    const items = document.querySelectorAll('[role="treeitem"]');
    if (!items.length) return null;
    // the item's text may run into its icons' names ("linked_filecitrello.bibmore_vert"), so look for the name anywhere
    return [...items].some((el) => /citrello\.bib/i.test(`${el.getAttribute("aria-label") || ""} ${el.textContent || ""}`));
  }

  // the citation, put in by the background script in the page's own world (where the editor is); else typed in
  async function insert(key, cmd) {
    const r = await chrome.runtime.sendMessage({ action: "overleaf-insert", key, cmd }).catch(() => null);
    if (r && r.ok) return r;
    const ed = document.querySelector(".cm-content");
    if (!ed) throw new Error("Click in your .tex file first, where the citation should go.");
    ed.focus();
    if (!document.execCommand("insertText", false, `${cmd}{${key}}`)) throw new Error("Couldn't type into the editor.");
    return { ok: true, text: `${cmd}{${key}}` };
  }

  const host = document.createElement("div");
  host.id = "citrello-overleaf";
  host.style.cssText = "position:fixed;right:18px;bottom:18px;z-index:2147483646";
  const root = host.attachShadow({ mode: "open" });
  root.innerHTML = `<style>
    :host{all:initial} *{box-sizing:border-box}
    .fab{font:700 14px/1 system-ui,-apple-system,"Segoe UI",sans-serif;background:#1d3f8f;color:#fff;border:0;border-radius:99px;
      padding:10px 16px;cursor:pointer;box-shadow:3px 3px 0 #f6d646;display:flex;gap:6px;align-items:center}
    .fab:hover{background:#163275}
    .panel{font:14px/1.45 system-ui,-apple-system,"Segoe UI",sans-serif;color:#14213d;background:#fff;border:2px solid #1d3f8f;
      border-radius:14px;box-shadow:6px 6px 0 #f6d646;width:400px;max-width:calc(100vw - 36px);padding:12px;margin-bottom:10px}
    .hidden{display:none!important}
    .top{display:flex;align-items:center;gap:8px;margin-bottom:8px} .top b{color:#1d3f8f;font-size:15px}
    .x{margin-left:auto;border:0;background:none;font-size:16px;cursor:pointer;color:#5b6787}
    input,select{font:inherit;border:1px solid #c8d3ea;border-radius:8px;padding:7px 9px;color:#14213d;background:#fff}
    input{width:100%} select{padding:4px 6px;font-size:13px}
    ul{list-style:none;margin:8px 0 0;padding:0;max-height:300px;overflow:auto}
    li{padding:7px 8px;border-radius:8px;cursor:pointer} li:hover,li.on{background:#eef3fc}
    li .l{font-weight:600} li .k{font:12px ui-monospace,Menlo,monospace;color:#5b6787;margin-left:6px}
    li .t{font-size:13px;color:#33405e;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
    li .warn{color:#b26b00;font-size:12px}
    .msg{font-size:13px;margin-top:8px} .ok{color:#2f6b40} .err{color:#b3261e} .muted{color:#5b6787}
    .row{display:flex;gap:8px;align-items:center;margin-top:8px;flex-wrap:wrap}
    button.go{font:600 13px system-ui,sans-serif;background:#1d3f8f;color:#fff;border:0;border-radius:99px;padding:6px 14px;cursor:pointer}
    button.ln{font:inherit;font-size:13px;border:0;background:none;color:#1d3f8f;text-decoration:underline;cursor:pointer;padding:0}
    code{font:12px ui-monospace,Menlo,monospace;background:#f3f5fa;padding:1px 4px;border-radius:4px;word-break:break-all}
    .bib{font-size:13px;border-top:1px solid #e3e8f3;margin-top:10px;padding-top:8px}
    #ref select{max-width:250px}
    #toast code{word-break:normal;white-space:nowrap}
    .bib ol{margin:6px 0 0;padding-left:18px} .bib li{padding:2px 0;cursor:default} .bib li:hover{background:none}
  </style>
  <div class="panel hidden" id="panel" role="dialog" aria-label="Cite with Citrello">
    <div class="top"><b>Cite with Citrello</b>
      <select id="cmd" title="The citation command">${COMMANDS.map((c) => `<option>${c}</option>`).join("")}</select>
      <button class="x" id="close" title="Close">✕</button></div>
    <input id="q" placeholder="Search your library, or paste a DOI or reference" autocomplete="off" spellcheck="false">
    <ul id="list"></ul>
    <div class="msg hidden" id="msg"></div>
    <div class="bib" id="ref"></div>
    <div class="bib" id="bib"></div>
  </div>
  <div class="panel hidden" id="toast" role="status" style="width:320px"></div>
  <div style="display:flex;justify-content:flex-end"><button class="fab" id="fab" title="Cite from your Citrello library (Ctrl+Shift+L)">🍋 Cite</button></div>`;
  const $ = (id) => root.getElementById(id);
  let items = [], sel = 0, timer = null, seq = 0, added = 0;

  chrome.storage.local.get("overleafCmd").then(({ overleafCmd }) => { if (COMMANDS.includes(overleafCmd)) $("cmd").value = overleafCmd; });
  $("cmd").onchange = () => chrome.storage.local.set({ overleafCmd: $("cmd").value });

  function say(text, kind) { const m = $("msg"); m.className = "msg " + (kind || ""); m.innerHTML = text; m.classList.toggle("hidden", !text); }

  function render() {
    const q = $("q").value.trim();
    let html = items.map((it, i) => `<li data-i="${i}" class="${i === sel ? "on" : ""}"><span class="l">${esc(it.label || it.key)}</span><span class="k">${esc(it.key)}</span>
      <div class="t">${esc(it.title)}${it.container ? ` · <i>${esc(it.container)}</i>` : ""}</div>
      ${/retract/i.test(it.reliability || "") ? '<div class="warn">⚠ Retracted: check before citing</div>' : ""}</li>`).join("");
    if (q && looksAddable(q)) html += `<li data-add="1" class="${items.length === sel ? "on" : ""}"><span class="l">+ Add to Citrello and cite</span>
      <div class="t">${esc(q.slice(0, 140))}</div></li>`;
    $("list").innerHTML = html;
    if (!html && q) say("Nothing in your library matches. Paste the paper's DOI or the full reference to add it.", "muted");
    else say("");
  }

  async function search() {
    const mine = ++seq;
    try {
      const d = await call("/api/clip/search", { q: $("q").value.trim() });
      if (mine !== seq) return;
      items = d.items || []; sel = 0;
      render();
      if (!d.total) say("Your Citrello library is empty. Paste a DOI to add a paper, or import your references in Citrello.", "muted");
    } catch (e) { if (mine === seq) { items = []; $("list").innerHTML = ""; say(esc(e.message), "err"); } }
  }

  async function cite(it) {
    const cmd = $("cmd").value;
    try {
      const r = await insert(it.key, cmd);
      call("/api/clip/cited", {}).catch(() => {});
      say(r.already ? `<code>${esc(it.key)}</code> is already in this citation.` : `Cited <code>${esc(it.key)}</code> ✓`, "ok");
      close(false);
      // a paper added to the library recently may not be in Overleaf's copy of citrello.bib yet
      const recent = it.created || (Date.now() - Date.parse(it.added || 0) < 24 * 3600 * 1000);
      if (recent && hasCitrelloBib() !== false) {
        toast(`<b>${esc(it.label || it.key)}</b> is new in your library. If it shows [?] after Recompile, refresh
          <code>citrello.bib</code> first.`, "Open citrello.bib", openBib);
      }
    } catch (e) { say(esc(e.message), "err"); }
  }

  async function addAndCite(text) {
    say("Looking it up and adding it to Citrello…", "muted");
    try {
      const it = await call("/api/clip/cite-add", { text });
      added++;
      if (!it.fulltext && (it.doi || it.url)) {  // its text too, in the background (with the person's access)
        chrome.runtime.sendMessage({ action: "fetch-text", papers: [{ key: it.key, doi: it.doi, url: it.url, title: it.title, type: it.type }] })
          .catch(() => {});
      }
      await cite(it);
      showBib();
    } catch (e) { say(esc(e.message), "err"); }
  }

  // a note above the Cite button (the panel is closed by then), with one action
  function toast(html, label, action) {
    const t = $("toast");
    t.innerHTML = `<div>${html}</div><div class="row"><button class="go" id="toastGo">${esc(label)}</button>` +
      `<button class="ln" id="toastX">Close</button></div>`;
    t.classList.remove("hidden");
    $("toastGo").onclick = () => { action(); t.classList.add("hidden"); };
    $("toastX").onclick = () => t.classList.add("hidden");
    clearTimeout(toast.timer);
    toast.timer = setTimeout(() => t.classList.add("hidden"), 20000);
  }
  // open citrello.bib in Overleaf's editor, where its Refresh button is (a click on it in the file list)
  function openBib() {
    const item = [...document.querySelectorAll('[role="treeitem"]')].find((el) => /citrello\.bib/i.test(el.textContent || ""));
    const target = item && (item.querySelector("button, [role=button], .item-name, span") || item);
    if (target) target.click();
    else say("Open citrello.bib in the file list on the left, then click Refresh.", "muted");
  }

  function pick(i) {
    if (i < items.length) return cite(items[i]);
    const q = $("q").value.trim();
    if (q && looksAddable(q)) return addAndCite(q);
  }

  // the footer: how the references get into Overleaf (citrello.bib), and a reminder to refresh it after adding
  // "Reference list": add \bibliographystyle + \bibliography{citrello} (or biblatex's lines) to the open file, or change
  // its style. Only the open file, only on a click.
  const bibCall = (op, style, kind) => chrome.runtime.sendMessage({ action: "overleaf-bib", op, style, kind }).catch(() => null);
  async function showRef() {
    const box = $("ref"), d = await bibCall("info");
    if (!d || !d.ok) { box.innerHTML = ""; return; }
    if (!d.hasDoc) {
      box.innerHTML = `<span class="muted">Reference list: open your main .tex file (the one with <code>\\begin{document}</code>) to add it.</span>`;
      return;
    }
    const kinds = d.biblatex ? ["biblatex"] : d.list || d.style ? ["bibtex"] : ["bibtex", "biblatex"];
    const opts = STYLES.filter((x) => kinds.includes(x[0]))
      .map(([k, id, name]) => `<option value="${k}:${id}"${id === d.style ? " selected" : ""}>${esc(name)}</option>`).join("") +
      (d.style && !STYLES.some((x) => x[1] === d.style) ? `<option value="${d.biblatex ? "biblatex" : "bibtex"}:${esc(d.style)}" selected>${esc(d.style)}</option>` : "") +
      `<option value="other">Other…</option>`;
    const has = d.list && d.citrello;
    box.innerHTML = (has ? `<b>Reference list:</b> ${esc(styleName(d.style || "?"))}`
        : d.list ? `<b>Reference list:</b> this file has one, but it doesn't read <code>citrello.bib</code> yet.`
        : `<b>Reference list:</b> not in this file yet, so citations show as [?].`) +
      `<div class="row"><select id="style">${opts}</select><button class="go" id="refGo">${has ? "Change style" : d.list ? "Add citrello.bib to it" : "Add the reference list"}</button></div>` +
      (d.style && has ? `<p class="muted" style="margin:6px 0 0">Journal templates often set the style: change it only if your journal allows.</p>` : "") +
      `<div id="refMsg"></div>`;
    $("refGo").onclick = async () => {
      let v = $("style").value;
      if (v === "other") {
        const name = (prompt("The style's name (a .bst file, e.g. ieeetr, or a biblatex style with \"biblatex:\" before it):") || "").trim();
        if (!name) return;
        v = /^biblatex:/i.test(name) ? `biblatex:${name.replace(/^biblatex:\s*/i, "")}` : `bibtex:${name}`;
      }
      const [kind, style] = v.split(":");
      if (has && style === d.style) return;
      const r = await bibCall("apply", style, kind);
      if (r && r.ok) { showRef(); say(has ? `Style changed to ${esc(styleName(style))}. Recompile to see it.` : "Reference list added. Recompile to see it.", "ok"); }
      else if (r && r.error === "mixed") $("refMsg").innerHTML = `<p class="err">This file uses ${d.biblatex ? "biblatex" : "BibTeX"}: choose one of its styles.</p>`;
      else $("refMsg").innerHTML = `<p class="err">Couldn't change the file. Click in the editor and try again.</p>`;
    };
  }

  async function showBib() {
    const box = $("bib"), has = hasCitrelloBib();
    if (has) {
      box.innerHTML = added
        ? `<b>New paper added.</b> Open <code>citrello.bib</code> in the file list and click <b>Refresh</b>, then Recompile.`
        : `<span class="muted">References come from <code>citrello.bib</code>. After adding papers, open it and click <b>Refresh</b>.</span>`;
      return;
    }
    box.innerHTML = `<b>So Overleaf knows your references:</b> add <code>citrello.bib</code> to this project once.
      <div class="row"><button class="go" id="getLink">Get my .bib link</button></div><div id="link"></div>`;
    $("getLink").onclick = async () => {
      $("getLink").disabled = true; $("getLink").textContent = "Getting it…";
      try {
        const d = await call("/api/clip/biblink", { make: true });
        if (d.desktop) {
          $("link").innerHTML = `<p class="muted">The .bib link comes from Citrello in the browser (citrello.app) with a free account.
            With Citrello for desktop: Documents → <b>Keep a .bib up to date</b>, in a folder Overleaf syncs with (Dropbox or Git).</p>`;
        } else if (d.error) {
          $("link").innerHTML = `<p class="err">${esc(d.error)}</p>`;
        } else if (!d.signed_in) {
          $("link").innerHTML = `<p class="muted">Sign in to Citrello first (Settings → Account, free): the link comes from your account.</p>`;
        } else {
          $("link").innerHTML = `<div class="row"><code id="url">${esc(d.url)}</code><button class="ln" id="copy">Copy</button></div>
            <ol><li>In Overleaf: <b>New file → From external URL</b>.</li><li>Paste the link, name the file <code>citrello.bib</code>.</li>
            <li>In your .tex: <code>\\bibliography{citrello}</code> (biblatex: <code>\\addbibresource{citrello.bib}</code>).</li></ol>
            <p class="muted" style="margin:6px 0 0">Anyone with the link can read your reference list. You can make a new link in Citrello's Settings.</p>`;
          $("copy").onclick = () => navigator.clipboard.writeText(d.url).then(() => { $("copy").textContent = "Copied ✓"; });
        }
        $("getLink").remove();
      } catch (e) {
        $("link").innerHTML = `<p class="err">${esc(e.message)}</p>`;
        $("getLink").disabled = false; $("getLink").textContent = "Try again";
      }
    };
  }

  function open() {
    $("panel").classList.remove("hidden");
    say(""); showBib(); showRef();
    $("q").focus(); $("q").select();
    search();
  }
  function close(refocus = true) {
    $("panel").classList.add("hidden");
    if (refocus) { const ed = document.querySelector(".cm-content"); if (ed) ed.focus(); }
  }

  $("fab").onclick = () => ($("panel").classList.contains("hidden") ? open() : close());
  $("close").onclick = () => close();
  $("q").addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(search, 180); });
  $("q").addEventListener("keydown", (e) => {
    const n = items.length + ($("q").value.trim() && looksAddable($("q").value.trim()) ? 1 : 0);
    if (e.key === "ArrowDown") { e.preventDefault(); sel = Math.min(sel + 1, Math.max(n - 1, 0)); render(); }
    else if (e.key === "ArrowUp") { e.preventDefault(); sel = Math.max(sel - 1, 0); render(); }
    else if (e.key === "Enter") { e.preventDefault(); pick(sel); }
    else if (e.key === "Escape") { e.preventDefault(); close(); }
    e.stopPropagation();  // keys typed here are not Overleaf's shortcuts
  });
  $("list").addEventListener("mousedown", (e) => e.preventDefault());  // keep the editor's cursor where it was
  $("list").addEventListener("click", (e) => {
    const li = e.target.closest("li");
    if (!li) return;
    if (li.dataset.add) addAndCite($("q").value.trim());
    else pick(Number(li.dataset.i));
  });
  // Ctrl+Shift+L (⌘+Shift+L on a Mac) opens it from the editor
  document.addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && e.shiftKey && !e.altKey && e.code === "KeyL") { e.preventDefault(); e.stopPropagation(); open(); }
  }, true);

  (document.body || document.documentElement).appendChild(host);
})();
