# Citrello

**References, the sweet part.**

Citrello is a free, open-source reference manager built for writing with AI. It runs in your browser at
**[citrello.app/app](https://citrello.app/app)**: nothing to install. Your library lives in your browser and is shared
with ChatGPT, Claude, Word and Overleaf:
- **ChatGPT and Claude:** every reference you or your AI adds is there in every chat.
- **Word:** documents get live citations in any of ~10,000 journal styles. Search them by journal name in Settings.
- **Mendeley and Zotero:** import from and export to both, so nobody is locked in.

> *Citron* hides "cit" for citation; *-ello* is the sweet Italian ending of limoncello, the
> drink that closes a good meal. Writing is the hard part. References should be the sweet finish.

## What it does
- **Library**
  - **Adding references:** by DOI, by a link to a paper or web page, or by pasting a reference as
    typed in a paper. Each one is looked up on Crossref (or doi.org for DataCite, Zenodo and other
    registries).
  - **Reliability rating:** each reference gets one:
    - **Verified:** matches the publisher record.
    - **Check:** e.g. no DOI, web page, preprint, year or authors differ.
    - **Problem:** retracted paper, or a DOI that's wrong or doesn't exist.
    - **Complete:** imported, details look complete, not checked online.
  - **Duplicates:** detected and skipped.
  - **Projects:** group the references of each paper.
  - **Verify online:** checks a whole imported library and corrects its details from the
    publisher record.
- **ChatGPT and Claude (web, desktop and phone):** they can search, add, organise, verify and format your
  references, read your papers' full text, check the citations in a text, and write Word documents with live
  citations. In ChatGPT, open Plugins and search for Citrello; in Claude, it's in the connector directory (Settings →
  Connectors → Browse connectors). Sign in with a free Citrello account. Any other app (Codex, Claude Code...): add the
  connector `https://mcp.citrello.app/mcp`. Requests go to your open Citrello tab, or to the cloud copy of your
  library when it's closed.
- **[Citrello for Word](https://citrello.app/word/)** (Word on Windows, Mac and the web): cite from your library,
  live citations in any style, the reference list, and converting Zotero / Mendeley / EndNote citations.
- **[Browser extension](https://citrello.app/extension):** adds the paper you're looking at, with its full text
  through your own access, and fetches the full texts of your whole library.
- **Documents: check and fix any paper.** Drop in a Word document, a PDF or a LaTeX project. It can come from
  Zotero, Mendeley (Desktop or Cite), EndNote or Word's own citations, be typed by hand, or be written with Claude
  using `[@Key]` markers. Citrello:
  - checks every reference online: retracted, wrong or nonexistent DOI, authors or year not matching the publisher;
  - finds the same paper listed twice, citations to references missing from the list, references never cited, and
    reference lists that weren't refreshed;
  - adds the references to your library in one click, and downloads the report as a spreadsheet;
  - **fixes Word documents:** writes a corrected copy where every citation is live (Mendeley Cite compatible),
    details come from the publisher's record, duplicates are merged, and the reference list is rebuilt in any of
    ~10,000 styles, with a list of every change.
- **LaTeX and Overleaf**
  - **Clean BibTeX and biblatex:** stable keys (the same as `[@Key]`), so `\cite{Key}` never breaks.
    Acronyms are brace-protected (`{LiDAR}`), special characters are escaped, and page ranges use `--`.
    Importing a `.bib` keeps its keys.
  - **Check a paper:** a `.tex` file or an Overleaf project `.zip`. Citrello reports:
    - cited keys missing from the `.bib`, which it can add from your library;
    - unused entries;
    - the same paper under two keys;
    - retracted papers, wrong DOIs and missing DOIs.
  - **Convert a hand-typed bibliography:** turns `\begin{thebibliography}` / `\bibitem` into `references.bib`
    plus matching `\cite` keys. Each reference is checked on Crossref and added to your library.
  - **Make an arXiv-ready `.zip`:** arXiv never runs BibTeX, so uploads without a `.bbl` show `[?]` for every
    citation. Citrello makes the `.bbl` in the project's own `\bibliographystyle` (no LaTeX installation needed),
    removes comments and build files, and lists what would make arXiv fail: missing figures, file names that differ
    only in capitals, biblatex, citations missing from the `.bib`, file names arXiv refuses, more than 50 MB.
  - **Overleaf:** a `.bib` link that Overleaf keeps up to date, and a Cite button in Overleaf's editor (with the
    extension).
  - **Claude and ChatGPT:** they can write `\cite{Key}` and give you the `.bib` for a project.
- **Import / export:** RIS, BibTeX, biblatex and CSL-JSON (Mendeley, Zotero, EndNote and others), plus a
  Mendeley account (import and export) and a Zotero account (import).

## Check a paper without installing anything
[citrello.app/check](https://citrello.app/check) runs the paper checker in your browser: drop in a Word file or PDF,
get the report and a fixed copy. Citrello's own code runs inside the browser (Pyodide), so the paper never leaves
your computer; only the reference lookups go to Crossref.

## Start
1. Open **[citrello.app/app](https://citrello.app/app)** and import your library (Zotero, Mendeley, EndNote, a .bib
   or .ris file), or add papers by DOI.
2. *Optional:* sign in with your email (Settings) to use ChatGPT and Claude: see
   [citrello.app/connect](https://citrello.app/connect).
3. *Optional:* [Citrello for Word](https://citrello.app/word/) (live citations in Word), the
   [browser extension](https://citrello.app/extension) (add papers and their full text with your access), and
   [Overleaf](https://citrello.app/overleaf).

**Moving from the desktop app?** The desktop app isn't developed any more. Your library moves over in one file:
see [citrello.app/download](https://citrello.app/download).

## Using it with ChatGPT and Claude
- "Add 10.1016/j.renene.2016.10.066 to my Citrello library, project *Decommissioning review*."
- "Write the introduction using my *Decommissioning review* references and give me a Word file in
  Elsevier Harvard style."
- "Edit this paragraph but keep every [@…] marker."
- "Write the related-work section in LaTeX with \\citep from my *Thesis* project, and give me the biblatex file."
- "Does the paper I cite in this sentence really say that?" (reads the paper's full text)

## Where your data is
- **Library:** in your browser, on your computer (the browser's own storage for citrello.app). Download a backup
  file now and then: Settings → Backup file.
- **Cloud copy (if you sign in):** a copy of the library in the EU, so ChatGPT, Claude and Word can use it while
  Citrello isn't open. See the [privacy policy](https://citrello.app/privacy).

**Privacy:** Citrello only goes online to look up references (Crossref, doi.org, the page you add), download
citation styles, reach your Mendeley or Zotero account if you connect them, keep the cloud copy if you sign in, and
count anonymous feature use (turn it off in Settings). There is no other tracking.

## Development
The web app is Citrello's Python running in the browser (Pyodide). `ui.html` is the interface; `app.py` answers its
requests (in the browser through `webapp.py`).
```
pip install python-docx citeproc-py pypdf pybtex pytest playwright
pytest -q                                   # unit tests
python packaging/build_web_check.py         # build the web app into site/public/app
(cd site/public && python -m http.server 8099)   # then open http://localhost:8099/app/
```
The account and connector service is in [`bridge/`](bridge/README.md). It runs on Cloudflare Workers.

## Limits
- **Mac:** the Mac version is a beta for Apple silicon, without the Word tab. Use Documents → Update for Word
  files on a Mac.
- **Some requests need Citrello open:** with Citrello closed, ChatGPT and Claude can search, read, add references by
  DOI and correct or delete them (from the cloud copy); Word documents, styles and checks need the app or
  citrello.app/app open.
- **Footnote styles** (e.g. Chicago notes) are not supported yet.
- **Formatting engine:** the open-source citeproc-py. A few styles may differ in small details from
  Zotero's or Mendeley's output.

## Contributing and licence
Issues and pull requests are welcome: see [CONTRIBUTING.md](CONTRIBUTING.md), which includes the
contributor licence agreement.

Copyright © 2026 Armin Hosseinghorbani. Citrello™ is a trademark of Armin Hosseinghorbani; the AGPL covers
the code, not the name or logo (see [TRADEMARKS.md](TRADEMARKS.md): forks are welcome under their own name).
Citrello is licensed under the
[GNU Affero General Public License v3.0 or later](LICENSE).

**What is not in this repository:** the Citrello browser extension and the server's paid parts (Claude's checks,
payments and the admin dashboard) are developed privately. The extension is free to use from the browsers' stores;
the server here runs without the paid parts (`bridge/src/ai.js`, `billing.js` and `admin.js` are stand-ins). Versions
of them published here before 19 December 2026 remain available under the AGPL. Citation styles are from the
[CSL project](https://citationstyles.org/) (CC BY-SA 3.0).
