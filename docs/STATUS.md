# Citrello status (updated 27 November 2026)

> **Decision, 20 December 2026: Citrello is a web app only.** The desktop app (Windows/Mac downloads, the VBA Word
> tab, the Claude Desktop .mcpb, Codex config, in-app updates) is no longer developed or offered. citrello.app/download
> now tells desktop users how to move their library (web app → Settings → Backup file → Restore… with their
> `library.json`); no page links to it. Supersedes "keep the desktop app" below. `app.py` stays: it is also the web
> app's request handler (through `webapp.py`).


## Released
- **Citrello 1.0.1** is the latest GitHub release (Windows `Citrello-windows.zip`, Mac beta `Citrello-mac.zip`,
  Apple silicon). Downloads: citrello.app/download. In-app updates work from 1.0.1 on; 1.0.0 users must download once.
- After 1.0.1, `main` also has: Citrello™ in the app sidebar, TRADEMARKS.md; **style search** (all ~10,150 usable CSL
  styles searchable by journal name in Settings and in "Check and fix"; unusable ones refused with a clear message);
  **"Make an arXiv-ready .zip"** for LaTeX projects (makes the .bbl arXiv needs, strips comments, checks for arXiv
  failures; also the connector tool `prepare_arxiv`). New dependency: pybtex. Next release would be 1.0.2.
- Style numbers (checked Nov 2026): CSL repository 10,869 styles, 720 footnote (not supported), so ~10,150 usable;
  a 300-style sample rendered fine except ~2% that crash in citeproc-py (refused when added). "10,000 styles" is fair.

## Live services
- **citrello.app** (Cloudflare): home, /download, /check (in-browser paper checker), /privacy.
- **mcp.citrello.app** (Cloudflare Worker + D1 + Durable Objects): sign-in by email code (Resend), ChatGPT /
  claude.ai web connector (`https://mcp.citrello.app/mcp`), usage count, latest-release endpoint, admin stats:
  `curl -H "Authorization: Bearer <BRIDGE_ADMIN_TOKEN>" https://mcp.citrello.app/admin/stats` (Armin has the token).
- Cloudflare account and the citrello.app DNS belong to Armin; Resend sends from hello@citrello.app.

## Business and legal decisions
- **Licence:** stays AGPL-3.0-or-later (open source helps trust, university IT approval, grants, SignPath).
  CONTRIBUTING.md has contributor terms that allow relicensing. Money later from hosted services (sync,
  "Citrello Plus", university licences, possibly job ads), never from user data.
- **Trademark:** UK IPO application for the word mark **CITRELLO** filed **6 November 2026**, Standard examination,
  classes 9 and 42 (broad research/academic software wording incl. AI, document checking, job-search and networking
  software). Application number: (ask Armin). Next: examiner report in ~2–4 weeks; publication + 2-month opposition;
  registration ~4 months. **Deadline to extend to US/EU with the same date: 6 May 2027** (Madrid via UK IPO).
  Class 35 (job ads/recruitment) deliberately not filed yet. Use ™ until registered, then ®.
  Earlier search: no conflicting marks (similar ones are lab instruments/aerials/appliances; a US "CITRELLO" for
  biscuits was cancelled in 1981).
- **Refmee** (refmee.com, Armin's main product: structured, verified references replacing reference letters for
  applicants, referees and institutions) stays a **separate brand**, endorsed as "by the team behind Citrello".
  Citrello is the free tool that reaches researchers and professors. Rules: separate consent before any Refmee
  marketing email to Citrello users; links/mentions in context are fine. Refmee needs its own trademark (check
  for the old "RefME" citation tool first).
- **Sign-up is optional** (welcome screen with Skip). Mandatory sign-up was considered and rejected.
- **Microsoft Store:** package builds in CI; submission postponed (needs Partner Center account + the three
  MSIX_* repository variables). **SignPath** (free code signing) application submitted; when approved, add the
  signing step (CODE_SIGNING.md is the required policy page). Mac signing/notarisation needs Apple's $99/year
  Developer Program, not done.

## Things Armin still needs to do (remind him)
- **Publish the browser extension** (steps given 8 Nov): Chrome Web Store developer account ($5 once), Microsoft
  Partner Center for Edge Add-ons (free), Firefox Add-ons account (free); upload the zips from the "Build the
  browser extension" workflow's artifacts; then put the store links on site/public/extension.html.
- (Done 8 Nov) **Register Citrello's Mendeley app** so "Import my Mendeley library" appears in the web app: dev.mendeley.com →
  My Apps; Armin already has an app and its ID/secret in GitHub (7 Nov). The app's redirect URL must be
  `https://citrello.app/app/mendeley.html`, and the ID must be in GitHub as `MENDELEY_CLIENT_ID` (a variable or
  a secret; site.yml reads both). Re-run "Deploy website" after changing it. Until then the button stays
  hidden and the export instructions show. The web app never uses the Mendeley secret.
- **Directories** (25 Nov 2026): **Claude: published** as a community connector,
  https://claude.ai/directory/connectors/citrello (automated review; "Verified" later, Anthropic asks for test
  access). **ChatGPT: published 15 Dec 2026** (accepted after review, published by Armin; it works). Earlier: package `packaging/build_chatgpt_plugin.py` (texts and 5+3 test cases in
  `packaging/chatgpt-plugin/plugin.json`); Armin: OpenAI organisation verification, demo video, upload at
  platform.openai.com/plugins, then send the domain-verification token (→ `OPENAI_APPS_CHALLENGE` in
  bridge/wrangler.toml). All steps, reviewer instructions and the video script: `packaging/connector-listing.md`.
  Reviewer account: reviewer@citrello.app with the 8-digit `REVIEWER_CODE` GitHub secret (Armin adds it; no email
  sent; its empty web-app library fills with the sample papers). The bridge lists the tools for accounts whose app
  never connected (`bridge/src/tools.json`, `packaging/build_bridge_tools.py`), serves the icon, and
  citrello.app/connect is the connectors' documentation page.
- **27 Nov 2026: ChatGPT plugin submitted for review** (platform.openai.com/plugins, package 1.0.3 with the demo video
  https://youtu.be/yGFXrq08eZ0 on the @citrelloapp YouTube channel, unlisted; domain verified through
  OPENAI_APPS_CHALLENGE; tool scan clean after marking overwriting tools destructive). **Chrome extension 1.0.2
  published** (science.org: a CAPTCHA box on the article's own page is no longer taken for a check; Computer
  Optics PDFs named like the page). Chrome listing: non-trader, "Offered by Citrello", contact hello@citrello.app.
- **Citrello for Word submitted to Microsoft's add-in store (AppSource), 26 Nov 2026**: Partner Center offer
  `citrello-word` (Office add-in), categories Productivity + Reference, industry Education, all markets, "offers
  in-app purchases" (Stripe plans). Manifest icons fixed to 32/64 px for the store. Reviewer notes and testing guide:
  `packaging/word-store-listing.md` (the reviewer account keeps 4,000 credits so testers can try the paid plans).
  Publisher Attestation (voluntary) not done yet. **Live in the store since 23 Dec 2026**;
  citrello.app/word leads with adding it from inside Word (the store link isn't on the page yet).
- **Edit docs/VALUE_PROPOSITION.html** (the value-proposition report, written 6 Nov 2026 before the web app plan).
  Remind him at the start of the first session in the new account. Update it once the web app exists (no-install,
  "what AI can't do without Citrello", claim checking).
- Edit the 1.0.1 release notes on GitHub: put `[@Key]` in backticks (removes the stray contributor "key").
- Send a real **Mendeley Cite** document to confirm that format works on real files (built from documentation,
  tested on generated files only).
- Try citrello.app/check with a real paper.

## Current focus: papers' full text (decided 8 Nov 2026)
Armin's direction: claim checking against abstracts is what Claude already does well; the real value is the
**full text people have access to but never download**. Keep **only the text** (not PDFs), tied to each reference,
so the AI can read it (`read_paper`, `find_in_papers`). Done (8 Nov): (1) PDFs dropped one by one or in bulk,
matched to references, marks and filters in the library; (2) the browser button takes the text from the paper's
page (the article on the page, or its PDF) with the person's access; (3) "Find free full texts" for imported
libraries: Europe PMC (read by the browser), Unpaywall's open-access PDFs (desktop: direct; web: through the
bridge's `/api/oa-pdf`, DOI only, nothing stored); (4) the **browser extension** (`extension/`, 8 Nov): a toolbar
button replacing the bookmarklet, and "Fetch the missing ones with my access" (bulk, one paper every 10–20 s, in
background tabs with the person's login; asks for site access on first use). Built by `packaging/build_extension.py`
(Chrome/Edge zip, Firefox zip; artifacts of the "Build the browser extension" workflow); tested in Chromium with
the web app (`tests/test_web_extension.py`). **Since 19 Dec 2026 the extension (and the server's paid parts) live in the private repository `citrello/citrello-private`**; see CLAUDE.md. **Not yet in the stores** (Armin: store accounts and submissions).
The toolbar button opens a **panel** under the icon (like Mendeley/Zotero; Alt+Shift+C), not a window: the web app
answers through its open tab (the extension opens one in the background if needed and leaves it), the desktop app
directly (it accepts extension origins for /api/clip/ only).
People must re-drag the bookmarklet to get the version that takes the text.
- **Mendeley one-click import works** in the web app (Armin registered a second Mendeley app, 8 Nov).
- **Full texts tab** (sidebar, under Library; 8 Nov): summary, the three ways (extension with university access,
  free copies, PDFs you have), and the list of references still without text (Open paper / Add PDF). Moved out of
  Import because it's a main feature. Extension: when the page doesn't show the article it tries the page's PDF
  links (fetched with the extension's access when the page can't), PDF viewer pages, and script PDF buttons (it
  catches where the button wanted to open); on a PDF itself, the panel adds its text to the matching reference
  (/api/clip/pdf). "Are you human?" checks are **never answered automatically**: the bulk fetch pauses, shows the
  tab, and continues on "Continue", three times slower on that site afterwards. Not handled yet: PDF buttons that
  start a file download (would need the "downloads" permission).
- Extension, 8 Nov (Armin's failures: Elsevier, AIP, Wiley, IEEE, web pages): waits for redirects to settle
  (doi.org → linkinghub → ScienceDirect), for script-built pages, and for security checks that clear by themselves;
  a rule book of platform PDF addresses (`publisherPdfUrls` in grab.js: IEEE stampPDF, ScienceDirect pdfft, Wiley
  pdfdirect, Springer, Nature, the "/doi/pdf/" platforms, IOP, MDPI, arXiv, APS); web pages keep their readable text
  or say "Web page: nothing to read"; up to 3 papers at once, never two from one publisher (DOI prefix), 10–20 s
  between a publisher's papers; "Copy a report" on the fetch page (how failing pages were built, no text) so Armin
  can send it. Armin offered his browser access: declined (credentials); the report is the way to learn paywalled sites.
- Before fetching full texts (extension or free copies), the references not yet verified are checked online first
  ("Check the references online first", ticked by default), so wrong DOIs are corrected and missing ones found.
  Fixed on the way: in the web app a Crossref 404 came back as an ordinary answer, so wrong DOIs were never
  corrected (verify, add by DOI); `core.http_json` now raises HTTPError for 4xx/5xx answers.
- Security checks that pass by themselves (Cloudflare "Just a moment…", e.g. science.org): the extension watches
  from outside the page (`isChallenge`, `passCheck` in fetch.js) for up to a minute, following the reload when it
  passes; only a check still there after that pauses for the person.
- From Armin's first "Copy a report" (9 Nov): only this paper's own PDF links are used (never "Recommended"/
  "Cited by" ones), citation_pdf_url and platform rules first; a refused PDF is opened in the tab like a click and
  the address it lands on (ScienceDirect's signed link) is fetched; the bulk fetch's PDFs must contain most of the
  reference's title words (`fulltext.same_paper`, header X-Check-Title) or they aren't kept; DOIs with # < > ; are
  encoded for doi.org; doi.org "not found" → "DOI not found: check it"; a different DOI on the page is accepted when
  the title matches (Zenodo versions); books → "Book: add the chapters you cite"; nothing with a DOI is called a web
  page; pages that start blank (SPIE) get time; PDFs from the DOI alone (DTIC, arXiv) when the page won't load.
  Extension tests run with a screen in CI (xvfb-run) so PDFs open in Chrome's viewer as for people.

## Current focus: Home and guided tours (decided 10 Nov 2026)
Armin: the app looked like an ordinary reference manager, so people never saw what it solves. Now a **Home** screen
(first in the sidebar; where a new, empty library opens) shows nine tasks in three groups, worded as the person's
goal: Check a paper (catch mistakes in my references; every citation matches the list; my sources say what I wrote),
Write (typed references → live citations; cite while I write; write with Claude/ChatGPT from my library; find
references), My library (tidy up; LaTeX paper ready). Each starts a **tour on the real screen** (`TOURS` in ui.html):
a spotlight on what to click and a bubble with Back/Next, "See all steps" (ticks itself), moving on by itself when
the step is done (file chosen, check finished, button clicked); a tour left halfway is offered again on Home. The
check tours offer a **sample paper** (`doccheck.sample_paper()`, `/api/sample-paper`) with six planted mistakes:
retracted paper, DOI that doesn't exist, duplicate, wrong year, citation with no reference, reference never cited.
Found on the way: in "Check and fix", typed reference lists were looked up online but the result's source wasn't
recorded, so every typed reference said "Not found online" and DOIs/years were never compared; fixed (10 Nov).
AI decision (10 Nov): Claude/ChatGPT subscriptions can't be used by other apps, so the "sources" and "find
references" tours send people to their Claude/ChatGPT (prompt to copy, links that open a new chat with it; the
`?q=` links are not verified to fill in the prompt). **"What your sources say"** (10 Nov, `sources.py`, in the
"Check and fix" results, tour 3): every sentence that cites a paper next to the passages of that paper's full text
that match it best (BM25 + the best sentences, shared words highlighted), no AI, on the computer; reads [@Key]
markers, Zotero/Mendeley/EndNote/Word fields, Mendeley Cite controls and typed [1] / (Author, year) citations; Word
documents only for now (not PDFs). 11 Nov (Armin): Full texts has two cards, "Every paper you can open" (with the
extension: it reads open-access and subscribed papers; without: free copies now + get the extension; tip to sign in to
the university library first) and "PDFs you already have". "Ask Claude / ChatGPT" opens the connector guide the
first time with the question waiting at its end (remembered per browser once done). Regular users: "Show
step-by-step guides" on Home (off → tiles go straight to the screen, the button flashes; "Don't show guides" in the
bubble), finished tours say "Show me again". 11 Nov, the journey without dead ends (Armin: "103 papers without
text and no button"): the sources panel adds the document's references to the library in one click (project named
after the document) and shows them; papers without text get "Get their full texts with my access" (extension, just
those papers), or "Get the free ones now" + get the extension, or "I have the PDFs" / "add its PDF" per paper; the
sentences refresh by themselves as texts arrive; long papers get filters (passages found / no clear match / without
text / not in library) and 20 sentences at a time; PDFs say it works on Word for now. Also: an unreadable document
offers the sample and "tell us"; "See them" after adding references; imports end with "Next: check them online ·
get the papers' full texts"; Verify's problems have "Show only these"; "Still needs you" says what to do.
**Matching by meaning in the browser** (11 Nov) was tried and **removed the same day** (Armin: too slow, poor
reasoning): MiniLM + nli-deberta-v3-small via transformers.js, ~220 MB download, 10–15 min first run for 103 papers.
**Claude checks** (12 Nov, pro feature; Armin decides the business model later): the app picks passages of each cited
paper's full text (`sources.ai_items`: the paper's opening + BM25 best matches) and the page sends them with the
sentence to the bridge (`/api/ai/judge`, the account's token from `/api/ai/session`), which asks Claude
(`bridge/src/ai.js`, official SDK 1.3.0, `AI_MODEL` default claude-opus-5-5 at effort low, structured JSON,
server-side fallback "default") for supports / partly / contradicts / not found + exact quote + one-line reason.
Verdicts cached in the browser (IndexedDB) so checking again never pays twice. Per citation: "More details" (the
quote highlighted in its passage, the reason) and, when not supported, "Find support: in my library"
(`sources.library_candidates` + Claude) or "on the web" (Claude web search, max 6 searches; "Add to my library").
Monthly allowances per account (`ai_usage`), decided by Armin 12 Nov (revised the same day): free = 10 citation
checks a month, and only those are sent to Claude (the rest of the paper is blurred with "Get Pro"); finding support
in the library or on the web is Pro only (server: `pro_only`); Pro = 3000 checks + 100 web checks (placeholders).
UI (12 Nov): no word-match passages any more, only Claude's decisions; each row = the citation as in the paper ([12],
[@Key] or author-year: `cite` from sources.py), the decision, "In my library", "From the web", "More details"
(paper, reason, quote in its passage). Signing in and "Citrello Pro" open in windows (`openSignIn`, `openPro`); the
Pro window's button emails hello@citrello.app until payments exist. Home (12 Nov): 8 tiles ("Find references" merged into "Check my sources"), no icons, smaller, colour per group
(Check a paper: lemon; Write: green; My library: blue); fits one 1366×768 screen. **Cloud copy** (12 Nov, Armin): signed in, the web app saves
its library (+ papers' text, gzip) to the bridge (`/api/cloud`, R2 bucket in the EU) 6 s after changes and every
minute; a new browser gets it back by itself; if both changed, the person chooses (confirm); Settings shows it and
turns it off (deletes it). The Library reminder for signed-out users: "Sign in so you don't lose it" (window
sign-in). Desktop app: not part of it (its library is a file on disk). Needs R2 enabled + token permission (see
bridge/README.md). The "both changed" choice isn't covered by a browser test yet. Pro switched on by `/admin/pro` until payments exist.
Estimated cost per action (Opus / Sonnet / Haiku): verdict ~1.2 / 0.6 / <0.1 cents; library check ~3 / 1.6 / 0.1
cents; web check ~20–30 / 12–18 cents (Haiku can't use the newer web search). Model: Sonnet 5.5 for both (Armin, 12 Nov; `AI_MODEL`, `AI_WEB_MODEL` in bridge/wrangler.toml). A real test runs
by hand: workflow "Real test of Claude checks" (tests/ai_real_check.py, real key, prints verdicts, time, cost). Consent asked once ("sends each cited sentence and a few passages").
Tested with a pretend Claude API (tests/anthropic_mock.py) end to end in Chromium and WebKit; **not yet tested with
the real Claude API** (waiting for Armin's ANTHROPIC_API_KEY GitHub secret). Cost note for Armin: Opus is $4/$20 per
million tokens; one sentence-and-paper is about 2–3k tokens in, so roughly 1–2 cents each with Opus, about 40 times less
with Haiku (AI_MODEL=claude-haiku-5-5).
Next: an optional AI verdict with a cheap
model paid by Citrello within a free monthly allowance for signed-in users (about 1–2 cents per paper); "find
references" (OpenAlex + stronger model, ~5–10 cents per paragraph) later, possibly paid credits.

## Current focus: Citrello for Word (started 12 Nov 2026)
Armin's priority. An Office add-in (Office.js), so it works in Word for Windows, Mac and the web, and can go in
Microsoft's add-in store (AppSource, through Partner Center; Armin makes the free account). Everything happens in
Word: the panel at **citrello.app/word/taskpane** runs Citrello's own engine (`/app/worker.js?mode=word`, its
own browser storage `/home/word`, no connector socket). Install page: **citrello.app/word** (sideload steps);
manifest: `site/public/word/manifest.xml` (id ef6ca1ae-67cf-48fb-89a7-189c074612ae).
- **First version (built, tested with a stand-in for Word):** sign in with the email code in the panel; the library
  comes from the cloud copy (read only; refreshed every 5 min); search and Cite; typing "Wang et al." / "Wang and Li"
  / "Wang (" suggests library papers by that first author (`/api/word-addin/suggest`), Cite gives "Wang et al. (2020)"
  (author left out) or replaces the typed "(…"; clicking in a citation shows its papers with details, Remove, add
  from search, page number and "leave the author out"; reference list as a content control that updates itself; style
  menu (11 bundled + search of all ~10,900) kept in the document's settings.
- **In the document:** citations are content controls tagged `CITRELLO_CITATION_v1_<base64 JSON>` (Mendeley Cite's
  layout: citationItems with itemData), the list is tagged `CITRELLO_BIBLIOGRAPHY`. "Check and fix" reads both
  (manager "Citrello for Word"). Formatting: `/api/word-addin/render` (app.py `word_render`); text is written in runs
  (italic/bold/superscript) so it keeps the document's font.
- **Tests:** `tests/test_word_addin_e2e.py` (Chromium, local bridge, `tests/office_mock.js` plays Word), unit tests in
  test_webapp.py and test_doccheck.py. **Not yet tried in real Word.**
- **After the check of a document (redesigned 23 Dec 2026):** one card for every document (`drawResult`): what Citrello
  can fix (`fixesNow`, from `docconvert.fixes`: own and other citations, each correction listed under "See them"), what
  needs the person, and what else they can do. Three separate decisions: look and check claims (changes nothing), fix or
  make the citations editable (this document only, `drawFound` says what will happen first), save its papers (the
  library, "Add"). Checking a claim on a paper that isn't in the library keeps its text in `data["checking"]`
  (library.py), beside the library. Never "bring it into Citrello": it sounds like adding to the library.
- **Converting citations (built 13 Nov 2026):** when the panel opens it reads the document (Office
  getFileAsync → the engine's "Check and fix"), and the "This document" card says how many citations were made with
  Zotero / Mendeley (Desktop, Cite) / EndNote / Word / the web app's fields / typed / [@Key] markers, and lists the
  problems (online checks, duplicates, list mismatches). "Make them Citrello citations" converts in place:
  `docconvert.py` (plan: target paragraphs by text signature + nth; convert: Word's paragraph XML from getOoxml →
  each citation wrapped in a CITRELLO content control, text unchanged, fields removed) and the panel puts it back with
  `getRange("Content").insertOoxml`; the reference list (typed paragraphs or Mendeley's control) becomes the
  Citrello list. Then everything is restyled with Track Changes on (WordApi 1.4 changeTrackingMode; the structural
  step runs with tracking off), so the visible changes are revisions. Duplicates merge into one key; online-corrected
  details are used. **Untested in real Word**: getOoxml/insertOoxml on a paragraph's content and wrapping
  multi-paragraph lists are the parts most likely to need adjusting.
- **Claude checks in Word (built 13 Nov 2026):** click a citation → "Check the claim" (free: 10 a month, the
  panel shows "N of 10 free claim checks left" and it drops with each paper checked; Pro: 3000) and "Find another
  reference" (Pro: in my library / on the web, then "Add to this citation" or "Use instead"; free → Pro card).
  Papers' text, one paper at a time: the library's text; else a free copy found online (Europe PMC, Unpaywall through
  the bridge: `sources.word_paper_text`, the paper is added to the library if it isn't there); else the abstract;
  else "Add its PDF" (file picker in the panel). The Word panel can't open paywalled pages with the person's access
  (no browser extension inside Word): that stays in the web app with the extension. Changes to the library made in
  Word go back to the cloud copy (pushLibrary), so the web app gets them. Verdicts are kept in the panel's
  localStorage per sentence + papers.
- **Paywalled papers from Word (built 13 Nov 2026):** papers with no free copy show "Get them with my access":
  Word saves the papers to the cloud copy and opens the person's browser (Office openBrowserWindow) on
  citrello.app/app/?word_fetch=keys. There the "Papers for Word" window (ui.html `wordFetchStart`) signs in if
  needed, pulls the cloud copy, asks for the extension if it's missing, has the extension fetch just those papers,
  then saves the cloud copy and says "Go back to Word". Word polls the cloud copy every 8 s (up to 20 min) and
  checks the claim again by itself. Tested end to end with a stand-in extension.
- **"Find another reference → On the web" (reworked 13 Nov 2026, Word and the web app):** Claude picks up to 5
  papers from their abstracts (web search + opening each page); all go to the library at once in the project
  "Found by Claude" (`sources.add_found`: Crossref details by DOI, or Claude's details marked "check" when the DOI
  can't be confirmed), shown straight away marked "From the abstract"; then each paper's free full text is fetched
  one at a time, Claude reads the full texts (judge kind "library", 1 unit) and each verdict is replaced by the
  exact sentence from the body ("From the full text"). Papers with no free copy: "Get them with my access" (Word:
  the browser journey; web app: the extension directly), then they're read automatically.
- **Web check cost (13 Nov 2026):** the Sonnet web search with page fetches cost ~20 cents a search (re-reading every
  fetched page at each step). Armin chose: the search step runs on Haiku 5.5 (`AI_WEB_MODEL`), search results only (no
  web_fetch), at most 3 searches, effort low: expected ~3-5 cents (1 cent per search + cheap tokens). Sonnet still checks
  the papers found against their full text afterwards. Not yet measured with the real API (ai-real-test.yml).
- **Extension notice (13 Nov 2026):** with page access granted (bulk fetch, or "Turn it on" in the toolbar panel /
  options), every page that loads is compared on the device with Citrello's list of library papers without text
  (`/api/clip/missing`, cached 5 min, only from an already-open Citrello tab): DOI from citation tags or the address,
  else the citation title. Match: orange "+" badge and a box on the page, "Add its text" (grab or linked PDF →
  `/api/clip/fulltext`). Privacy page and store listing updated. Needs the extension republished to reach people.
- **Formatting while Citrello is closed (24 Dec 2026):** `format_references`, `list_styles` and `get_reference` with a style
  are answered from the cloud copy (`bridge/src/citestyle.js`: citeproc-js, the 11 bundled styles, others fetched from the
  CSL repository; up to 200 references at once, because it holds up other requests). In-text citations are the same as the
  app's; in the reference list some details differ (citeproc-js follows the style more closely than citeproc-py).
- **Word: only a button adds to the library (Armin, 24 Dec 2026).** "Add all references to my library" in the document's
  card and page, "Add to my library" on each paper of a citation (also Citrello's own). Don't write "nothing is changed
  or added to your library" in the panel.
- **Sign-in steps (24 Dec 2026):** `/admin/signins` and the dashboard's "Sign-ins that stopped": who asked for a code by
  email and has no account yet (address masked, about a day), where, whether the email went out, wrong codes; and daily
  totals of each step (`usage_counts` `signin:<step>:<place>`). Google sign-ins aren't in it. `/api/oa-pdf` gives up
  after 20 seconds, so a repository that never answers doesn't hold the app up.
- **What to check, by kind (23 Dec 2026):** the Word panel's card and "This document" show one line for each kind of
  problem (`KINDS` in taskpane.js, a colour each, a count), with ⚠ on references not found online and retracted papers.
  A citation whose paper wasn't found online (`missing` in the plan's `papers`) has a red box: find another in the
  library (what was found is kept, so making the citations editable first isn't paid twice), "Use instead" replaces only
  that paper, or look on Google Scholar. "Also add its papers to my library" is a tick (off) before fixing; papers not
  found online are never added with the others. A lookup with no answer says "Could not be checked online", never "Not found".
- **Fix them + comments in Word (13 Nov 2026):** for documents whose citations are Citrello's already, the card offers
  "Fix them" (`docconvert.fixes`: details checked online written into each citation's itemData, the same paper under
  two keys merged, existing keys kept; then restyled with Track Changes; a reference list added at the end under a
  "References" heading when there's none, also after converting). "Add them as Word comments"
  (`docconvert.notes`, WordApi 1.4 `insertComment`): retracted / not found / DOI problems on each citation of that
  paper, a typed [7] with no reference, [@Key] markers not in the library, entries never cited; problems that
  fixing corrects and minor notes (No DOI, preprint, web page) are left out; no duplicates on a second press.
- **Business model decided (Armin, 15 Nov 2026): credits.** Free: everything without AI cost (library, online
  checks, converting/fixing, Word add-in, extension, checker, connectors). Claude's checks cost credits: Check the
  claim 3 credits per paper, Find another reference (library) 8. New accounts get **100 credits once** (no monthly
  free allowance), usable for either task (so Find another is no longer Pro-only). Packs suggested £5 / £15 / £35
  for 600 / 2,500 / 7,000 credits, valid 12 months (prices not final). Payments: Stripe (Armin has an account);
  check for Stripe "Managed Payments" (Stripe as merchant of record), else Stripe Tax + EU non-Union OSS. Model stays
  Sonnet 5.5 (Haiku 5.5 tested 15 Nov: 4/6, missed both contradictions). To build: credit ledger in the bridge
  (D1), per-task spend replacing the monthly quota, Stripe Checkout + webhook, pricing page, balance in the panels.
- **Credits and plans built (15 Nov 2026).** Changed from packs to two subscriptions (Armin): **Student** (PhD and
  Master's, 1,000 credits/month, £6/month or £50/year) and **Researcher** (4,000/month, £18/month or £150/year);
  credits still per task (claim 3/paper, library find 8), 100 free once, plan credits first and not carried over.
  Stripe Managed Payments (Stripe/Link is seller of record), Armin's new Citrello Stripe account, `STRIPE_SECRET_KEY`
  GitHub secret (sandbox key first). Bridge: `src/credits.js`, `src/billing.js`, migration 0005, `/admin/credits`
  replaces `/admin/pro`; `scripts/stripe-setup.mjs` creates products/prices/webhook/portal at deploy. Clients: Word
  panel and web app show "N credits left · Student plan", a Plans window (monthly/yearly, prices from Stripe, Choose →
  Stripe's page in the browser, Manage plan → portal; the balance refreshes by itself every 5 s for 15 min). Site:
  /pricing, /thanks, /terms (draft written by Claude: Armin should read it; not legal advice), privacy names
  Stripe/Link and Anthropic. Tests: billing e2e with a pretend Stripe, Word and web e2e updated.
  **To do:** test-buy in the sandbox (card 4242 4242 4242 4242), then a live key; Word store listing says plans are
  sold in the add-in ("additional purchase").
- **Word add-in: "Try it with sample papers" (15 Nov 2026).** No account needed: six real papers
  (site/public/word/samples.json) go into the Word engine's library (only when it's empty); citing, styles, the
  list, the document check, converting and comments work; Claude's checks ask to sign in; signing in replaces the
  samples with the person's library. This is how Microsoft's reviewers test it (a fixed-code reviewer login was
  considered and not built). Store texts and reviewer notes: packaging/word-store-listing.md. Waiting for Microsoft's
  business verification (ETA 18 Nov), then Armin submits.
- **Extension published on the Chrome Web Store (15 Nov 2026):**
  https://chromewebstore.google.com/detail/gacnlcefeollfdigegohidlciicghpmf (Chrome, Edge, Brave… install from it).
  citrello.app/extension has "Add to Chrome" / "Add to Edge"; the web app's "Get the extension" links go to the store
  (`EXT_URL` in ui.html; Firefox still goes to citrello.app/extension). Edge users install from the Chrome Web Store (Armin did). Microsoft's Edge Add-ons store: later (optional).
  Firefox Add-ons: postponed (Armin, 15 Nov); the Firefox package still builds; citrello.app/extension says "Coming soon".
- **Finding papers on the web: switched off (Armin, 14 Nov 2026).** A web search can't show that no paper supports a
  sentence ("feels like a scam"), so "Find another reference" searches only the library, where Citrello has the full
  texts (results say "From the full text" or "From the abstract only"). Removed from the Word panel, the web app,
  the Pro window and the website; the bridge answers `/api/ai/find-web` with 410 unless `AI_WEB_FIND = "1"`
  (`ai.findOnWeb` kept, Haiku search step, if it ever comes back). Credits: claim check 3, library find 8.
- **Two fetch tabs from Word, fixed (14 Nov):** with Citrello already open and signed in, the extension's hello
  arriving while "Papers for Word" was loading the library started a second run, so two fetch pages opened.
  `wordFetchStep` now runs once at a time (test: the already-open-tab scenario asserts one fetch).
- Windows install when "More Add-ins" is greyed out (university accounts): the PowerShell line on citrello.app/word
  registers the manifest under HKCU\Software\Microsoft\Office\16.0\WEF\Developer (worked for Armin).
- **Next:** Armin tries it in Word on the web (citrello.app/word steps); Pro "Find me a new paper" and "Check this
  citation" (Claude, through the bridge); adding papers to the library from Word (needs the cloud copy to be saved
  back); desktop app's cloud copy (desktop-only users have no library in the add-in yet); Partner Center submission
  (store name idea: "Citrello – citations checked by AI"; needs privacy page, support URL, screenshots, a test
  account for Microsoft's reviewers).

## The web app
**Progress:** steps 1 and 2 are live at citrello.app/app and tested in Chromium and WebKit: library in the browser,
import/export, backup/restore, check and fix Word/PDF/LaTeX, arXiv .zip, style search, progress bars. Step 3 too:
sign in in the web app and the open citrello.app tab answers ChatGPT/Claude (the bridge accepts the browser's token).
Armin still has to apply to Claude's connector directory and ChatGPT's app directory. Step 4 too: the browser button
and Zotero (online, or its zotero.sqlite file) in the web app; Mendeley through an exported file. Next: step 5
(claim check). Armin's section 3 decisions are recorded in the plan: free
cloud copy with a limit, EU storage; Word add-in later; desktop app kept, web app leads.

**docs/WEB_APP_PLAN.md** is the plan: everything in the browser at citrello.app/app so nobody hits install
warnings; the browser tab acts as the connector's device; optional cloud copy for an always-on connector, Word
add-in (Office.js, also Mac/web) and Overleaf live link; claim checking ("does the cited paper support this
sentence?") with the person's own AI, Consensus recommended alongside; "what AI can't do without Citrello".
Decisions for Armin are in its section 3.

## Claude and ChatGPT without Citrello open; the dashboard (6 Dec 2026)
- Half the accounts connected Claude/ChatGPT without ever opening Citrello, so every request failed with "isn't
  open". Now `bridge/src/offline.js` answers from the account's cloud copy when nothing is open: search, details,
  projects, read_paper, find_in_papers, and adding references **by DOI** (doi.org) and to projects, saved into the cloud
  copy (device "connector"). Empty library: answers say how to start (`next_step`). Everything else (styles, Word,
  LaTeX, imports, verify) says to open citrello.app/app. Accounts that use the desktop app and have no cloud copy still
  get "isn't open" (Relay remembers `desktop` in its storage; desktop libraries never reach the cloud copy).
- The web app merges what the connector added (`/api/web/cloud-merge`, never asks) and then saves the cloud copy.
- Dashboard (mcp.citrello.app/admin): open now, active 15 min/today/7/30 days, accounts over time, sign-ups per day,
  people active per day, connector requests per day, funnel, "came back after day one", tools table (answered / from
  cloud copy / Citrello closed / errors), weekly retention groups, accounts table with filters and CSV.
  Data: `activity_days` (day, account, via ai/web/desktop/word), `tool_calls` (per day/tool/outcome, no account),
  `devices.online_since` (migration 0006). Daily activity exists only from 6 Dec 2026. Privacy policy updated.

## Claims checked one by one (7 Dec 2026)
- Documents → "Check my claims" lists every claim as soon as the check ends; nothing goes to Claude until a click.
  Each claim has "Check · N credits" (3 per cited paper): it adds the document's references, asks sign-in/plans if
  needed, gets only the missing texts (free copies, then the extension), then asks Claude. "Check all" (3 at a time),
  "Get all full texts" (slow, uses the user's access), filters (Not checked, Supports, Doubtful, No access).
- Free full texts download in the background whenever the app is open (`/api/fulltext/find-free` with `{auto: 2}`,
  `fulltext.auto_free_keys`); items get `free_tried` and are retried after 14 days. Paywalled papers are fetched
  only for a check or on "Get all full texts" (Armin chose this safer option). `CITRELLO_NO_AUTO_FREE=1` turns it
  off (tests); on localhost the web app skips it unless `localStorage.citrelloAutoFree`.
- Speed (7 Dec, after Armin waited ages): the web app's Python does one thing at a time, so a background download
  held up every click. Background downloads now take one paper at a time and wait while the person is using the app
  (20 s after a click/key, during a document check or a claim check). Extension 1.0.3: a claim's fetch (`quiet`)
  opens the fetch page behind Citrello, starts without the Start button once site access is allowed, sends
  `fetch-done` (which papers had no access) and closes itself. Older extensions still need Start: the claim says so.
- Library suggestions: "Use this instead" / "Add to this citation" (replaces the broken "Copy citation"); applied
  in the fixed copy by `doccheck.apply_replacements` (Mendeley Cite, Zotero, typed, `[@Key]` markers), with Undo.

## Simpler reference panel and document check (6 Dec 2026)
- Reference panel: "Copy in {style}" buttons (Reference, In-text citation) instead of the formatted box; the key and
  "Copy \\cite for LaTeX" at the bottom. Full text box: "Get full text" (extension, else free copies) and "Open paper",
  with "Make sure you have access to the paper."; no word count or date.
- Library header: Add several, Import, Export (white), Verify online (blue).
- Full texts tab: pictures removed; a large lead line says full texts are what claim checks (here, Claude, ChatGPT) need.
- Documents: one path. Summary chips, Citations, References, then "Fix my document" (checklist: live citations,
  corrected details, duplicates merged, list rebuilt; style; "Another journal?"). The copy is saved as
  `<name>-citrello.docx`. No CSV link, no project box (the document's name is the project, added automatically when
  fixing or checking claims). "Check my claims" replaces "What your sources say".
- Bug fixed: claim checks on typed citations (no live citations) found no references, because typed entries were matched
  to the library by their rough parse. `sources.check(path, refs)` now uses the document check's corrected records.
- Bug fixed: in Mendeley Cite papers most citations were missed (a 43-citation paper showed 5 sentences): content
  controls were looked up by `id()` of lxml elements nobody held, and lxml makes new objects. They're kept alive now.
- Reference panel: no copy buttons; full text shows a green "Saved" tag, or Get full text / Open paper. No separate
  "Remove text" (deleting the reference deletes its text).

## Account menu, in-app billing, tabs (6 Dec 2026)
- **Pricing is hidden on the website** (nav, footers, FAQ link removed); `/pricing` still exists for Stripe. Plans are
  shown inside the app (the Plans window, `openPro`).
- **Account menu** at the bottom of the app's sidebar (like Claude's): initial, name made from the email, credits left;
  the menu shows the email, credits, Upgrade (Plans window), Settings, Plan and billing, Get help, sign in/out, version.
  Settings is no longer in the sidebar list (its hidden `navb` button is still how the tab opens; tests open it with
  `#acctBtn` → `#acctSettings`).
- **Plan and billing** card in Settings: free credits or the plan, renewal date, **Cancel plan / Keep my plan in the
  app** (bridge `POST /api/billing/cancel`, `{resume: true}` undoes; sets Stripe's `cancel_at_period_end`; D1 column
  `users.plan_cancel`, migration 0008; `plan.cancels` in the quota). Stripe's portal stays for switching plan, card and
  invoices.
- **Tabs:** opening Citrello in a new tab takes the library over (the old tab saves, stops and shows "Use Citrello
  here"); after 6 s without an answer the new tab takes the lock anyway (`steal`). One tab at a time is still needed:
  each tab would otherwise keep its own copy of the library in memory and overwrite the other's changes.
- Shorter text in Settings and Full texts.
- **Settings redesigned** (one line per setting, control on the right; `.set-row`, `.switch`): Account, Plan and
  billing, Connections (Claude, ChatGPT, Word tiles + connector address), Browser extension (install button for this
  browser, "Installed" when it says hello; the bookmark button folded away for Safari/Firefox), Citation style,
  Library (cloud copy, backup file, Overleaf link, install as app). Removed: the Claude Code tile and guide, the
  Crossref email field (lookups use hello@citrello.app), the sidebar's connector status line.

## Find another reference: the library, then open-access papers (24 Dec 2026)
- Armin's rule: the library first; when nothing there **clearly** supports the sentence (not only when it's empty), try
  hard among open-access papers, because Citrello must show the exact words. 8 credits once for all of it.
- Steps in `site/public/app/find.js` (the web app and Word use the same): library candidates → Claude; then Claude's 4
  search words (`/api/ai/find-words`, not charged) → OpenAlex (`sources.open_candidates`; only the words are sent) →
  free copies through `/api/oa-pdf` side by side, else Europe PMC, else the abstract (`open_read`, 10 s a paper) →
  Claude reads up to 6; a second round with other words when none clearly supports it. A quote that isn't in the paper is
  dropped (server). The first reading opens a "find" (`finds` table, a fingerprint of the sentence, 30 minutes, 4 more
  readings), so the rounds and a retry aren't charged again; nothing read = nothing charged; asking again within 30
  minutes after "none" shows the same answer.
- The paper chosen (`open_keep`, with Crossref's record) stays beside the library in Word ("Add to my library" is its own
  button); in the web app it joins the library, where the fixed copy takes its references from.
- Tested with a pretend Claude and real papers; Claude's own choice of words and verdicts not measured yet.
- Word panel: "Add page" and "Year only" removed (nobody edits those by hand; what a document already has is kept). A name
  typed in the sentence ("Wang et al.") and cited from the suggestion still leaves the author out by itself.
- Word's name suggestions (`word_suggest`): exact first authors on top; under them close matches: half typed, misspelt
  (names of 5 letters or more), co-authors. "Topham's" and "van der Berg" count as exact. Cite puts a misspelt name
  right in the sentence; for a co-author it writes the paper's own authors.

## What the document check claims is true (24 Dec 2026)
A real document's scan said "correct 65, merge 24 duplicates"; most of it was wrong. Now (tests: `tests/test_scan_claims.py`):
- A paper cited both by Citrello and by another program (a half-converted document) is one reference (`doccheck._one_each`,
  `other_ids`), not a duplicate. It's a duplicate when one program has it twice or the document's own list prints it twice.
- `core.keep_right`: the writer's details stay when right: full page range, article number, online or print year, conference name.
  `crossref_to_csl` takes the volume's year, not the online date. Hyphens, case, `&amp;`, abbreviations aren't differences.
- Each correction says old and new ("journal to correct (Energies 2023, Vol. 16, Page 1336 -> Energies)").
- A web page with its link and the day it was opened needs no date or author (Word panel); an author that isn't a name is flagged.
- Converting: a paragraph goes back to Word without the document's web settings (27 MB in that document), and one paragraph
  Word refuses no longer stops the others. Not tested in real Word.

## Accents in .bib imports (24 Dec 2026)
- `library._delatex` reads every LaTeX way of writing an accent (`{\"u}`, `\"{u}`, `\'{\i}`, `{\v{r}}`, `{\~{\^e}}`...) and special
  letters, escapes and `\emph`; formulas stay as they are; links and DOIs keep `~` and `--` (`_address`).
- Names, titles and journals already spoiled by older imports: importing the same .bib again puts the accents back
  (`_same_but_accents` in `add_csl`; not on fields edited by hand), and the online check takes the publisher's spelling.

## Ideas and next steps (not started unless noted)
1. **Launch**: quiet test with 5–10 real users and their own papers (Zotero, Mendeley Cite, EndNote, typed); fix
   what breaks; then launch posts (r/PhD, Hacker News...) led by the free checker ("find fake and retracted
   references in your paper"); a 30–60 s demo video. Armin wants to launch "very soon".
2. **Overleaf**: the .bib link (bridge, private URL Overleaf refreshes) exists; Dec 2026: "Writing in Overleaf?" card in Documents (web) and **Cite in Overleaf** in the browser extension 1.0.4 (Cite button in the editor). Checked by Armin on overleaf.com, 18 Dec 2026: on a free Overleaf account the .bib link imports as citrello.bib ("From external URL", with Refresh), and the Cite button puts \cite{key} at the cursor; two fixes from that test (plain titles, finding citrello.bib in Overleaf's file list). Next: publish extension 1.0.4, then "Check this project" and "arXiv .zip" buttons in Overleaf.
3. **Word tab for Mac**: done as Citrello for Word (see above).
4. **One program instead of two** (app + connector) to halve the download size.
5. **Research job positions** in Citrello (software side is covered by the trademark; job ads = class 35 later),
   linking to Refmee for applications.
6. Store submission, SignPath signing step, Mac notarisation (see above).
7. Web version of the full app with cloud sync ("Citrello Plus") later.
8. Footnote styles (Chicago notes, OSCOLA: 720 styles, humanities and law). biblatex projects for arXiv (needs
   Biber's .bbl format; today Citrello points to Overleaf's Submit → arXiv). Style search inside the Word tab.

## Known limits
- Windows SmartScreen and Mac Gatekeeper warnings until signing.
- PDF checks can't be fixed (report only); scanned PDFs can't be read; unusual two-column layouts may split refs.
- ChatGPT: Citrello is a published ChatGPT plugin (15 Dec 2026; search "Citrello" in Plugins; works on free ChatGPT accounts, checked by Armin 16 Dec); web connectors need the app running or the cloud copy.
- The Claude Desktop extension doesn't update itself (users re-drag it after connector changes).
