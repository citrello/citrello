// Citation styles while Citrello is closed: the same styles as the app's citeformat.py, formatted with citeproc-js (the
// formatter Zotero uses; AGPL). The 11 styles that come with Citrello are built in; any other is fetched from the CSL
// repository, like the app does. Runs in the relay's Durable Object, which has the computing time for it.
// src/locales/: CSL locale files, CC BY-SA 3.0 (their authors are named in each file).
import CSL from "citeproc";
import acs from "../../styles/american-chemical-society.csl";
import apa from "../../styles/apa.csl";
import chicago from "../../styles/chicago-author-date.csl";
import elsevierHarvard from "../../styles/elsevier-harvard.csl";
import elsevierTitles from "../../styles/elsevier-with-titles.csl";
import harvard from "../../styles/harvard-cite-them-right.csl";
import ieee from "../../styles/ieee.csl";
import mla from "../../styles/modern-language-association.csl";
import nature from "../../styles/nature.csl";
import springer from "../../styles/springer-basic-author-date.csl";
import vancouver from "../../styles/vancouver.csl";
import catalogGz from "../../styles/catalog.json.gz";
import enUS from "./locales/en-US.xml";
import enGB from "./locales/en-GB.xml";

export const DEFAULT_STYLE = "apa";
const MAX_REFS = 200;  // at once: formatting is pure computing, and other people's requests wait meanwhile
const BUILT_IN = {
  "american-chemical-society": acs, apa, "chicago-author-date": chicago, "elsevier-harvard": elsevierHarvard,
  "elsevier-with-titles": elsevierTitles, "harvard-cite-them-right": harvard, ieee, "modern-language-association": mla,
  nature, "springer-basic-author-date": springer, vancouver,
};
const STYLES = "https://raw.githubusercontent.com/citation-style-language/styles/master/";
const LOCALES = "https://raw.githubusercontent.com/citation-style-language/locales/master/";

const unescape = (s) => s.replace(/&#(\d+);/g, (_, n) => String.fromCodePoint(+n)).replace(/&quot;/g, '"')
  .replace(/&apos;/g, "'").replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&amp;/g, "&");

function info(id, xml) {
  const head = xml.slice(0, 6000), t = head.match(/<title>([^<]+)<\/title>/), f = head.match(/citation-format="([^"]+)"/);
  return { id, title: t ? unescape(t[1]) : "", format: f ? f[1] : "author-date" };
}

// -> the file's text, or null when there is no such file
async function fetchText(url) {
  let r;
  try {
    r = await fetch(url, { headers: { "User-Agent": "citrello/1.0" }, signal: AbortSignal.timeout(10000), cf: { cacheTtl: 86400, cacheEverything: true } });
    if (r.status === 404) return null;
    if (r.ok) return await r.text();
  } catch { /* said below */ }
  throw new Error("The citation style couldn't be downloaded just now. Try again in a moment, or use one that is built in: " +
    Object.keys(BUILT_IN).join(", ") + ".");
}

// citeformat.style_path: the style's own rules, or its parent's when it is a journal that follows another style
async function loadStyle(styleId) {
  let id = String(styleId || DEFAULT_STYLE).toLowerCase().trim().replace(/[^a-z0-9-]/g, "") || DEFAULT_STYLE;
  for (let hop = 0; hop < 3; hop++) {
    const xml = Object.hasOwn(BUILT_IN, id) ? BUILT_IN[id]
      : (await fetchText(`${STYLES}${id}.csl`)) || (await fetchText(`${STYLES}dependent/${id}.csl`));
    if (!xml) throw new Error(`Unknown citation style '${id}'. Find its id with list_styles.`);
    const parent = (xml.slice(0, 6000).match(/<link[^>]*rel="independent-parent"[^>]*>/) || [""])[0].match(/zotero\.org\/styles\/([a-z0-9-]+)/);
    if (!parent) return { id, xml };
    id = parent[1];
  }
  throw new Error(`Citrello can't format with '${styleId}' yet. Pick a similar style.`);
}

async function loadLocale(xml) {
  const lang = (xml.slice(0, 6000).match(/default-locale="([A-Za-z-]+)"/) || [])[1] || "en-US";
  if (lang === "en-US") return { lang, text: enUS };
  if (lang === "en-GB") return { lang, text: enGB };
  const full = { de: "de-DE", fr: "fr-FR", es: "es-ES", pt: "pt-PT", it: "it-IT", nl: "nl-NL", en: "en-US" }[lang] || lang;
  return { lang, text: (await fetchText(`${LOCALES}locales-${full}.xml`)) || enUS };
}

// citeformat._csl_for_citeproc
function forCiteproc(csl, key, initials) {
  const c = structuredClone(csl || {});
  for (const k of Object.keys(c)) if (!c[k]) delete c[k];
  c.id = key;
  if (c.DOI && /doi\.org\//i.test(c.URL || "")) delete c.URL;  // the style prints the DOI
  c.type = c.type || "article";
  if (c.type === "article" && c["container-title"]) c.type = "article-journal";
  // "Kyung-il" shortens to "K.-I." only with a capital after the hyphen (citeformat._initial_after_hyphen)
  if (initials) for (const role of ["author", "editor"]) for (const p of c[role] || [])
    if (p.given) p.given = p.given.replace(/(?<=[\p{L}\p{N}_])-([\p{L}\p{N}_])/gu, (_, ch) => "-" + ch.toUpperCase());
  return c;
}

// The references in one style, as mcp_server.t_format gives them: plain text, in the order given
export async function formatItems(items, styleId) {
  if (items.length > MAX_REFS) {
    throw new Error(`While Citrello isn't open, up to ${MAX_REFS} references can be formatted at once (this is ${items.length}). ` +
      "Give fewer keys, or for the whole list ask the user to open citrello.app/app and try again.");
  }
  const { id, xml } = await loadStyle(styleId);
  const about = info(id, xml);
  if (about.format === "note") throw new Error("Footnote styles are not supported yet.");
  const locale = await loadLocale(xml);
  const byKey = new Map(items.map((it) => [it.key, forCiteproc(it.csl, it.key, xml.includes("initialize-with"))]));
  const keys = [...byKey.keys()];
  const inText = {}, bibliography = [];
  if (keys.length) {
    let engine;
    try {
      engine = new CSL.Engine({ retrieveLocale: (l) => (l === locale.lang ? locale.text : l === "en-GB" ? enGB : enUS),
                                retrieveItem: (k) => byKey.get(k) }, xml);
    } catch (e) {
      console.error(e && e.stack || e);
      throw new Error(`Citrello can't format with “${about.title}” yet. Pick a similar style, such as the publisher's general one.`);
    }
    engine.setOutputFormat("text");
    const breathe = () => new Promise((ok) => setTimeout(ok, 0));  // let waiting requests in between the steps
    await breathe();
    engine.updateItems(keys);
    await breathe();
    for (const k of keys) inText[k] = engine.makeCitationCluster([{ id: k }]).trim();
    await breathe();
    const made = engine.makeBibliography();
    for (const e of (made && made[1]) || []) {
      bibliography.push(e.trim().replace(/^(\[\d+\]|\(\d+\)|\d+\.)(?=\S)/, "$1 ")  // "[1]Title" -> "[1] Title"
        .replace(/(?<!\. )\. \. (?![.\s])/, ". "));  // no author: the title moved to the front leaves "2020. . IEA"
    }
  }
  return { style: about.title, in_text: inText, bibliography };
}

// ---------- finding a style (citeformat.list_styles / search_styles) ----------
const fold = (s) => String(s || "").normalize("NFKD").replace(/[^\x00-\x7f]/g, "").toLowerCase().replace(/&/g, " and ")
  .replace(/[^a-z0-9]+/g, " ").trim();

export async function findStyles(query) {
  const q = fold(query);
  if (!q) {
    const styles = Object.entries(BUILT_IN).map(([id, xml]) => info(id, xml))
      .sort((a, b) => (a.title.toLowerCase() < b.title.toLowerCase() ? -1 : 1));
    return { styles, note: "These are built in. Search by a journal or publisher name to find any of the 10,000+ others; pass its id as `style`." };
  }
  const raw = await new Response(new Blob([catalogGz]).stream().pipeThrough(new DecompressionStream("gzip"))).json();
  const at = Object.fromEntries(raw.columns.map((c, i) => [c, i])), ws = q.split(" "), hits = [];
  for (const row of raw.styles) {
    const s = { id: row[at.id], title: row[at.title], format: row[at.format], installed: Object.hasOwn(BUILT_IN, row[at.id]) };
    const t = fold(s.title), sh = fold(row[at.short]), i = s.id.replace(/-/g, " ");
    const hay = `${t} ${sh} ${i}`.split(" ");
    if (!ws.every((w) => hay.some((h) => h.startsWith(w)))) continue;
    hits.push([[s.installed ? 0 : 1, [t, sh, i].includes(q) ? 0 : t.startsWith(q) || sh.startsWith(q) ? 1 : ` ${t}`.includes(` ${q}`) ? 2 : 3,
                s.format === "note" ? 1 : 0, t.length], s]);
  }
  hits.sort(([a], [b]) => { for (let k = 0; k < a.length; k++) if (a[k] !== b[k]) return a[k] - b[k]; return 0; });
  return { styles: hits.slice(0, 25).map(([, s]) => s).filter((s) => s.format !== "note"),
           note: "Pass the id as `style`. Footnote styles are not supported yet." };
}
