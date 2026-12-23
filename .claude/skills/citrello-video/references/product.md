# Citrello: what it is and what it does (product sheet for videos and posts)

Last checked against the code and citrello.app: 23 December 2026. When a fact here may have changed (prices,
versions, stores), check citrello.app/pricing or ask Armin before putting it on screen.

## In one line
Citrello (citrello.app, "References, the sweet part.") is a free, open-source reference manager built for writing
with AI: it checks that every citation says what you wrote, and it lets Claude and ChatGPT cite only real papers
from your own library.

- Made by Armin Hosseinghorbani, a researcher, on his own ("I'm a researcher and I built the tool I wished I had").
- Free and open source (AGPL). No ads. Anonymous feature counts only, which people can turn off.
- Brand: cobalt #1d3f8f, lemon #f6d646, leaf #3e7b4f; fonts Gloock (headlines) and Figtree (text); a lemon-slice icon.
  Home page line: "References used to be the bitter end. Now they're dessert."

**It is a web app: nothing to install** (Mac, Windows, Linux, Chromebook). The old desktop app is no longer offered: never
show it, its Word tab, or citrello.app/download.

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
- In Citrello (web app, Word panel): one click per claim, steps shown while it runs, then the verdict and the paper's own
  words. 3 credits per paper. "Find another reference" (8 credits in the library, 25 on the web), then "Use this instead" or
  "Add to this citation".
- In the person's own Claude or ChatGPT through the connector: free (it uses their AI plan, not credits).
- It needs the paper's full text: free ones are fetched in the background; for the rest, the extension or their own PDF.

**Check and fix a paper (free).** Drop a Word file or PDF on citrello.app/check without an account: up to 10 problems are shown,
and the results go along into the app, without checking again. In the app, results are grouped: Not found anywhere, Retracted,
Wrong DOI, Found by title, Details differ, Listed twice, Correction published, Missing details, Preprint or web page. "Citrello
can fix N of these for you" makes a corrected copy with live citations in any style. The paper is read in the browser and
never uploaded; the references' details are looked up on Crossref and doi.org.

**Home.** Drop a paper; what Citrello can do, in a plain grid (two are Claude's); your setup and library at the right; recent
documents; how-to guides. Sign-up: Google or an email code, 100 free credits, or "Just looking?" without an account. Signing out
saves the library to the account's cloud copy and clears it from that browser; signing in brings it back.

**Research map.** From the papers in the library and public data (OpenAlex): the topics and the niche, people closest to the work
on a globe, as a constellation or a list (possible collaborators, supervisors, reviewers, with the reason for each), much-cited papers
that are missing, new papers, retracted papers cited, journals. Real people appear on it: show Armin's own map, and zoom
where he is happy to.

**Paper cards.** Question, method, findings with quotes, limitations, written by Claude for 1 credit a paper.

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
  documents, styles and checks need a citrello.app/app tab open.

**Library.** Add by DOI, link or pasted reference; import from Zotero (through the extension, or a file),
Mendeley and EndNote; RIS, BibTeX, CSV, CSL-JSON in and out; projects; reliability labels (verified, check, problem,
retracted, preprint); duplicate finding; full texts of papers (text only, never the PDF), found free online
(open access) or added with the browser extension.

**Word: "Citrello for Word", in Microsoft's add-in store since December 2026.** Word on Windows, Mac and the web: Home > Add-ins > More
Add-ins, search Citrello, Add. The panel: search and press Cite; write "Wang et al." and it offers the paper; click a
citation to see its papers, check the claim or find another; reference list; 10,000+ styles. Opening any
document (its citations made with any program, or typed) checks it and shows what Citrello can fix (one button, changes
tracked), what needs the person, and what else they can do. Nothing changes without a click, and the library only
changes with "Save its papers". A reviewer can check the claims of somebody else's paper with neither changing. Don't
say "bring it into Citrello" (it sounds like adding to the library). **Never name the program that made the citations.** "Try it with sample papers" works without an account.
- "The store is blocked": it's because of the university email used in Word. Switch Word to a personal email (File > Account), tick
  optional connected experiences in the privacy settings, close Word and open it again. Or use Word on the web with a personal account.

**LaTeX and Overleaf.** A .bib with stable keys; a private .bib link Overleaf refreshes ("citrello.bib", free Overleaf
plan); check a LaTeX project (missing/unused/duplicate entries, unreliable references); make an arXiv-ready .zip
with the .bbl. With the extension, a "Cite" button inside Overleaf's editor.

**Browser extension** (Chrome, Edge; Firefox coming): "Add to Citrello" on any paper's page; takes the paper's text
with the person's own library access; bulk "fetch the missing ones with my access"; a note when you open a paper
that's in your library without its text.

**Where it runs.** citrello.app/app in the browser, the Word add-in, the extension, and Claude and ChatGPT.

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
- Documents stay in the person's browser ("Your paper never leaves your
  computer" is true for the free paper check).
- The library is in the browser; when signed in, also in the account's cloud copy (in the EU), so Word, Claude and ChatGPT can reach
  it. So don't say "your library never leaves your computer" in a video that shows someone signed in.
- Claim checks send the cited sentence and short passages of the paper to Claude: so **never say "nothing leaves
  your laptop" in a claim-check video.**

## Numbers
Use only numbers Armin agrees to show. The dashboard (mcp.citrello.app/admin; `curl
https://mcp.citrello.app/admin/stats`) has them; ask it for today's. Never invent "trusted by thousands", "#1" or testimonials.

## Links for end cards and captions
- citrello.app (home), citrello.app/app (open the app), citrello.app/check (check a paper free),
  citrello.app/connect (ChatGPT and Claude), citrello.app/pricing, citrello.app/extension.
- Claude directory: claude.ai/directory/connectors/citrello. GitHub: github.com/citrello/citrello.
- Socials: YouTube channel "citrelloapp"; Armin posts on his own LinkedIn, TikTok and Instagram (link in the
  first comment on LinkedIn).

## Don't show or say (out of date, or not true)
- The desktop app, its download page, a "Word tab", or "the app running on your computer" (a few lines on /connect and
  /overleaf still say so: zoom past them).
- "The AI can't be wrong": Claude gives a verdict with a quote, and the person decides.
