// Answering Claude and ChatGPT when Citrello isn't open anywhere: from the account's cloud copy (src/cloud.js, saved
// by citrello.app/app when signed in). Reading works fully (search, details, projects, the papers' text); adding works
// by DOI, and so do correcting and deleting references; changes are saved into the cloud copy, which the web app
// brings back the next time it opens (webapp.cloud_merge). Citation styles: src/citestyle.js. Everything that
// needs Citrello's Python (Word, LaTeX, imports, online checks) still asks for Citrello to be opened.
//
// Ports of the Python with the same results: library.search / short_ref / make_key, fulltext.passages, the tools'
// summaries (mcp_server._summary). Keep them in step (tests/test_bridge_offline_e2e.py checks a few against Python).

import { countUsage } from "./activity.js";
import { readBig } from "./bigcopy.js";
import { DEFAULT_STYLE, findStyles, formatItems } from "./citestyle.js";

const keyOf = (userId) => `library/${userId}.json.gz`;
const MAX_BYTES = 25 * 1024 * 1024;  // compressed; bigger ones are read as they stream (bigcopy.js) and only changed by an open Citrello
const WEB_APP = "citrello.app/app";

// ---------- the text helpers (citrello_core.norm, fulltext._words, ...) ----------
export function norm(s) {
  return String(s || "").normalize("NFKD").replace(/[^\x00-\x7f]/g, "").toLowerCase().replace(/[^a-z0-9]+/g, " ").trim();
}
const words = (s) => norm(s).split(" ").filter((w) => w.length > 2);
const yearOf = (c) => { try { return String(c.issued["date-parts"][0][0] || ""); } catch { return ""; } };

export function shortRef(it) {
  const c = it.csl || {};
  const names = (c.author || []).map((a) => a.family || a.literal || "");
  const au = names.length ? names[0] + (names.length > 2 ? " et al." : names.length === 2 ? ` & ${names[1]}` : "") : "";
  return `${au} (${yearOf(c) || "n.d."}) ${c.title || ""}`.trim();
}

function summary(it) {
  const c = it.csl || {};
  const out = { key: it.key, citation_marker: `[@${it.key}]`, reference: shortRef(it), type: c.type || null,
                container: c["container-title"] || c.publisher || null, doi: c.DOI || null, projects: it.projects || [] };
  if (it.reliability) out.reliability = it.reliability;
  if (it.checks && it.checks.length) out.issues = it.checks.map((ch) => ch.text);
  out.full_text = !!it.fulltext;
  return out;
}

function search(data, query, project) {
  const q = norm(query).split(" ").filter(Boolean);
  const out = data.items.filter((it) => {
    if (project && !(it.projects || []).includes(project)) return false;
    const c = it.csl || {};
    const hay = norm([it.key, c.title || "", c["container-title"] || "", yearOf(c), c.DOI || "", (it.tags || []).join(" "),
                      (c.author || []).map((a) => a.family || a.literal || "").join(" ")].join(" "));
    return q.every((w) => hay.includes(w));
  });
  return out.sort((a, b) => String(b.added || "").localeCompare(String(a.added || "")));
}

const getItem = (data, k) => { k = String(k || "").replace(/^@/, ""); return data.items.find((it) => it.key === k || it.id === k); };

// fulltext.chunks / passages (BM25 over paragraph-sized pieces)
function chunks(text, size = 900) {
  const out = []; let cur = [], start = 0, pos = 0, len = 0;
  for (const para of text.split("\n\n")) {
    if (cur.length && len + para.length > size) { out.push([start, cur.join("\n\n")]); cur = []; len = 0; start = pos; }
    cur.push(para); len += para.length; pos += para.length + 2;
  }
  if (cur.length) out.push([start, cur.join("\n\n")]);
  return out;
}
const STOP = new Set(("the and for with that this from are was were has have had been their which into than also these those " +
  "such can may our its not but all any more most other some per via using used use based between").split(" "));

export function passages(text, query, n = 4) {
  const pieces = chunks(text);
  const q = words(query).filter((w) => !STOP.has(w));
  if (!q.length || !pieces.length) return [];
  const docs = pieces.map(([, p]) => { const m = new Map(); for (const w of words(p)) m.set(w, (m.get(w) || 0) + 1); return m; });
  const total = (d) => { let s = 0; for (const v of d.values()) s += v; return s; };
  const avg = docs.reduce((s, d) => s + total(d), 0) / docs.length;
  const qs = [...new Set(q)];
  const df = new Map(qs.map((w) => [w, docs.filter((d) => d.has(w)).length]));
  const scored = [];
  docs.forEach((d, i) => {
    const length = total(d) || 1;
    let s = 0;
    for (const w of qs) {
      const f = d.get(w) || 0;
      if (f) s += Math.log(1 + (docs.length - df.get(w) + 0.5) / (df.get(w) + 0.5)) * f * 2.2 / (f + 1.2 * (0.25 + 0.75 * length / avg));
    }
    if (s > 0) scored.push([s, i]);
  });
  scored.sort((a, b) => b[0] - a[0] || b[1] - a[1]);
  const best = scored.slice(0, n).map(([, i]) => i).sort((a, b) => a - b);
  return best.map((i) => ({ at: Math.round(100 * pieces[i][0] / Math.max(text.length, 1)), text: pieces[i][1] }));
}

// library.make_key: Topham2017, Topham2017b...
const LATIN = { "ß": "ss", "æ": "ae", "Æ": "AE", "ø": "o", "Ø": "O", "ł": "l", "Ł": "L", "đ": "d", "Đ": "D", "þ": "th", "œ": "oe", "Œ": "OE" };
const ascii = (s) => String(s || "").replace(/[ßæÆøØłŁđĐþœŒ]/g, (ch) => LATIN[ch]).normalize("NFKD").replace(/[^\x00-\x7f]/g, "");
export function makeKey(csl, taken) {
  const a = (csl.author && csl.author[0]) || (csl.editor && csl.editor[0]) || {};
  let name = a.family || a.literal || "";
  name = ascii(name.includes(" ") && a.family ? name.split(/\s+/).pop() : (name ? name.split(/\s+/)[0] : "")).replace(/[^A-Za-z]/g, "");
  if (!name) {
    const ws = (ascii(csl.title || "").match(/[A-Za-z]+/g) || []).filter((w) => !["the", "a", "an", "on", "of"].includes(w.toLowerCase()));
    name = ws[0] || "Ref";
  }
  const base = name[0].toUpperCase() + name.slice(1) + (yearOf(csl) || "nd");
  let key = base, n = 0;
  while (taken.has(key)) { n += 1; key = base + "abcdefghijklmnopqrstuvwxyz"[(n - 1) % 26].repeat(1 + Math.floor((n - 1) / 26)); }
  return key;
}

// citrello_core.whole_names: "van der" + "Berg" in one piece
function wholeName(a) {
  const before = ["dropping-particle", "non-dropping-particle"].map((k) => String(a[k] || "").trim()).filter(Boolean).join(" ");
  const fam = String(a.family || "");
  if (!before || !fam || fam.toLowerCase().startsWith(before.toLowerCase() + " ")) return a;
  return { ...a, family: before + (/['\u2019-]$/.test(before) ? "" : " ") + fam };
}

// citrello_core.trim_csl
const CSL_KEEP = new Set(["type", "title", "author", "editor", "container-title", "issued", "volume", "issue", "page", "DOI", "URL",
  "publisher", "publisher-place", "ISSN", "ISBN", "edition", "collection-title", "number", "genre", "container-title-short", "accessed"]);
function trimCsl(csl) {
  const out = {};
  for (const [k, v] of Object.entries(csl || {})) {
    if (!CSL_KEEP.has(k) || !v || (Array.isArray(v) && !v.length)) continue;
    out[k] = typeof v === "number" ? String(v) : v;
  }
  for (const k of ["container-title", "title", "ISSN", "ISBN"]) if (Array.isArray(out[k])) out[k] = out[k][0] || "";
  for (const k of ["author", "editor"]) {
    if (out[k]) out[k] = out[k].filter((a) => a && typeof a === "object").map(wholeName)
      .map((a) => Object.fromEntries(["family", "given", "literal"].filter((x) => a[x]).map((x) => [x, String(a[x])])));
  }
  for (const k of ["issued", "accessed"]) {
    if (!out[k]) continue;
    const parts = (out[k]["date-parts"] || [[null]])[0] || [null];
    out[k] = { "date-parts": [parts.slice(0, 3).map((p) => /^\d+$/.test(String(p)) ? Number(p) : p)] };
    if (out[k]["date-parts"][0][0] == null) delete out[k];
  }
  return Object.fromEntries(Object.entries(out).filter(([, v]) => v && !(Array.isArray(v) && !v.length)));
}

const normDoi = (d) => String(d || "").trim().toLowerCase().replace(/^(https?:\/\/(dx\.)?doi\.org\/|doi:\s*)/, "").replace(/[.,; ]+$/, "");
function doiIn(text) {
  const t = decodeURIComponent(String(text || "").replace(/%(?![0-9a-f]{2})/gi, "%25"));
  const m = t.match(/\b(10\.\d{4,9}\/[^\s"<>]+)/i);
  if (m) return normDoi(m[1].replace(/[)\]]+$/, ""));
  const ax = t.match(/arxiv\.org\/(?:abs|pdf)\/(\d{4}\.\d{4,5})/i) || t.match(/^\s*arxiv:\s*(\d{4}\.\d{4,5})/i);
  return ax ? "10.48550/arxiv." + ax[1] : null;
}

// ---------- the cloud copy ----------
async function loadBundle(env, userId) {
  if (!env.CLOUD) return { state: "none" };
  const obj = await env.CLOUD.get(keyOf(userId));
  if (!obj) return { state: "none" };
  if (obj.size > Number(env.CLOUD_MAX_READ || MAX_BYTES)) {
    try {
      const { library, texts, close } = await readBig(obj.body);
      return { state: "ok", big: true, bundle: { library: { ...library, items: library.items || [], projects: library.projects || [] }, fulltext: {}, texts, close } };
    } catch (e) { console.error("big copy", e && e.message); return { state: "too_big" }; }
  }
  const raw = await new Response(obj.body.pipeThrough(new DecompressionStream("gzip"))).text();
  const bundle = JSON.parse(raw);
  if (!bundle || bundle.citrello_cloud !== 1 || !bundle.library) return { state: "none" };
  bundle.library.items = bundle.library.items || [];
  bundle.library.projects = bundle.library.projects || [];
  bundle.fulltext = bundle.fulltext || {};
  return { state: "ok", bundle, meta: obj.customMetadata || {} };
}

async function saveBundle(env, userId, bundle) {
  const raw = new TextEncoder().encode(JSON.stringify(bundle));
  const gz = await new Response(new Blob([raw]).stream().pipeThrough(new CompressionStream("gzip"))).arrayBuffer();
  const meta = { saved_at: String(Math.floor(Date.now() / 1000)), items: String(bundle.library.items.length),
                 texts: String(Object.keys(bundle.fulltext).length), device: "connector" };
  await countUsage(env, "cloud_save");
  await env.CLOUD.put(keyOf(userId), gz, { httpMetadata: { contentType: "application/gzip" }, customMetadata: meta });
}

const emptyBundle = () => ({ citrello_cloud: 1, library: { items: [], projects: [] }, fulltext: {} });

// ---------- the tools ----------
// fn(item, text) for each of the items that has its text
async function eachText(bundle, items, fn) {
  const byName = new Map(items.filter((it) => it.fulltext).map((it) => [`${it.id}.txt`, it]));
  if (bundle.texts) return bundle.texts(new Set(byName.keys()), (name, text) => text && fn(byName.get(name), text));
  for (const [name, it] of byName) if (bundle.fulltext[name]) fn(it, bundle.fulltext[name]);
}
// the same words as mcp_server.py (EMPTY_TIP, FIRST_ADDED_TIP, NO_TEXT), for when Citrello is closed
const EMPTY_TIP = "The user's Citrello library is empty, so there is nothing to cite yet. Tell the user, in these words or " +
  "close to them: \"Your Citrello library is empty. Bring your references in, it takes about a minute: open " +
  `https://${WEB_APP}/?import to import from Zotero, Mendeley, EndNote, or a .bib or .ris file. Or send ` +
  "me DOIs or links here and I'll add the papers for you.\"";
const FIRST_ADDED_TIP = "These are the first papers in the user's library. Tell the user once, in one short sentence close to: " +
  `\"They're in your Citrello library: see and organise them at https://${WEB_APP}, and import the ` +
  `rest from Zotero, Mendeley or EndNote (https://${WEB_APP}/?import) so I can cite all your papers.\"`;
const NO_TEXT = (ref) => `Citrello doesn't have the full text of ${ref} yet, so this claim can't be checked against the paper. Tell the ` +
  "user, close to: \"I can't check this yet: Citrello doesn't have the paper's text. Add the free Citrello browser " +
  "extension (https://citrello.app/extension): it saves the text of the papers you open, with your university " +
  `access. Or drop the PDF on the reference in https://${WEB_APP} (only the text is kept).\"`;

const READ_TOOLS = new Set(["search_references", "get_reference", "list_projects", "read_paper", "find_in_papers", "research_map",
  "format_references", "list_styles"]);
const WRITE_TOOLS = new Set(["add_reference", "add_references", "add_to_project", "update_reference", "delete_references"]);

// library.edit_item (fixing a reference by hand): same fields and rules
const EDIT_FIELDS = { title: "title", journal: "container-title", journal_short: "container-title-short",
  book_title: "container-title", volume: "volume", issue: "issue", pages: "page", doi: "DOI", url: "URL",
  publisher: "publisher", place: "publisher-place", type: "type", genre: "genre", edition: "edition", number: "number",
  series: "collection-title", isbn: "ISBN", issn: "ISSN", year: "issued", date: "issued", accessed: "accessed",
  authors: "author", editors: "editor" };
function editDate(v, field) {
  if (v && typeof v === "object") return v;
  const m = String(v).trim().match(/^(\d{4})(?:-(\d{1,2}))?(?:-(\d{1,2}))?$/);
  if (!m) throw new Error(`${field}: write the date as YYYY, YYYY-MM or YYYY-MM-DD (got ${JSON.stringify(v)}).`);
  return { "date-parts": [m.slice(1).filter(Boolean).map(Number)] };
}
function editPeople(v, field) {
  if (!Array.isArray(v)) throw new Error(`${field}: give a list of names, e.g. ["Hsu, Liyi", "Dupré, Matthieu"].`);
  return v.map((p) => {
    if (p && typeof p === "object") return Object.fromEntries(["family", "given", "literal"].filter((k) => p[k]).map((k) => [k, String(p[k]).trim()]));
    p = String(p || "").trim();
    if (!p) return null;
    if (p.startsWith("{") && p.endsWith("}")) return { literal: p.slice(1, -1).trim() };
    if (p.includes(",")) { const i = p.indexOf(","), fam = p.slice(0, i).trim(), giv = p.slice(i + 1).trim(); return giv ? { family: fam, given: giv } : { family: fam }; }
    const i = p.lastIndexOf(" ");
    return i > 0 ? { family: p.slice(i + 1), given: p.slice(0, i) } : { literal: p };
  }).filter((p) => p && Object.keys(p).length);
}
const nameOf = (p) => p.literal || [p.family, p.given].filter(Boolean).join(", ");
const showField = (f, v) => (f === "author" || f === "editor") ? ((v || []).map(nameOf).join("; ") || "none")
  : f === "issued" || f === "accessed" ? ((v && v["date-parts"] && v["date-parts"][0].join("-")) || "none") : (v ? String(v) : "none");

function editItem(data, key, changes) {
  if (!changes || typeof changes !== "object" || !Object.keys(changes).length)
    throw new Error('Give the fields to change, e.g. {"authors": ["Hsu, Liyi"], "year": 2017}.');
  const it = getItem(data, key);
  if (!it) throw new Error(`No reference with key '${key}'. Use search_references.`);
  const old = { ...(it.csl || {}) }, csl = { ...old }, done = [];
  for (const [name, v] of Object.entries(changes)) {
    const field = EDIT_FIELDS[String(name).toLowerCase()] || (CSL_KEEP.has(name) ? name : null);
    if (!field) throw new Error(`Unknown field '${name}'. Fields: ${Object.keys(EDIT_FIELDS).sort().join(", ")}.`);
    if (v == null || v === "" || (Array.isArray(v) && !v.length)) delete csl[field];
    else if (field === "author" || field === "editor") csl[field] = editPeople(v, name);
    else if (field === "issued" || field === "accessed") csl[field] = editDate(v, name);
    else if (field === "DOI") csl[field] = normDoi(v);
    else csl[field] = String(v).trim();
    done.push(field);
  }
  const fresh = trimCsl(csl);
  if (!fresh.title) throw new Error("A reference needs a title.");
  if (fresh["container-title"] !== old["container-title"] && !done.includes("container-title-short")) delete fresh["container-title-short"];
  if ((normDoi(old.DOI) !== normDoi(fresh.DOI) || norm(old.title) !== norm(fresh.title)) && (old.title || old.DOI)) {
    const was = Object.fromEntries(["title", "DOI"].filter((k) => old[k]).map((k) => [k, old[k]]));
    it.was = it.was || [];
    if (!it.was.some((w) => w.title === was.title && w.DOI === was.DOI)) it.was.push(was);
  }
  if (!it.before_edit) it.before_edit = old;
  it.csl = fresh;
  it.hand_fields = [...new Set([...(it.hand_fields || []), ...done])].sort();
  it.edited = new Date().toISOString().replace(/\.\d+Z$/, "+00:00");
  it.checks = (it.checks || []).filter((c) => String(c.text || "").startsWith("Preprint"));
  it.reliability = it.checks.length ? "check" : "complete";
  return { ...summary(it), changed: [...new Set(done)].map((f) => `${f}: ${showField(f, old[f])} → ${showField(f, fresh[f])}`), details: fresh };
}

function deleteItems(bundle, keys) {
  const data = bundle.library;
  if (!keys || !keys.length) throw new Error("Give the keys of the references to delete.");
  const found = keys.map((k) => getItem(data, k));
  const missing = keys.filter((k, i) => !found[i]);
  if (missing.length) throw new Error(`No reference with key(s) ${missing.join(", ")}; nothing was deleted.`);
  const ids = new Set(found.map((it) => it.id));
  data.items = data.items.filter((it) => !ids.has(it.id));
  for (const id of ids) delete bundle.fulltext[`${id}.txt`];
  // the web app removes these from its own library when it next opens (webapp.cloud_merge)
  data.connector_deleted = [...(data.connector_deleted || []), ...ids].slice(-1000);
  return { deleted: found.map((it) => ({ key: it.key, reference: shortRef(it) })) };
}
export const OFFLINE_TOOLS = new Set([...READ_TOOLS, ...WRITE_TOOLS]);

function tSearch(bundle, a) {
  const data = bundle.library, hits = search(data, a.query, a.project);
  const lim = Math.max(1, Math.min(parseInt(a.limit, 10) || 25, 200));
  const out = { total_in_library: data.items.length, matches: hits.length, references: hits.slice(0, lim).map(summary) };
  if (!data.items.length) out.next_step = EMPTY_TIP;
  return out;
}

async function tGet(bundle, a) {
  const it = getItem(bundle.library, a.key);
  if (!it) throw new Error(`No reference with key '${a.key}'. Use search_references.`);
  const out = { ...summary(it), details: it.csl };
  if (it.card) out.paper_card = it.card;  // its question, method and findings with exact quotes (supervisor.py)
  if (a.style) {
    const f = await formatItems([it], a.style);
    out.formatted_citation = f.in_text[it.key];
    out.formatted_reference = f.bibliography[0];
  }
  return out;
}

function tFormat(bundle, a) {  // mcp_server.t_format
  let items;
  if (a.keys && a.keys.length) {
    items = a.keys.map((k) => getItem(bundle.library, k));
    const missing = a.keys.filter((k, i) => !items[i]);
    if (missing.length) throw new Error(`Unknown keys: ${missing.join(", ")}. Use search_references.`);
  } else if (a.project) items = search(bundle.library, "", a.project);
  else throw new Error("Give keys or a project.");
  return formatItems(items, a.style || DEFAULT_STYLE);
}

function tMap(bundle) {  // the research map made in Citrello (research_map.py), kept in the library
  let m = bundle.library.research_map;
  if (m) {  // the co-author lines and coordinates are for the drawing
    const { edges, ...rest } = m;
    m = { ...rest, people: (m.people || []).map(({ titles, inst_id, lat, lon, ...p }) => p) };
  }
  if (!m) return { map: null, message: `The user hasn't made their research map yet. Ask them to open Citrello (${WEB_APP}) → Research map → Make my map (free).` };
  return { map: m, note: `From the DOIs in the user's library and OpenAlex (public data), made ${String(m.made || "").slice(0, 10)}. People and papers come with the reason they're suggested; check before acting on them.` };
}

function tProjects(bundle) {
  const data = bundle.library, counts = {};
  for (const it of data.items) for (const p of it.projects || []) counts[p] = (counts[p] || 0) + 1;
  const out = { projects: data.projects.map((p) => ({ name: p, references: counts[p] || 0 })),
                references_without_project: data.items.filter((it) => !(it.projects || []).length).length };
  if (!data.items.length) out.next_step = EMPTY_TIP;
  return out;
}

async function tRead(bundle, a) {
  const it = getItem(bundle.library, a.key);
  if (!it) throw new Error(`No reference ${a.key} in the library.`);
  let text = null;
  await eachText(bundle, [it], (_, t) => { text = t; });
  if (!text) return { key: it.key, reference: shortRef(it), full_text: false, message: NO_TEXT(shortRef(it)) };
  const out = { key: it.key, reference: shortRef(it), full_text: true, words: text.split(/\s+/).filter(Boolean).length,
                source: (it.fulltext || {}).source || null };
  if (it.card) out.paper_card = it.card;
  if (a.query) {
    out.passages = passages(text, a.query, 5);
    out.note = "The passages of the paper that best match the query. Ask again with other words, or without a query to read from the start.";
  } else {
    const limit = Math.max(2000, Math.min(parseInt(a.max_chars, 10) || 12000, 60000));
    out.text = text.slice(0, limit);
    out.truncated = text.length > limit;
  }
  return out;
}

async function tFind(bundle, a) {
  const data = bundle.library;
  let items = data.items.filter((it) => it.fulltext);
  if (a.keys && a.keys.length) { const want = new Set(a.keys.map((k) => String(k).replace(/^@/, ""))); items = items.filter((it) => want.has(it.key)); }
  if (a.project) items = items.filter((it) => (it.projects || []).includes(a.project));
  const qw = new Set(words(a.query)), hits = [];
  await eachText(bundle, items, (it, text) => {
    const best = passages(text, a.query, 1);
    if (best.length) {
      const score = new Set(words(best[0].text).filter((w) => qw.has(w))).size;
      hits.push([score, { key: it.key, citation_marker: `[@${it.key}]`, reference: shortRef(it), passage: best[0].text, at: best[0].at }]);
    }
  });
  hits.sort((x, y) => y[0] - x[0]);
  return { searched: items.length, without_full_text: data.items.filter((it) => !it.fulltext).length,
           results: hits.slice(0, Math.max(1, Math.min(parseInt(a.limit, 10) || 8, 25))).map(([, h]) => h) };
}

async function lookupDoi(env, doi) {
  const base = env.DOI_ORG_BASE || "https://doi.org";
  const r = await fetch(`${base}/${encodeURI(doi)}`, { headers: { Accept: "application/vnd.citationstyles.csl+json",
    "User-Agent": "Citrello/1 (https://citrello.app)" }, redirect: "follow" });
  await countUsage(env, "doi_org");
  if (r.status === 404) throw new Error(`The DOI ${doi} doesn't exist (doi.org doesn't know it). Check it for typos.`);
  if (!r.ok) throw new Error(`doi.org didn't answer for ${doi} (${r.status}). Try again in a moment.`);
  const csl = trimCsl(await r.json());
  if (!csl.title) throw new Error(`doi.org has no details for ${doi}.`);
  csl.DOI = csl.DOI || doi;
  return csl;
}

function addProject(data, it, project) {
  if (!project) return;
  it.projects = it.projects || [];
  if (!it.projects.includes(project)) it.projects.push(project);
  if (!data.projects.includes(project)) data.projects.push(project);
}

async function addOne(env, bundle, reference, project) {
  const data = bundle.library;
  const doi = doiIn(reference);
  if (!doi) {
    throw new Error("While Citrello isn't open, references can only be added by DOI or a doi.org/publisher link with the DOI in it. " +
      `Find the paper's DOI and add it with that, or ask the user to open ${WEB_APP} (then any reference text works).`);
  }
  const have = data.items.find((it) => normDoi(it.csl && it.csl.DOI) === doi);
  if (have) { addProject(data, have, project); return { ...summary(have), status: "already in the library (same DOI)" }; }
  const csl = await lookupDoi(env, doi);
  const it = { id: crypto.randomUUID(), key: makeKey(csl, new Set(data.items.map((i) => i.key))), csl, projects: [], tags: [],
               added: new Date().toISOString().replace(/\.\d+Z$/, "+00:00"), source: "connector" };
  data.items.push(it);
  addProject(data, it, project);
  return { ...summary(it), status: "added" };
}

// The account's situation, for the answer when a tool can't be used without Citrello open.
// It goes to the AI, which passes it on: so it says what to tell the user, in a sentence they can act on at once.
function openText(email, why) {
  return `${why} Tell the user, in these words or close to them: "Open https://${WEB_APP} in a new browser tab ` +
    `(signed in as ${email || "the same email"}) and keep that tab open, then ask me again. It takes about 10 seconds ` +
    `and nothing needs installing. The Citrello desktop app works too." When they say it's open, try again.`;
}

// -> MCP tools/call result, or null when the cloud copy can't answer (the caller then says Citrello isn't open)
export async function offlineCall(env, userId, email, params, { lock, hasDesktop }) {
  const name = params && params.name, a = (params && params.arguments) || {};
  const ok = (obj) => ({ content: [{ type: "text", text: JSON.stringify(obj, null, 1) }], isError: false });
  const err = (text) => ({ content: [{ type: "text", text }], isError: true });
  let loaded;
  try { loaded = await loadBundle(env, userId); } catch (e) { console.error(e && e.stack || e); return null; }
  if (loaded.state === "too_big") return err(openText(email, "This library is too big to be read while Citrello is closed."));
  // without a cloud copy: an account that uses the desktop app keeps its library on that computer only
  if (loaded.state === "none" && hasDesktop) return null;
  if (loaded.big && !READ_TOOLS.has(name)) {
    await loaded.bundle.close();
    if (WRITE_TOOLS.has(name)) return err(openText(email, "This library is too big to be changed while Citrello is closed (searching and reading it work)."));
  }
  if (!OFFLINE_TOOLS.has(name)) {
    const why = (name === "create_word_document" || name === "update_word_document") && loaded.state !== "none"
      ? "Making or updating a Word document needs Citrello open: Citrello itself writes the .docx with live citations."
      : loaded.state === "none"
      ? "This needs Citrello open, and the user hasn't opened Citrello yet (their library is empty)."
      : "This needs Citrello open (while Citrello is closed, it can only search, read, format references, add references by DOI, and correct or delete references).";
    return err(openText(email, why) + (loaded.state === "none" ? ` ${EMPTY_TIP}` : ""));
  }
  try {
    if (READ_TOOLS.has(name)) {
      const bundle = loaded.state === "ok" ? loaded.bundle : emptyBundle();
      const fn = { search_references: tSearch, get_reference: tGet, list_projects: tProjects, read_paper: tRead, find_in_papers: tFind,
                   research_map: tMap, format_references: tFormat, list_styles: (_, x) => findStyles(x.query) }[name];
      let out;
      try { out = await fn(bundle, a); } finally { if (bundle.close) await bundle.close(); }
      if (name === "search_references" || name === "list_projects") out.answered_from = "the cloud copy of the library (Citrello isn't open right now)";
      return ok(out);
    }
    // writes: one at a time per account (lock), on the latest copy
    return await lock(async () => {
      const again = await loadBundle(env, userId);
      if (again.big) await again.bundle.close();
      if (again.big || again.state === "too_big") return err(openText(email, "This library is too big to be changed while Citrello is closed."));
      const bundle = again.state === "ok" ? again.bundle : emptyBundle();
      const wasEmpty = !bundle.library.items.length;
      let out;
      if (name === "add_reference") out = await addOne(env, bundle, String(a.reference || ""), a.project);
      else if (name === "add_references") {
        const results = [];
        for (const ref of (a.references || []).slice(0, 100)) {
          try { results.push(await addOne(env, bundle, String(ref), a.project)); }
          catch (e) { results.push({ reference_text: String(ref).slice(0, 120), error: e.message }); }
        }
        out = { results };
      } else if (name === "update_reference") out = editItem(bundle.library, a.key, a.changes);
      else if (name === "delete_references") out = deleteItems(bundle, a.keys);
      else {  // add_to_project
        if (!a.project) throw new Error("Give a project name.");
        const done = [];
        for (const k of a.keys || []) {
          const it = getItem(bundle.library, k);
          if (!it) throw new Error(`No reference with key '${k}'`);
          addProject(bundle.library, it, String(a.project));
          done.push(it.key);
        }
        out = { project: a.project, added: done };
      }
      const added = (r) => r && r.status === "added";
      if (wasEmpty && (added(out) || (out.results || []).some(added))) out.tell_user = FIRST_ADDED_TIP;  // the first papers
      await saveBundle(env, userId, bundle);
      out.saved_to = `the user's Citrello cloud library (Citrello isn't open right now); it shows in ${WEB_APP} next time it opens`;
      return ok(out);
    });
  } catch (e) {
    return err(`Error: ${e.message}`);
  }
}
