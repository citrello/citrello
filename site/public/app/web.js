// Citrello web app: the desktop app's interface (ui.html), with its requests answered in this browser.
// Every fetch("/api/...") the interface makes goes to worker.js (Citrello's Python, running here) instead of a
// local server, and links to /api/... files (exports, fixed documents) become downloads made in the browser.
(function () {
  "use strict";
  document.documentElement.classList.add("web");
  // a locally served copy can be pointed at a local test bridge: /app/?bridge=http://localhost:8787 (read now:
  // the page tidies the address bar when it starts)
  const params = new URLSearchParams(location.search);
  const LOCAL = ["localhost", "127.0.0.1"].includes(location.hostname);
  const bridge = params.get("bridge");
  // tests only (a locally served copy): a stand-in for Mendeley's sign-in page and API
  const mendeleyAuth = (LOCAL && params.get("mendeley_auth")) || "https://api.mendeley.com/oauth/authorize";
  const mendeleyApi = LOCAL && params.get("mendeley_api");

  // ---------- loading screen ----------
  const cover = document.createElement("div");
  cover.id = "webCover";
  cover.setAttribute("role", "status");
  cover.innerHTML = '<div class="wc-box"><div class="logo">citr<span>ello</span></div>' +
    '<p id="webCoverText">Opening Citrello…</p><div class="wc-bar"><div></div></div>' +
    '<p class="wc-fine">Everything runs in this browser. Your library stays on this computer.</p></div>';
  const style = document.createElement("style");
  style.textContent = `
    #webCover { position: fixed; inset: 0; z-index: 1000; display: grid; place-items: center; background: var(--bg, #f6f8fd);
      color: var(--ink, #14213d); font: 15px/1.5 Figtree, system-ui, sans-serif; text-align: center; padding: 16px; }
    #webCover .logo { font: 40px Gloock, Georgia, serif; color: var(--cobalt, #1d3f8f); }
    #webCover .logo span { color: var(--leaf, #3e7b4f); }
    #webCover .wc-bar { width: min(320px, 80vw); height: 6px; margin: 14px auto; border-radius: 3px; overflow: hidden;
      background: var(--line, #d5def0); }
    #webCover .wc-bar div { width: 30%; height: 100%; background: var(--lemon, #f6d646); animation: wcslide 1.4s ease-in-out infinite; }
    #webCover .wc-fine { color: var(--muted, #4a5774); font-size: 13px; }
    #webCover.err .wc-bar { display: none; }
    @keyframes wcslide { 0% { transform: translateX(-100%); } 100% { transform: translateX(340%); } }
    @media (prefers-reduced-motion: reduce) { #webCover .wc-bar div { animation: none; width: 100%; } }`;
  document.head.appendChild(style);
  const coverText = (t, err) => {
    const p = cover.querySelector("#webCoverText");  // works before the loading screen is on the page too
    if (p) p.textContent = t;
    cover.classList.toggle("err", !!err);
  };
  let coverGone = false;
  const hideCover = () => { coverGone = true; cover.remove(); };
  document.addEventListener("DOMContentLoaded", () => { if (!coverGone) document.body.appendChild(cover); });

  // ---------- the worker ----------
  let worker = null, readyResolve, readyReject;
  const ready = new Promise((res, rej) => { readyResolve = res; readyReject = rej; });
  ready.catch(() => {});
  const pending = new Map();
  const progress = new Map(); // path of a progress poll -> latest answer, while a job keeps Python busy
  let nextId = 0;

  function startWorker() {
    // this tab holds the library (one tab at a time): the Citrello extension uses this one, never a second
    document.documentElement.dataset.citrelloMain = "1";
    const q = new URLSearchParams();
    if (bridge) q.set("bridge", bridge);
    if (mendeleyApi) q.set("mendeley_api", mendeleyApi);
    worker = new Worker("worker.js" + (q.toString() ? "?" + q : ""));
    worker.onmessage = (ev) => {
      const m = ev.data;
      if (m.type === "status") coverText(m.text);
      else if (m.type === "ready") { hideCover(); readyResolve(); }
      else if (m.type === "error") { coverText(m.text + " Try reloading the page, or use another browser.", true); readyReject(new Error(m.text)); }
      else if (m.type === "progress") { if (m.body) progress.set(m.path, m.body); else progress.delete(m.path); }
      else if (m.type === "library-changed") {
        if (typeof loadLibrary === "function") loadLibrary();
        cloudSoon();
        webDocuments().catch(() => {});
      }
      else if (m.type === "papers") window.dispatchEvent(new CustomEvent("citrello-papers", { detail: m }));
      else if (m.type === "connection") window.dispatchEvent(new CustomEvent("citrello-connection", { detail: m.state }));
      else if (m.type === "storage-error") console.warn("Citrello: couldn't save to the browser's storage:", m.text);
      else if (m.type === "response" && pending.has(m.id)) { pending.get(m.id)(m); pending.delete(m.id); }
    };
    worker.onerror = (e) => { coverText("Citrello couldn't start: " + (e.message || "unknown error"), true); readyReject(e); };
  }

  // Ask for the browser to keep this site's storage (fewer automatic clean-ups, e.g. Safari after 7 days)
  if (navigator.storage && navigator.storage.persist) navigator.storage.persist().catch(() => {});

  // The browser button's pop-up (clip.html) uses the open Citrello tab when there is one: it asks over a
  // BroadcastChannel (same site only), and that tab answers its /api/clip/ requests. With no tab open, the pop-up
  // opens Citrello itself.
  const CLIP = !!window.CITRELLO_CLIP;
  // Citrello for Word opens this page to fetch papers (?word_fetch=…). When Citrello is already open in another tab,
  // this tab uses that one (its sign-in and library) instead of saying "already open": every request goes there.
  const WORD_FETCH = params.has("word_fetch") || (() => { try { return !!sessionStorage.getItem("citrelloWordFetch"); } catch { return false; } })();
  const RELAY_OK = CLIP || WORD_FETCH;
  const channel = "BroadcastChannel" in window ? new BroadcastChannel("citrello-web-app") : null;
  const me = Math.random().toString(36).slice(2);
  let relay = false; // this pop-up's requests go to the open Citrello tab
  let heard = Date.now(); // when the open tab last said anything
  // A tab opened for Word whose open Citrello tab stopped answering (frozen, or waiting for an answer nobody sees)
  // starts again and takes Citrello over.
  const TAKE = "citrelloTakeOver";
  const taking = (() => { try { const t = sessionStorage.getItem(TAKE); sessionStorage.removeItem(TAKE); return !!t; } catch { return false; } })();
  function openTabIsStuck() {
    try { sessionStorage.setItem(TAKE, "1"); } catch { return; }
    location.reload();
  }
  function watchOpenTab(id) {  // asked for something: as long as it answers, it's only busy
    if (!WORD_FETCH || CLIP) return;
    const look = () => {
      if (!pending.has(id)) return;
      const asked = Date.now();
      channel.postMessage({ type: "ping", from: me });
      setTimeout(() => {
        if (!pending.has(id)) return;
        if (heard < asked) openTabIsStuck(); else look();
      }, 8000);
    };
    setTimeout(look, 4000);
  }

  function askOpenTab() {
    if (channel && !worker && !relay) channel.postMessage({ type: "ping", from: me });
  }

  // One tab holds the library at a time: two tabs would each keep their own copy and overwrite each other's changes.
  // A newly opened tab takes over: the tab that had it saves, lets go and offers "Use Citrello here" (that tab takes
  // it back). So opening Citrello again (from the website, a link, a bookmark) always just works.
  let release = null;  // lets go of the lock this tab holds
  function holdLock(lock) {
    if (!lock) return null;
    startWorker();
    return new Promise((res) => { release = res; });  // kept while this tab has the library
  }
  function startHere() {
    if (!navigator.locks) return startWorker();
    navigator.locks.request("citrello-web-app", { ifAvailable: true }, (lock) => {
      if (relay) return null;
      if (lock) return holdLock(lock);
      if (RELAY_OK && !taking && (CLIP || Date.now() - heard < 25000)) {  // the open tab (maybe still starting): keep asking it
        coverText("Waiting for your open Citrello tab…");
        setTimeout(() => { askOpenTab(); if (!relay) setTimeout(startHere, 1000); }, 500);
        return null;
      }
      takeOver();
      return null;
    });
  }
  function takeOver() {
    coverText("Opening Citrello in this tab…");
    if (channel) channel.postMessage({ type: "takeover", from: me, at: Date.now() });
    let got = false;
    navigator.locks.request("citrello-web-app", (lock) => { got = true; return holdLock(lock); });
    // the other tab didn't answer (closed mid-way, or the browser froze it): take the lock anyway
    setTimeout(() => {
      if (!got) navigator.locks.request("citrello-web-app", { steal: true }, (lock) => { got = true; return holdLock(lock); });
    }, 6000);
  }
  // Another tab took over: save, stop, and offer to take Citrello back
  let movedAway = false, leaving = false;
  async function letGo(late) {
    if (leaving || !worker) return;
    leaving = true;
    // (late: this tab was frozen and the other one has been working since: saving now would undo its work)
    if (!late) try { await Promise.race([apiFetch(new URL("/api/web/flush", location.origin), { method: "POST" }), new Promise((r) => setTimeout(r, 3000))]); } catch {}
    movedAway = true;
    worker.terminate();
    worker = null;
    delete document.documentElement.dataset.citrelloMain;
    if (release) { release(); release = null; }
    const box = document.createElement("div");
    box.id = "webMoved";
    box.setAttribute("role", "dialog");
    box.innerHTML = '<div class="wc-box"><div class="logo">citr<span>ello</span></div>' +
      '<p>Citrello is open in another tab now.</p><p><button class="primary" id="webUseHere">Use Citrello here</button></p></div>';
    box.style.cssText = "position:fixed;inset:0;z-index:1001;display:grid;place-items:center;text-align:center;padding:16px;" +
      "background:var(--bg,#f6f8fd);color:var(--ink,#14213d);font:15px/1.5 Figtree,system-ui,sans-serif";
    box.querySelector(".logo").style.cssText = "font:40px Gloock,Georgia,serif;color:var(--cobalt,#1d3f8f)";
    box.querySelector(".logo span").style.color = "var(--leaf,#3e7b4f)";
    document.body.appendChild(box);
    box.querySelector("#webUseHere").onclick = () => location.reload();
  }

  if (channel) channel.addEventListener("message", async (ev) => {
    const m = ev.data || {};
    if (m.to === me) heard = Date.now();
    if (m.type === "pong" && m.to === me && RELAY_OK && !worker && !relay) {
      relay = true;
      hideCover();
      readyResolve();
    } else if (m.type === "response" && m.to === me && pending.has(m.id)) {
      pending.get(m.id)(m);
      pending.delete(m.id);
    } else if (m.type === "takeover" && m.from !== me && worker && !relay) {
      letGo(m.at && Date.now() - m.at > 5000);
    } else if (m.type === "ping" && worker && !relay) {
      channel.postMessage({ type: "alive", to: m.from });  // (maybe still starting)
      try { await ready; } catch (e) { return; }
      channel.postMessage({ type: "pong", to: m.from });
    } else if (m.type === "request" && m.to === "open-tab" && worker && !relay) {
      const url = new URL(m.path, location.origin);
      if (m.tab) window.userActiveAt = Date.now();  // the background downloads (ui.html) wait: they'd hold the other tab up
      let res;
      if (!m.tab && !url.pathname.startsWith("/api/clip/")) {  // the pop-up only adds what it found (a tab: anything)
        res = { status: 403, ctype: "application/json", body: new TextEncoder().encode('{"error":"not allowed"}') };
      } else {
        const r = await apiFetch(url, { method: m.method, headers: m.headers, body: m.body });
        const headers = Object.fromEntries([...r.headers].filter(([k]) => k !== "content-type"));  // (the cloud copy's stamp is one)
        res = { status: r.status, ctype: r.headers.get("Content-Type"), headers, body: new Uint8Array(await r.arrayBuffer()) };
        if ((url.pathname === "/api/clip/add" || url.pathname === "/api/clip/fulltext") && r.ok && typeof loadLibrary === "function") loadLibrary();
      }
      channel.postMessage({ type: "response", to: m.from, id: m.id, headers: {}, ...res });
    }
  });

  if (CLIP && channel) {
    askOpenTab();
    setTimeout(() => { if (!relay) startHere(); }, 600);
  } else {
    startHere();
  }

  // ---------- fetch("/api/...") -> worker ----------
  const realFetch = window.fetch.bind(window);
  const isApi = (url) => url.origin === location.origin && url.pathname.startsWith("/api/");

  async function bodyBytes(b) {
    if (b == null) return null;
    if (typeof b === "string") return new TextEncoder().encode(b);
    if (b instanceof ArrayBuffer) return new Uint8Array(b);
    if (ArrayBuffer.isView(b)) return new Uint8Array(b.buffer.slice(b.byteOffset, b.byteOffset + b.byteLength));
    if (b instanceof Blob) return new Uint8Array(await b.arrayBuffer());
    if (b instanceof URLSearchParams) return new TextEncoder().encode(b.toString());
    throw new Error("Unsupported request body");
  }

  async function apiFetch(url, opts) {
    const method = (opts.method || "GET").toUpperCase();
    const live = method === "GET" && progress.get(url.pathname + url.search);
    if (live) return new Response(live, { status: 200, headers: { "Content-Type": "application/json" } });
    await ready;
    const headers = {};
    new Headers(opts.headers || {}).forEach((v, k) => {
      // the desktop server's handler reads headers by their usual spelling (X-Filename, Content-Type…)
      headers[k.replace(/(^|-)([a-z])/g, (_, d, c) => d + c.toUpperCase())] = v;
    });
    if (movedAway) throw new Error("Citrello is open in another tab.");
    const body = await bodyBytes(opts.body);
    const id = ++nextId;
    const m = await new Promise((resolve) => {
      pending.set(id, resolve);
      if (relay) {
        channel.postMessage({ type: "request", to: "open-tab", from: me, id, method, tab: !CLIP,
                              path: url.pathname + url.search, headers, body });
        watchOpenTab(id);
      }
      else worker.postMessage({ type: "request", id, method,
                                path: url.pathname + url.search, headers, body }, body ? [body.buffer] : []);
    });
    if (method !== "GET" && m.status < 400 && url.pathname.startsWith("/api/library/")) stateSoon();  // papers added or removed
    return new Response(m.body, { status: m.status, headers: { "Content-Type": m.ctype, ...m.headers } });
  }

  window.fetch = function (input, opts) {
    const url = new URL(typeof input === "string" || input instanceof URL ? input : input.url, location.href);
    if (!isApi(url)) return realFetch(input, opts);
    return apiFetch(url, opts || {});
  };

  // ---------- links to /api/... files -> downloads made here ----------
  function fileName(disposition, fallback) {
    const star = /filename\*=UTF-8''([^;]+)/i.exec(disposition || "");
    if (star) return decodeURIComponent(star[1]);
    const plain = /filename="?([^";]+)"?/i.exec(disposition || "");
    return plain ? plain[1] : fallback;
  }
  async function download(url) {
    const r = await apiFetch(url, {});
    if (!r.ok) {
      const data = await r.json().catch(() => ({}));
      throw new Error(data.error || r.statusText);
    }
    const blob = await r.blob();
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = fileName(r.headers.get("Content-Disposition"), url.pathname.split("/").pop());
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 60000);
  }
  document.addEventListener("click", (e) => {
    const a = e.target.closest && e.target.closest("a[href]");
    if (!a) return;
    const url = new URL(a.getAttribute("href"), location.href);
    if (!isApi(url)) return;
    e.preventDefault();
    e.stopPropagation();
    download(url).then(() => window.dispatchEvent(new CustomEvent("citrello-downloaded", { detail: url.pathname })))
      .catch((err) => (typeof toast === "function" ? toast(err.message) : alert(err.message)));
  }, true);

  // ---------- backup and restore (Settings → Library), and the reminder in the Library ----------
  const DAY = 86400;
  let stateAsked = 0, stateTimer = null;
  const stateSoon = () => { clearTimeout(stateTimer); stateTimer = setTimeout(() => backupState().catch(() => {}), 500); };
  async function backupState() {
    const asked = ++stateAsked;  // several can be waiting at once: only the latest one's answer counts
    const r = await fetch("/api/web/state");
    const s = await r.json();
    const info = document.getElementById("webBackupInfo");
    if (info) info.textContent = s.last_backup
      ? `Last backup ${new Date(s.last_backup * 1000).toLocaleDateString()}: ${s.backup_count} references (${s.items} now).`
      : `No backup yet (${s.items} references).`;
    const nag = document.getElementById("webBackupNag");
    if (nag) {
      const session = await (await fetch("/api/ai/session")).json().catch(() => ({}));
      const ready = await cloudAvailable(session.bridge);
      if (asked !== stateAsked) return;
      // without the cloud copy switched on, signing in keeps nothing: then it's the backup reminder, as before
      const signedIn = !ready || !!session.signed_in, off = !ready || cloudOff();
      const old = !s.last_backup || Date.now() / 1000 - s.last_backup > 7 * DAY;
      const grown = s.items - (s.backup_count || 0) >= 10;
      // signed out: sign in, and the cloud copy keeps the library safe; signed in with the cloud copy off: backups
      const show = s.items > 0 && (!signedIn || (off && (old || grown)));
      nag.classList.toggle("hidden", !show);
      const signIn = document.getElementById("webNagSignIn"), backup = document.getElementById("webNagBackup");
      if (signIn) signIn.classList.toggle("hidden", signedIn);
      if (backup) backup.classList.toggle("hidden", !signedIn);
      document.getElementById("webBackupNagText").innerHTML = !signedIn
        ? "<b>Your library is only in this browser.</b> Sign in so you don't lose it: Citrello keeps a safe copy (stored in the EU) and brings it back on any computer."
        : s.last_backup ? `Your library is kept in this browser only. Your last backup has ${s.backup_count} of ${s.items} references.`
          : "Your library is kept in this browser only. Save a backup file in case the browser's data is cleared.";
    }
    const settings = document.getElementById("tab-settings");
    if (settings && !settings.classList.contains("hidden")) { cloudInfo(s).catch(() => {}); bibLinkInfo().catch(() => {}); }  // only when it's on screen
  }

  // ---------- the cloud copy: signed in, the library (with the papers' text) is saved to Citrello's server ----------
  // A few seconds after each change and once a minute. In a new browser it comes back by itself; when this browser
  // and the cloud copy both changed, the person chooses. Stored in the EU; turned off (and deleted) in Settings.
  const cloudOff = () => { try { return localStorage.getItem("citrelloCloudOff") === "1"; } catch { return false; } };
  let cloudReady = null;  // is the cloud copy switched on at Citrello's server? (asked once per visit)
  async function cloudAvailable(bridge) {
    if (cloudReady !== null || !bridge) return !!cloudReady;
    const stop = new AbortController(), t = setTimeout(() => stop.abort(), 8000);  // no answer: as when it's unreachable
    try { cloudReady = !!(await (await realFetch(bridge + "/api/cloud/available", { signal: stop.signal })).json()).ready; }
    catch { return false; } finally { clearTimeout(t); }
    return cloudReady;
  }
  let cloudBusy = false, cloudAgain = false, cloudTimer = null;
  async function cloudSession() {
    const s = await (await fetch("/api/ai/session")).json().catch(() => ({}));
    return s.signed_in ? s : null;
  }
  // leaving the page cancels what's in flight (the next visit saves again), instead of a cut-off request
  const cloudAbort = new AbortController();
  window.addEventListener("pagehide", () => cloudAbort.abort());
  const cloudCall = (sess, method, path, opts = {}) => realFetch(sess.bridge + path,
    { method, body: opts.body, signal: cloudAbort.signal, headers: { "Authorization": "Bearer " + sess.token, ...(opts.headers || {}) } });
  function cloudSay(text, kind) {
    const el = document.getElementById("webCloudMsg");
    if (el) { el.className = "notice " + (kind || "ok"); el.textContent = text; el.classList.toggle("hidden", !text); }
  }
  const seen = (info) => ({ "X-Saved-At": String(info.saved_at || ""), "X-From": info.device || "" });
  async function cloudRestore(sess, info) {
    const home = (on) => { window.citrelloWeb.fetching = on; if (typeof renderHomeLib === "function") renderHomeLib().catch(() => {}); };
    home(true);  // Home says the library is on its way, not that it's empty
    try { return await cloudFetch(sess, info); } finally { home(false); }
  }
  async function cloudFetch(sess, info) {
    const r = await cloudCall(sess, "GET", "/api/cloud/data");
    if (!r.ok) throw new Error("The cloud copy couldn't be downloaded.");
    const res = await fetch("/api/web/cloud-restore", { method: "POST", headers: seen(info), body: await r.arrayBuffer() });
    const d = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(d.error || "The cloud copy couldn't be restored.");
    if (typeof loadLibrary === "function") loadLibrary();
    if (d.items && typeof toast === "function") toast(`Your library is back: ${d.items} references from your cloud copy`);
    return d;
  }
  let askLater = false;  // there's a question about the two copies: asked when this tab is looked at
  document.addEventListener("visibilitychange", () => { if (!document.hidden && askLater) { askLater = false; cloudSync("visible"); } });
  async function cloudSync(why) {
    if (cloudOff()) return;
    while (cloudBusy && (why === "word" || why === "arrive")) await new Promise((r) => setTimeout(r, 300));  // (its answer is waited for)
    if (cloudBusy) { cloudAgain = true; return; }  // e.g. signing in while one runs: right after it, not a minute later
    cloudBusy = true;
    try {
      const sess = await cloudSession();
      if (!sess) return;
      const ir = await cloudCall(sess, "GET", "/api/cloud");
      const info = await ir.json().catch(() => ({}));
      if (!ir.ok || !info.ready) return;
      let st = await (await fetch("/api/web/state")).json();
      // another account's library in this browser (someone signed out and in as someone else): never copy one
      // account's library into another's cloud copy. Ask, and either open this account's library or leave both alone.
      const me = String(sess.email || ""), owner = String(st.cloud_owner || "");
      if (st.items > 0 && owner && me && owner.toLowerCase() !== me.toLowerCase()) {
        if (document.hidden) { askLater = true; return; }  // a question nobody sees would freeze this tab
        const unsaved = st.stamp !== st.cloud_stamp
          ? ` Changes made since it was last saved to ${owner}'s cloud copy stay only in this browser's backups.` : "";
        if (!confirm(`This browser has the library of ${owner} (${st.items} references), and you're now signed in as ${me}.\n\n` +
                     `OK: open ${me}'s library here. ${owner}'s library stays in its own cloud copy.${unsaved}\n` +
                     `Cancel: leave this browser's library as it is, and don't save it to ${me}'s cloud copy.`)) {
          return;
        }
        if (info.exists) { await cloudRestore(sess, info); return; }
        await fetch("/api/web/restore", { method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ items: [], projects: [] }) });
        await fetch("/api/web/cloud-owner", { method: "POST" });
        if (typeof loadLibrary === "function") loadLibrary();
        st = await (await fetch("/api/web/state")).json();
      }
      const changedHere = st.stamp !== st.cloud_stamp;
      // (the server keeps whole seconds: another device's change in the same second as this browser's save counts too)
      const changedThere = info.exists && info.device !== st.cloud_device && (info.saved_at > (st.cloud_at || 0) ||
        (info.saved_at >= Math.floor(st.cloud_at || 0) && info.device !== st.cloud_from));
      if (!info.exists && st.items === 0 && info.reviewer) {                   // the directories' reviewers: sample papers
        const r = await fetch("/word/samples.json");
        if (r.ok) {
          await fetch("/api/library/import", { method: "POST", body: await r.arrayBuffer(), headers: { "X-Filename": "samples.json" } });
          // the openly licensed ones' full text, so "Check the claim" and read_paper have a paper to read
          const texts = await fetch("/word/samples-text.json").then((x) => x.ok ? x.json() : {}).catch(() => ({}));
          for (const [key, t] of Object.entries(texts)) {
            if (key.startsWith("_") || !t.text) continue;
            await fetch("/api/clip/fulltext", { method: "POST", headers: { "Content-Type": "application/json", "X-Key": key },
              body: JSON.stringify({ text: t.text }) }).catch(() => {});
          }
          await cloudSave(sess);
          if (typeof loadLibrary === "function") loadLibrary();
        }
      } else if (changedThere && st.items > 0 && (info.device === "connector" || /^word:/.test(info.device || ""))) {
        // Claude or ChatGPT added references while no Citrello tab was open, or Citrello for Word saved papers and their
        // texts (they only add): merge, keep this browser's work
        const r = await cloudCall(sess, "GET", "/api/cloud/data");
        if (!r.ok) throw new Error("The cloud copy couldn't be downloaded.");
        const res = await fetch("/api/web/cloud-merge", { method: "POST", headers: seen(info), body: await r.arrayBuffer() });
        const d = await res.json().catch(() => ({}));
        if (!res.ok) throw new Error(d.error || "The cloud copy couldn't be read.");
        if (typeof loadLibrary === "function") loadLibrary();
        const from = info.device === "connector" ? "your AI chats" : "Word";
        if (d.added && typeof toast === "function") toast(`${d.added} reference${d.added === 1 ? "" : "s"} added from ${from}`);
        if (d.same) {  // nothing here that the cloud copy doesn't have: no need to send it all again
          const now = await (await fetch("/api/web/state")).json();
          await fetch("/api/web/cloud-saved", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ stamp: now.stamp, at: info.saved_at, from: info.device }) });
        } else await cloudSave(sess, st);
      } else if (info.exists && st.items === 0 && !st.emptied_here) await cloudRestore(sess, info); // a new browser: it comes back
      else if (changedThere && !changedHere) await cloudRestore(sess, info);  // another browser saved newer work
      else if (changedThere && changedHere) {                                  // both changed: the person chooses
        if (document.hidden) { askLater = true; return; }
        const when = new Date(info.saved_at * 1000).toLocaleString();
        if (confirm(`Your cloud copy (${info.items} references, saved ${when} in another browser) is different from ` +
                    `the library in this browser (${st.items} references).\n\nOK: use ${me ? me + "'s" : "the"} cloud copy here.\n` +
                    `Cancel: keep this browser's library and save it to ${me ? me + "'s" : "the"} cloud copy.`)) await cloudRestore(sess, info);
        else await cloudSave(sess, st);
      } else if (changedHere) await cloudSave(sess, st);
      else if (!owner && me && info.exists && !changedThere) await fetch("/api/web/cloud-owner", { method: "POST" });  // in step: an older browser learns whose it is
      backupState().catch(() => {});
    } catch (e) {
      cloudSay(e.message, "err");
    } finally {
      cloudBusy = false;
      if (cloudAgain) { cloudAgain = false; setTimeout(() => cloudSync(why), 0); }
    }
  }
  async function cloudSave(sess) {
    const b = await fetch("/api/web/cloud-bundle");
    const body = await b.arrayBuffer();
    const st = await (await fetch("/api/web/state")).json();
    const r = await cloudCall(sess, "PUT", "/api/cloud", { body, headers: { "Content-Type": "application/gzip",
      "X-Items": b.headers.get("X-Items") || "0", "X-Texts": b.headers.get("X-Texts") || "0", "X-Device": st.cloud_device } });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(d.error_description || "The cloud copy couldn't be saved.");
    await fetch("/api/web/cloud-saved", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ stamp: b.headers.get("X-Stamp"), at: d.saved_at, from: st.cloud_device }) });
    bibLinkPush(sess).catch(() => {});  // the .bib link for Overleaf follows the library
  }
  // ---------- the .bib link for Overleaf (bridge: src/biblink.js) ----------
  let bibLinkOn = null;  // null: not asked yet
  async function bibLinkPush(sess, force) {
    if (bibLinkOn === null) bibLinkOn = !!(await (await cloudCall(sess, "GET", "/api/biblink")).json().catch(() => ({}))).on;
    if (!bibLinkOn && !force) return;
    const bib = await (await fetch("/api/library/export?fmt=bib&project=*")).text();
    const r = await cloudCall(sess, "PUT", "/api/biblink/bib", { body: bib, headers: { "Content-Type": "text/plain; charset=utf-8" } });
    return r.json().catch(() => ({}));
  }
  function bibLinkSay(text, kind) {
    const el = document.getElementById("bibLinkMsg");
    if (el) { el.className = "notice " + (kind || "ok"); el.textContent = text; el.classList.toggle("hidden", !text); }
  }
  function bibLinkShow(info) {
    const on = !!(info && info.on);
    bibLinkOn = on;
    const off = document.getElementById("bibLinkOff"), box = document.getElementById("bibLinkOnBox");
    if (!off || !box) return;
    off.classList.toggle("hidden", on); box.classList.toggle("hidden", !on);
    if (on) {
      document.getElementById("bibLinkUrl").textContent = info.url;
      document.getElementById("bibLinkState").textContent = info.saved_at
        ? `${info.entries} references, updated ${new Date(info.saved_at * 1000).toLocaleString()}.` : "";
    }
  }
  async function bibLinkInfo() {
    if (!document.getElementById("bibLinkBox")) return;
    const sess = await cloudSession();
    if (!sess) { bibLinkShow(null); return; }
    bibLinkShow(await (await cloudCall(sess, "GET", "/api/biblink")).json().catch(() => ({})));
  }
  async function bibLinkAction(method, path) {
    bibLinkSay("");
    const sess = await cloudSession();
    if (!sess) return bibLinkSay("Sign in first (Settings → Account): the link comes from your account.", "warn");
    try {
      const r = await cloudCall(sess, method, path);
      const d = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(d.error_description || "That didn't work. Try again.");
      bibLinkShow(d);
      if (d.on) bibLinkShow(await bibLinkPush(sess, true));  // the .bib is there straight away
    } catch (e) { bibLinkSay(e.message, "err"); }
  }
  // the extension's Cite panel in Overleaf asks for the link (make: switch it on first). Not signed in: says so.
  window.citrelloBibLink = async (make) => {
    const sess = await cloudSession();
    if (!sess) return { on: false, signed_in: false };
    let info = await (await cloudCall(sess, "GET", "/api/biblink")).json().catch(() => ({}));
    if (!info.on && make) {
      const r = await cloudCall(sess, "POST", "/api/biblink");
      info = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(info.error_description || "The link couldn't be made. Try again.");
      bibLinkOn = true;
      info = (await bibLinkPush(sess, true)) || info;
      bibLinkInfo().catch(() => {});
    }
    return { on: !!info.on, url: info.url || "", entries: info.entries || 0, saved_at: info.saved_at || 0, signed_in: true };
  };
  async function ovlLinkMake() {  // Documents → "Writing in Overleaf?": the same .bib link as in Settings
    const box = document.getElementById("ovlLink");
    const esc = (t) => String(t).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
    box.innerHTML = '<span class="muted small">Making your link…</span>';
    try {
      const d = await window.citrelloBibLink(true);
      if (!d.signed_in) {
        box.innerHTML = '<div class="notice warn" style="margin:0">Sign in first (Settings → Account): the link comes from your account.</div>';
        return;
      }
      box.innerHTML = `<div class="g-copy"><code id="ovlLinkUrl">${esc(d.url)}</code><button data-copy-el="ovlLinkUrl">Copy</button></div>
        <p class="small" style="margin:6px 0 0">In Overleaf: <b>New file → From external URL</b>, paste it, name it <code>citrello.bib</code>,
        and use <code>\\bibliography{citrello}</code> (biblatex: <code>\\addbibresource{citrello.bib}</code>). After adding papers, open
        <code>citrello.bib</code> in Overleaf and click <b>Refresh</b>. Anyone with the link can read your reference list; you can make a new one in Settings.</p>`;
    } catch (err) {
      box.innerHTML = `<div class="notice err" style="margin:0">${esc(err.message)}</div><button id="ovlLinkMake">Try again</button>`;
    }
  }
  document.addEventListener("click", async (e) => {
    const id = e.target && e.target.id;
    if (id === "ovlLinkMake") return ovlLinkMake();
    if (id === "bibLinkOn") return bibLinkAction("POST", "/api/biblink");
    if (id === "bibLinkReset") {
      if (confirm("Make a new link? The old one stops working, so Overleaf needs the new one.")) return bibLinkAction("POST", "/api/biblink/reset");
      return;
    }
    if (id === "bibLinkStop") {
      if (confirm("Turn off the .bib link? Overleaf can't refresh from it any more (its last copy stays in your project).")) return bibLinkAction("DELETE", "/api/biblink");
      return;
    }
    const c = e.target.closest && e.target.closest("[data-copy-el]");
    if (c) {
      const t = document.getElementById(c.dataset.copyEl).textContent;
      await navigator.clipboard.writeText(t).catch(() => {});
      c.textContent = "Copied ✓"; setTimeout(() => { c.textContent = "Copy"; }, 2000);
    }
  });
  async function cloudInfo(st) {  // Settings: what's saved, and turning it off
    const el = document.getElementById("webCloudInfo");
    if (!el) return;
    const sess = await cloudSession();
    const on = document.getElementById("webCloudOn"), offBtn = document.getElementById("webCloudOff");
    if (!sess) { el.textContent = "Sign in to keep a safe copy (in the EU) that comes back on any computer.";
      on.classList.add("hidden"); offBtn.classList.add("hidden"); return; }
    if (cloudOff()) { el.textContent = "The cloud copy is off: your library is only in this browser.";
      on.classList.remove("hidden"); offBtn.classList.add("hidden"); return; }
    const info = await (await cloudCall(sess, "GET", "/api/cloud")).json().catch(() => ({}));
    on.classList.add("hidden"); offBtn.classList.toggle("hidden", !info.ready);
    el.textContent = !info.ready ? "Not switched on yet." : !info.exists ? "Saving…"
      : `Saved ${new Date(info.saved_at * 1000).toLocaleString([], { dateStyle: "medium", timeStyle: "short" })}: ${info.items} references and ${info.texts} papers' text · ` +
        `${(info.bytes / 1048576).toFixed(1)} of ${Math.round(info.limit_bytes / 1048576)} MB · in the EU` +
        (st && st.stamp !== st.cloud_stamp ? " · saving the latest changes…" : "");
  }
  async function cloudRemove() {
    if (!confirm("Turn off the cloud copy and delete it from Citrello's server? Your library stays in this browser.")) return;
    const sess = await cloudSession();
    if (sess) await cloudCall(sess, "DELETE", "/api/cloud");
    try { localStorage.setItem("citrelloCloudOff", "1"); } catch {}
    backupState().catch(() => {});
  }
  const cloudSoon = () => { clearTimeout(cloudTimer); cloudTimer = setTimeout(() => cloudSync("changed"), 6000); };
  // Word files the connector saved (Settings → ChatGPT and Claude)
  async function webDocuments() {
    const box = document.getElementById("webDocs");
    if (!box) return;
    const { documents } = await (await fetch("/api/web/documents")).json();
    box.innerHTML = "";
    const wrap = document.getElementById("webDocsBox");
    if (wrap) wrap.classList.toggle("hidden", !documents.length);  // only when there's something to download
    if (!documents.length) return;
    for (const d of documents) {
      const row = document.createElement("div");
      row.className = "row";
      row.style.margin = "4px 0";
      const a = document.createElement("a");
      a.href = "/api/web/documents/" + encodeURIComponent(d.name);
      a.textContent = d.name;
      const when = document.createElement("span");
      when.className = "muted";
      when.textContent = " · " + new Date(d.time * 1000).toLocaleString();
      row.append(a, when);
      box.appendChild(row);
    }
  }
  // Installing Citrello as an app (the browser's own install; manifest.webmanifest): the button shows only when the
  // browser offers it (Chrome, Edge), and goes once it's installed or when Citrello already runs as the app.
  let installPrompt = null;
  const installBox = () => document.getElementById("webInstallBox");
  window.addEventListener("beforeinstallprompt", (e) => {
    e.preventDefault();
    installPrompt = e;
    if (installBox()) installBox().classList.remove("hidden");
  });
  window.addEventListener("appinstalled", () => {
    installPrompt = null;
    if (installBox()) installBox().classList.add("hidden");
    if (typeof toast === "function") toast("Citrello is installed: open it from your apps, Start menu or Dock");
  });
  document.addEventListener("click", async (e) => {
    if (!e.target || e.target.id !== "webInstall" || !installPrompt) return;
    installPrompt.prompt();
    await installPrompt.userChoice.catch(() => null);
    installPrompt = null;
    if (installBox()) installBox().classList.add("hidden");
  });
  // when the connection changes, the sidebar shows it straight away
  window.addEventListener("citrello-connection", () => {
    if (typeof renderSideConn === "function") fetch("/api/account").then((r) => r.json()).then(renderSideConn).catch(() => {});
  });
  window.addEventListener("citrello-downloaded", (e) => { if (e.detail === "/api/web/backup") backupState(); });
  document.addEventListener("DOMContentLoaded", () => {
    if (CLIP) return;
    ready.then(backupState).catch(() => {});
    ready.then(() => {
      if (relay) return;  // the open tab does this
      cloudSync("start"); setInterval(() => cloudSync("timer"), 60000);
    }).catch(() => {});
    const nagSignIn = document.getElementById("webNagSignIn");
    if (nagSignIn) nagSignIn.onclick = () => typeof openSignIn === "function" && openSignIn(() => cloudSync("signin"),
      "Sign in so you don't lose your library: Citrello keeps a copy safe (stored in the EU) and brings it back on any computer.");
    const off = document.getElementById("webCloudOff"), on = document.getElementById("webCloudOn");
    if (off) off.onclick = () => cloudRemove().catch((e) => cloudSay(e.message, "err"));
    if (on) on.onclick = () => { try { localStorage.removeItem("citrelloCloudOff"); } catch {} cloudSync("on").then(() => backupState()); };
    document.addEventListener("click", (e) => {
      if (e.target.closest && e.target.closest('.side button.navb')) setTimeout(() => {
        backupState().catch(() => {});
        webDocuments().catch(() => {});
      }, 300);
    });
    const file = document.getElementById("webRestoreFile");
    if (file) file.addEventListener("change", async () => {
      const f = file.files[0];
      file.value = "";
      if (!f) return;
      const msg = document.getElementById("webRestoreMsg");
      if (!confirm(`Replace the library in this browser with the backup “${f.name}”?`)) return;
      const r = await fetch("/api/web/restore", { method: "POST", body: await f.arrayBuffer() });
      const data = await r.json().catch(() => ({}));
      msg.innerHTML = "";
      const div = document.createElement("div");
      div.className = "notice " + (r.ok ? "ok" : "err");
      div.textContent = r.ok ? `Restored: ${data.items} references.` : (data.error || "Couldn't restore.");
      msg.appendChild(div);
      if (r.ok) { if (typeof loadLibrary === "function") loadLibrary(); backupState(); }
    });
  });

  // ---------- settings made at deploy (config.json): e.g. Citrello's Mendeley app ----------
  let configPromise = null;
  const config = () => configPromise || (configPromise = realFetch("config.json", { cache: "no-store" })
    .then((r) => (r.ok ? r.json() : {})).catch(() => ({})));

  // ---------- "Import my Mendeley library": sign in to Mendeley in a pop-up ----------
  // Mendeley sends the person back to /app/mendeley.html with a short-lived token, which hands it to this tab.
  // No Citrello server is involved; the library is then read straight from Mendeley by this browser.
  async function mendeleyToken() {
    // open the window straight away: Safari only allows pop-ups opened during the click itself
    const w = window.open("", "citrello-mendeley", "width=520,height=720");
    if (!w) throw new Error("Your browser blocked the Mendeley window. Allow pop-ups for this site and click again.");
    const cfg = await config();
    if (!cfg.mendeley_client_id) {
      w.close();
      throw new Error("Mendeley import isn't set up yet. Export from Mendeley instead (see below).");
    }
    const state = Array.from(crypto.getRandomValues(new Uint8Array(16)), (b) => b.toString(16).padStart(2, "0")).join("");
    const url = mendeleyAuth + "?" + new URLSearchParams({ client_id: cfg.mendeley_client_id, response_type: "token",
      redirect_uri: location.origin + "/app/mendeley.html", scope: "all", state });
    const ch = new BroadcastChannel("citrello-mendeley");
    const answer = new Promise((resolve, reject) => {
      ch.onmessage = (ev) => {
        const m = ev.data || {};
        if (m.state !== state) return;
        ch.close();
        if (m.access_token) resolve(m.access_token);
        else reject(new Error("Mendeley didn't sign you in" + (m.error ? ": " + m.error : ".")));
      };
    });
    w.location.href = url;
    return answer;
  }
  config().then((cfg) => {
    const show = () => document.querySelectorAll(".mendeley-web").forEach((el) => el.classList.toggle("hidden", !cfg.mendeley_client_id));
    if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", show); else show();
  });

  // Signing out: the library goes with the account. It's saved to the account's cloud copy first, then this browser
  // forgets it (references, papers' text, checked documents); signing in again brings it back. When it can't be saved
  // (the cloud copy isn't available, or it's another account's library), the person decides: nothing is lost silently.
  // Returns false to stay signed in, "kept" (signed out, library left here) or "cleared".
  async function beforeSignOut() {
    const sess = await cloudSession();
    if (!sess) return "kept";
    const st = await (await fetch("/api/web/state")).json();
    const clear = async () => { await fetch("/api/web/sign-out-clear", { method: "POST" }); return "cleared"; };
    if (!st.items) return clear();
    const me = String(sess.email || ""), owner = String(st.cloud_owner || "");
    if (owner && me && owner.toLowerCase() !== me.toLowerCase()) {  // someone else's library: never into this account
      return confirm(`This browser's library (${st.items} references) belongs to ${owner}, not ${me}. Sign out and remove it ` +
                     `from this browser? It stays in ${owner}'s cloud copy if it was saved there.`) ? clear() : false;
    }
    if (!(await cloudAvailable(sess.bridge))) {
      return confirm(`Your library (${st.items} references) can't be saved to your account right now, so it stays in this ` +
                     "browser after you sign out (anyone using this browser can see it).\n\nSign out anyway?") ? "kept" : false;
    }
    if (cloudOff() && !confirm(`Save your library (${st.items} references) to your account before signing out? It's ` +
        "removed from this browser and comes back when you sign in again.\n\nOK: save it and sign out.\nCancel: stay signed in.")) {
      return false;
    }
    try { localStorage.removeItem("citrelloCloudOff"); } catch { /* private window */ }
    try { await cloudSave(sess); }
    catch (e) {
      return confirm(`Your library couldn't be saved to your account (${e.message}). It stays in this browser after you ` +
                     "sign out.\n\nSign out anyway?") ? "kept" : false;
    }
    return clear();
  }
  window.citrelloWeb = { ready, config, mendeleyToken, cloudSync, beforeSignOut, isGuest: () => relay };
})();
