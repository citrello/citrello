// The features the app counts (usage.py FEATURES: keep the same names), in plain words for the dashboard, grouped.
export const FEATURE_GROUPS = [
  ["Getting started", {
    app_open: "Opened Citrello", from_ai_import: "Came from ChatGPT/Claude to import", from_ai_paper: "Came from ChatGPT/Claude to check a paper", welcome_finish: "Finished the welcome steps", sign_in: "Signed in",
    signup_shown: "Saw the sign-up screen", signup_done: "Made an account or signed in on the sign-up screen",
    connect_app: "Opened the app while connecting ChatGPT/Claude",
    signin_google: "Signed in with Google", signup_extension: "Clicked “Add the extension” after signing up",
    sample_library: "Tried the six sample papers", tour_start: "Started a guided tour", tour_finish: "Finished a guided tour",
  }],
  ["Library", {
    add_reference: "Added a reference (search box)", browser_button_add: "Added with the browser button",
    import_file: "Imported a file (RIS, BibTeX...)", import_zotero: "Imported from Zotero", import_mendeley: "Imported from Mendeley",
    verify_online: "Checked references online", export: "Exported references", web_backup: "Saved a backup (web)",
  }],
  ["Full texts", {
    free_fulltexts: "Looked for free full texts", extension_fetch: "Fetched texts with the extension",
    browser_button_fulltext: "Saved a text with the browser button", pdf_attach: "Added a PDF",
  }],
  ["Documents", {
    doc_check: "Checked a document", checker_results_reused: "Opened the website checker's results in the app (no second check)", sample_paper: "Tried the sample paper", doc_fix: "Made a fixed copy",
    doc_fixed_download: "Downloaded the fixed copy", sources_view: "Opened “What your sources say”",
    claim_check: "Checked a claim with Claude (app)", paper_card: "Made a paper card",
    research_map: "Made their research map",
  }],
  ["LaTeX and styles", {
    latex_check: "Checked a LaTeX project", arxiv_zip: "Made an arXiv .zip", bib_autoexport: "Set up an automatic .bib",
    style_install: "Added a citation style",
  }],
  ["Connections (desktop)", {
    connect_claude_desktop: "Connected Claude Desktop", connect_codex: "Connected Codex",
    word_tab_install: "Installed the Word tab (Windows)", word_tab_cite: "Cited with the Word tab (Windows)",
    word_doc_update: "Updated a Word document's citations",
  }],
  ["Word add-in", {
    word_open: "Opened the Word panel", word_cite: "Cited in Word", word_bibliography: "Added a reference list in Word",
    word_convert: "Converted citations in Word", word_suggest: "Used “Wang et al.” suggestions",
    word_claim_check: "Checked a claim with Claude (Word)",
  }],
  ["Overleaf (browser extension)", {
    overleaf_cite: "Cited in Overleaf", overleaf_add: "Added a reference from Overleaf",
  }],
];
export const FEATURES = new Set(FEATURE_GROUPS.flatMap(([, f]) => Object.keys(f)));
export const PLACES = ["desktop", "web", "word"];

// One request from an app: {where, version, features: {name: times}}. No install ID: these only add to the day's
// totals. Unknown names are ignored and each count is capped, so a bad request can't distort much.
export async function noteFeatures(env, body) {
  const place = PLACES.includes(body && body.where) ? body.where : "desktop";
  const f = body && body.features && typeof body.features === "object" ? body.features : {};
  const day = new Date().toISOString().slice(0, 10);
  const stmts = [];
  for (const [k, v] of Object.entries(f).slice(0, 100)) {
    if (!FEATURES.has(k)) continue;
    const n = Math.min(1000, Math.floor(Number(v)));
    if (!(n >= 1)) continue;
    stmts.push(env.DB.prepare(`INSERT INTO feature_counts (day, feature, place, n, people) VALUES (?1, ?2, ?3, ?4, 1)
        ON CONFLICT(day, feature, place) DO UPDATE SET n = n + ?4, people = people + 1`).bind(day, k, place, n));
  }
  if (stmts.length) await env.DB.batch(stmts);
  return stmts.length;
}
