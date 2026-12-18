# The supervisor: paper cards, topic maps and "Ask your library"

Plan agreed with Armin, 18 December 2026. Step 1 of the "supervisor" idea: an agent that knows the researcher's field
from the papers in their own library. Later steps (OpenAlex abstracts to recommend papers they don't have; a shared
store of open-access texts) are not part of this plan. Other users' paywalled texts are never used (licences and
the privacy promise: see the conversation of 18 Dec).

## What the person gets
1. **Paper cards.** For each paper with its full text: the question it asks, the method, the main findings with
   their numbers, limitations, each finding with the exact quote from the paper. Shown in the reference's detail
   panel. Made once per paper.
2. **A topic map per project.** From the cards of a project's papers: the main themes, where papers agree, where
   they contradict each other (with both quotes), the methods used, key numbers side by side, and open questions
   nobody in the project answers. A "Topic map" view of the project.
3. **Ask your library.** A question box on the project (and the whole library): the answer comes only from the
   person's papers, every statement with `[@Key]` and a quote; it says plainly when the papers don't cover it.
4. **Through their own ChatGPT or Claude (free):** the connector reads the cards and the map, so the person's AI
   can answer overview questions on their own plan.

## How it works (same shape as claim checks)
The app (web, desktop, Word) picks the text on the person's side and sends it to the bridge; the bridge calls
Claude, charges credits, returns the answer and keeps nothing. Results are stored in the person's library (so they
travel in the cloud copy and the connector can read them).

| Step | Where | Model | Credits | Our cost (approx.) |
|---|---|---|---|---|
| Card | `POST /api/ai/card` (bridge/src/ai.js): up to ~40,000 characters of the paper (title, abstract, results, conclusions first) | Haiku 5.5 | 1 per paper | ~$0.002–0.005 |
| Topic map | `POST /api/ai/map`: the project's cards (compact) | Sonnet 5.5 | 50 per map | ~$0.30–0.50 |
| Question | `POST /api/ai/ask`: the map + the best passages of the project's papers (fulltext.passages) | Sonnet 5.5, map cached | 5 per question | ~$0.02–0.05 |

Credits are the existing ones (`COST` in bridge/src/credits.js); free accounts' 100 credits are enough to try it on
a small project. One Student month (1,000 credits) ≈ a 300-paper library's cards + 2 maps + 100+ questions.

**Quotes are checked on the person's side:** every quote Claude gives must be found in the paper's text (allowing
spaces and hyphens to differ); one that isn't is dropped or marked "not found in the text", never shown as a quote.

## Where things go in the code
- `bridge/src/ai.js`: `card()`, `map()`, `ask()` with JSON schemas (like `judge()`); `credits.COST` gets `card: 1,
  map: 50, ask: 5`; `countClaude` as now. Prompt caching for the map in `ask()`.
- `supervisor.py` (new): pick a paper's text for its card; check quotes; build the map's input from cards; pick
  passages for a question; store `item["card"]` and `data["maps"][project]` with the date and the papers it covers
  (so the app can say "3 papers added since the map was made: update it").
- `app.py`: `/api/supervisor/cards` (which papers need one, then one batch at a time), `/api/supervisor/map`,
  `/api/supervisor/ask`; the page calls the bridge like `aiJudgeAll` does.
- `ui.html`: a card section in the reference detail; a "Topic map" view for a project with "Make cards for N papers
  (N credits)" and "Make the map (50 credits)"; the question box with answers that link to the papers and quotes.
- `mcp_server.py` + `bridge/src/offline.js`: `get_reference` and `read_paper` include the card; a new tool
  `topic_map` (a project's map); instructions tell the AI to start from the map for overview questions.
- `usage.py` / `bridge/src/features.js`: `card_make`, `topic_map`, `library_ask`.
- Dashboard: Claude's estimated cost uses today's prices per model (it still uses older Sonnet prices).
- Privacy page and the first-use note: cards, maps and questions send paper text to Claude (Anthropic), like claim
  checks; nothing is kept by Citrello's server.

## Tests
Unit tests for text picking, quote checking and storing (pretend Claude answers); the bridge's new endpoints with the
pretend Claude API (tests/anthropic_mock.py) and credits charged/refunded; an e2e scenario in the web app: make cards
for a small project, make its map, ask a question, see quotes that open the paper; the connector reading the map.

## Order of work (about 2–3 days)
1. Cards (bridge, app, detail panel, connector) and quote checking. **Done 18 Dec 2026.**
2. Topic map and its view.
3. Ask your library.
4. Connector tool `topic_map`, feature counts, dashboard cost fix, privacy text.
