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

export async function noteToolCall(env, tool, outcome) {
  try {
    await env.DB.prepare(`INSERT INTO tool_calls (day, tool, outcome, n) VALUES (?, ?, ?, 1)
        ON CONFLICT (day, tool, outcome) DO UPDATE SET n = n + 1`).bind(today(), String(tool || "?").slice(0, 40), outcome).run();
  } catch (e) { console.error("tool_calls", e && e.message); }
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
