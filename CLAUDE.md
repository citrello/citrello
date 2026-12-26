# Citrello: notes for Claude

Citrello (citrello.app) is an open-source (AGPL-3.0-or-later) reference manager built for writing with AI. Owner and sole
maintainer: Armin Hosseinghorbani, a researcher, not a developer: plain language, exact click-by-click steps, the answer first.

This public repository holds the app itself: the library, reference checker, citation styles, LaTeX, research map, connector
and web app. **Everything else is private** (`citrello/citrello-private`, next to this one at `../citrello-private`): the server,
the website's pages, the claim check, Citrello for Word, the browser extension, the plans and the full notes.
**Read `../citrello-private/CLAUDE.md` and `APP.md` there before working here** (add that repository to the session if it's missing).

Rules
- Never copy anything from the private repository here: code, prompts, tests, notes, commit messages. `sources.py`, `supervisor.py`
  and `docconvert.py` are stand-ins; `tests/test_private_parts.py` and `.gitignore` guard the rest.
- The deploy workflows put the private parts in place (`.github/actions/private-parts`) and stop if they can't.
- Never write a bare `@name` in anything posted to GitHub; no model names in commits or code; no user's document or data anywhere.
- Ask Armin before publishing, deleting or emailing. Pushing to `main` is the normal workflow and deploys.
- Test what you build and say what wasn't tested. Never skip a test to get green.

```bash
pip install python-docx citeproc-py pypdf pybtex pytest playwright
pytest -q                                   # unit tests
python packaging/build_web_check.py         # build the web app into site/public/app
```
