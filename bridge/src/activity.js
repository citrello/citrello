// The dashboard's activity records (migrations/0006_activity.sql). Failing to record never fails a request.
export const today = () => new Date().toISOString().slice(0, 10);

// how a device reaches Citrello, from its name: the web app "<browser> on <system> (web app)" (older "Web browser"),
// Word "Word add-in on ...", anything else is the desktop app (named after the computer)
export const placeOf = (name) => name === "Web browser" || / \(web app\)$/.test(name || "") ? "web"
  : /^Word/.test(name || "") ? "word" : "desktop";

export async function noteActive(env, userId, via) {
  try {
    await env.DB.prepare("INSERT OR IGNORE INTO activity_days (day, user_id, via) VALUES (?, ?, ?)").bind(today(), userId, via).run();
  } catch (e) { console.error("activity", e && e.message); }
}

// Which AI app a connector belongs to, from the OAuth client it registered (its name and where it sends people back):
// ChatGPT (chatgpt.com, openai.com), Claude (claude.ai, claude.com: the Claude apps and website), else "other" (e.g.
// Claude Code or Codex, which use a localhost address). AI_SQL does the same in SQL for a joined oauth_clients "c".
export const AIS = ["chatgpt", "claude", "other"];
export function aiOf(client) {
  const s = `${(client && client.name) || ""} ${(client && client.redirect_uris) || ""}`;
  if (/chatgpt|openai/i.test(s)) return "chatgpt";
  if (/claude|anthropic/i.test(s)) return "claude";
  return "other";
}
export const AI_SQL = `CASE WHEN c.name LIKE '%chatgpt%' OR c.name LIKE '%openai%' OR c.redirect_uris LIKE '%chatgpt%' OR c.redirect_uris LIKE '%openai%' THEN 'chatgpt'
  WHEN c.name LIKE '%claude%' OR c.name LIKE '%anthropic%' OR c.redirect_uris LIKE '%claude%' OR c.redirect_uris LIKE '%anthropic%' THEN 'claude' ELSE 'other' END`;

// Where a new account found Citrello, as the page says it (site/public/from.js); "connect_..." = signed up while
// connecting their AI. Any other word is "unknown", so nothing else can be stored.
export const SIGNUP_SOURCES = ["direct", "google", "other_search", "linkedin", "tiktok", "instagram", "facebook", "youtube", "reddit", "x",
  "whatsapp", "github", "producthunt", "email", "claude", "chatgpt", "other_ai", "connect_claude", "connect_chatgpt", "extension", "word",
  "other_link", "other_site"];
export const signupSource = (s) => SIGNUP_SOURCES.includes(s) ? s : "unknown";

export async function noteToolCall(env, tool, outcome, ai) {
  const name = String(tool || "?").slice(0, 40);
  try {
    await env.DB.prepare(`INSERT INTO tool_calls (day, tool, outcome, n) VALUES (?, ?, ?, 1)
        ON CONFLICT (day, tool, outcome) DO UPDATE SET n = n + 1`).bind(today(), name, outcome).run();
    if (AIS.includes(ai)) {
      await env.DB.prepare(`INSERT INTO tool_calls_ai (day, ai, tool, outcome, n) VALUES (?, ?, ?, ?, 1)
          ON CONFLICT (day, ai, tool, outcome) DO UPDATE SET n = n + 1`).bind(today(), ai, name, outcome).run();
    }
  } catch (e) { console.error("tool_calls", e && e.message); }
}

// A failed request's reason, from a fixed list. Only the reason is kept, never the message (it can hold file names
// or reference titles). The rules follow the messages in mcp_server.py, library.py and webapp.py.
const ERROR_KINDS = [
  ["needs_citrello_open", /needs Citrello open|while Citrello is closed|while Citrello isn't open/i],
  ["web_connector_file", /From a web connector/i],
  ["needs_desktop", /needs Citrello for desktop/i],
  ["needs_the_app", /Ask the user to (use|import)/i],
  ["file_not_found", /File not found|^Error: Not found:|No such file|cannot find the (file|path)/i],
  ["file_unreadable", /Unrecognised file|couldn't be read|could not be read|not a valid|Package not found|BadZipFile/i],
  ["not_in_library", /No reference|Unknown keys|no project called/i],
  ["library_busy", /library is busy/i],
  ["online_lookup_failed", /online|website refused|open the link|Couldn't reach|internet|Zotero|timed out|HTTP \d{3}/i],
  ["bad_input", /Give keys|needs at least a title|Format must be|Type a project name|required|missing|invalid/i],
];
export function errorKind(text) {
  const t = String(text || "");
  for (const [kind, re] of ERROR_KINDS) if (re.test(t)) return kind;
  return "other";
}
// the text of a failed tools/call reply (a JSON-RPC error, or a result marked isError)
export function errorText(reply) {
  if (!reply) return "";
  if (reply.error) return "protocol " + (reply.error.message || "");
  const r = reply.result || reply;
  return ((r.content || []).find((c) => c && c.type === "text") || {}).text || "";
}

export async function noteToolError(env, tool, text) {
  const kind = /^protocol /.test(text) ? "protocol" : errorKind(text);
  try {
    await env.DB.prepare(`INSERT INTO tool_errors (day, tool, kind, n) VALUES (?, ?, ?, 1)
        ON CONFLICT (day, tool, kind) DO UPDATE SET n = n + 1`).bind(today(), String(tool || "?").slice(0, 40), kind).run();
  } catch (e) { console.error("tool_errors", e && e.message); }
}

export async function noteOnline(env, deviceId, on) {
  if (!deviceId) return;
  try {
    await env.DB.prepare("UPDATE devices SET online_since = ? WHERE id = ?").bind(on ? Math.floor(Date.now() / 1000) : null, deviceId).run();
  } catch (e) { console.error("online", e && e.message); }
}

// how much of an outside service was used today (migrations/0007_usage.sql)
export async function countUsage(env, what, n = 1) {
  if (!n || !env.DB) return;
  try {
    await env.DB.prepare(`INSERT INTO usage_counts (day, what, n) VALUES (?, ?, ?)
        ON CONFLICT (day, what) DO UPDATE SET n = n + excluded.n`).bind(today(), what, Math.round(n)).run();
  } catch (e) { console.error("usage", e && e.message); }
}
