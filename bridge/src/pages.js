// Small HTML pages served by the bridge: home, sign-in for connectors, privacy, unsubscribe.

export const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) =>
  ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);

const CSS = `
:root{--bg:#f7f9ff;--card:#fff;--ink:#14213d;--muted:#5b6781;--line:#d5dced;--cobalt:#1d3f8f;--on:#fff;--gold:#b98f00;
--err:#b3261e;--ok:#3e7b4f}
@media (prefers-color-scheme:dark){:root{--bg:#0f1730;--card:#18223f;--ink:#eef2ff;--muted:#a9b5d3;--line:#34416a;
--cobalt:#a9c0ff;--on:#0f1730;--gold:#f6d646;--err:#ff8a80;--ok:#8fd0a1}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);
font:16px/1.5 Figtree,system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
main{max-width:470px;margin:0 auto;padding:28px 16px}
.brand{display:flex;align-items:center;gap:9px;font:400 26px/1 Gloock,Georgia,serif;color:var(--cobalt);margin:0 0 18px}
.brand svg{width:34px;height:34px}.brand b{font-weight:400;color:var(--gold)}
.card{background:var(--card);border:1px solid var(--line);border-radius:16px;padding:24px}
h1{font:400 28px/1.15 Gloock,Georgia,serif;color:var(--cobalt);margin:0 0 8px}p{margin:8px 0}
.muted{color:var(--muted)}.small{font-size:14px}
input[type=email],input[type=text]{flex:1;min-width:0;width:100%;padding:11px 13px;border:1px solid var(--line);border-radius:12px;
background:var(--bg);color:var(--ink);font:inherit}
input.code{letter-spacing:6px;font-size:22px;text-align:center}
button{padding:11px 18px;border:0;border-radius:99px;background:var(--cobalt);color:var(--on);font:inherit;font-weight:600;cursor:pointer}
button.wide{width:100%;margin-top:14px;padding:13px}
button.link{background:none;color:var(--muted);padding:0;margin-top:12px;font-weight:400;text-decoration:underline;font-size:14px}
:focus-visible{outline:2px solid var(--cobalt);outline-offset:2px}
.row{display:flex;gap:8px}.check{display:flex;gap:9px;align-items:flex-start;font-size:14px;margin:14px 0 10px;cursor:pointer}
.check input{margin:3px 0 0;width:16px;height:16px;flex:none;accent-color:var(--cobalt)}
.gift{display:inline-block;white-space:nowrap;background:#f6d646;color:#14213d;border-radius:99px;padding:1px 10px;font-weight:700;font-size:14px}
#g{min-height:44px;margin-top:16px;display:flex;justify-content:center}
.or{display:flex;align-items:center;gap:10px;color:var(--muted);font-size:14px;margin:14px 0}
.or:before,.or:after{content:"";flex:1;height:1px;background:var(--line)}.noor{margin-top:18px}
.pair{display:flex;align-items:center;gap:12px;margin-bottom:16px}.pair svg{width:52px;height:52px}
.pair span{border:1px solid var(--line);border-radius:14px;height:52px;padding:0 10px;display:grid;place-items:center;font-weight:700;font-size:14px}
.pair i{width:34px;border-top:2.5px dashed var(--cobalt)}
ul.can{list-style:none;padding:0;margin:12px 0 6px}ul.can li{padding:7px 0 7px 27px;border-top:1px solid var(--line);position:relative}
ul.can li:before{content:"✓";position:absolute;left:4px;color:var(--ok);font-weight:700}
.err{color:var(--err)}.ok{color:var(--ok)}code{background:var(--bg);border:1px solid var(--line);border-radius:6px;
padding:1px 6px;word-break:break-all}a{color:inherit}ol{padding-left:20px}
@media (max-width:420px){.row{flex-wrap:wrap}.row button{width:100%}}`;

const LOGO = '<svg viewBox="0 0 64 64" aria-hidden="true"><rect width="64" height="64" rx="14" fill="#1d3f8f"/><circle cx="32" cy="32" r="18" fill="#f6d646"/><path d="M32 14v36M14 32h36M19 19l26 26M45 19L19 45" stroke="#fff" stroke-width="3"/><circle cx="32" cy="32" r="5" fill="#3e7b4f"/></svg>';

// `script`: this page's own JavaScript (allowed by a nonce); `google`: the page also loads Google's sign-in button.
export function page(title, body, status = 200, { script = "", google = false } = {}) {
  const nonce = script ? btoa(String.fromCharCode(...crypto.getRandomValues(new Uint8Array(16)))) : "";
  const g = google ? " https://accounts.google.com/gsi/" : "";
  const html = `<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>${esc(title)}</title>
<link rel="icon" href="/favicon.svg" type="image/svg+xml"><link rel="icon" href="/icon.png" type="image/png" sizes="192x192"><link rel="apple-touch-icon" href="/icon.png">
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Gloock&family=Figtree:wght@400;600;700&display=swap">
<style>${CSS}</style></head><body><main><div class="brand">${LOGO}<span>citr<b>ello</b></span></div>
${body}</main>${script ? `<script nonce="${nonce}">${script}</script>` : ""}${google ? '<script src="https://accounts.google.com/gsi/client" async></script>' : ""}</body></html>`;
  return new Response(html, { status, headers: {
    "Content-Type": "text/html; charset=utf-8",
    "X-Frame-Options": "DENY",
    "Content-Security-Policy": "default-src 'none'; img-src 'self'; style-src 'unsafe-inline' https://fonts.googleapis.com" + g +
      "; font-src https://fonts.gstatic.com; form-action 'self' https: http://localhost:* http://127.0.0.1:*; frame-ancestors 'none'; base-uri 'none'" +
      (script || google ? `; script-src${script ? ` 'nonce-${nonce}'` : ""}${google ? " https://accounts.google.com/gsi/client" : ""}` : "") +
      (google ? `; frame-src${g}; connect-src${g}` : ""),
    // Google's button needs to know which site it is on; the address's details (state...) never leave with it
    "Referrer-Policy": google ? "strict-origin" : "no-referrer",
    "Cache-Control": "no-store",
  } });
}

export function home(origin) {
  return page("Citrello connector", `<div class="card"><h1>Citrello for Claude and ChatGPT</h1>
<p>Your AI cites real papers from your own Citrello library.</p>
<ol class="small">
<li>In Claude or ChatGPT, add Citrello from the list of connectors, or with this address:<br><code>${esc(origin)}/mcp</code></li>
<li>Sign in when asked. That makes your free account if you're new.</li>
<li>Citrello opens in your browser: bring your papers in.</li></ol>
<p class="small"><a href="https://citrello.app/connect">Step by step</a> · <a href="https://citrello.app/app/">Open Citrello</a> · <a href="/privacy">Privacy</a></p></div>`);
}

const AI_NAME = { claude: "Claude", chatgpt: "ChatGPT" };

// The page Claude, ChatGPT (any OAuth client) sends the person to. step: "start" (Google, or an email), "code" (the
// emailed code), "allow" (signed in: one button allows the connection and opens the web app, signed in, in a new tab).
export function authorize({ params, client, ai = "", step, email = "", error = "", info = "", news = false, google = "", ticket = "", app = "" }) {
  const hidden = Object.entries(params)
    .map(([k, v]) => `<input type="hidden" name="${esc(k)}" value="${esc(v)}">`).join("");
  let host = "";
  try { host = new URL(params.redirect_uri).host; } catch {}
  const name = AI_NAME[ai] || client.name || "your AI";
  const keepNews = `<input type="hidden" name="newsletter" value="${news ? "1" : ""}">`;
  const msg = (error ? `<p class="err small" role="alert">${esc(error)}</p>` : "") + (info ? `<p class="ok small">${esc(info)}</p>` : "");
  const askedBy = `<p class="small muted">Asked by ${esc(client.name || "an app")} (${esc(host)})</p>`;
  if (step === "allow") {
    // On a phone the sign-in page is often a sheet inside the AI's app, where a second page would replace it and stop
    // the connection: there the button only allows it.
    const script = `(function(){var f=document.getElementById("allow"),b=document.getElementById("go"),phone=/Android|iPhone|iPad|iPod|Mobile/i.test(navigator.userAgent)||(navigator.maxTouchPoints>1&&/Mac/.test(navigator.userAgent)),done=false;
if(phone){b.textContent="Allow";document.getElementById("later").hidden=false;}
f.addEventListener("submit",function(e){if(done){e.preventDefault();return;}done=true;if(!phone)window.open(f.dataset.app,"_blank","noopener");});})();`;
    return page("Connect Citrello", `<div class="card"><div class="pair"><span>${esc(name)}</span><i></i>${LOGO}</div>
<h1>Let ${esc(name)} use your library?</h1><p class="small muted">Signed in as ${esc(email)}</p>
<ul class="can"><li>Search your papers and cite them</li><li>Add and correct references</li><li>Read the papers' text you saved</li></ul>
<form method="post" id="allow" data-app="${esc(app)}">${hidden}<input type="hidden" name="step" value="allow">
<input type="hidden" name="ticket" value="${esc(ticket)}"><button type="submit" class="wide" id="go">Allow and open Citrello</button></form>
<p class="small muted" id="later" hidden>Then open citrello.app/app on your computer to bring your papers in.</p>${askedBy}</div>`, 200, { script });
  }
  if (step === "code") {
    return page("Sign in to Citrello", `<div class="card"><h1>Check your email</h1>
<p class="small muted">We sent a 6-digit code to <b>${esc(email)}</b>. It expires in 10 minutes.</p>${msg}
<form method="post">${hidden}${keepNews}<input type="hidden" name="email" value="${esc(email)}">
<input type="hidden" name="step" value="verify">
<div class="row"><input id="code" class="code" name="code" type="text" inputmode="numeric" aria-label="Code"
autocomplete="one-time-code" pattern="[0-9 ]*" maxlength="8" required autofocus>
<button type="submit">Continue</button></div></form>
<form method="post">${hidden}${keepNews}<input type="hidden" name="step" value="start">
<button class="link" type="submit">Use a different email</button></form></div>`);
  }
  // the tick is one box for both ways in; Google's answer is posted with it
  const script = google ? `window.onload=function(){if(!window.google)return;google.accounts.id.initialize({client_id:${JSON.stringify(google)},ux_mode:"popup",auto_select:false,
callback:function(r){var f=document.getElementById("gf");f.credential.value=r.credential;f.newsletter.value=document.getElementById("news").checked?"1":"";f.submit();}});
google.accounts.id.renderButton(document.getElementById("g"),{theme:"outline",size:"large",text:"continue_with",shape:"pill",width:300,logo_alignment:"left"});
document.getElementById("gbox").hidden=false;};` : "";
  return page("Sign in to Citrello", `<div class="card"><h1>Connect Citrello to ${esc(name)}</h1>
<p>${esc(name)} will cite real papers from your own library. <span class="gift">100 free credits</span> to check your claims.</p>${msg}
${google ? `<div id="gbox" hidden><div id="g"></div><div class="or">or with your email</div></div>
<form method="post" id="gf">${hidden}<input type="hidden" name="step" value="google"><input type="hidden" name="credential"><input type="hidden" name="newsletter"></form>` : ""}
<form method="post" class="${google ? "" : "noor"}">${hidden}<input type="hidden" name="step" value="send">
<div class="row"><input id="email" name="email" type="email" value="${esc(email)}" placeholder="you@university.edu" aria-label="Your email"
autocomplete="email" required ${google ? "" : "autofocus"}><button type="submit">Email me a code</button></div>
<label class="check"><input type="checkbox" name="newsletter" id="news" value="1"${news ? " checked" : ""}><span>Email me about new features and tips on research with AI (a few times a year). <span class="muted">Optional</span></span></label></form>
<p class="small muted">By continuing, you agree to Citrello’s <a href="https://citrello.app/terms" target="_blank" rel="noopener">terms</a>
and <a href="https://citrello.app/privacy" target="_blank" rel="noopener">privacy policy</a>.</p>
<p class="small muted">No password. Already have an account? The same buttons sign you in.</p>${askedBy}</div>`, 200, { script, google: !!google });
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
<input type="hidden" name="s" value="${esc(params.s)}"><button type="submit" class="wide">Unsubscribe</button></form></div>`);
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
