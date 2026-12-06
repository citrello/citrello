import { countUsage } from "./activity.js";
// A private link to the person's .bib, for Overleaf ("New file → From external URL", then "Refresh"): the web app
// sends the library's .bib here whenever its cloud copy is saved, and the link serves it. The link is a long random
// token; making a new one stops the old one, and turning it off deletes the .bib. Kept in the cloud copy's R2 bucket:
//   biblink/<user id>   the current token          bib/<token>.bib   the .bib itself
export class BibLinkError extends Error {
  constructor(status, code, message) { super(message); this.status = status; this.code = code; }
}

const MB = 1024 * 1024;
const ptrKey = (userId) => `biblink/${userId}`;
const bibKey = (token) => `bib/${token}.bib`;
const TOKEN = /^[A-Za-z0-9_-]{32,64}$/;

function bucket(env) {
  if (!env.CLOUD) throw new BibLinkError(503, "cloud_not_set_up", "The .bib link isn't switched on yet.");
  return env.CLOUD;
}

function newToken() {
  const b = crypto.getRandomValues(new Uint8Array(24));
  return btoa(String.fromCharCode(...b)).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

async function tokenOf(env, userId) {
  const p = await bucket(env).get(ptrKey(userId));
  return p ? (await p.text()).trim() : "";
}

const urlOf = (env, token) => `${String(env.PUBLIC_URL || "https://mcp.citrello.app").replace(/\/+$/, "")}/bib/${token}.bib`;

export async function info(env, userId) {
  if (!env.CLOUD) return { ready: false, on: false };
  const token = await tokenOf(env, userId);
  if (!token) return { ready: true, on: false };
  const head = await env.CLOUD.head(bibKey(token));
  const m = (head && head.customMetadata) || {};
  return { ready: true, on: true, url: urlOf(env, token), saved_at: Number(m.saved_at) || 0, entries: Number(m.entries) || 0 };
}

export async function enable(env, userId) {
  if (!(await tokenOf(env, userId))) await bucket(env).put(ptrKey(userId), newToken());
  return info(env, userId);
}

export async function disable(env, userId) {
  const b = bucket(env), token = await tokenOf(env, userId);
  if (token) await b.delete([bibKey(token), ptrKey(userId)]);
  return { ready: true, on: false };
}

export async function reset(env, userId) {  // a new link; the old one stops working (its .bib moves to the new one)
  const b = bucket(env), old = await tokenOf(env, userId);
  if (!old) throw new BibLinkError(400, "not_on", "There's no .bib link to replace.");
  const token = newToken(), cur = await b.get(bibKey(old));
  if (cur) await b.put(bibKey(token), await cur.arrayBuffer(), { httpMetadata: { contentType: "text/plain; charset=utf-8" }, customMetadata: cur.customMetadata || {} });
  await b.put(ptrKey(userId), token);
  await b.delete(bibKey(old));
  return info(env, userId);
}

export async function save(env, userId, request) {
  const b = bucket(env), token = await tokenOf(env, userId);
  if (!token) throw new BibLinkError(400, "not_on", "Turn on the .bib link first.");
  const text = await request.text();
  if (text.length > 20 * MB) throw new BibLinkError(413, "too_big", "That .bib is bigger than 20 MB.");
  const entries = (text.match(/^@\w+\s*\{/gm) || []).length;
  await countUsage(env, "bib_save");
  await b.put(bibKey(token), text, { httpMetadata: { contentType: "text/plain; charset=utf-8" },
                                     customMetadata: { saved_at: String(Math.floor(Date.now() / 1000)), entries: String(entries) } });
  return info(env, userId);
}

// GET /bib/<token>.bib, for Overleaf (no sign-in: the token is the key)
export async function serve(env, token) {
  const notFound = () => new Response("This .bib link doesn't exist (it may have been replaced or turned off).\n",
    { status: 404, headers: { "Content-Type": "text/plain; charset=utf-8", "Cache-Control": "no-store" } });
  if (!env.CLOUD || !TOKEN.test(token)) return notFound();
  const obj = await env.CLOUD.get(bibKey(token));
  if (!obj) return notFound();
  return new Response(obj.body, { headers: { "Content-Type": "text/plain; charset=utf-8", "Cache-Control": "no-store",
                                             "X-Robots-Tag": "noindex", "Access-Control-Allow-Origin": "*" } });
}
