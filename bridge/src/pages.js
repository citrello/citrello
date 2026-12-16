import { FEATURE_GROUPS } from "./features.js";
// Small HTML pages served by the bridge: home, sign-in for connectors, privacy, unsubscribe.

export const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) =>
  ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);

const CSS = `
:root{--bg:#fffdf6;--card:#fff;--ink:#2b2a26;--muted:#6f6b60;--line:#e9e4d4;--accent:#e2b007;--accent-ink:#2b2a26;
--err:#b3261e;--ok:#2e7d32}
@media (prefers-color-scheme:dark){:root{--bg:#1c1b18;--card:#262521;--ink:#f3efe3;--muted:#b4ae9c;--line:#3a3832;
--accent:#f2c94c;--accent-ink:#1c1b18;--err:#ff8a80;--ok:#81c784}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);
font:16px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
main{max-width:520px;margin:0 auto;padding:40px 16px}
.brand{display:flex;align-items:center;gap:10px;font-weight:700;font-size:20px;margin-bottom:24px}
.logo{width:32px;height:32px;border-radius:9px;background:var(--accent);color:var(--accent-ink);display:grid;
place-items:center;font-weight:800}
.card{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:24px}
h1{font-size:22px;margin:0 0 8px}p{margin:8px 0}.muted{color:var(--muted)}.small{font-size:14px}
label{display:block;font-weight:600;margin:16px 0 6px}
input[type=email],input[type=text]{width:100%;padding:11px 12px;border:1px solid var(--line);border-radius:10px;
background:var(--bg);color:var(--ink);font-size:16px}
input.code{letter-spacing:6px;font-size:22px;text-align:center}
button{margin-top:18px;width:100%;padding:12px;border:0;border-radius:10px;background:var(--accent);
color:var(--accent-ink);font-weight:700;font-size:16px;cursor:pointer}
button.link{background:none;color:var(--muted);width:auto;padding:0;margin-top:12px;font-weight:400;
text-decoration:underline;font-size:14px}
.check{display:flex;gap:8px;align-items:flex-start;font-weight:400;font-size:14px}
.err{color:var(--err)}.ok{color:var(--ok)}code{background:var(--bg);border:1px solid var(--line);border-radius:6px;
padding:1px 6px;word-break:break-all}a{color:inherit}ol{padding-left:20px}`;

export function page(title, body, status = 200) {
  const html = `<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>${esc(title)}</title>
<link rel="icon" href="/favicon.svg" type="image/svg+xml"><link rel="icon" href="/icon.png" type="image/png" sizes="192x192"><link rel="apple-touch-icon" href="/icon.png">
<style>${CSS}</style></head><body><main><div class="brand"><div class="logo">C</div>Citrello</div>
${body}</main></body></html>`;
  return new Response(html, { status, headers: {
    "Content-Type": "text/html; charset=utf-8",
    "X-Frame-Options": "DENY",
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; form-action 'self' https: http://localhost:* http://127.0.0.1:*; frame-ancestors 'none'",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
  } });
}

export function home(origin) {
  return page("Citrello connector", `<div class="card"><h1>Citrello connector</h1>
<p>Use your Citrello reference library from ChatGPT or Claude on the web and on your phone.</p>
<ol class="small">
<li>Open the Citrello app on your computer and sign in (Settings → Account).</li>
<li>Add a connector with this address:<br><code>${esc(origin)}/mcp</code></li>
<li>Sign in with the same email when asked.</li></ol>
<p class="small muted">The library stays on your computer. Citrello needs to be running for the connector to reach it.</p>
<p class="small"><a href="https://citrello.app">citrello.app</a> · <a href="/privacy">Privacy</a></p></div>`);
}

// The sign-in page an OAuth client (ChatGPT, claude.ai) sends the user to.
export function authorize({ params, client, step, email = "", error = "", info = "" }) {
  const hidden = Object.entries(params)
    .map(([k, v]) => `<input type="hidden" name="${esc(k)}" value="${esc(v)}">`).join("");
  let host = "";
  try { host = new URL(params.redirect_uri).host; } catch {}
  const who = `<p><b>${esc(client.name || "An app")}</b> <span class="muted small">(${esc(host)})</span>
wants to use your Citrello library: search, add and format your references.</p>`;
  const msg = (error ? `<p class="err small">${esc(error)}</p>` : "") + (info ? `<p class="ok small">${esc(info)}</p>` : "");
  if (step === "code") {
    return page("Sign in to Citrello", `<div class="card"><h1>Check your email</h1>${who}
<p class="small muted">We sent a 6-digit code to <b>${esc(email)}</b>. It expires in 10 minutes.</p>${msg}
<form method="post">${hidden}<input type="hidden" name="email" value="${esc(email)}">
<input type="hidden" name="step" value="verify">
<label for="code">Code</label><input id="code" class="code" name="code" type="text" inputmode="numeric"
autocomplete="one-time-code" pattern="[0-9 ]*" maxlength="8" required autofocus>
<button type="submit">Allow access</button></form>
<form method="post">${hidden}<input type="hidden" name="step" value="start">
<button class="link" type="submit">Use a different email</button></form></div>`);
  }
  return page("Sign in to Citrello", `<div class="card"><h1>Sign in to Citrello</h1>${who}${msg}
<form method="post">${hidden}<input type="hidden" name="step" value="send">
<label for="email">Email</label><input id="email" name="email" type="email" value="${esc(email)}"
autocomplete="email" required autofocus>
<p class="small muted">Use the email you signed in with in the Citrello app.</p>
<button type="submit">Email me a code</button></form>
<p class="small muted">New to Citrello? Get the free app at <a href="https://citrello.app">citrello.app</a>.</p></div>`);
}

export function message(title, text, status = 200) {
  return page(title, `<div class="card"><h1>${esc(title)}</h1><p>${esc(text)}</p></div>`, status);
}

export function unsubscribe(params, done) {
  if (done) return message("Unsubscribed", "You won't get emails about new features any more. " +
    "You can turn them back on in the Citrello app (Settings → Account).");
  return page("Unsubscribe", `<div class="card"><h1>Unsubscribe</h1>
<p>Stop emails about new Citrello features?</p>
<form method="post"><input type="hidden" name="u" value="${esc(params.u)}">
<input type="hidden" name="s" value="${esc(params.s)}"><button type="submit">Unsubscribe</button></form></div>`);
}

export function privacy() {
  // the full policy is on the website; this page is the short version for people who arrive at mcp.citrello.app
  return page("Citrello privacy", `<div class="card"><h1>Privacy</h1>
<p>Citrello's privacy policy is at <a href="https://citrello.app/privacy">citrello.app/privacy</a>. In short:</p>
<p>Your library is on your computer, or, in the web app when you're signed in, in a cloud copy for your account
(stored with Cloudflare in the EU, deleted when you turn it off or delete your account). When Claude or ChatGPT uses
Citrello, the request passes through this server to your open Citrello, or is answered from your cloud copy; the
contents aren't kept. For your account we keep your email, when you signed up and were last active, the devices you
signed in on, which days you used Citrello and from where, and whether you want feature emails.</p>
<p>We don't sell or share your data. You can delete your account and everything we store about you in Citrello
(Settings → Account). Questions: hello@citrello.app.</p></div>`);
}

// The admin dashboard (/admin): an empty page that asks for the admin key, keeps it in this tab only (sessionStorage),
// and shows /admin/stats. No numbers are in the page itself.
// The admin dashboard (/admin): an empty page that asks for the admin key, keeps it in this tab only (sessionStorage),
// and shows /admin/stats and /admin/users. No numbers are in the page itself. Charts are drawn here as SVG (no libraries).
export function admin() {
  const html = `<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Citrello dashboard</title><meta name="robots" content="noindex">
<link rel="icon" href="/favicon.svg" type="image/svg+xml">
<style>
:root{--cobalt:#1d3f8f;--cobalt-soft:rgba(29,63,143,.14);--lemon:#f6d646;--leaf:#3e7b4f;--ink:#14213d;--muted:#5b6478;--faint:#8a93a6;
  --line:#e3e8f2;--grid:#eef1f7;--bg:#f6f8fc;--card:#fff;--sky:#eef3fb;--bad:#b3261e;--good:#2f7a45;--shadow:0 1px 2px rgba(20,33,61,.05)}
@media (prefers-color-scheme:dark){:root:not([data-theme="light"]){--cobalt:#8fb0ff;--cobalt-soft:rgba(143,176,255,.18);--ink:#e8ecf6;--muted:#a3acc0;--faint:#7d869a;
  --line:#2a3246;--grid:#222a3c;--bg:#0f1420;--card:#171e2d;--sky:#1d2638;--bad:#ff8a80;--good:#7fd19a;--shadow:none}}
*{box-sizing:border-box}body{margin:0;font:15px/1.45 system-ui,-apple-system,"Segoe UI",sans-serif;color:var(--ink);background:var(--bg)}
main{max-width:1180px;margin:0 auto;padding:24px 16px 64px}
header{display:flex;align-items:flex-end;justify-content:space-between;gap:12px;flex-wrap:wrap;margin-bottom:8px}
h1{color:var(--cobalt);font:700 28px Georgia,serif;margin:0}
h2{font-size:13px;text-transform:uppercase;letter-spacing:.07em;color:var(--muted);margin:30px 0 10px;font-weight:700}
h3{font-size:15px;margin:0 0 2px}.muted{color:var(--muted);font-size:13px}.err{color:var(--bad)}
.bar{display:flex;gap:10px;align-items:center;flex-wrap:wrap;font-size:13px;color:var(--muted)}
.kpis{display:grid;grid-template-columns:repeat(auto-fill,minmax(160px,1fr));gap:12px}
.card{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:14px 16px;box-shadow:var(--shadow);min-width:0}
.kpi b{display:block;font:700 30px/1.15 Georgia,serif;color:var(--ink);font-variant-numeric:tabular-nums}
.kpi span{color:var(--muted);font-size:13px}.kpi small{display:block;color:var(--faint);font-size:12px;margin-top:2px}
.live{display:inline-block;width:9px;height:9px;border-radius:50%;background:var(--good);margin-right:6px;vertical-align:middle;box-shadow:0 0 0 3px rgba(47,122,69,.18)}
.two{display:grid;grid-template-columns:repeat(auto-fit,minmax(340px,1fr));gap:12px}
.chart{position:relative;margin-top:10px}.chart svg{display:block;width:100%;height:220px;overflow:visible}
.chart text{fill:var(--faint);font-size:11px;font-family:inherit}
.tip{position:absolute;pointer-events:none;background:var(--card);border:1px solid var(--line);border-radius:10px;padding:6px 10px;font-size:12px;
  box-shadow:0 4px 14px rgba(20,33,61,.12);white-space:nowrap;display:none;z-index:2}.tip b{font-size:14px}
.seg{display:inline-flex;border:1px solid var(--line);border-radius:999px;overflow:hidden}
.seg button{background:none;color:var(--muted);border:0;padding:4px 12px;font:inherit;font-size:12px;cursor:pointer;border-radius:0}
.seg button.on{background:var(--cobalt);color:#fff}
.funnel .row{display:grid;grid-template-columns:minmax(150px,220px) 1fr 90px;gap:10px;align-items:center;margin:8px 0;font-size:14px}
.funnel .track{background:var(--grid);border-radius:6px;height:22px;overflow:hidden}
.funnel .fill{background:var(--cobalt);height:100%;border-radius:0 4px 4px 0;min-width:2px}
.funnel .num{text-align:right;font-variant-numeric:tabular-nums}.funnel .num small{color:var(--muted)}
.hero{font:700 44px/1 Georgia,serif;color:var(--cobalt)}
table{width:100%;border-collapse:collapse;font-size:14px}
.tablewrap{overflow-x:auto;background:var(--card);border:1px solid var(--line);border-radius:14px;box-shadow:var(--shadow)}
td,th{padding:8px 12px;border-bottom:1px solid var(--line);text-align:left;white-space:nowrap}th{background:var(--sky);font-size:12px;color:var(--muted);text-transform:uppercase;letter-spacing:.04em}
td.n,th.n{text-align:right;font-variant-numeric:tabular-nums}tr:last-child td{border-bottom:0}
.heat{display:inline-block;min-width:52px;text-align:center;border-radius:6px;padding:2px 6px}
form{display:flex;gap:8px;flex-wrap:wrap;margin-top:16px}input{flex:1;min-width:220px;font:inherit;padding:9px 12px;border:1px solid var(--line);border-radius:10px;background:var(--card);color:var(--ink)}
button{font:inherit;font-weight:700;border:0;border-radius:999px;background:var(--cobalt);color:#fff;padding:9px 18px;cursor:pointer}
button.link{background:none;color:var(--muted);text-decoration:underline;padding:0;font-weight:400}
.chips{display:flex;gap:6px;flex-wrap:wrap}.chips button{background:var(--card);color:var(--muted);border:1px solid var(--line);font-weight:600;padding:5px 12px;font-size:13px}
.chips button.on{background:var(--cobalt);color:#fff;border-color:var(--cobalt)}
.tables{display:grid;grid-template-columns:repeat(auto-fill,minmax(280px,1fr));gap:12px}
.note{font-size:12px;color:var(--faint);margin-top:6px}
</style></head><body><main>
<header><div><h1>Citrello dashboard</h1><div class="bar" id="when">Private: the numbers need your admin key (BRIDGE_ADMIN_TOKEN).</div></div>
<div class="bar" id="tools"></div></header>
<form id="login"><input type="password" id="key" placeholder="Admin key" autocomplete="off" aria-label="Admin key"><button>Show</button></form>
<p class="err" id="msg"></p>
<div id="out"></div>
<script>
(function () {
  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"]/g, (c) => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}[c]));
  const fmt = (n) => n == null ? "–" : Number(n).toLocaleString();
  const pct = (a, b) => b ? Math.round(100 * a / b) + "%" : "–";
  const DAY = 86400000;
  const iso = (d) => d.toISOString().slice(0, 10);
  const nice = (s) => new Date(s + "T00:00:00Z").toLocaleDateString(undefined, { day: "numeric", month: "short", timeZone: "UTC" });
  const kpi = (n, label, sub, live) => '<div class="card kpi"><b>' + (live && n > 0 ? '<i class="live"></i>' : '') + fmt(n) + '</b><span>' + esc(label) + '</span>' +
    (sub ? '<small>' + sub + '</small>' : '') + '</div>';
  const simple = (title, rows, cols) => '<div><h2>' + esc(title) + '</h2><div class="tablewrap"><table><tr>' +
    cols.map((c) => '<th' + (c[2] ? ' class="n"' : '') + '>' + esc(c[1]) + '</th>').join("") + '</tr>' +
    (rows.length ? rows.map((r) => '<tr>' + cols.map((c) => '<td' + (c[2] ? ' class="n"' : '') + '>' + esc(r[c[0]] == null ? "–" : r[c[0]]) + '</td>').join("") + '</tr>').join("")
                 : '<tr><td colspan="' + cols.length + '" class="muted">None yet</td></tr>') + '</table></div></div>';

  // every day from first to last (missing days are 0)
  function daily(rows, from, to) {
    const m = new Map(rows.map((r) => [r.day, r]));
    const out = [];
    for (let d = new Date(from + "T00:00:00Z"); iso(d) <= to; d = new Date(d.getTime() + DAY)) out.push({ day: iso(d), row: m.get(iso(d)) });
    return out;
  }

  // One series over days: kind "line" (with a soft area) or "bars". Hover: crosshair (line) or the bar, with a tooltip.
  function chart(el, points, kind, label, extra) {
    const W = Math.max(280, el.clientWidth), H = 220, L = 34, R = 10, T = 12, B = 26, w = W - L - R, h = H - T - B;
    const max = Math.max(1, ...points.map((p) => p.v));
    // a round top just above the highest value (1, 1.2, 1.5, 2, 2.5, 3, 4, 5, 6 or 8 times a power of ten), with a middle line
    const p10 = Math.pow(10, Math.floor(Math.log10(max)));
    const top = [1, 1.2, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10].map((m) => m * p10).find((v) => v >= max) || max;
    const ticks = [0, top / 2, top].filter((v, i, a) => a.indexOf(v) === i);
    const n = points.length, x = (i) => L + (n <= 1 ? w / 2 : (kind === "bars" ? (i + 0.5) * w / n : i * w / (n - 1))), y = (v) => T + h - (v / top) * h;
    let s = '<svg viewBox="0 0 ' + W + ' ' + H + '" role="img" aria-label="' + esc(label) + '">';
    for (const v of ticks) s += '<line x1="' + L + '" x2="' + (W - R) + '" y1="' + y(v) + '" y2="' + y(v) + '" stroke="var(--grid)"/>' +
      '<text x="' + (L - 6) + '" y="' + (y(v) + 4) + '" text-anchor="end">' + fmt(Math.round(v)) + '</text>';
    const every = Math.max(1, Math.ceil(n / Math.max(2, Math.floor(w / 70))));
    points.forEach((p, i) => { if (i % every === 0 || i === n - 1 && (n - 1) % every > every / 2)
      s += '<text x="' + x(i) + '" y="' + (H - 6) + '" text-anchor="middle">' + nice(p.day) + '</text>'; });
    if (kind === "bars") {
      const bw = Math.max(1, Math.min(18, w / n - 2));
      points.forEach((p, i) => { if (p.v > 0) {
        const r = Math.min(4, bw / 2), x0 = x(i) - bw / 2, y0 = y(p.v), y1 = y(0);
        s += '<path d="M' + x0 + ',' + y1 + 'V' + (y0 + r) + 'Q' + x0 + ',' + y0 + ' ' + (x0 + r) + ',' + y0 + 'H' + (x0 + bw - r) + 'Q' + (x0 + bw) + ',' + y0 + ' ' + (x0 + bw) + ',' + (y0 + r) + 'V' + y1 + 'Z" fill="var(--cobalt)"/>'; } });
    } else if (n) {
      const line = points.map((p, i) => (i ? "L" : "M") + x(i).toFixed(1) + "," + y(p.v).toFixed(1)).join("");
      s += '<path d="' + line + 'L' + x(n - 1) + ',' + y(0) + 'L' + x(0) + ',' + y(0) + 'Z" fill="var(--cobalt-soft)"/>' +
        '<path d="' + line + '" fill="none" stroke="var(--cobalt)" stroke-width="2" stroke-linejoin="round"/>' +
        '<circle cx="' + x(n - 1) + '" cy="' + y(points[n - 1].v) + '" r="4" fill="var(--cobalt)" stroke="var(--card)" stroke-width="2"/>';
    }
    s += '<line id="xh" x1="0" x2="0" y1="' + T + '" y2="' + (T + h) + '" stroke="var(--faint)" stroke-dasharray="3 3" visibility="hidden"/>' +
      '<circle id="xd" r="5" fill="var(--cobalt)" stroke="var(--card)" stroke-width="2" visibility="hidden"/>' +
      '<rect x="' + L + '" y="' + T + '" width="' + w + '" height="' + h + '" fill="transparent" id="hit"/></svg><div class="tip"></div>';
    el.innerHTML = s;
    const svg = el.querySelector("svg"), tip = el.querySelector(".tip"), xh = el.querySelector("#xh"), xd = el.querySelector("#xd");
    const move = (ev) => {
      const r = svg.getBoundingClientRect(), px = (ev.clientX - r.left) * W / r.width;
      const i = Math.max(0, Math.min(n - 1, Math.round(kind === "bars" ? (px - L) / (w / n) - 0.5 : (px - L) / (w / Math.max(1, n - 1)))));
      const p = points[i];
      xh.setAttribute("x1", x(i)); xh.setAttribute("x2", x(i)); xh.setAttribute("visibility", "visible");
      if (kind !== "bars") { xd.setAttribute("cx", x(i)); xd.setAttribute("cy", y(p.v)); xd.setAttribute("visibility", "visible"); }
      tip.innerHTML = '<div class="muted">' + nice(p.day) + '</div><b>' + fmt(p.v) + '</b> ' + esc(label) + (extra ? extra(p) : "");
      tip.style.display = "block";
      const left = x(i) * r.width / W;
      tip.style.left = Math.min(r.width - tip.offsetWidth, Math.max(0, left - tip.offsetWidth / 2)) + "px";
      tip.style.top = "-8px";
    };
    svg.addEventListener("pointermove", move);
    svg.addEventListener("pointerleave", () => { tip.style.display = "none"; xh.setAttribute("visibility", "hidden"); xd.setAttribute("visibility", "hidden"); });
  }

  let showAll = false;
  let S = null, U = [], range = sessionStorage.getItem("citrelloAdminRange") || "90", filter = "all", query = "", timer = null;
  const charts = [];
  function drawCharts() { for (const c of charts) c(); }
  window.addEventListener("resize", () => { clearTimeout(drawCharts.t); drawCharts.t = setTimeout(drawCharts, 150); });

  function render() {
    const s = S, i = s.installs || {}, c = s.claude_checks || {}, now = s.now || {}, f = s.funnel || {}, ret = s.returned || {};
    const today = iso(new Date());
    const signups = s.signups_by_day || [], first = signups.length ? signups[0].day : today;
    const asked = range === "all" ? first : iso(new Date(Date.now() - (Number(range) - 1) * DAY));
    const from = asked < first ? first : asked;  // nothing to show before the first account
    // cumulative accounts: count the ones before the window too
    let total = signups.filter((r) => r.day < from).reduce((a, r) => a + r.n, 0);
    const days = daily(signups, from, today);
    const cum = days.map((d) => ({ day: d.day, v: (total += d.row ? d.row.n : 0), add: d.row ? d.row.n : 0 }));
    const perDay = days.map((d) => ({ day: d.day, v: d.row ? d.row.n : 0 }));
    const actRows = s.active_by_day || [], since = s.activity_since;
    const byDay = {};
    for (const r of actRows) (byDay[r.day] = byDay[r.day] || {})[r.via] = r.n;
    const actFrom = since && since > from ? since : from;
    const act = daily([], actFrom, today).map((d) => ({ day: d.day, v: (byDay[d.day] || {}).all || 0, by: byDay[d.day] || {} }));
    const callRows = s.tool_calls_by_day || [], callBy = {};
    for (const r of callRows) (callBy[r.day] = callBy[r.day] || {})[r.outcome] = r.n;
    const calls = daily([], actFrom, today).map((d) => { const o = callBy[d.day] || {}; return { day: d.day, o, v: Object.values(o).reduce((a, b) => a + b, 0) }; });
    const week = signups.filter((r) => r.day >= iso(new Date(Date.now() - 6 * DAY))).reduce((a, r) => a + r.n, 0);
    // does the daily record cover the whole window? (it starts on activity_since); before that, "last seen" stands in
    const full = (n) => !!since && since <= iso(new Date(Date.now() - (n - 1) * DAY));
    const month = full(30) ? now.active_30d : s.active_users_30d;
    const stick = month ? Math.round(100 * now.active_today / month) + "%" : "–";

    // what people use: anonymous feature counts (src/features.js), per place and in the last 7 days
    const FEATURE_GROUPS = ${JSON.stringify(FEATURE_GROUPS)};
    const feat = {}, feat7 = {};
    for (const r of (s.features_30d || [])) { const f = (feat[r.feature] = feat[r.feature] || { n: 0, people: 0 }); f.n += r.n; f.people += r.people; f[r.place] = r.n; }
    for (const r of (s.features_7d || [])) feat7[r.feature] = r.n;
    const featRows = FEATURE_GROUPS.map(([group, names]) => '<tr><th colspan="7" style="text-align:left">' + esc(group) + '</th></tr>' +
      Object.entries(names).map(([k, words]) => { const f = feat[k] || {}; return '<tr><td>' + esc(words) + '</td><td class="n">' + fmt(f.n || 0) +
        '</td><td class="n">' + fmt(f.people || 0) + '</td><td class="n">' + fmt(f.desktop || 0) + '</td><td class="n">' + fmt(f.web || 0) +
        '</td><td class="n">' + fmt(f.word || 0) + '</td><td class="n">' + fmt(feat7[k] || 0) + '</td></tr>'; }).join("")).join("");
    // failed requests: the reason in plain words (src/activity.js errorKind)
    const ERROR_WORDS = { needs_citrello_open: "Citrello wasn't open", web_connector_file: "A file the web connector may not use",
      needs_desktop: "Needs the desktop app", needs_the_app: "Must be done in the app", file_not_found: "File not found",
      file_unreadable: "File couldn't be read", not_in_library: "Reference or project not in the library", library_busy: "Library busy",
      online_lookup_failed: "Online lookup failed", bad_input: "The AI sent incomplete or wrong details", protocol: "Connector error", other: "Other" };
    // tools: one row per tool
    const tools = {};
    for (const r of s.tools_30d || []) { const t = tools[r.tool] = tools[r.tool] || { tool: r.tool, total: 0 }; t[r.outcome] = r.n; t.total += r.n; }
    const toolRows = Object.values(tools).sort((a, b) => b.total - a.total);
    const allCalls = toolRows.reduce((a, t) => a + t.total, 0), closed = toolRows.reduce((a, t) => a + (t.closed || 0) + (t.closed_desktop || 0), 0);

    // ChatGPT and Claude side by side (by_ai: connected/used from the start, active days and requests from 15 Dec)
    const B = s.by_ai || {}, AI_NAMES = [["chatgpt", "ChatGPT"], ["claude", "Claude"], ["other", "Other AI apps"]];
    const aiTools = {}, aiReq = {}, aiOk = {};
    for (const r of B.tools_30d || []) {
      const t = (aiTools[r.tool] = aiTools[r.tool] || {}); t[r.ai] = (t[r.ai] || 0) + r.n;
      aiReq[r.ai] = (aiReq[r.ai] || 0) + r.n;
      if (r.outcome === "ok" || r.outcome === "cloud") aiOk[r.ai] = (aiOk[r.ai] || 0) + r.n;
    }
    const g = (o, k) => (o || {})[k] || 0;
    const aiRow = (label, fn, note) => '<tr><td>' + esc(label) + (note ? ' <span class="muted">' + esc(note) + '</span>' : '') + '</td>' +
      AI_NAMES.map(([k]) => '<td class="n">' + fn(k) + '</td>').join("") + '</tr>';
    const fromAi = B.since ? "from " + nice(B.since) : "from 15 Dec 2026";
    const fromTool = s.tool_use_since ? "from " + nice(s.tool_use_since) : "from 16 Dec 2026";
    const aiTable = '<h2>ChatGPT and Claude</h2><div class="tablewrap"><table><tr><th></th>' + AI_NAMES.map(([, t]) => '<th class="n">' + t + '</th>').join("") + '</tr>' +
      aiRow("Connected", (k) => fmt(g(B.connected, k))) +
      aiRow("Used a Citrello tool through it", (k) => fmt(g(B.used, k)), fromTool) +
      aiRow("Used a tool today", (k) => fmt(g(B.active_today, k)), fromTool) +
      aiRow("Used a tool in the last 7 days", (k) => fmt(g(B.active_7d, k)), fromTool) +
      aiRow("Connector on today (the AI checked in, maybe no use)", (k) => fmt(g(B.on_today, k))) +
      aiRow("Requests (30 days)", (k) => fmt(g(aiReq, k)), fromAi) +
      aiRow("Requests that worked", (k) => g(aiReq, k) ? pct(g(aiOk, k), g(aiReq, k)) : "–", fromAi) +
      '</table></div><p class="note">“Other AI apps”: connectors with a local address, such as Claude Code or Codex. Someone who connected both ChatGPT and Claude counts under both. ' +
      '“Connector on”: Claude and ChatGPT contact Citrello by themselves when a chat starts, so it doesn’t mean the person used Citrello; only “used a tool” does.</p>';

    const steps = [["Asked for a sign-in code", (f.signed_up || 0) + (f.sign_in_unfinished || 0)], ["Signed up", f.signed_up], ["Connected Claude or ChatGPT", f.connected_ai], ["   · ChatGPT", g(B.connected, "chatgpt")], ["   · Claude", g(B.connected, "claude")],
                   ["Their AI contacted Citrello (connector on)", f.ai_contacted],
                   ["Used a Citrello tool from their AI", f.used_ai], ["   · ChatGPT", g(B.used, "chatgpt")], ["   · Claude", g(B.used, "claude")],
                   ["Opened Citrello (app, web or Word)", f.opened_citrello], ["Checked claims", f.checked_claims], ["Paying", f.paying]];
    const VIA = { tool: "used a tool through AI", tool_chatgpt: "of which ChatGPT", tool_claude: "of which Claude", web: "web app", desktop: "desktop", word: "Word", ai: "AI connector on (not counted)" };
    const coh = s.cohorts || [];
    const heat = (a, b, ok) => { if (!ok) return '<span class="muted">·</span>'; const p = b ? a / b : 0;
      return '<span class="heat" style="background:rgba(29,63,143,' + (0.06 + p * 0.8).toFixed(2) + ');color:' + (p > 0.45 ? '#fff' : 'inherit') + '">' + pct(a, b) + '</span>'; };
    const weekAgo = (st, k) => new Date(st + "T00:00:00Z").getTime() + (k + 1) * 7 * DAY <= Date.now();

    $("out").innerHTML =
      '<h2>Right now</h2><div class="kpis">' +
        kpi(now.open_now, "have Citrello open now", "app or web-app tab connected", true) +
        kpi(now.active_15min, "active in the last 15 minutes", "a tool through their AI, Citrello open, or a sign-in") +
        kpi(now.active_today, "really used it today", "a tool through their AI (" + fromTool + ") or Citrello opened") +
        kpi(now.ai_on_today, "AI connector on today", "Claude/ChatGPT checked in; not necessarily used") +
        kpi(full(7) ? now.active_7d : s.active_users_7d, "active in the last 7 days", full(7) ? "weekly active" : "from “last seen” until a week of daily records exists") +
        kpi(full(30) ? now.active_30d : s.active_users_30d, "active in the last 30 days", full(30) ? "monthly active" : "from “last seen” until 30 days of daily records exist") +
        kpi(s.users, "accounts", "+" + fmt(week) + " in the last 7 days") +
      '</div>' + (since ? '<p class="note">Daily activity is recorded from ' + nice(since) + '. "Active in the last 15 minutes" and "came back" also cover the time before.</p>' :
                          '<p class="note">Daily activity starts being recorded with this version: the day-by-day numbers fill in from today.</p>') +
      '<header style="margin-top:22px"><h2 style="margin:0">Growth</h2><div class="seg" id="range">' +
        [["30", "30 days"], ["90", "90 days"], ["all", "All time"]].map(([k, t]) => '<button data-r="' + k + '" class="' + (range === k ? "on" : "") + '">' + t + '</button>').join("") +
      '</div></header>' +
      '<div class="two" style="margin-top:10px"><div class="card"><h3>Accounts over time</h3><div class="muted">Total accounts at the end of each day</div><div class="chart" id="cCum"></div></div>' +
        '<div class="card"><h3>New sign-ups per day</h3><div class="muted">' + fmt(perDay.reduce((a, p) => a + p.v, 0)) + ' in this period</div><div class="chart" id="cNew"></div></div></div>' +
      '<div class="two" style="margin-top:12px"><div class="card"><h3>People active per day</h3><div class="muted">Really used it: a tool through Claude/ChatGPT, web app, desktop or Word · today/month: ' + stick + '</div><div class="chart" id="cAct"></div></div>' +
        '<div class="card"><h3>Claude and ChatGPT requests per day</h3><div class="muted">Tool calls through the connector</div><div class="chart" id="cCalls"></div></div></div>' +
      '<h2>How far people get</h2><div class="two"><div class="card funnel">' +
        steps.map(([t, n]) => '<div class="row"><div' + (t.startsWith(" ") ? ' style="padding-left:16px;color:var(--muted)"' : '') + '>' + esc(t.trim()) + '</div><div class="track"><div class="fill" style="width:' + (steps[0][1] ? 100 * (n || 0) / steps[0][1] : 0).toFixed(1) + '%"></div></div>' +
          '<div class="num">' + fmt(n) + ' <small>' + pct(n || 0, steps[0][1]) + '</small></div></div>').join("") +
        '<p class="note">Each line counts the accounts that ever got there. "Their AI contacted Citrello" counts from ' + (since ? nice(since) : "today") + '; "Used a Citrello tool" ' + esc(fromTool) + '.</p></div>' +
        '<div class="card"><h3>Came back after their first day</h3><div class="hero">' + pct(ret.came_back, ret.eligible) + '</div>' +
          '<div class="muted">' + fmt(ret.came_back) + ' of ' + fmt(ret.eligible) + ' accounts older than a day used Citrello again on a later day: a tool through their AI (' + esc(fromTool) + ') or Citrello opened. The AI only checking in doesn’t count.</div>' +
          '<h3 style="margin-top:18px">Claude/ChatGPT requests that failed because Citrello was closed</h3><div class="hero" style="font-size:32px">' + pct(closed, allCalls) + '</div>' +
          '<div class="muted">' + fmt(closed) + ' of ' + fmt(allCalls) + ' requests in the last 30 days.</div></div></div>' +
      aiTable +
      '<h2>What people ask Claude and ChatGPT to do (30 days)</h2><div class="tablewrap"><table><tr><th>Tool</th><th class="n">Requests</th><th class="n">ChatGPT</th><th class="n">Claude</th><th class="n">Answered by open Citrello</th>' +
        '<th class="n">From the cloud copy</th><th class="n">Citrello closed</th><th class="n">Errors</th><th class="n">Worked</th></tr>' +
        (toolRows.length ? toolRows.map((t) => { const okN = (t.ok || 0) + (t.cloud || 0);
          return '<tr><td>' + esc(t.tool) + '</td><td class="n">' + fmt(t.total) + '</td><td class="n">' + fmt(g(aiTools[t.tool], "chatgpt")) + '</td><td class="n">' + fmt(g(aiTools[t.tool], "claude")) +
            '</td><td class="n">' + fmt(t.ok || 0) + '</td><td class="n">' + fmt(t.cloud || 0) +
            '</td><td class="n">' + fmt((t.closed || 0) + (t.closed_desktop || 0)) + (t.closed_desktop ? ' <span class="muted">(' + t.closed_desktop + ' desktop)</span>' : '') + '</td><td class="n">' + fmt((t.error || 0) + (t.cloud_error || 0)) + '</td><td class="n">' + pct(okN, t.total) + '</td></tr>'; }).join("")
          : '<tr><td colspan="9" class="muted">No requests recorded yet</td></tr>') + '</table></div>' +
      '<p class="note">ChatGPT and Claude columns count ' + esc(fromAi) + '.</p>' +
      '<h2>Why requests failed (last 30 days)</h2><div class="tablewrap"><table><tr><th>Tool</th><th>Reason</th><th class="n">Times</th></tr>' +
        ((s.tool_errors_30d || []).length ? s.tool_errors_30d.map((r) => '<tr><td>' + esc(r.tool) + '</td><td>' + esc(ERROR_WORDS[r.kind] || r.kind) + '</td><td class="n">' + fmt(r.n) + '</td></tr>').join("")
          : '<tr><td colspan="3" class="muted">No failed requests recorded yet (reasons are recorded from 9 December 2026)</td></tr>') + '</table></div>' +
      '<h2>What people use (last 30 days)</h2><p class="muted">Anonymous counts from the app, the web app and the Word panel ' +
        '(from 9 December 2026; each app sends yesterday’s counts the next time it opens). <b>App-days</b>: each computer or browser counts once per day it used the feature.</p>' +
        '<div class="tablewrap"><table><tr><th>Feature</th><th class="n">Times</th><th class="n">App-days</th><th class="n">Desktop</th><th class="n">Web</th><th class="n">Word</th><th class="n">Last 7 days</th></tr>' +
        featRows + '</table></div>' +
      '<h2>Do they keep using it? (weekly sign-up groups)</h2><div class="tablewrap"><table><tr><th>Signed up in the week of</th><th class="n">People</th>' +
        '<th class="n">Week 1</th><th class="n">Week 2</th><th class="n">Week 3</th><th class="n">Week 4</th></tr>' +
        (coh.length ? coh.map((r) => '<tr><td>' + nice(r.starts) + '</td><td class="n">' + fmt(r.size) + '</td>' +
          [r.w1, r.w2, r.w3, r.w4].map((v, k) => '<td class="n">' + heat(v, r.size, weekAgo(r.starts, k)) + '</td>').join("") + '</tr>').join("")
          : '<tr><td colspan="6" class="muted">None yet</td></tr>') + '</table></div>' +
      '<p class="note">Share of each group active again 1, 2, 3 and 4 weeks after signing up (from the daily activity record).</p>' +
      capacityHtml(s.capacity) +
      '<h2>Claude checks in Citrello</h2><div class="kpis">' + kpi(c.claim_checks_7d, "claim checks, 7 days") + kpi(c.claim_checks_30d, "claim checks, 30 days") +
        kpi(c.library_finds_30d, "“find another reference”, 30 days") + kpi(c.users_checking_30d, "people using them, 30 days") + kpi(c.credits_spent_30d, "credits spent, 30 days") + '</div>' +
      '<div class="tables">' + simple("Paying plans", s.plans || [], [["plan", "Plan"], ["every", "Billed"], ["n", "People", 1]]) +
        simple("Where signed-in people use it (30 days)", s.places_30d || [], [["place", "Where"], ["n", "People", 1]]) +
        simple("Desktop app: systems (30 days)", i.by_os_30d || [], [["os", "System"], ["n", "Computers", 1]]) +
        simple("Desktop app: versions (30 days)", i.by_version_30d || [], [["version", "Version"], ["n", "Computers", 1]]) + '</div>' +
      '<h2>Desktop app (anonymous daily count)</h2><div class="kpis">' + kpi(i.active_1d, "used today") + kpi(i.active_7d, "used in 7 days") + kpi(i.active_30d, "used in 30 days") +
        kpi(i.new_7d, "new in 7 days") + kpi(i.returning_30d, "came back, 30 days") + kpi(i.total, "installs ever") + '</div>' +
      '<h2>Accounts</h2><div class="bar" style="margin-bottom:10px"><input id="q" placeholder="Search emails" value="' + esc(query) + '" style="max-width:280px">' +
        '<div class="chips" id="chips">' + [["all", "All"], ["open", "Open now"], ["ai", "Used from AI"], ["chatgpt", "ChatGPT"], ["claude", "Claude"], ["connected", "Connected, never used"], ["news", "Feature emails"]]
          .map(([k, t]) => '<button data-f="' + k + '" class="' + (filter === k ? "on" : "") + '">' + t + '</button>').join("") + '</div>' +
        '<button class="link" id="csv">Download as CSV</button></div><div class="tablewrap" id="acctTable"></div>' +
      '<p class="note">For running Citrello. Send feature emails only to people with “Yes” under Feature emails.</p>';

    charts.length = 0;
    charts.push(() => chart($("cCum"), cum, "line", "accounts", (p) => p.add ? '<div class="muted">+' + fmt(p.add) + ' that day</div>' : ""));
    charts.push(() => chart($("cNew"), perDay, "bars", "new sign-ups"));
    charts.push(() => chart($("cAct"), act, "line", "people active", (p) => '<div class="muted">' +
      Object.keys(VIA).filter((k) => p.by[k]).map((k) => VIA[k] + " " + p.by[k]).join(" · ") + '</div>'));
    charts.push(() => chart($("cCalls"), calls, "bars", "requests", (p) => p.v ? '<div class="muted">' +
      [["ok", "answered"], ["cloud", "from cloud copy"], ["closed", "Citrello closed"], ["closed_desktop", "desktop app closed"], ["error", "errors"]].filter(([k]) => p.o[k]).map(([k, t]) => t + " " + p.o[k]).join(" · ") + '</div>' : ""));
    drawCharts();
    renderUsers();
    $("range").onclick = (e) => { const r = e.target.dataset && e.target.dataset.r; if (r) { range = r; sessionStorage.setItem("citrelloAdminRange", r); render(); } };
    $("chips").onclick = (e) => { const k = e.target.dataset && e.target.dataset.f; if (k) { filter = k; [...$("chips").children].forEach((b) => b.classList.toggle("on", b.dataset.f === k)); renderUsers(); } };
    $("q").oninput = (e) => { query = e.target.value; renderUsers(); };
    $("csv").onclick = downloadCsv;
  }

  // Capacity: each service next to its limit, with a status word (never colour alone)
  const size = (b) => b == null ? "–" : b < 1048576 ? Math.max(1, Math.round(b / 1024)) + " KB" : b < 1073741824 ? (b / 1048576).toFixed(1) + " MB" : (b / 1073741824).toFixed(2) + " GB";
  function meter(name, used, limit, show, note) {
    const p = limit ? used / limit : 0;
    const st = p >= 0.85 ? ["Act now", "var(--bad)"] : p >= 0.6 ? ["Watch", "#b7791f"] : ["OK", "var(--good)"];
    return '<div class="row"><div>' + esc(name) + (note ? '<div class="muted">' + esc(note) + '</div>' : '') + '</div><div class="track"><div class="fill" style="width:' +
      Math.min(100, 100 * p).toFixed(1) + '%;background:' + st[1] + '"></div></div><div class="num">' + show + ' <small style="color:' + st[1] + ';font-weight:700">' + st[0] + '</small></div></div>';
  }
  function capacityHtml(c) {
    if (!c) return "";
    const e = c.email, r = c.requests, st = c.storage, cl = c.claude, u = c.unpaywall;
    return '<h2>Capacity and limits</h2><div class="two"><div class="card funnel">' +
      meter("Emails today (Resend)", e.today, e.limit_day, fmt(e.today) + " / " + fmt(e.limit_day), "busiest day in 30 days: " + fmt(e.peak_day_30d)) +
      meter("Emails this month", e.month, e.limit_month, fmt(e.month) + " / " + fmt(e.limit_month)) +
      meter("Cloud copies (R2 storage)", st.bytes || 0, st.limit_bytes, size(st.bytes || 0) + " / " + size(st.limit_bytes),
            st.r2_on ? fmt(st.libraries) + " libraries, biggest " + size(st.biggest) + " · " + fmt(st.bib_files) + " .bib links" : "not switched on") +
      meter("Database (D1)", st.db_bytes || 0, st.db_limit_bytes, size(st.db_bytes) + " / " + size(st.db_limit_bytes)) +
      meter("Connector requests today", r.connector_today, r.limit_day, fmt(r.connector_today) + " / " + fmt(r.limit_day), "busiest day: " + fmt(r.connector_peak_day_30d)) +
      meter("Unpaywall today", u.today, u.limit_day, fmt(u.today) + " / " + fmt(u.limit_day)) +
      '<p class="note">Limits are the free plans’ unless set otherwise. Counting since ' + (c.counting_since ? nice(c.counting_since) : "today") + '.</p></div>' +
      '<div class="card"><h3>Claude (Anthropic), last 30 days</h3><div class="hero" style="font-size:32px">$' + (cl.est_cost_30d_usd || 0).toFixed(2) + '</div>' +
      '<div class="muted">estimated at Sonnet’s list price · ' + fmt(cl.calls_30d) + ' calls · ' + fmt(cl.in_tokens_30d) + ' tokens in, ' + fmt(cl.out_tokens_30d) + ' out</div>' +
      '<h3 style="margin-top:18px">Crossref and doi.org</h3><div class="muted">Reference lookups run on each person’s own computer or browser, so they never add up ' +
      'to one limit. Citrello’s server only asks doi.org when Claude adds a paper while Citrello is closed: ' + fmt(c.doi_org.today) + ' today, busiest day ' + fmt(c.doi_org.peak_day_30d) + '.</div></div></div>';
  }

  const day = (t) => t ? new Date(t * 1000).toLocaleDateString() : "–";
  const ago = (t) => { if (!t) return "–"; const m = Math.round((Date.now() / 1000 - t) / 60);
    return m < 2 ? "just now" : m < 60 ? m + " min ago" : m < 1440 ? Math.round(m / 60) + " h ago" : day(t); };
  function shown() {
    const q = query.trim().toLowerCase();
    return U.filter((r) => (!q || String(r.email).toLowerCase().includes(q)) &&
      (filter === "all" || filter === "open" && r.online || filter === "ai" && r.used_ai || filter === "connected" && r.connector && !r.used_ai || filter === "news" && r.newsletter ||
       (filter === "chatgpt" || filter === "claude") && String(r.ais || "").split(",").includes(filter)));
  }
  const aiNames = (ais) => String(ais || "").split(",").filter(Boolean).sort()
    .map((a) => ({ chatgpt: "ChatGPT", claude: "Claude", other: "Other" }[a] || a)).join(" + ") || "–";
  function renderUsers() {
    const all = shown(), rows = showAll ? all : all.slice(0, 50);
    $("acctTable").innerHTML = '<table><tr><th>Email</th><th>Signed up</th><th>Last active</th><th class="n">Active days</th><th>Uses</th><th>AI</th><th>Claude or ChatGPT</th>' +
      '<th class="n">Claim checks</th><th>Plan</th><th>Feature emails</th></tr>' +
      (rows.map((r) => '<tr><td>' + (r.online ? '<i class="live" title="Citrello open now"></i>' : '') + esc(r.email) +
        (r.reviewer ? ' <span class="muted">(reviewer account)</span>' : '') + '</td><td>' + day(r.created_at) + '</td><td>' + ago(r.last_seen) +
        '</td><td class="n">' + (r.active_days || "–") + '</td><td>' + esc(r.places || "–") + '</td><td>' + esc(aiNames(r.ais)) + '</td><td>' + (r.used_ai ? "Uses it" : r.ai_contacted ? "Connector on, no tool used yet" : r.connector ? "Connected" : "–") +
        '</td><td class="n">' + (r.claim_checks || "–") + '</td><td>' + esc(r.plan || "–") + '</td><td>' + (r.newsletter ? "Yes" : "–") + '</td></tr>').join("") ||
       '<tr><td colspan="10" class="muted">Nobody here</td></tr>') + '</table>' +
      (all.length > rows.length ? '<p style="padding:8px 12px;margin:0"><button class="link" id="more">Show all ' + all.length + '</button></p>' : '');
    if ($("more")) $("more").onclick = () => { showAll = true; renderUsers(); };
  }
  function downloadCsv() {
    const cols = ["email", "created_at", "last_seen", "active_days", "places", "ais", "connector", "used_ai", "claim_checks", "plan", "newsletter"];
    const cell = (v) => { v = v == null ? "" : String(v); return /[",\\n]/.test(v) ? '"' + v.replace(/"/g, '""') + '"' : v; };
    const when = (t) => t ? new Date(t * 1000).toISOString() : "";
    const csv = [cols.join(",")].concat(shown().map((r) => cols.map((k) => cell(k === "created_at" || k === "last_seen" ? when(r[k]) : r[k])).join(","))).join("\\n");
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([csv], { type: "text/csv" }));
    a.download = "citrello-accounts-" + iso(new Date()) + ".csv";
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  }

  // Everything on the dashboard as text to paste into a chat with Claude: all the numbers, and one line per account
  // without its email (signed up, last active, active days, where, AI, claim checks, plan, feature emails)
  async function copyForClaude() {
    const d = (t) => t ? new Date(t * 1000).toISOString().slice(0, 10) : "";
    const accounts = U.filter((r) => !r.reviewer).map((r) => [d(r.created_at), d(r.last_seen), r.active_days || 0, r.places || "",
      (r.used_ai ? "uses AI" : r.connector ? "connected" : "") + (r.ais ? " (" + r.ais + ")" : ""), r.claim_checks || 0, r.plan || "", r.newsletter ? 1 : 0, r.online ? "open now" : ""].join("|"));
    const text = "Citrello dashboard snapshot, " + new Date().toISOString().slice(0, 16).replace("T", " ") + " UTC (no emails)\\n\\n" +
      "NUMBERS (JSON):\\n" + JSON.stringify(S) + "\\n\\nACCOUNTS (" + accounts.length + ", newest first; signed up|last active|active days|uses|Claude or ChatGPT|claim checks|plan|feature emails|now):\\n" +
      accounts.join("\\n");
    const b = $("copyAi");
    try { await navigator.clipboard.writeText(text); b.textContent = "Copied: paste it into the chat"; }
    catch {
      const t = document.createElement("textarea");
      t.value = text; t.style.cssText = "width:100%;height:200px;margin-top:10px";
      $("out").prepend(t); t.select(); b.textContent = "Select all and copy the text below";
    }
    setTimeout(() => { b.textContent = "Copy for Claude"; }, 4000);
  }

  async function show(key) {
    $("msg").textContent = "";
    const auth = { headers: { Authorization: "Bearer " + key } };
    const r = await fetch("/admin/stats", auth);
    if (r.status === 401) { sessionStorage.removeItem("citrelloAdmin"); $("login").style.display = ""; return $("msg").textContent = "That key isn't right."; }
    if (!r.ok) return $("msg").textContent = "The numbers couldn't be loaded (" + r.status + ").";
    sessionStorage.setItem("citrelloAdmin", key);
    $("login").style.display = "none";
    S = await r.json();
    const u = await fetch("/admin/users?limit=500", auth).then((x) => x.json()).catch(() => ({}));
    U = u.users || [];
    $("when").innerHTML = "Updated " + new Date().toLocaleTimeString() + " · refreshes every minute";
    $("tools").innerHTML = '<button id="copyAi">Copy for Claude</button> <button class="link" id="again">Refresh now</button> · <button class="link" id="out_">Forget the key</button>';
    render();
    $("again").onclick = () => show(key);
    $("out_").onclick = () => { sessionStorage.removeItem("citrelloAdmin"); location.reload(); };
    $("copyAi").onclick = copyForClaude;
    clearTimeout(timer);
    timer = setTimeout(() => { if (document.visibilityState === "visible" && !document.activeElement.matches("input")) show(key).catch(() => {}); else timer = setTimeout(() => show(key).catch(() => {}), 60000); }, 60000);
  }
  $("login").onsubmit = (e) => { e.preventDefault(); const k = $("key").value.trim(); if (k) show(k).catch(() => $("msg").textContent = "The numbers couldn't be loaded."); };
  const saved = sessionStorage.getItem("citrelloAdmin");
  if (saved) show(saved).catch(() => {});
})();
</script></main></body></html>`;
  return new Response(html, { headers: {
    "Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store", "X-Frame-Options": "DENY", "Referrer-Policy": "no-referrer",
    "X-Robots-Tag": "noindex",
    "Content-Security-Policy": "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; img-src 'self' blob:; frame-ancestors 'none'",
  } });
}
