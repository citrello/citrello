# Citrello: what it is and what it does (product sheet for videos and posts)

Last checked against the code and citrello.app: 16 December 2026. When a fact here may have changed (prices,
versions, stores), check citrello.app/pricing or ask Armin before putting it on screen.

## In one line
Citrello (citrello.app, "References, the sweet part.") is a free, open-source reference manager built for writing
with AI: it checks that every citation says what you wrote, and it lets Claude and ChatGPT cite only real papers
from your own library.

- Made by Armin Hosseinghorbani, a researcher, on his own ("I'm a researcher and I built the tool I wished I had").
- Free and open source (AGPL). No ads. Anonymous feature counts only, which people can turn off.
- Brand: cobalt #1d3f8f, lemon #f6d646, leaf #3e7b4f; fonts Gloock (headlines) and Figtree (text); a lemon-slice icon.
  Home page line: "References used to be the bitter end. Now they're dessert."

## Who it's for
PhD and Master's students, researchers and supervisors who write papers and theses in Word or LaTeX/Overleaf, and
who use (or are wary of) ChatGPT and Claude for writing.

## The problems it solves (pains for hooks)
- AI makes up references, or cites a real paper that doesn't say what the sentence claims.
- Citing from the abstract alone; a reviewer or supervisor finds that "the paper doesn't say that".
- Reference lists with mistakes: wrong DOIs, retracted papers, duplicates, references that don't exist, wrong first
  author, missing years, typed lists that break when the style changes.
- Moving from Mendeley/Zotero/EndNote, or a thesis full of hand-typed citations.
- Overleaf Premium is needed for its own Zotero/Mendeley sync.

## Features (what can be shown working)
**Check the claim (the flagship).** For each cited sentence, Claude reads the cited paper's full text and says
whether it supports it: *supports it / partly / contradicts / not found*, with the exact quote from the paper.
"Find another reference that does" suggests a better paper from the library or the web.
- In Citrello (web app, desktop app, Word panel): uses credits (3 credits per paper checked).
- In the person's own Claude or ChatGPT through the connector: free (it uses their AI plan, not credits).

**Check and fix a paper (free, no account).** Drop a Word file or PDF on citrello.app/check: it finds references that
don't exist, retracted papers, wrong DOIs and duplicates, online on Crossref. The paper is checked inside the
browser and never uploaded. In the app, "Fix" makes a corrected copy with live citations in any style.

**Claude and ChatGPT connector.**
- Claude: in Claude's connector directory (Settings → Connectors → Browse connectors → Citrello); works on
  claude.ai, the desktop and phone apps, and Claude Code.
- ChatGPT: a published ChatGPT plugin (Plugins → search "Citrello" → Connect), since 15 Dec 2026. **Works on free
  ChatGPT accounts** (checked 16 Dec 2026).
- The AI can search the library, add references (by DOI, link or reference text, each checked on Crossref), correct
  or delete them, read the papers' full text, check citations, format references in any style, make Word documents
  with live citations, check LaTeX projects, make an arXiv .zip, import from Zotero.
- "Your AI can't make up references": it cites only papers in your library, each checked online.
- Some things work with Citrello closed (search, read, add by DOI, correct, delete, from the cloud copy); Word
  documents, styles and checks need Citrello open (the app or a citrello.app/app tab).

**Library.** Add by DOI, link or pasted reference; one-click import from Zotero (its own database or online),
Mendeley and EndNote; RIS, BibTeX, CSV, CSL-JSON in and out; projects; reliability labels (verified, check, problem,
retracted, preprint); duplicate finding; full texts of papers (text only, never the PDF), found free online
(open access) or added with the browser extension.

**Word.** "Citrello for Word" add-in on Windows, Mac and Word on the web: cite as you write, "Wang et al."
suggestions, reference list, 10,000+ journal styles, switch style in one click. Citations from Zotero, Mendeley,
EndNote, Word's own, or typed by hand become live Citrello citations. A Word tab for the Windows desktop app too.

**LaTeX and Overleaf.** A .bib with stable keys; a private .bib link Overleaf refreshes ("citrello.bib", free Overleaf
plan); check a LaTeX project (missing/unused/duplicate entries, unreliable references); make an arXiv-ready .zip
with the .bbl. New (Dec 2026, extension 1.0.4, being tested): a "Cite" button inside Overleaf's editor.

**Browser extension** (Chrome, Edge; Firefox coming): "Add to Citrello" on any paper's page; takes the paper's text
with the person's own library access; bulk "fetch the missing ones with my access"; a note when you open a paper
that's in your library without its text.

**Where it runs.** citrello.app/app in the browser (nothing to install; works on Mac, Windows, Linux, Chromebook);
desktop app for Windows and Mac (Apple silicon); Word add-in; works offline with the library.

## Prices (citrello.app/pricing; prices include VAT)
| Plan | Price | What |
|---|---|---|
| Free | £0 | Library, Word, Overleaf, 10,000+ styles, check and fix papers, check claims in your own Claude or ChatGPT, **100 credits once** to try checks in Citrello (about 33 papers) |
| Student | £6 a month or £50 a year | 1,000 credits a month (about 330 papers) |
| Researcher | £18 a month or £150 a year | 4,000 credits a month |

Credits: 3 per paper checked, 8 per "find another reference" in the library, 25 per web find. A plan's credits
renew monthly and don't carry over; the 100 free credits don't expire. No credits are taken for checks that fail.
**The 100 free credits are permanent for every account: never call them "limited time" or "today only".**

## Privacy (say it exactly)
- The library and documents stay on the person's computer or in their browser ("Your paper never leaves your
  computer" is true for the free paper check).
- Optional cloud copy (in the EU) only when signed in and switched on, so the AI can reach the library while
  Citrello is closed.
- Claim checks send the cited sentence and short passages of the paper to Claude: so **never say "nothing leaves
  your laptop" in a claim-check video.**

## Numbers
Use only numbers Armin agrees to show. The dashboard (mcp.citrello.app/admin; `curl
https://mcp.citrello.app/admin/stats`) has them; on 16 Dec 2026: about 126 accounts, about 100 active a week,
about 110 connected to Claude or ChatGPT. Never invent "trusted by thousands", "#1" or testimonials.

## Links for end cards and captions
- citrello.app (home), citrello.app/app (open the app), citrello.app/check (check a paper free),
  citrello.app/connect (ChatGPT and Claude), citrello.app/pricing, citrello.app/extension.
- Claude directory: claude.ai/directory/connectors/citrello. GitHub: github.com/citrello/citrello.
- Socials: YouTube channel "citrelloapp"; Armin posts on his own LinkedIn, TikTok and Instagram (link in the
  first comment on LinkedIn).
