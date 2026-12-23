// Citrello bridge: accounts, sign-in, and a remote MCP endpoint for ChatGPT / claude.ai that relays
// to the Citrello app on the user's computer.
//
//   /mcp                       remote MCP server (Streamable HTTP, OAuth 2.1 bearer tokens)
//   /.well-known/...           OAuth metadata (RFC 9728, RFC 8414)
//   /register /authorize /token  OAuth: dynamic client registration, email-code sign-in, PKCE
//   /api/auth/start|verify     the Citrello app signs in with an emailed code
//   /api/auth/google|config    ...or with Google (ID token checked here; GOOGLE_CLIENT_ID)
//   /api/me ...                account settings for the app
//   /device/connect            the app's WebSocket
//   /admin/stats|broadcast     user counts and feature emails (ADMIN_TOKEN)
//   /admin/money               credits and Claude's cost per person, Stripe's money by month (read key)
import { Relay } from "./relay.js";
import { noteActive, placeOf, countUsage, aiOf, AI_SQL, signupSource } from "./activity.js";
import { ICON_PNG_B64, ICON_SVG } from "./icon.js";
import { isReviewer, reviewerCode } from "./reviewer.js";
import { thanksEmail, welcomeEmail } from "./emails.js";
import * as pages from "./pages.js";
import { noteFeatures } from "./features.js";
import * as ai from "./ai.js";
import * as billing from "./billing.js";
import * as credits from "./credits.js";
import * as cloud from "./cloud.js";
import { admin } from "./admin.js";
import * as biblink from "./biblink.js";

export { Relay };

const ACCESS_TTL = 3600;               // 1 hour
const REFRESH_TTL = 180 * 86400;       // 180 days
const LOGIN_CODE_TTL = 600;            // 10 minutes
const AUTH_CODE_TTL = 300;             // 5 minutes
const TICKET_TTL = 600;                // 10 minutes: the connecting page's tickets
const MAX_CODES_PER_HOUR = 5;
const MAX_CODE_ATTEMPTS = 5;
const SCOPE = "citrello";

class HttpError extends Error {
  constructor(status, code, message) { super(message || code); this.status = status; this.code = code; }
}

const now = () => Math.floor(Date.now() / 1000);

const CORS = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Methods": "GET, POST, PUT, DELETE, OPTIONS",
  "Access-Control-Allow-Headers": "Authorization, Content-Type, Mcp-Session-Id, Mcp-Protocol-Version, X-Items, X-Texts, X-Device",
  "Access-Control-Expose-Headers": "WWW-Authenticate, Mcp-Session-Id",
};

function json(obj, status = 200, headers = {}) {
  return new Response(JSON.stringify(obj), { status, headers: {
    "Content-Type": "application/json", "Cache-Control": "no-store", ...CORS, ...headers } });
}

function b64url(bytes) {
  let s = "";
  for (const b of bytes) s += String.fromCharCode(b);
  return btoa(s).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

const randomToken = (n = 32) => b64url(crypto.getRandomValues(new Uint8Array(n)));

async function sha256(text) {
  return new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text)));
}

const hashHex = async (text) => [...(await sha256(text))].map((b) => b.toString(16).padStart(2, "0")).join("");

async function hmac(key, text) {
  const k = await crypto.subtle.importKey("raw", new TextEncoder().encode(key), { name: "HMAC", hash: "SHA-256" },
    false, ["sign"]);
  return b64url(new Uint8Array(await crypto.subtle.sign("HMAC", k, new TextEncoder().encode(text))));
}

function safeEqual(a, b) {
  a = String(a); b = String(b);
  if (a.length !== b.length) return false;
  let d = 0;
  for (let i = 0; i < a.length; i++) d |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return d === 0;
}

async function readBody(request) {
  const type = request.headers.get("Content-Type") || "";
  if (type.includes("application/json")) {
    try { return await request.json(); } catch { throw new HttpError(400, "invalid_request", "Body is not valid JSON"); }
  }
  if (type.includes("application/x-www-form-urlencoded") || type.includes("multipart/form-data")) {
    return Object.fromEntries(await request.formData());
  }
  const text = await request.text();
  if (!text) return {};
  try { return JSON.parse(text); } catch { return Object.fromEntries(new URLSearchParams(text)); }
}

function bearer(request) {
  const h = request.headers.get("Authorization") || "";
  return h.toLowerCase().startsWith("bearer ") ? h.slice(7).trim() : "";
}

// Browsers can't add headers to a WebSocket, so the web app (citrello.app/app) sends its device token as a
// WebSocket subprotocol instead: new WebSocket(url, ["citrello", token]).
const WS_PROTOCOL = "citrello";
function wsProtocolToken(request) {
  const offered = (request.headers.get("Sec-WebSocket-Protocol") || "").split(",").map((s) => s.trim());
  return offered.includes(WS_PROTOCOL) ? offered.find((p) => p.startsWith("cdt_")) || "" : "";
}

// ---------------------------------------------------------------------------
// Email
// ---------------------------------------------------------------------------

async function sendEmails(env, messages) {
  if (!env.RESEND_API_KEY) {
    for (const m of messages) console.log(`[email not sent: no RESEND_API_KEY] to=${m.to} subject=${m.subject}`);
    return;
  }
  const from = env.MAIL_FROM || "Citrello <hello@citrello.app>";
  for (let i = 0; i < messages.length; i += 100) {
    const batch = messages.slice(i, i + 100).map((m) => ({ from, to: [m.to], subject: m.subject, text: m.text,
      ...(m.html ? { html: m.html } : {}), ...(m.headers ? { headers: m.headers } : {}), ...(m.reply_to ? { reply_to: m.reply_to } : {}) }));
    const single = batch.length === 1;
    const r = await fetch(single ? "https://api.resend.com/emails" : "https://api.resend.com/emails/batch", {
      method: "POST",
      headers: { Authorization: `Bearer ${env.RESEND_API_KEY}`, "Content-Type": "application/json" },
      body: JSON.stringify(single ? batch[0] : batch),
    });
    if (!r.ok) {
      console.error("Resend error", r.status, await r.text());
      throw new HttpError(502, "email_failed", "The email couldn't be sent. Please try again in a minute.");
    }
    await countUsage(env, "email", batch.length);
  }
}

// The welcome email (src/emails.js), once, to a new account. A service email about the account, so it goes to
// everyone; switched on with WELCOME_EMAILS = "1". A failure never stops the sign-in.
async function sendWelcome(env, email, name) {
  if (env.WELCOME_EMAILS !== "1" || isReviewer(env, email)) return;
  try {
    await sendEmails(env, [{ to: email, ...welcomeEmail(name),
                             ...(env.WELCOME_REPLY_TO ? { reply_to: env.WELCOME_REPLY_TO } : {}) }]);
  } catch (e) { console.error("welcome email", e && e.message); }
}

// The thank-you email (src/emails.js), once per account, when its first paid plan starts. From hello@citrello.app,
// replies to Armin (WELCOME_REPLY_TO). Switched on with THANKS_EMAILS = "1". Claimed in the database before it's
// sent, so Stripe's several events for one payment send it once; a failed send is unclaimed, so a later event tries
// again. Accounts that had a plan before migration 0014 are marked as thanked and never get it.
async function sendPlanThanks(env, r) {
  if (env.THANKS_EMAILS !== "1" || !r || !r.user || !r.plan || !["active", "trialing"].includes(r.status)) return false;
  const u = await env.DB.prepare("UPDATE users SET plan_thanked_at = ? WHERE id = ? AND plan_thanked_at IS NULL RETURNING email")
    .bind(now(), r.user).first();
  if (!u || isReviewer(env, u.email)) return false;
  const m = thanksEmail(r.plan, r.name);
  try {
    await sendEmails(env, [{ to: u.email, subject: m.subject, text: m.text,
                             ...(env.WELCOME_REPLY_TO ? { reply_to: env.WELCOME_REPLY_TO } : {}) }]);
    return true;
  } catch (e) {
    console.error("thank-you email", e && e.message);
    await env.DB.prepare("UPDATE users SET plan_thanked_at = NULL WHERE id = ?").bind(r.user).run();
    return false;
  }
}

// ---------------------------------------------------------------------------
// Users and sign-in codes
// ---------------------------------------------------------------------------

function normEmail(email) {
  const e = String(email || "").trim().toLowerCase();
  if (e.length > 254 || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(e)) {
    throw new HttpError(400, "invalid_email", "Please enter a valid email address.");
  }
  return e;
}



async function sendLoginCode(env, rawEmail, place) {
  const email = normEmail(rawEmail);
  const t = now();
  const row = await env.DB.prepare("SELECT sent_count, window_start FROM login_codes WHERE email = ?").bind(email).first();
  let sent = 0, windowStart = t;
  if (row && row.window_start > t - 3600) { sent = row.sent_count; windowStart = row.window_start; }
  if (sent >= MAX_CODES_PER_HOUR) {
    throw new HttpError(429, "too_many_codes", "Too many codes requested. Please wait an hour and try again.");
  }
  if (isReviewer(env, email)) {  // the code is the fixed one: nothing to send; asking counts like sending
    await env.DB.prepare(`INSERT INTO login_codes (email, code_hash, expires_at, attempts, sent_count, window_start)
        VALUES (?1, '', 0, 0, ?2, ?3) ON CONFLICT(email) DO UPDATE SET attempts = 0, sent_count = ?2, window_start = ?3`)
      .bind(email, sent + 1, windowStart).run();
    return { email };
  }
  const n = crypto.getRandomValues(new Uint32Array(1))[0] % 1_000_000;
  const code = String(n).padStart(6, "0");
  await env.DB.prepare(`INSERT INTO login_codes (email, code_hash, expires_at, attempts, sent_count, window_start, place, sent_at, email_ok)
      VALUES (?1, ?2, ?3, 0, ?4, ?5, ?6, ?7, 0)
      ON CONFLICT(email) DO UPDATE SET code_hash = ?2, expires_at = ?3, attempts = 0, sent_count = ?4, window_start = ?5,
        place = ?6, sent_at = ?7, email_ok = 0`)
    .bind(email, await hashHex(`${email}:${code}`), t + LOGIN_CODE_TTL, sent + 1, windowStart, place || null, t).run();
  await noteSignIn(env, email, "asked", place);
  try {
    await sendCodeEmail(env, email, code);
  } catch (e) {
    await noteSignIn(env, email, "email_failed", place);
    throw e;
  }
  await env.DB.prepare("UPDATE login_codes SET email_ok = 1 WHERE email = ?").bind(email).run();
  return { email, code: env.DEV_RETURN_CODES === "1" ? code : undefined };
}

// Sign-in steps, counted per day with no email or account (usage_counts "signin:<step>:<place>"), to see where people
// stop. Addresses at the domains reserved for tests (example.com...) are not people.
const TEST_EMAIL = /@(example\.(com|org|net)|[^@]+\.(test|example|invalid))$/i;
const TEST_EMAIL_SQL = "(l.email LIKE '%@example.com' OR l.email LIKE '%@example.org' OR l.email LIKE '%@example.net' OR l.email LIKE '%.test' OR l.email LIKE '%.invalid')";
async function noteSignIn(env, email, step, place) {
  if (TEST_EMAIL.test(email) && env.DEV_RETURN_CODES !== "1") return;
  await countUsage(env, `signin:${step}:${place || "unknown"}`);
}

async function sendCodeEmail(env, email, code) {
  await sendEmails(env, [{
    to: email,
    subject: `${code} is your Citrello code`,
    text: `Your Citrello sign-in code is ${code}\n\nIt expires in 10 minutes. If you didn't ask for it, ignore this email.\n\n` +
          `Citrello - references, the sweet part.\nhttps://citrello.app`,
    html: `<div style="font-family:system-ui,sans-serif;font-size:16px;color:#2b2a26">
<p>Your Citrello sign-in code is</p><p style="font-size:30px;font-weight:700;letter-spacing:6px">${code}</p>
<p style="color:#6f6b60">It expires in 10 minutes. If you didn't ask for it, ignore this email.</p>
<p style="color:#6f6b60">Citrello · references, the sweet part · <a href="https://citrello.app">citrello.app</a></p></div>`,
  }]);
}

// Checks the code; on success returns the user (created on first sign-in).
async function checkLoginCode(env, rawEmail, rawCode, from) {
  const email = normEmail(rawEmail);
  const code = String(rawCode || "").replace(/\D/g, "");
  const t = now();
  const row = await env.DB.prepare("SELECT code_hash, expires_at, attempts, place FROM login_codes WHERE email = ?")
    .bind(email).first();
  if (isReviewer(env, email)) {
    if (row && row.attempts >= MAX_CODE_ATTEMPTS) {
      throw new HttpError(400, "too_many_attempts", "Too many wrong codes. Please ask for a new one.");
    }
    if (!safeEqual(await hashHex(code), await hashHex(reviewerCode(env)))) {
      await env.DB.prepare(`INSERT INTO login_codes (email, code_hash, expires_at, attempts, sent_count, window_start)
          VALUES (?1, '', 0, 1, 0, ?2) ON CONFLICT(email) DO UPDATE SET attempts = attempts + 1`).bind(email, t).run();
      throw new HttpError(400, "wrong_code", "That code isn't right.");
    }
  } else if (!row || !row.code_hash || row.expires_at < t) {
    await noteSignIn(env, email, "code_expired", row && row.place);
    throw new HttpError(400, "code_expired", "This code has expired. Please ask for a new one.");
  } else if (row.attempts >= MAX_CODE_ATTEMPTS) {
    await noteSignIn(env, email, "too_many_wrong", row.place);
    throw new HttpError(400, "too_many_attempts", "Too many wrong codes. Please ask for a new one.");
  } else if (!safeEqual(row.code_hash, await hashHex(`${email}:${code}`))) {
    await env.DB.prepare("UPDATE login_codes SET attempts = attempts + 1 WHERE email = ?").bind(email).run();
    await noteSignIn(env, email, "wrong_code", row.place);
    throw new HttpError(400, "wrong_code", "That code isn't right. Check the latest email from Citrello.");
  }
  await env.DB.prepare("UPDATE login_codes SET code_hash = '', expires_at = 0, attempts = 0 WHERE email = ?").bind(email).run();
  await noteSignIn(env, email, "signed_in", row && row.place);
  return userFor(env, email, "", from);
}

// The account for an email whose owner has proved it (a code, or Google): made the first time.
// `from`: where they found Citrello (one word); a new account adds one to that day's total for it, nothing on the account.
async function userFor(env, email, name, from) {
  const t = now();
  const made = await env.DB.prepare("INSERT INTO users (id, email, created_at, last_seen) VALUES (?, ?, ?, ?) ON CONFLICT(email) DO NOTHING")
    .bind("u_" + randomToken(12), email, t, t).run();
  await env.DB.prepare("UPDATE users SET last_seen = ? WHERE email = ?").bind(t, email).run();
  if (made.meta && made.meta.changes === 1) {
    await countUsage(env, "signup_from:" + signupSource(from));
    await sendWelcome(env, email, name);
  }
  return env.DB.prepare("SELECT * FROM users WHERE email = ?").bind(email).first();
}

// "Continue with Google": the page gets an ID token from Google (Google Identity Services); we check its signature
// with Google's public keys, that it was made for our client ID, is fresh, and that Google verified the email.
let googleKeys = null, googleKeysAt = 0;
async function googleKey(env, kid) {
  if (!googleKeys || now() - googleKeysAt > 3600 || !googleKeys.find((k) => k.kid === kid)) {
    const r = await fetch(env.GOOGLE_CERTS_URL || "https://www.googleapis.com/oauth2/v3/certs");
    if (!r.ok) throw new HttpError(502, "google_unavailable", "Google sign-in isn't answering. Please try again, or use your email.");
    googleKeys = (await r.json()).keys || []; googleKeysAt = now();
  }
  const jwk = googleKeys.find((k) => k.kid === kid);
  if (!jwk) throw new HttpError(400, "google_token", "Google sign-in didn't work. Please try again.");
  return crypto.subtle.importKey("jwk", jwk, { name: "RSASSA-PKCS1-v1_5", hash: "SHA-256" }, false, ["verify"]);
}

const fromB64url = (s) => Uint8Array.from(atob(s.replace(/-/g, "+").replace(/_/g, "/") + "===".slice((s.length + 3) % 4)), (c) => c.charCodeAt(0));

async function googleEmail(env, credential) {
  if (!env.GOOGLE_CLIENT_ID) throw new HttpError(400, "google_off", "Google sign-in isn't set up yet. Please use your email.");
  const bad = () => new HttpError(400, "google_token", "Google sign-in didn't work. Please try again, or use your email.");
  const parts = String(credential || "").split(".");
  if (parts.length !== 3) throw bad();
  let head, claims, sig;
  try {
    head = JSON.parse(new TextDecoder().decode(fromB64url(parts[0])));
    claims = JSON.parse(new TextDecoder().decode(fromB64url(parts[1])));
    sig = fromB64url(parts[2]);
  } catch { throw bad(); }
  if (!head || head.alg !== "RS256" || !claims) throw bad();
  const ok = await crypto.subtle.verify("RSASSA-PKCS1-v1_5", await googleKey(env, head.kid), sig,
    new TextEncoder().encode(parts[0] + "." + parts[1]));
  if (!ok) throw bad();
  if (claims.aud !== env.GOOGLE_CLIENT_ID || !["accounts.google.com", "https://accounts.google.com"].includes(claims.iss)) throw bad();
  if (!(claims.exp > now())) throw new HttpError(400, "google_token", "Google sign-in took too long. Please try again.");
  if (!(claims.email_verified === true || claims.email_verified === "true") || !claims.email) {
    throw new HttpError(400, "google_email", "Google didn't confirm this email. Please sign in with your email instead.");
  }
  return { email: normEmail(claims.email), name: claims.given_name || claims.name || "" };  // the name: for the welcome email
}

async function setNewsletter(env, userId, on) {
  await env.DB.prepare("UPDATE users SET newsletter = ?, newsletter_at = ? WHERE id = ?")
    .bind(on ? 1 : 0, on ? now() : null, userId).run();
}

async function deviceFromRequest(env, request, allowWsProtocol = false) {
  const token = bearer(request) || (allowWsProtocol ? wsProtocolToken(request) : "");
  if (!token.startsWith("cdt_")) throw new HttpError(401, "unauthorized", "Not signed in");
  const row = await env.DB.prepare(`SELECT d.id AS device_id, d.name AS device_name, d.last_seen AS device_seen,
      u.id AS user_id, u.email, u.newsletter, u.last_seen
      FROM devices d JOIN users u ON u.id = d.user_id WHERE d.token_hash = ?`).bind(await hashHex(token)).first();
  if (!row) throw new HttpError(401, "unauthorized", "This computer has been signed out. Please sign in again.");
  const t = now();
  if (row.device_seen < t - 600) {
    await env.DB.batch([
      env.DB.prepare("UPDATE devices SET last_seen = ? WHERE id = ?").bind(t, row.device_id),
      env.DB.prepare("UPDATE users SET last_seen = ? WHERE id = ?").bind(t, row.user_id),
    ]);
    await noteActive(env, row.user_id, placeOf(row.device_name));
  }
  return row;
}

const relay = (env, userId) => env.RELAY.get(env.RELAY.idFromName(userId));

async function relayCall(env, userId, path, body) {
  const r = await relay(env, userId).fetch(`https://relay${path}`, body === undefined ? {} :
    { method: "POST", body: JSON.stringify(body) });
  return r.json();
}

function userPublic(u) {
  return { id: u.user_id || u.id, email: u.email, newsletter: !!u.newsletter };
}

// ---------------------------------------------------------------------------
// App API
// ---------------------------------------------------------------------------

async function apiAuthStart(request, env) {
  const b = await readBody(request);
  const res = await sendLoginCode(env, b.email, b.device_name ? placeOf(String(b.device_name)) : null);
  return json({ ok: true, email: res.email, ...(res.code ? { dev_code: res.code } : {}) });
}

async function apiAuthVerify(request, env) {
  const b = await readBody(request);
  return newDevice(env, await checkLoginCode(env, b.email, b.code, b.from), b);
}

async function apiAuthGoogle(request, env) {
  const b = await readBody(request);
  const g = await googleEmail(env, b.credential);
  return newDevice(env, await userFor(env, g.email, g.name, b.from), b);
}

// What the sign-up screen can offer (the Google client ID is public: it is in every Google button).
function apiAuthConfig(env) {
  return json({ google_client_id: env.GOOGLE_CLIENT_ID || null });
}

// What they agreed to on a sign-up screen (the app's or the connecting page): the terms, and the emails if ticked.
async function noteAgreed(env, user, b) {
  const yes = (v) => v === true || v === "true" || v === "1";
  if (yes(b.terms)) await env.DB.prepare("UPDATE users SET terms_at = ? WHERE id = ? AND terms_at IS NULL").bind(now(), user.id).run();
  if (yes(b.newsletter)) { await setNewsletter(env, user.id, true); user.newsletter = 1; }
}

async function newDevice(env, user, b) {
  await noteAgreed(env, user, b);
  const token = "cdt_" + randomToken(32);
  const deviceId = "d_" + randomToken(12);
  const t = now();
  const clip = (s, n) => String(s || "").slice(0, n);
  await env.DB.prepare(`INSERT INTO devices (id, user_id, name, platform, app_version, token_hash, created_at, last_seen)
      VALUES (?, ?, ?, ?, ?, ?, ?, ?)`)
    .bind(deviceId, user.id, clip(b.device_name, 80), clip(b.platform, 80), clip(b.app_version, 40),
          await hashHex(token), t, t).run();
  return json({ token, device_id: deviceId, user: userPublic(user) });
}

// Single-use tickets of the connecting page (see migrations/0016_connect_tickets.sql).
async function newTicket(env, kind, userId, clientId) {
  const t = "cct_" + randomToken(32);
  await env.DB.prepare("INSERT INTO connect_tickets (token_hash, kind, user_id, client_id, expires_at) VALUES (?, ?, ?, ?, ?)")
    .bind(await hashHex(t), kind, userId, clientId, now() + TICKET_TTL).run();
  return t;
}
async function useTicket(env, kind, ticket) {
  const row = await env.DB.prepare("DELETE FROM connect_tickets WHERE token_hash = ? AND kind = ? RETURNING *")
    .bind(await hashHex(String(ticket || "")), kind).first();
  if (!row || row.expires_at < now()) return null;
  const user = await env.DB.prepare("SELECT * FROM users WHERE id = ?").bind(row.user_id).first();
  return user && { user, client_id: row.client_id };
}

// The web app, opened by "Allow and open Citrello": signed in with the page's ticket. `current`: the account already
// signed in in that browser; it stays, and the answer says whether it is the same one.
async function apiAuthTicket(request, env) {
  const b = await readBody(request);
  const t = await useTicket(env, "app", b.ticket);
  if (!t) throw new HttpError(400, "ticket_expired", "This link has expired. Please sign in.");
  if (b.current) {
    const same = String(b.current).toLowerCase() === t.user.email.toLowerCase();
    return json({ already: true, same, ...(same ? {} : { email: t.user.email }) });
  }
  return newDevice(env, t.user, b);
}

async function apiMe(request, env) {
  const d = await deviceFromRequest(env, request);
  if (request.method === "POST") {
    const b = await readBody(request);
    if ("newsletter" in b) await setNewsletter(env, d.user_id, !!b.newsletter);
  }
  const user = await env.DB.prepare("SELECT * FROM users WHERE id = ?").bind(d.user_id).first();
  const { results } = await env.DB.prepare(
    "SELECT id, name, platform, app_version, created_at, last_seen FROM devices WHERE user_id = ? ORDER BY last_seen DESC")
    .bind(d.user_id).all();
  const status = await relayCall(env, d.user_id, "/status");
  const online = new Set(status.devices.map((x) => x.deviceId));
  const conn = await env.DB.prepare(
    "SELECT COUNT(DISTINCT client_id) AS n FROM oauth_tokens WHERE user_id = ? AND kind = 'refresh' AND expires_at > ?")
    .bind(d.user_id, now()).first();
  // for the app's "Your setup": which AIs are connected (Claude, ChatGPT) and whether the Word add-in has been used
  const aiRows = (await env.DB.prepare(`SELECT DISTINCT ${AI_SQL} AS ai FROM oauth_tokens o JOIN oauth_clients c ON c.id = o.client_id
      WHERE o.user_id = ? AND o.kind = 'refresh' AND o.expires_at > ?`).bind(d.user_id, now()).all()).results || [];
  const word = await env.DB.prepare("SELECT 1 AS y FROM activity_days WHERE user_id = ? AND via = 'word' LIMIT 1").bind(d.user_id).first();
  const origin = new URL(request.url).origin;
  return json({
    ais: aiRows.map((r) => r.ai).filter(Boolean),
    word: !!word,
    user: userPublic(user),
    device_id: d.device_id,
    devices: results.map((x) => ({ ...x, this_device: x.id === d.device_id, online: online.has(x.id) })),
    connector_url: `${origin}/mcp`,
    connectors: conn ? conn.n : 0,
  });
}

async function apiSignOut(request, env) {
  const d = await deviceFromRequest(env, request);
  const b = await readBody(request).catch(() => ({}));
  const target = b.device_id || d.device_id;
  await env.DB.prepare("DELETE FROM devices WHERE id = ? AND user_id = ?").bind(target, d.user_id).run();
  await relayCall(env, d.user_id, "/disconnect", { deviceId: target });
  return json({ ok: true });
}

async function apiDeleteAccount(request, env) {
  const d = await deviceFromRequest(env, request);
  const user = await env.DB.prepare("SELECT email FROM users WHERE id = ?").bind(d.user_id).first();
  await env.DB.batch([
    env.DB.prepare("DELETE FROM oauth_tokens WHERE user_id = ?").bind(d.user_id),
    env.DB.prepare("DELETE FROM oauth_codes WHERE user_id = ?").bind(d.user_id),
    env.DB.prepare("DELETE FROM connect_tickets WHERE user_id = ?").bind(d.user_id),
    env.DB.prepare("DELETE FROM devices WHERE user_id = ?").bind(d.user_id),
    env.DB.prepare("DELETE FROM activity_days WHERE user_id = ?").bind(d.user_id),
    env.DB.prepare("DELETE FROM login_codes WHERE email = ?").bind(user ? user.email : ""),
    env.DB.prepare("DELETE FROM users WHERE id = ?").bind(d.user_id),
  ]);
  await relayCall(env, d.user_id, "/disconnect", {});
  await cloud.remove(env, d.user_id);  // the cloud copy of the library goes with the account
  if (env.CLOUD) await biblink.disable(env, d.user_id);  // and the .bib link
  return json({ ok: true });
}

async function deviceConnect(request, env) {
  if (request.headers.get("Upgrade") !== "websocket") return new Response("expected websocket", { status: 426 });
  const d = await deviceFromRequest(env, request, true);
  await env.DB.batch([
    env.DB.prepare("UPDATE devices SET last_seen = ? WHERE id = ?").bind(now(), d.device_id),
    env.DB.prepare("UPDATE users SET last_seen = ? WHERE id = ?").bind(now(), d.user_id),
  ]);
  await noteActive(env, d.user_id, placeOf(d.device_name));
  const headers = new Headers(request.headers);
  headers.set("X-Device-Id", d.device_id);
  headers.set("X-Device-Name", d.device_name || "");
  headers.set("X-Device-Protocol", bearer(request) ? "" : WS_PROTOCOL);
  headers.delete("Sec-WebSocket-Protocol"); // the token must not travel further than this
  return relay(env, d.user_id).fetch(new Request("https://relay/connect", { headers }));
}

// ---------------------------------------------------------------------------
// OAuth 2.1 for connectors
// ---------------------------------------------------------------------------

function authServerMetadata(origin) {
  return {
    issuer: origin,
    authorization_endpoint: `${origin}/authorize`,
    token_endpoint: `${origin}/token`,
    registration_endpoint: `${origin}/register`,
    revocation_endpoint: `${origin}/revoke`,
    response_types_supported: ["code"],
    grant_types_supported: ["authorization_code", "refresh_token"],
    code_challenge_methods_supported: ["S256"],
    token_endpoint_auth_methods_supported: ["none", "client_secret_post", "client_secret_basic"],
    scopes_supported: [SCOPE],
    service_documentation: "https://citrello.app",
  };
}

function okRedirectUri(u) {
  try {
    const url = new URL(u);
    if (url.hash) return false;
    if (url.protocol === "https:") return true;
    return url.protocol === "http:" && ["localhost", "127.0.0.1", "[::1]"].includes(url.hostname);
  } catch { return false; }
}

async function register(request, env) {
  const b = await readBody(request);
  const uris = Array.isArray(b.redirect_uris) ? b.redirect_uris.map(String) : [];
  if (!uris.length || uris.length > 10 || !uris.every(okRedirectUri)) {
    return json({ error: "invalid_redirect_uri", error_description: "redirect_uris must be https (or http://localhost)" }, 400);
  }
  const method = b.token_endpoint_auth_method || "client_secret_basic";
  if (!["none", "client_secret_post", "client_secret_basic"].includes(method)) {
    return json({ error: "invalid_client_metadata", error_description: "Unsupported token_endpoint_auth_method" }, 400);
  }
  const id = "c_" + randomToken(16);
  const secret = method === "none" ? null : "cs_" + randomToken(32);
  const name = String(b.client_name || "").replace(/[\u0000-\u001f]/g, "").slice(0, 100);
  await env.DB.prepare("INSERT INTO oauth_clients (id, name, redirect_uris, secret_hash, created_at) VALUES (?, ?, ?, ?, ?)")
    .bind(id, name, JSON.stringify(uris), secret ? await hashHex(secret) : null, now()).run();
  return json({
    client_id: id, client_id_issued_at: now(), ...(secret ? { client_secret: secret, client_secret_expires_at: 0 } : {}),
    client_name: name, redirect_uris: uris, token_endpoint_auth_method: method,
    grant_types: ["authorization_code", "refresh_token"], response_types: ["code"], scope: SCOPE,
  }, 201);
}

async function getClient(env, id) {
  if (!id) return null;
  const c = await env.DB.prepare("SELECT * FROM oauth_clients WHERE id = ?").bind(String(id)).first();
  if (c) c.redirect_uris = JSON.parse(c.redirect_uris);
  return c;
}

const AUTH_PARAMS = ["response_type", "client_id", "redirect_uri", "state", "code_challenge",
                     "code_challenge_method", "scope", "resource"];

// Google's button works only on addresses listed for our client ID ("Authorised JavaScript origins"). Ask Google
// whether it draws it for this one, so the page never shows a button that doesn't work (remembered for ten minutes).
let googleHere = null, googleHereAt = 0;
async function googleReady(env, origin) {
  if (!env.GOOGLE_CLIENT_ID) return "";
  if (googleHere === null || env.GOOGLE_BUTTON_URL || now() - googleHereAt > 600) {
    try {
      const r = await fetch((env.GOOGLE_BUTTON_URL || "https://accounts.google.com/gsi/button") +
        `?type=standard&client_id=${encodeURIComponent(env.GOOGLE_CLIENT_ID)}&iframe_id=c&cas=c`,
        { headers: { Referer: origin + "/" }, signal: AbortSignal.timeout(2500) });
      googleHere = r.status === 200;
      await r.body?.cancel();
    } catch { googleHere = false; }
    googleHereAt = now();
  }
  return googleHere ? env.GOOGLE_CLIENT_ID : "";
}

// Sign in (Google or an emailed code), then one button that allows the connection and opens the web app, signed in.
async function authorize(request, env) {
  const input = request.method === "POST" ? await readBody(request)
    : Object.fromEntries(new URL(request.url).searchParams);
  const params = {};
  for (const k of AUTH_PARAMS) if (input[k] !== undefined && input[k] !== "") params[k] = String(input[k]);

  const client = await getClient(env, params.client_id);
  if (!client) return pages.message("Can't sign in", "This connector isn't registered. Remove it and add it again.", 400);
  if (!params.redirect_uri && client.redirect_uris.length === 1) params.redirect_uri = client.redirect_uris[0];
  if (!client.redirect_uris.includes(params.redirect_uri)) {
    return pages.message("Can't sign in", "The connector sent an unexpected return address.", 400);
  }
  const back = (extra) => {
    const u = new URL(params.redirect_uri);
    for (const [k, v] of Object.entries(extra)) u.searchParams.set(k, v);
    if (params.state) u.searchParams.set("state", params.state);
    return Response.redirect(u.toString(), 302);
  };
  if (params.response_type !== "code") return back({ error: "unsupported_response_type" });
  if (!params.code_challenge || (params.code_challenge_method || "plain") !== "S256") {
    return back({ error: "invalid_request", error_description: "PKCE with S256 is required" });
  }

  const step = request.method === "POST" ? input.step : "start";
  const origin = new URL(request.url).origin;
  const ai = aiOf({ name: client.name, redirect_uris: client.redirect_uris });
  const known = ai === "claude" || ai === "chatgpt" ? ai : "";
  const news = input.newsletter === "1";
  const show = async (o) => pages.authorize({ params, client, ai: known, news,
    ...(o.step === "start" ? { google: await googleReady(env, origin) } : {}), ...o });
  const from = known ? "connect_" + known : "other_ai";  // signed up while connecting their AI
  const signedIn = async (user) => {
    await noteAgreed(env, user, { terms: true, newsletter: news });  // "By continuing, you agree" is above the buttons
    const app = env.APP_URL || "https://citrello.app/app/";
    return show({ step: "allow", email: user.email, ticket: await newTicket(env, "allow", user.id, client.id),
      app: `${app}#connected=${known || "ai"}.${await newTicket(env, "app", user.id, client.id)}` });
  };
  if (step === "send") {
    try {
      const res = await sendLoginCode(env, input.email, `connector_${ai}`);
      return show({ step: "code", email: res.email, info: res.code ? `Development mode: your code is ${res.code}` : "" });
    } catch (e) {
      if (!(e instanceof HttpError)) throw e;
      return show({ step: "start", email: input.email, error: e.message });
    }
  }
  if (step === "verify") {
    let user;
    try { user = await checkLoginCode(env, input.email, input.code, from); }
    catch (e) {
      if (!(e instanceof HttpError)) throw e;
      return show({ step: "code", email: input.email, error: e.message });
    }
    return signedIn(user);
  }
  if (step === "google") {
    let user;
    try {
      const g = await googleEmail(env, input.credential);
      user = await userFor(env, g.email, g.name, from);
    } catch (e) {
      if (!(e instanceof HttpError)) throw e;
      return show({ step: "start", error: e.message });
    }
    return signedIn(user);
  }
  if (step === "allow") {
    const t = await useTicket(env, "allow", input.ticket);
    if (!t || t.client_id !== client.id) return show({ step: "start", error: "That took too long. Please sign in again." });
    const code = "cac_" + randomToken(32);
    await env.DB.prepare(`INSERT INTO oauth_codes (code_hash, client_id, user_id, redirect_uri, challenge, scope, expires_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)`)
      .bind(await hashHex(code), client.id, t.user.id, params.redirect_uri, params.code_challenge,
            params.scope || SCOPE, now() + AUTH_CODE_TTL).run();
    return back({ code, iss: origin });
  }
  return show({ step: "start" });
}

async function clientFromTokenRequest(request, env, b) {
  let id = b.client_id, secret = b.client_secret;
  const h = request.headers.get("Authorization") || "";
  if (h.toLowerCase().startsWith("basic ")) {
    try {
      const [u, p] = atob(h.slice(6).trim()).split(":");
      id = decodeURIComponent(u); secret = decodeURIComponent(p || "");
    } catch { throw new HttpError(401, "invalid_client"); }
  }
  const client = await getClient(env, id);
  if (!client) throw new HttpError(401, "invalid_client", "Unknown client");
  if (client.secret_hash && !safeEqual(client.secret_hash, await hashHex(String(secret || "")))) {
    throw new HttpError(401, "invalid_client", "Wrong client secret");
  }
  return client;
}

async function issueTokens(env, clientId, userId, scope) {
  const access = "cat_" + randomToken(32), refresh = "crt_" + randomToken(32), t = now();
  const ins = "INSERT INTO oauth_tokens (token_hash, kind, client_id, user_id, scope, created_at, expires_at) VALUES (?, ?, ?, ?, ?, ?, ?)";
  await env.DB.batch([
    env.DB.prepare(ins).bind(await hashHex(access), "access", clientId, userId, scope, t, t + ACCESS_TTL),
    env.DB.prepare(ins).bind(await hashHex(refresh), "refresh", clientId, userId, scope, t, t + REFRESH_TTL),
  ]);
  return json({ access_token: access, token_type: "Bearer", expires_in: ACCESS_TTL, refresh_token: refresh, scope });
}

async function token(request, env) {
  const b = await readBody(request);
  const client = await clientFromTokenRequest(request, env, b);
  if (b.grant_type === "authorization_code") {
    const h = await hashHex(String(b.code || ""));
    const row = await env.DB.prepare("DELETE FROM oauth_codes WHERE code_hash = ? RETURNING *").bind(h).first();
    if (!row || row.expires_at < now() || row.client_id !== client.id) throw new HttpError(400, "invalid_grant", "Invalid or expired code");
    if (b.redirect_uri && b.redirect_uri !== row.redirect_uri) throw new HttpError(400, "invalid_grant", "redirect_uri mismatch");
    const verifier = String(b.code_verifier || "");
    if (verifier.length < 43 || b64url(await sha256(verifier)) !== row.challenge) {
      throw new HttpError(400, "invalid_grant", "PKCE verification failed");
    }
    return issueTokens(env, client.id, row.user_id, row.scope);
  }
  if (b.grant_type === "refresh_token") {
    const h = await hashHex(String(b.refresh_token || ""));
    const row = await env.DB.prepare("DELETE FROM oauth_tokens WHERE token_hash = ? AND kind = 'refresh' RETURNING *").bind(h).first();
    if (!row || row.expires_at < now() || row.client_id !== client.id) throw new HttpError(400, "invalid_grant", "Invalid or expired refresh token");
    return issueTokens(env, client.id, row.user_id, row.scope);
  }
  throw new HttpError(400, "unsupported_grant_type");
}

async function revoke(request, env) {
  const b = await readBody(request);
  await clientFromTokenRequest(request, env, b);
  await env.DB.prepare("DELETE FROM oauth_tokens WHERE token_hash = ?").bind(await hashHex(String(b.token || ""))).run();
  return json({});
}

// ---------------------------------------------------------------------------
// MCP endpoint
// ---------------------------------------------------------------------------

async function mcp(request, env) {
  const origin = new URL(request.url).origin;
  const unauthorized = () => json({ jsonrpc: "2.0", id: null, error: { code: -32001, message: "Sign-in required" } }, 401, {
    "WWW-Authenticate": `Bearer resource_metadata="${origin}/.well-known/oauth-protected-resource", scope="${SCOPE}"` });
  const tok = bearer(request);
  if (!tok.startsWith("cat_")) return unauthorized();
  const row = await env.DB.prepare(`SELECT t.user_id, u.email, u.last_seen, c.name AS client_name, c.redirect_uris
      FROM oauth_tokens t JOIN users u ON u.id = t.user_id LEFT JOIN oauth_clients c ON c.id = t.client_id
      WHERE t.token_hash = ? AND t.kind = 'access' AND t.expires_at > ?`).bind(await hashHex(tok), now()).first();
  if (!row) return unauthorized();

  if (request.method === "GET") return new Response("This server doesn't stream events", { status: 405, headers: { ...CORS, Allow: "POST" } });
  if (request.method === "DELETE") return new Response(null, { status: 204, headers: CORS });
  const ai = aiOf({ name: row.client_name, redirect_uris: row.redirect_uris });  // chatgpt, claude or other
  // "ai" / "ai_<which>": the connector was on and the AI contacted Citrello today. AI apps do that by themselves when
  // a chat starts (asking for the tool list), so this is not use; real use is "tool" (below, a tools/call).
  await noteActive(env, row.user_id, "ai");
  await noteActive(env, row.user_id, "ai_" + ai);
  await countUsage(env, "mcp_request");

  let body;
  try { body = await request.json(); } catch {
    return json({ jsonrpc: "2.0", id: null, error: { code: -32700, message: "Parse error" } }, 400);
  }
  const msgs = Array.isArray(body) ? body : [body];
  const replies = [];
  for (const msg of msgs) {
    const { reply } = await relayCall(env, row.user_id, "/rpc", { msg, email: row.email, userId: row.user_id, ai });
    if (reply) replies.push(reply);
    if (msg && msg.method === "tools/call") {  // the AI used a Citrello tool: real use (from 16 Dec 2026)
      await noteActive(env, row.user_id, "tool");
      await noteActive(env, row.user_id, "tool_" + ai);
      if (row.last_seen < now() - 600) await env.DB.prepare("UPDATE users SET last_seen = ? WHERE id = ?").bind(now(), row.user_id).run();
    }
  }
  if (!replies.length) return new Response(null, { status: 202, headers: CORS });
  return json(Array.isArray(body) ? replies : replies[0]);
}

// ---------------------------------------------------------------------------
// Anonymous usage count (the app sends one ping a day; no personal data)
// ---------------------------------------------------------------------------

// ---------------------------------------------------------------------------
// Free (open-access) PDFs for the web app's "Find free full texts"
// ---------------------------------------------------------------------------
// Most repositories don't let web pages download their files, so the web app asks here with a DOI. Only copies
// Unpaywall lists as open access are fetched; the PDF goes straight back to the browser (which keeps only its
// text) and nothing is stored here. Only the DOI is sent.
const OA_UA = "Citrello/1.0 (hello@citrello.app)";
async function oaPdf(request, env) {
  const doi = (new URL(request.url).searchParams.get("doi") || "").trim();
  if (!/^10\.\d{4,9}\/[^\s?#]{1,300}$/.test(doi)) throw new HttpError(400, "bad_doi", "That isn't a DOI.");
  const up = await fetch(`https://api.unpaywall.org/v2/${encodeURI(doi)}?email=hello@citrello.app`,
                         { headers: { "User-Agent": OA_UA, Accept: "application/json" } });
  await countUsage(env, "unpaywall");
  if (!up.ok) throw new HttpError(404, "not_found", "No free copy found.");
  const d = await up.json();
  const urls = [...new Set([d.best_oa_location, ...(d.oa_locations || [])]
    .filter((l) => l && l.url_for_pdf).map((l) => l.url_for_pdf))].slice(0, 4);
  const end = AbortSignal.timeout(20000);  // a site that never answers: the app's library waits for this, so not for long
  for (const u of urls) {
    if (end.aborted) break;
    try {
      if (!/^https?:\/\//.test(u)) continue;
      const r = await fetch(u, { headers: { "User-Agent": OA_UA, Accept: "application/pdf" }, redirect: "follow", signal: end });
      if (!r.ok) continue;
      const buf = await r.arrayBuffer();
      if (buf.byteLength > 40e6 || new TextDecoder().decode(new Uint8Array(buf.slice(0, 5))) !== "%PDF-") continue;
      return new Response(buf, { headers: { "Content-Type": "application/pdf", "Cache-Control": "no-store", ...CORS } });
    } catch {}
  }
  throw new HttpError(404, "not_found", "No free copy could be downloaded.");
}

async function usagePing(request, env) {
  const b = await readBody(request);
  const id = String(b.install_id || "");
  if (!/^[0-9a-f]{32}$/.test(id)) throw new HttpError(400, "invalid_request", "Bad install_id");
  const clip = (v, n) => String(v ?? "").replace(/[^\w.\- ]/g, "").slice(0, n);
  const os = ["windows", "mac", "linux"].includes(b.os) ? b.os : "other";
  const t = now(), dayStart = t - (t % 86400);
  await env.DB.prepare(`INSERT INTO installs (id, first_seen, last_seen, days, version, os, os_version, store, signed_in)
      VALUES (?1, ?2, ?2, 1, ?3, ?4, ?5, ?6, ?7)
      ON CONFLICT(id) DO UPDATE SET days = days + (CASE WHEN last_seen < ?8 THEN 1 ELSE 0 END), last_seen = ?2,
        version = ?3, os = ?4, os_version = ?5, store = ?6, signed_in = ?7`)
    .bind(id, t, clip(b.version, 20), os, clip(b.os_version, 20), b.store ? 1 : 0, b.signed_in ? 1 : 0, dayStart).run();
  return json({ ok: true });
}

// ---------------------------------------------------------------------------
// Latest release, for the app's update check (GitHub's answer, cached for everyone)
// ---------------------------------------------------------------------------

async function latestRelease(request, env, ctx) {
  const cache = caches.default;
  const key = new Request("https://cache.citrello.internal/latest-release");
  const hit = await cache.match(key);
  if (hit) return new Response(hit.body, hit);
  // GitHub allows few unauthenticated requests per address, and Cloudflare's addresses are shared: sign in with
  // GITHUB_TOKEN when it's set, and when GitHub still says no, answer with the last good copy (kept in D1)
  const headers = { "User-Agent": "citrello-bridge", Accept: "application/vnd.github+json" };
  if (env.GITHUB_TOKEN) headers.Authorization = `Bearer ${env.GITHUB_TOKEN}`;
  let body = null;
  try {
    const r = await fetch("https://api.github.com/repos/citrello/citrello/releases/latest", { headers });
    if (r.ok) {
      const rel = await r.json();
      body = {
        tag_name: rel.tag_name, html_url: rel.html_url, published_at: rel.published_at,
        assets: (rel.assets || []).map((a) => ({ name: a.name, size: a.size, digest: a.digest || "",
                                                 browser_download_url: a.browser_download_url })),
      };
      // a release whose download files aren't attached yet (the build takes about 20 minutes after publishing)
      // can't be installed: keep offering the last complete one, and look again soon
      if (!body.assets.length) body = null;
      else await env.DB.prepare("INSERT INTO kv (k, v, at) VALUES ('latest_release', ?1, ?2) ON CONFLICT(k) DO UPDATE SET v = ?1, at = ?2")
        .bind(JSON.stringify(body), now()).run().catch(() => {});
    } else {
      console.error("GitHub latest release", r.status);
    }
  } catch (e) {
    console.error("GitHub latest release", e && e.message);
  }
  let fresh = !!body;
  if (!body) {
    const row = await env.DB.prepare("SELECT v FROM kv WHERE k = 'latest_release'").first().catch(() => null);
    if (!row) return json({ error: "unavailable" }, 502);
    body = JSON.parse(row.v);
  }
  // the last good copy is kept for a minute only, so a new release (or GitHub answering again) shows soon
  const res = json(body, 200, { "Cache-Control": `public, max-age=${fresh ? 600 : 60}` });
  if (ctx) ctx.waitUntil(cache.put(key, res.clone()));
  return res;
}

// ---------------------------------------------------------------------------
// Unsubscribe and admin
// ---------------------------------------------------------------------------

const unsubscribeKey = (env) => `unsubscribe:${env.ADMIN_TOKEN || "dev"}`;

async function unsubscribeUrl(env, origin, userId) {
  return `${origin}/unsubscribe?u=${encodeURIComponent(userId)}&s=${await hmac(unsubscribeKey(env), userId)}`;
}

async function unsubscribe(request, env) {
  const url = new URL(request.url);
  const p = request.method === "POST" ? { ...Object.fromEntries(url.searchParams), ...(await readBody(request)) }
    : Object.fromEntries(url.searchParams);
  if (!p.u || !p.s || !safeEqual(p.s, await hmac(unsubscribeKey(env), p.u))) {
    return pages.message("Link not valid", "This unsubscribe link isn't valid. You can turn emails off in the Citrello app.", 400);
  }
  if (request.method !== "POST") return pages.unsubscribe(p, false);
  await setNewsletter(env, p.u, false);
  return pages.unsubscribe(p, true);
}

function requireAdmin(request, env) {
  if (!env.ADMIN_TOKEN || !safeEqual(bearer(request), env.ADMIN_TOKEN)) throw new HttpError(401, "unauthorized");
}

// The dashboard's numbers (/admin/stats, /admin/users): the admin key, or the read-only key READ_TOKEN, which can only
// look (it can't email people or give credits), for the Claude sessions that read the dashboard
function requireReader(request, env) {
  const tok = bearer(request);
  if (env.READ_TOKEN && tok && safeEqual(tok, env.READ_TOKEN)) return;
  requireAdmin(request, env);
}

// Claude checks (src/ai.js): signed-in accounts only; errors are explained in plain words
async function aiCall(request, env, fn) {
  const d = await deviceFromRequest(env, request);
  try {
    return json(await fn(d));
  } catch (e) {
    if (e instanceof ai.AiError || ai.isCreditError(e)) throw new HttpError(e.status, e.code, e.message);
    if (ai.isApiError(e)) {  // the Claude API said no (busy, overloaded, bad key...)
      console.error("Claude API", e.status, e.message);
      throw new HttpError(e.status === 429 || e.status === 529 ? 503 : 502, "ai_unavailable",
                          "Claude is busy or unavailable right now. Please try again in a minute.");
    }
    throw e;
  }
}

// The cloud copy of a web-app library (src/cloud.js): signed-in accounts only
async function bibLinkCall(request, env, fn) {
  const d = await deviceFromRequest(env, request);
  try {
    return json(await fn(d));
  } catch (e) {
    if (e instanceof biblink.BibLinkError) throw new HttpError(e.status, e.code, e.message);
    throw e;
  }
}

async function cloudCall(request, env, fn) {
  const d = await deviceFromRequest(env, request);
  try {
    return json(await fn(d));
  } catch (e) {
    if (e instanceof cloud.CloudError) throw new HttpError(e.status, e.code, e.message);
    throw e;
  }
}

// Give credits to an account by hand (support, refunds, testers): {"email": ..., "credits": 500}
async function adminCredits(request, env) {
  requireAdmin(request, env);
  const b = await readBody(request);
  const n = Math.trunc(Number(b.credits));
  if (!Number.isFinite(n) || !n || Math.abs(n) > 100000) throw new HttpError(400, "invalid_request", "Say how many credits (for example 500).");
  try {
    return json({ ok: true, email: b.email, balance: await credits.give(env, b.email, n, String(b.why || "given by admin").slice(0, 80)) });
  } catch (e) {
    if (credits.CreditError && e instanceof credits.CreditError) throw new HttpError(e.status, e.code, e.message);
    throw e;
  }
}

// Plans and payments (src/billing.js): signed-in accounts; Stripe's webhook needs no sign-in (it's checked with Stripe)
async function billingCall(request, env, fn) {
  const d = await deviceFromRequest(env, request);
  try {
    return json(await fn(d));
  } catch (e) {
    if (e instanceof credits.CreditError) throw new HttpError(e.status, e.code, e.message);
    throw e;
  }
}
async function stripeWebhook(request, env) {
  if (!env.STRIPE_SECRET_KEY) return json({ ok: true, ignored: "billing off" });
  let event;
  try { event = await request.json(); } catch { throw new HttpError(400, "invalid_request", "Not JSON."); }
  try {
    const r = await billing.webhook(env, event);
    const thanked = await sendPlanThanks(env, r);
    const { name, ...said } = r || {};  // the name stays here: Stripe doesn't need it back
    return json({ ok: true, ...said, ...(thanked ? { thanked: true } : {}) });
  } catch (e) {
    if (e instanceof credits.CreditError) return json({ ok: false, error: e.message }, 502);  // Stripe retries later
    throw e;
  }
}

async function adminStats(request, env) {
  requireReader(request, env);
  const t = now(), d7 = t - 7 * 86400, d30 = t - 30 * 86400;
  const q = (sql, ...a) => env.DB.prepare(sql).bind(...a).first().then((r) => r.n);
  return json({
    users: await q("SELECT COUNT(*) AS n FROM users"),
    new_users_7d: await q("SELECT COUNT(*) AS n FROM users WHERE created_at > ?", d7),
    new_users_30d: await q("SELECT COUNT(*) AS n FROM users WHERE created_at > ?", d30),
    active_users_7d: await q("SELECT COUNT(*) AS n FROM users WHERE last_seen > ?", d7),
    active_users_30d: await q("SELECT COUNT(*) AS n FROM users WHERE last_seen > ?", d30),
    newsletter_subscribers: await q("SELECT COUNT(*) AS n FROM users WHERE newsletter = 1"),
    devices: await q("SELECT COUNT(*) AS n FROM devices"),
    users_with_connector: await q("SELECT COUNT(DISTINCT user_id) AS n FROM oauth_tokens WHERE kind = 'refresh' AND expires_at > ?", t),
    // signed-in places used in the last 30 days: the web app ("Chrome on Mac (web app)", older "Web browser"),
    // Word ("Word add-in on ..."), the desktop app's computer names
    places_30d: (await env.DB.prepare(`SELECT CASE WHEN name = 'Web browser' OR name LIKE '%(web app)' THEN 'Web app' WHEN name LIKE 'Word%' THEN 'Word'
        ELSE 'Desktop app' END AS place, COUNT(DISTINCT user_id) AS n FROM devices WHERE last_seen > ? GROUP BY place ORDER BY n DESC`).bind(d30).all()).results,
    plans: (await env.DB.prepare(`SELECT plan, plan_interval AS every, COUNT(*) AS n FROM users
        WHERE plan IS NOT NULL AND plan_until > ? GROUP BY plan, plan_interval ORDER BY n DESC`).bind(t).all()).results,
    claude_checks: {
      claim_checks_7d: await q("SELECT COUNT(*) AS n FROM credit_log WHERE what = 'claim check' AND at > ?", d7),
      claim_checks_30d: await q("SELECT COUNT(*) AS n FROM credit_log WHERE what = 'claim check' AND at > ?", d30),
      library_finds_30d: await q("SELECT COUNT(*) AS n FROM credit_log WHERE what = 'library find' AND at > ?", d30),
      users_checking_30d: await q("SELECT COUNT(DISTINCT user_id) AS n FROM credit_log WHERE delta < 0 AND at > ?", d30),
      credits_spent_30d: await q("SELECT COALESCE(-SUM(delta), 0) AS n FROM credit_log WHERE delta < 0 AND at > ?", d30),
    },
    ...(await adminActivity(env, t)),
    installs: {
      total: await q("SELECT COUNT(*) AS n FROM installs WHERE id != ?", ""),
      active_1d: await q("SELECT COUNT(*) AS n FROM installs WHERE last_seen > ?", t - 86400),
      active_7d: await q("SELECT COUNT(*) AS n FROM installs WHERE last_seen > ?", d7),
      active_30d: await q("SELECT COUNT(*) AS n FROM installs WHERE last_seen > ?", d30),
      new_7d: await q("SELECT COUNT(*) AS n FROM installs WHERE first_seen > ?", d7),
      returning_30d: await q("SELECT COUNT(*) AS n FROM installs WHERE last_seen > ? AND days > 1", d30),
      signed_in_30d: await q("SELECT COUNT(*) AS n FROM installs WHERE last_seen > ? AND signed_in = 1", d30),
      by_os_30d: (await env.DB.prepare("SELECT os, COUNT(*) AS n FROM installs WHERE last_seen > ? GROUP BY os ORDER BY n DESC").bind(d30).all()).results,
      by_version_30d: (await env.DB.prepare("SELECT version, COUNT(*) AS n FROM installs WHERE last_seen > ? GROUP BY version ORDER BY n DESC LIMIT 10").bind(d30).all()).results,
    },
  });
}

// Capacity: how much of each outside service and of storage is used, next to its limit. The limits are the free
// plans' unless set (vars LIMIT_*): Resend 100 emails a day and 3,000 a month, Workers 100,000 requests a day,
// D1 5 GB, R2 10 GB, Unpaywall 100,000 a day. Anthropic has no fixed limit: what it costs is shown instead.
async function adminCapacity(env, t) {
  const day = (secs) => new Date(secs * 1000).toISOString().slice(0, 10);
  const today = day(t), month = today.slice(0, 8) + "01", d30 = day(t - 29 * 86400);
  const rows = (await env.DB.prepare("SELECT day, what, n FROM usage_counts WHERE day >= ?").bind(d30 < month ? d30 : month).all()).results;
  const sum = (what, from) => rows.filter((r) => r.what === what && r.day >= from).reduce((a, r) => a + r.n, 0);
  const peak = (what) => Math.max(0, ...rows.filter((r) => r.what === what && r.day >= d30).map((r) => r.n));
  let r2 = null;
  if (env.CLOUD) {
    r2 = { libraries: 0, bib_files: 0, bytes: 0, biggest: 0 };
    for (const prefix of ["library/", "bib/"]) {
      let cursor;
      do {
        const page = await env.CLOUD.list({ prefix, cursor, limit: 1000 });
        for (const o of page.objects) {
          r2.bytes += o.size; r2.biggest = Math.max(r2.biggest, o.size);
          if (prefix === "bib/") r2.bib_files++; else r2.libraries++;
        }
        cursor = page.truncated ? page.cursor : undefined;
      } while (cursor);
    }
  }
  const probe = await env.DB.prepare("SELECT COUNT(*) AS n FROM users").run();
  const lim = (name, dflt) => Number(env[name]) || dflt;
  return {
    email: { today: sum("email", today), peak_day_30d: peak("email"), month: sum("email", month),
             limit_day: lim("LIMIT_EMAIL_DAY", 100), limit_month: lim("LIMIT_EMAIL_MONTH", 3000) },
    requests: { connector_today: sum("mcp_request", today), connector_peak_day_30d: peak("mcp_request"), limit_day: lim("LIMIT_REQUESTS_DAY", 100000) },
    claude: { calls_30d: sum("claude_calls", d30), in_tokens_30d: sum("claude_in_tokens", d30), out_tokens_30d: sum("claude_out_tokens", d30),
              // the Sonnet line's list price ($2 / $10 per million tokens), for an estimate (exact per call: /admin/money)
              est_cost_30d_usd: Math.round((sum("claude_in_tokens", d30) * 2 + sum("claude_out_tokens", d30) * 10) / 1e4) / 100 },
    unpaywall: { today: sum("unpaywall", today), peak_day_30d: peak("unpaywall"), limit_day: lim("LIMIT_UNPAYWALL_DAY", 100000) },
    doi_org: { today: sum("doi_org", today), peak_day_30d: peak("doi_org") },
    storage: { ...(r2 || {}), r2_on: !!r2, limit_bytes: lim("LIMIT_R2_BYTES", 10 * 1024 ** 3),
               saves_today: sum("cloud_save", today) + sum("bib_save", today),
               db_bytes: (probe.meta && (probe.meta.size_after || probe.meta.db_size)) || null, db_limit_bytes: lim("LIMIT_D1_BYTES", 5 * 1024 ** 3) },
    counting_since: rows.length ? rows.map((r) => r.day).sort()[0] : null,
  };
}

// The dashboard's activity numbers: who is using Citrello now, every day, and how (migrations/0006_activity.sql).
// days of real use: a Citrello tool used through the AI, or Citrello opened (desktop app, web app, Word panel)
const REAL = "via IN ('tool', 'web', 'desktop', 'word')";

async function adminActivity(env, t) {
  const all = (sql, ...a) => env.DB.prepare(sql).bind(...a).all().then((r) => r.results);
  const one = (sql, ...a) => env.DB.prepare(sql).bind(...a).first().then((r) => (r ? r.n : 0));
  const day = (secs) => new Date(secs * 1000).toISOString().slice(0, 10);
  const d1 = day(t), d7 = day(t - 6 * 86400), d30 = day(t - 29 * 86400), d90 = day(t - 89 * 86400);
  // real use: a Citrello tool used through the AI, or Citrello opened (app, web app, Word). Not the AI checking in.
  const active = (from) => one(`SELECT COUNT(DISTINCT user_id) AS n FROM activity_days WHERE ${REAL} AND day >= ?`, from);
  const aiOn = (from) => one("SELECT COUNT(DISTINCT user_id) AS n FROM activity_days WHERE via = 'ai' AND day >= ?", from);
  const users = await one("SELECT COUNT(*) AS n FROM users");
  return {
    now: {
      active_15min: await one("SELECT COUNT(*) AS n FROM users WHERE last_seen > ?", t - 900),   // a tool call, Citrello open, or a sign-in
      open_now: await one("SELECT COUNT(DISTINCT user_id) AS n FROM devices WHERE online_since IS NOT NULL"),  // Citrello open
      active_today: await active(d1), active_7d: await active(d7), active_30d: await active(d30),
      ai_on_today: await aiOn(d1), ai_on_7d: await aiOn(d7),
    },
    tool_use_since: (await env.DB.prepare("SELECT MIN(day) AS d FROM activity_days WHERE via = 'tool'").first() || {}).d || null,
    activity_since: (await env.DB.prepare("SELECT MIN(day) AS d FROM activity_days").first() || {}).d || null,
    // where new accounts found Citrello (site/public/from.js), counted from 23 Dec 2026
    signup_sources: await all(`SELECT day, substr(what, 13) AS source, n FROM usage_counts WHERE what LIKE 'signup_from:%' ORDER BY day`).catch(() => []),
    signups_by_day: await all(`SELECT date(created_at, 'unixepoch') AS day, COUNT(*) AS n FROM users GROUP BY day ORDER BY day`),
    active_by_day: await all(`SELECT day, via, COUNT(DISTINCT user_id) AS n FROM activity_days WHERE day >= ? GROUP BY day, via
        UNION ALL SELECT day, 'all' AS via, COUNT(DISTINCT user_id) AS n FROM activity_days WHERE ${REAL} AND day >= ? GROUP BY day ORDER BY day`, d90, d90),
    // how far people get: each step counts the accounts that got there
    funnel: {
      // asked for a sign-in code in the last day or so and hasn't got in (older codes are deleted daily, so this is
      // not a total since the start); test addresses aren't people. Details: /admin/signins
      sign_in_unfinished: await one(`SELECT COUNT(*) AS n FROM login_codes l WHERE l.code_hash != '' AND NOT ${TEST_EMAIL_SQL}
          AND NOT EXISTS (SELECT 1 FROM users u WHERE u.email = l.email)`),
      signed_up: users,
      connected_ai: await one("SELECT COUNT(DISTINCT user_id) AS n FROM oauth_tokens"),
      ai_contacted: await one("SELECT COUNT(DISTINCT user_id) AS n FROM activity_days WHERE via = 'ai'"),  // connector on, AI checked in
      used_ai: await one("SELECT COUNT(DISTINCT user_id) AS n FROM activity_days WHERE via = 'tool'"),     // used a tool (from 17 Dec)
      opened_citrello: await one("SELECT COUNT(DISTINCT user_id) AS n FROM devices"),
      checked_claims: await one("SELECT COUNT(DISTINCT user_id) AS n FROM credit_log WHERE what = 'claim check'"),
      paying: await one("SELECT COUNT(*) AS n FROM users WHERE plan IS NOT NULL AND plan_until > ?", t),
    },
    // came back: real use (a tool through the AI, or Citrello opened) on a later day than the day they signed up.
    // AI tool use is recorded from 16 Dec 2026; before that only Citrello opened counts.
    returned: {
      eligible: await one("SELECT COUNT(*) AS n FROM users WHERE created_at < ?", t - 86400),
      came_back: await one(`SELECT COUNT(*) AS n FROM users u WHERE u.created_at < ? AND EXISTS (SELECT 1 FROM activity_days a
          WHERE a.user_id = u.id AND ${REAL.replace(/via/g, "a.via")} AND a.day > date(u.created_at, 'unixepoch'))`, t - 86400),
    },
    tools_30d: await all(`SELECT tool, outcome, SUM(n) AS n FROM tool_calls WHERE day >= ? GROUP BY tool, outcome`, d30),
    features_30d: await all(`SELECT feature, place, SUM(n) AS n, SUM(people) AS people FROM feature_counts WHERE day >= ? GROUP BY feature, place`, d30).catch(() => []),
    features_7d: await all(`SELECT feature, SUM(n) AS n, SUM(people) AS people FROM feature_counts WHERE day >= ? GROUP BY feature`, d7).catch(() => []),
    tool_errors_30d: await all(`SELECT tool, kind, SUM(n) AS n FROM tool_errors WHERE day >= ? GROUP BY tool, kind ORDER BY n DESC`, d30).catch(() => []),
    tool_calls_by_day: await all(`SELECT day, outcome, SUM(n) AS n FROM tool_calls WHERE day >= ? GROUP BY day, outcome ORDER BY day`, d90),
    // ChatGPT and Claude side by side. Connected / used: from the connectors people added (their OAuth client), so
    // it covers everyone since the start; someone with both counts under both. Active days and requests per AI are
    // recorded from 15 December 2026 (activity "ai_<which>", table tool_calls_ai).
    by_ai: await byAi(env, all, d1, d7, d30),
    capacity: await adminCapacity(env, t),
    // weekly sign-up groups: how many were active again 1, 2, 3... weeks after signing up
    cohorts: await all(`SELECT strftime('%Y-%W', u.created_at, 'unixepoch') AS week, MIN(date(u.created_at, 'unixepoch')) AS starts,
        COUNT(DISTINCT u.id) AS size,
        COUNT(DISTINCT CASE WHEN a.day >= date(u.created_at, 'unixepoch', '+7 days') AND a.day < date(u.created_at, 'unixepoch', '+14 days') THEN u.id END) AS w1,
        COUNT(DISTINCT CASE WHEN a.day >= date(u.created_at, 'unixepoch', '+14 days') AND a.day < date(u.created_at, 'unixepoch', '+21 days') THEN u.id END) AS w2,
        COUNT(DISTINCT CASE WHEN a.day >= date(u.created_at, 'unixepoch', '+21 days') AND a.day < date(u.created_at, 'unixepoch', '+28 days') THEN u.id END) AS w3,
        COUNT(DISTINCT CASE WHEN a.day >= date(u.created_at, 'unixepoch', '+28 days') AND a.day < date(u.created_at, 'unixepoch', '+35 days') THEN u.id END) AS w4
        FROM users u LEFT JOIN activity_days a ON a.user_id = u.id AND ${REAL.replace(/via/g, "a.via")} WHERE u.created_at > ?
        GROUP BY week ORDER BY week DESC LIMIT 10`, t - 70 * 86400),
  };
}

async function byAi(env, all, d1, d7, d30) {
  const per = (rows) => Object.fromEntries(rows.map((r) => [r.ai, r.n]));
  const tokensAi = `SELECT DISTINCT o.user_id, ${AI_SQL} AS ai FROM oauth_tokens o JOIN oauth_clients c ON c.id = o.client_id`;
  // per AI: days it used a Citrello tool ("tool_<which>", from 16 Dec 2026); "on": days it contacted Citrello at all
  const activeAi = (from) => all(`SELECT substr(via, 6) AS ai, COUNT(DISTINCT user_id) AS n FROM activity_days
      WHERE via LIKE 'tool^_%' ESCAPE '^' AND day >= ? GROUP BY via`, from).then(per);
  const onAi = (from) => all(`SELECT substr(via, 4) AS ai, COUNT(DISTINCT user_id) AS n FROM activity_days
      WHERE via LIKE 'ai^_%' ESCAPE '^' AND day >= ? GROUP BY via`, from).then(per);
  try {
    return {
      connected: per(await all(`SELECT ai, COUNT(DISTINCT user_id) AS n FROM (${tokensAi}) GROUP BY ai`)),
      // used a Citrello tool through that AI (from 16 Dec 2026)
      used: per(await all(`SELECT substr(via, 6) AS ai, COUNT(DISTINCT user_id) AS n FROM activity_days
          WHERE via LIKE 'tool^_%' ESCAPE '^' GROUP BY via`)),
      active_today: await activeAi(d1), active_7d: await activeAi(d7), active_30d: await activeAi(d30),
      on_today: await onAi(d1), on_7d: await onAi(d7),
      tools_30d: await all(`SELECT ai, tool, outcome, SUM(n) AS n FROM tool_calls_ai WHERE day >= ? GROUP BY ai, tool, outcome`, d30),
      since: (await env.DB.prepare("SELECT MIN(day) AS d FROM tool_calls_ai").first() || {}).d || null,
    };
  } catch (e) { console.error("by_ai", e && e.message); return null; }
}

// Sign-ins that didn't finish (the last day or so; older codes are deleted), and each step's count per day (kept). The
// address is masked: what matters is when, where, whether the email went out, and what happened then.
async function adminSignins(request, env) {
  requireReader(request, env);
  const { results } = await env.DB.prepare(`SELECT l.*, ${TEST_EMAIL_SQL} AS test, EXISTS (SELECT 1 FROM users u WHERE u.email = l.email) AS has_account
      FROM login_codes l WHERE l.code_hash != '' ORDER BY l.expires_at DESC LIMIT 200`).all();
  const steps = (await env.DB.prepare("SELECT day, what, n FROM usage_counts WHERE what LIKE 'signin:%' ORDER BY day, what").all()).results;
  const iso = (t) => t ? new Date(t * 1000).toISOString() : null;
  return json({
    unfinished: results.map((r) => {
      const [who, domain] = String(r.email).split("@");
      return { who: `${who.slice(0, 2)}…(${who.length})`, domain, test: !!r.test, has_account: !!r.has_account, place: r.place,
               last_code_at: iso(r.sent_at || r.expires_at - LOGIN_CODE_TTL), first_code_at: iso(r.window_start),
               codes_that_hour: r.sent_count, wrong_codes: r.attempts, email_sent: r.email_ok === null ? null : !!r.email_ok,
               still_valid: r.expires_at > now() };
    }),
    steps: steps.map((r) => { const [, step, place] = r.what.split(":"); return { day: r.day, step, place, n: r.n }; }),
  });
}

// The newest accounts, for the dashboard: who signed up, when, and whether they use Citrello with their AI or a plan.
// For running the service; feature emails go only to those who agreed (newsletter).
// Sign-ins that didn't finish (the last day or so; older codes are deleted), and each step's count per day (kept). The
// address is masked: what matters is when, where, whether the email went out, and what happened then.
async function adminSignins(request, env) {
  requireReader(request, env);
  const { results } = await env.DB.prepare(`SELECT l.*, ${TEST_EMAIL_SQL} AS test, EXISTS (SELECT 1 FROM users u WHERE u.email = l.email) AS has_account
      FROM login_codes l WHERE l.code_hash != '' ORDER BY l.expires_at DESC LIMIT 200`).all();
  const steps = (await env.DB.prepare("SELECT day, what, n FROM usage_counts WHERE what LIKE 'signin:%' ORDER BY day, what").all()).results;
  const iso = (t) => t ? new Date(t * 1000).toISOString() : null;
  return json({
    unfinished: results.map((r) => {
      const [who, domain] = String(r.email).split("@");
      return { who: `${who.slice(0, 2)}…(${who.length})`, domain, test: !!r.test, has_account: !!r.has_account, place: r.place,
               last_code_at: iso(r.sent_at || r.expires_at - LOGIN_CODE_TTL), first_code_at: iso(r.window_start),
               codes_that_hour: r.sent_count, wrong_codes: r.attempts, email_sent: r.email_ok === null ? null : !!r.email_ok,
               still_valid: r.expires_at > now() };
    }),
    steps: steps.map((r) => { const [, step, place] = r.what.split(":"); return { day: r.day, step, place, n: r.n }; }),
  });
}

async function adminUsers(request, env) {
  requireReader(request, env);
  const url = new URL(request.url), t = now();
  const limit = Math.min(500, Math.max(1, Number(url.searchParams.get("limit")) || 100));
  const { results } = await env.DB.prepare(`SELECT u.email, u.created_at, u.last_seen, u.newsletter,
      CASE WHEN u.plan IS NOT NULL AND u.plan_until > ?1 THEN u.plan ELSE NULL END AS plan,
      EXISTS (SELECT 1 FROM oauth_tokens o WHERE o.user_id = u.id AND o.kind = 'refresh' AND o.expires_at > ?1) AS connector,
      (SELECT COUNT(*) FROM credit_log c WHERE c.user_id = u.id AND c.what = 'claim check') AS claim_checks,
      (SELECT COUNT(DISTINCT a.day) FROM activity_days a WHERE a.user_id = u.id AND a.via IN ('tool', 'web', 'desktop', 'word')) AS active_days,
      EXISTS (SELECT 1 FROM activity_days a WHERE a.user_id = u.id AND a.via = 'tool') AS used_ai,
      EXISTS (SELECT 1 FROM activity_days a WHERE a.user_id = u.id AND a.via = 'ai') AS ai_contacted,
      (SELECT GROUP_CONCAT(DISTINCT ${AI_SQL}) FROM oauth_tokens o JOIN oauth_clients c ON c.id = o.client_id WHERE o.user_id = u.id) AS ais,
      EXISTS (SELECT 1 FROM devices d WHERE d.user_id = u.id AND d.online_since IS NOT NULL) AS online,
      (SELECT GROUP_CONCAT(DISTINCT CASE WHEN d.name = 'Web browser' OR d.name LIKE '%(web app)' THEN 'web app' WHEN d.name LIKE 'Word%' THEN 'Word' ELSE 'desktop' END)
         FROM devices d WHERE d.user_id = u.id) AS places
      FROM users u ORDER BY u.created_at DESC, u.rowid DESC LIMIT ?2`).bind(t, limit).all();
  return json({ users: results.map((r) => ({ ...r, reviewer: isReviewer(env, r.email) })) });
}

// The money view (/admin/money): who uses credits and what their Claude checks cost, what each pays, and Stripe's
// money in by month (gross, fees, net). Claude's cost is exact per call from claude_costs (since it started); credits
// spent before that are priced at the average cost of a credit. Read-only (the read key works).
async function stripeGet(env, path, params = {}) {
  const q = new URLSearchParams(params).toString();
  const r = await fetch(`${env.STRIPE_API_BASE || "https://api.stripe.com"}/v1${path}${q ? "?" + q : ""}`,
    { headers: { Authorization: `Bearer ${env.STRIPE_SECRET_KEY}`, "Stripe-Version": "2025-03-31.basil" } });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error((j.error && j.error.message) || `Stripe answered ${r.status}`);
  return j;
}

async function adminMoney(request, env) {
  requireReader(request, env);
  const t = now(), d30 = t - 30 * 86400, day30 = new Date(d30 * 1000).toISOString().slice(0, 10);
  const usd = (micro) => Math.round(micro / 100) / 1e4;  // dollars, to a hundredth of a cent
  // the average cost of a credit: from the exact log once it has enough calls, else from the day counts of tokens
  const log = await env.DB.prepare(`SELECT MIN(at) AS since, COUNT(*) AS calls, COALESCE(SUM(cost_micro), 0) AS micro FROM claude_costs`).first();
  const since = log.since || t + 1;
  const loggedCredits = (await env.DB.prepare("SELECT COALESCE(-SUM(delta), 0) AS n FROM credit_log WHERE delta < 0 AND at >= ?").bind(since).first()).n;
  const tok = (await env.DB.prepare(`SELECT what, SUM(n) AS n FROM usage_counts WHERE day >= ? AND what IN ('claude_in_tokens', 'claude_out_tokens') GROUP BY what`)
    .bind(day30).all()).results || [];
  const tokN = (w) => (tok.find((x) => x.what === w) || {}).n || 0;
  const credits30 = (await env.DB.prepare("SELECT COALESCE(-SUM(delta), 0) AS n FROM credit_log WHERE delta < 0 AND at >= ?").bind(d30).first()).n;
  const perCredit = log.calls >= 20 && loggedCredits ? log.micro / loggedCredits
    : credits30 ? credits.claudeCostMicro("sonnet", tokN("claude_in_tokens"), tokN("claude_out_tokens")) / credits30 : 0;
  const { results } = await env.DB.prepare(`SELECT u.id, u.email, u.plan, u.plan_interval, u.plan_status, u.plan_until, u.plan_cancel,
      u.stripe_subscription, u.created_at,
      (SELECT COALESCE(-SUM(c.delta), 0) FROM credit_log c WHERE c.user_id = u.id AND c.delta < 0 AND c.at >= ?1) AS credits_30d,
      (SELECT COALESCE(-SUM(c.delta), 0) FROM credit_log c WHERE c.user_id = u.id AND c.delta < 0 AND c.at >= ?1 AND c.at < ?3) AS unlogged_30d,
      (SELECT COALESCE(-SUM(c.delta), 0) FROM credit_log c WHERE c.user_id = u.id AND c.delta < 0) AS credits_all,
      (SELECT COALESCE(-SUM(c.delta), 0) FROM credit_log c WHERE c.user_id = u.id AND c.delta < 0 AND c.at < ?3) AS unlogged_all,
      (SELECT COUNT(*) FROM credit_log c WHERE c.user_id = u.id AND c.delta < 0 AND c.at >= ?1) AS checks_30d,
      (SELECT COALESCE(SUM(k.cost_micro), 0) FROM claude_costs k WHERE k.user_id = u.id AND k.at >= ?1) AS micro_30d,
      (SELECT COALESCE(SUM(k.cost_micro), 0) FROM claude_costs k WHERE k.user_id = u.id) AS micro_all
      FROM users u
      WHERE EXISTS (SELECT 1 FROM credit_log c WHERE c.user_id = u.id AND c.delta < 0) OR (u.plan IS NOT NULL AND u.plan_until > ?2)
      ORDER BY credits_30d DESC, credits_all DESC LIMIT 200`).bind(d30, t, since).all();
  const stripeOn = !!env.STRIPE_SECRET_KEY;
  let stripeError = null;
  const people = [];
  for (const r of results) {
    const paying = r.plan && r.plan_until > t;
    let price = null;
    if (paying && stripeOn && r.stripe_subscription && people.filter((p) => p.price).length < 50) {
      try {
        const sub = await stripeGet(env, `/subscriptions/${encodeURIComponent(r.stripe_subscription)}`);
        const p = sub.items && sub.items.data && sub.items.data[0] && sub.items.data[0].price;
        if (p) price = { amount: p.unit_amount / 100, currency: p.currency, interval: (p.recurring || {}).interval || r.plan_interval };
      } catch (e) { stripeError = e.message; }
    }
    const cost30 = r.micro_30d + r.unlogged_30d * perCredit;
    people.push({
      email: r.email, reviewer: isReviewer(env, r.email), joined: r.created_at,
      plan: paying ? r.plan : null, interval: paying ? r.plan_interval : null, status: paying ? r.plan_status : null,
      cancels: paying ? !!r.plan_cancel : false, renews_or_ends: paying ? r.plan_until : null,
      price, per_month: price ? Math.round((price.interval === "year" ? price.amount / 12 : price.amount) * 100) / 100 : 0,
      credits_30d: r.credits_30d, credits_all: r.credits_all, checks_30d: r.checks_30d,
      claude_usd_30d: usd(cost30), claude_usd_all: usd(r.micro_all + r.unlogged_all * perCredit),
      estimated: r.unlogged_all > 0,
    });
  }
  // Stripe: money in by calendar month (last 6 months), from the balance transactions (what actually reached the account)
  let months = null;
  if (stripeOn) {
    try {
      const from = new Date(); from.setUTCMonth(from.getUTCMonth() - 5, 1); from.setUTCHours(0, 0, 0, 0);
      const txs = [];
      let after = null;
      for (let page = 0; page < 10; page++) {
        const j = await stripeGet(env, "/balance_transactions", { limit: "100", "created[gte]": String(Math.floor(from / 1000)),
                                                                  ...(after ? { starting_after: after } : {}) });
        txs.push(...(j.data || []));
        if (!j.has_more || !j.data.length) break;
        after = j.data[j.data.length - 1].id;
      }
      const by = {};
      for (const x of txs) {
        if (x.type === "payout" || x.type === "transfer") continue;  // money moving to the bank isn't income
        const m = new Date(x.created * 1000).toISOString().slice(0, 7);
        const b = by[m] = by[m] || { month: m, currency: x.currency, gross: 0, refunds: 0, fees: 0, net: 0, payments: 0, types: {}, fee_parts: {} };
        const refund = /refund|dispute/.test(x.type), feeOnly = /fee/.test(x.type);  // e.g. "stripe_fee": a fee on its own line
        if (refund) b.refunds += x.amount;
        else if (feeOnly) b.fees -= x.amount;
        else { b.gross += x.amount; if (x.amount > 0) b.payments++; }
        b.fees += x.fee; b.net += x.net; b.types[x.type] = (b.types[x.type] || 0) + 1;
        // what the fees are made of, in Stripe's words (processing, Managed Payments, tax, currency conversion...)
        for (const f of x.fee_details || []) {
          const k = f.type + (f.description ? ": " + f.description : "");
          b.fee_parts[k] = Math.round(((b.fee_parts[k] || 0) + f.amount / 100) * 100) / 100;
        }
        if (feeOnly && !(x.fee_details || []).length) {
          const k = "line: " + (x.description || x.type);
          b.fee_parts[k] = Math.round(((b.fee_parts[k] || 0) - x.amount / 100) * 100) / 100;
        }
      }
      months = Object.values(by).sort((a, b) => a.month.localeCompare(b.month))
        .map((b) => ({ ...b, gross: b.gross / 100, refunds: b.refunds / 100, fees: b.fees / 100, net: b.net / 100 }));
    } catch (e) { stripeError = e.message; }
  }
  // Claude's cost by calendar month (exact from the log; tokens at list price for days before it)
  const claudeMonths = (await env.DB.prepare(`SELECT substr(day, 1, 7) AS month, what, SUM(n) AS n FROM usage_counts
      WHERE what IN ('claude_in_tokens', 'claude_out_tokens') GROUP BY month, what`).all()).results || [];
  const loggedMonths = (await env.DB.prepare(`SELECT strftime('%Y-%m', at, 'unixepoch') AS month, SUM(cost_micro) AS micro FROM claude_costs GROUP BY month`).all()).results || [];
  const cm = {};
  for (const r of claudeMonths) { const x = cm[r.month] = cm[r.month] || { month: r.month, tin: 0, tout: 0 }; if (r.what === "claude_in_tokens") x.tin = r.n; else x.tout = r.n; }
  const claude_by_month = Object.values(cm).sort((a, b) => a.month.localeCompare(b.month)).map((x) => {
    const lm = loggedMonths.find((l) => l.month === x.month);
    return { month: x.month, usd_list_price_estimate: usd(credits.claudeCostMicro("sonnet", x.tin, x.tout)), usd_logged: lm ? usd(lm.micro) : null,
             in_tokens: x.tin, out_tokens: x.tout };
  });
  return json({
    people, months, claude_by_month, stripe_error: stripeError, stripe_on: stripeOn,
    claude: { logged_since: log.since || null, logged_calls: log.calls, logged_usd: usd(log.micro), usd_per_credit: usd(perCredit),
              credits_30d: credits30, usd_30d_estimate: usd(credits30 * perCredit) },
    prices_note: "Claude at list prices (US dollars); Stripe amounts in the account's currency, after Stripe's fees in 'net'.",
  });
}

async function adminBroadcast(request, env) {
  requireAdmin(request, env);
  const b = await readBody(request);
  if (!b.subject || !b.text) throw new HttpError(400, "invalid_request", "subject and text are required");
  const origin = new URL(request.url).origin;
  let users;
  if (b.test_to) {
    users = [await env.DB.prepare("SELECT id, email FROM users WHERE email = ?").bind(normEmail(b.test_to)).first()
             || { id: "test", email: normEmail(b.test_to) }];
  } else {
    if (b.confirm !== true) throw new HttpError(400, "confirm_required", "Send a test first, then repeat with confirm: true");
    users = (await env.DB.prepare("SELECT id, email FROM users WHERE newsletter = 1").all()).results;
  }
  const messages = [];
  for (const u of users) {
    const link = await unsubscribeUrl(env, origin, u.id);
    messages.push({
      to: u.email, subject: String(b.subject),
      text: `${b.text}\n\n--\nYou get this because you asked for news about Citrello features.\nUnsubscribe: ${link}`,
      headers: { "List-Unsubscribe": `<${link}>`, "List-Unsubscribe-Post": "List-Unsubscribe=One-Click" },
    });
  }
  await sendEmails(env, messages);
  return json({ sent: messages.length });
}

async function adminSubscribers(request, env) {
  requireAdmin(request, env);
  const { results } = await env.DB.prepare("SELECT email, newsletter_at FROM users WHERE newsletter = 1 ORDER BY newsletter_at").all();
  const csv = "email,agreed_at\n" + results.map((r) => `${r.email},${new Date(r.newsletter_at * 1000).toISOString()}`).join("\n");
  return new Response(csv, { headers: { "Content-Type": "text/csv; charset=utf-8", "Cache-Control": "no-store" } });
}

// ---------------------------------------------------------------------------
// Router
// ---------------------------------------------------------------------------

async function route(request, env, ctx) {
  // A fixed public address keeps OAuth issuer and resource URLs stable (wrangler dev rewrites the host).
  if (env.PUBLIC_URL) {
    const u = new URL(request.url);
    request = new Request(env.PUBLIC_URL.replace(/\/+$/, "") + u.pathname + u.search, request);
  }
  const url = new URL(request.url);
  const path = url.pathname.replace(/\/+$/, "") || "/";
  const m = request.method;
  if (m === "OPTIONS") return new Response(null, { status: 204, headers: { ...CORS, "Access-Control-Max-Age": "86400" } });

  if (path === "/mcp") return mcp(request, env);
  // OpenAI's check that the plugin's server is ours: the token its submission page shows, as plain text
  if (path === "/.well-known/openai-apps-challenge" && (m === "GET" || m === "HEAD")) {
    const t = String(env.OPENAI_APPS_CHALLENGE || "").trim();
    return new Response(t || "Not found", { status: t ? 200 : 404, headers: { "Content-Type": "text/plain; charset=utf-8" } });
  }
  if (path === "/.well-known/oauth-protected-resource" || path === "/.well-known/oauth-protected-resource/mcp") {
    return json({ resource: `${url.origin}/mcp`, authorization_servers: [url.origin], scopes_supported: [SCOPE],
                  bearer_methods_supported: ["header"], resource_name: "Citrello" });
  }
  if (path === "/.well-known/oauth-authorization-server" || path === "/.well-known/openid-configuration"
      || path === "/.well-known/oauth-authorization-server/mcp") {
    return json(authServerMetadata(url.origin));
  }
  if (path === "/register" && m === "POST") return register(request, env);
  if (path === "/authorize" && (m === "GET" || m === "POST")) return authorize(request, env);
  if (path === "/token" && m === "POST") return token(request, env);
  if (path === "/revoke" && m === "POST") return revoke(request, env);

  if (path === "/api/ping" && m === "POST") return usagePing(request, env);
  if (path === "/api/usage/features" && m === "POST") { await noteFeatures(env, await readBody(request)); return json({ ok: true }); }
  if (path === "/api/latest" && m === "GET") return latestRelease(request, env, ctx);
  if (path === "/api/oa-pdf" && m === "GET") return oaPdf(request, env);
  if (path === "/api/auth/start" && m === "POST") return apiAuthStart(request, env);
  if (path === "/api/auth/verify" && m === "POST") return apiAuthVerify(request, env);
  if (path === "/api/auth/google" && m === "POST") return apiAuthGoogle(request, env);
  if (path === "/api/auth/config" && m === "GET") return apiAuthConfig(env);
  if (path === "/api/auth/ticket" && m === "POST") return apiAuthTicket(request, env);
  if (path === "/api/me" && (m === "GET" || m === "POST")) return apiMe(request, env);
  if (path === "/api/signout" && m === "POST") return apiSignOut(request, env);
  if (path === "/api/account/delete" && m === "POST") return apiDeleteAccount(request, env);
  if (path === "/device/connect") return deviceConnect(request, env);
  if (path === "/api/ai/quota" && m === "GET") return aiCall(request, env, (d) => ai.quota(env, d.user_id));
  if (path === "/api/ai/card" && m === "POST") return aiCall(request, env, async (d) => ai.card(env, d.user_id, await readBody(request)));
  if (path === "/api/ai/judge" && m === "POST") return aiCall(request, env, async (d) => ai.judge(env, d.user_id, await readBody(request)));
  // Finding papers on the web is switched off (Armin, 14 Nov): a web search can't show that no paper supports a
  // sentence, so Citrello finds better sources only in the person's library, where it has the full texts.
  if (path === "/api/ai/find-web" && m === "POST") {
    if (env.AI_WEB_FIND !== "1") return json({ error: "not_offered", error_description: "Finding papers on the web isn't part of Citrello. Find another reference in your library instead." }, 410);
    return aiCall(request, env, async (d) => ai.findOnWeb(env, d.user_id, await readBody(request)));
  }
  if (path === "/admin/credits" && m === "POST") return adminCredits(request, env);
  if (path === "/api/billing" && m === "GET") return billingCall(request, env, (d) => billing.info(env, d.user_id));
  if (path === "/api/billing/checkout" && m === "POST") return billingCall(request, env, async (d) => billing.checkout(env, d, await readBody(request)));
  if (path === "/api/billing/cancel" && m === "POST") return billingCall(request, env, async (d) => billing.cancel(env, d, await readBody(request)));
  if (path === "/api/billing/portal" && m === "POST") return billingCall(request, env, (d) => billing.portal(env, d));
  if (path === "/api/stripe/webhook" && m === "POST") return stripeWebhook(request, env);
  if (path === "/api/cloud/available" && m === "GET") return json({ ready: !!env.CLOUD });  // is the cloud copy switched on?
  // reviewer: the web app fills an empty library with sample papers for the directories' reviewers
  if (path === "/api/cloud" && m === "GET") return cloudCall(request, env, async (d) =>
    ({ ...(await cloud.info(env, d.user_id)), ...(isReviewer(env, d.email) ? { reviewer: true } : {}) }));
  if (path === "/api/cloud" && m === "PUT") return cloudCall(request, env, (d) => cloud.save(env, d.user_id, request));
  // the private .bib link for Overleaf (src/biblink.js)
  if (path === "/api/biblink" && m === "GET") return bibLinkCall(request, env, (d) => biblink.info(env, d.user_id));
  if (path === "/api/biblink" && m === "POST") return bibLinkCall(request, env, (d) => biblink.enable(env, d.user_id));
  if (path === "/api/biblink" && m === "DELETE") return bibLinkCall(request, env, (d) => biblink.disable(env, d.user_id));
  if (path === "/api/biblink/reset" && m === "POST") return bibLinkCall(request, env, (d) => biblink.reset(env, d.user_id));
  if (path === "/api/biblink/bib" && m === "PUT") return bibLinkCall(request, env, (d) => biblink.save(env, d.user_id, request));
  { const bm = path.match(/^\/bib\/([A-Za-z0-9_-]+)\.bib$/); if (bm && (m === "GET" || m === "HEAD")) return biblink.serve(env, bm[1]); }
  if (path === "/api/cloud" && m === "DELETE") return cloudCall(request, env, async (d) => { await cloud.remove(env, d.user_id); return { ok: true }; });
  if (path === "/api/cloud/data" && m === "GET") {
    const d = await deviceFromRequest(env, request);
    try {
      const obj = await cloud.load(env, d.user_id);
      return new Response(obj.body, { headers: { "Content-Type": "application/gzip", "Cache-Control": "no-store", ...CORS } });
    } catch (e) { if (e instanceof cloud.CloudError) throw new HttpError(e.status, e.code, e.message); throw e; }
  }

  if (path === "/admin" || path === "/admin/") return admin();  // the dashboard; its numbers need the admin key
  if (path === "/admin/stats") return adminStats(request, env);
  if (path === "/admin/users") return adminUsers(request, env);
  if (path === "/admin/money") return adminMoney(request, env);
  if (path === "/admin/signins") return adminSignins(request, env);
  if (path === "/admin/broadcast" && m === "POST") return adminBroadcast(request, env);
  if (path === "/admin/subscribers.csv") return adminSubscribers(request, env);

  if (path === "/unsubscribe") return unsubscribe(request, env);
  if (path === "/privacy") return pages.privacy();
  if (path === "/") return pages.home(url.origin);
  if (path === "/favicon.svg") return new Response(ICON_SVG, { headers: { "Content-Type": "image/svg+xml", "Cache-Control": "public, max-age=86400" } });
  if (path === "/favicon.ico" || path === "/icon.png" || path === "/apple-touch-icon.png") {
    const png = Uint8Array.from(atob(ICON_PNG_B64), (c) => c.charCodeAt(0));
    return new Response(png, { headers: { "Content-Type": "image/png", "Cache-Control": "public, max-age=86400" } });
  }
  return json({ error: "not_found" }, 404);
}

export default {
  async fetch(request, env, ctx) {
    try {
      return await route(request, env, ctx);
    } catch (e) {
      if (e instanceof HttpError) return json({ error: e.code, error_description: e.message }, e.status);
      console.error(e && e.stack || e);
      return json({ error: "server_error", error_description: "Something went wrong on the Citrello server." }, 500);
    }
  },

  // Daily clean-up of expired codes and tokens.
  async scheduled(event, env) {
    const t = now();
    await env.DB.batch([
      env.DB.prepare("DELETE FROM oauth_codes WHERE expires_at < ?").bind(t),
      env.DB.prepare("DELETE FROM connect_tickets WHERE expires_at < ?").bind(t),
      env.DB.prepare("DELETE FROM oauth_tokens WHERE expires_at < ?").bind(t),
      env.DB.prepare("DELETE FROM login_codes WHERE window_start < ? AND expires_at < ?").bind(t - 86400, t),
      // installs not seen for two years are forgotten
      env.DB.prepare("DELETE FROM installs WHERE last_seen < ?").bind(t - 2 * 365 * 86400),
    ]);
  },
};
