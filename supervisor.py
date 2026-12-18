"""
The supervisor (docs/SUPERVISOR_PLAN.md), part 1: paper cards.

A paper card is what Claude notes once from a paper's full text: the question it asks, its method, its main findings
(each with the exact words from the paper), its limitations and keywords. Claude is asked through Citrello's server
(bridge/src/ai.js, paid with credits); this module picks the text that is sent, checks every quote against the
paper's own text (a quote that isn't there is dropped, never shown as a quote) and keeps the card in the library
(item["card"]), so it travels in the cloud copy and the connector can read it.
"""
import re
import unicodedata
from datetime import datetime, timezone

import fulltext
import library

MAX_SEND = 40_000   # characters of a paper sent for its card (title, abstract and the start, then results onwards)
_RESULTS = re.compile(r"^\s*(?:\d+(?:\.\d+)*\.?\s*|[IVX]+\.\s*)?(results|results and discussion|discussion|conclusions?|summary)\b",
                      re.I | re.M)


def card_text(text):
    """The part of a paper's text Claude reads for its card: all of it when short; otherwise the start (title,
    abstract, introduction) and the text from the results or discussion on, where the findings are."""
    text = (text or "").strip()
    if len(text) <= MAX_SEND:
        return text
    head = text[:15_000]
    m = next((m for m in _RESULTS.finditer(text) if m.start() > 6_000), None)
    tail = text[m.start():m.start() + MAX_SEND - len(head)] if m else text[-(MAX_SEND - len(head)):]
    return head + "\n\n[…]\n\n" + tail


def _norm(s):
    """For finding a quote in the text: same letters, whatever the spaces, hyphens at line ends, quotes and dashes."""
    s = unicodedata.normalize("NFKC", s or "").lower()
    s = re.sub(r"-\s*\n\s*", "", s)                      # words split at line ends
    s = s.translate(str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"', "–": "-", "—": "-", "−": "-"}))
    return re.sub(r"[^0-9a-z%]+", " ", s).strip()


def quote_in(quote, text):
    q = _norm(quote)
    return bool(q) and len(q) >= 12 and q in _norm(text)


def inputs(keys, limit=4):
    """[{ref, title, text}] for up to `limit` of these references that have their full text and no card yet."""
    data = library.load()
    out = []
    for key in keys:
        it = library.get(data, key)
        if not it or it.get("card") or not it.get("fulltext"):
            continue
        text = fulltext.read(it)
        if not text:
            continue
        out.append({"ref": it["key"], "title": it["csl"].get("title", ""), "text": card_text(text)})
        if len(out) >= limit:
            break
    return out


def needing(keys=None):
    """Keys of references (these, or the whole library) that have their full text and no card yet."""
    data = library.load()
    wanted = set(keys) if keys else None
    return [it["key"] for it in data["items"]
            if (wanted is None or it["key"] in wanted) and it.get("fulltext") and not it.get("card")]


def _clip(s, n):
    return re.sub(r"\s+", " ", str(s or "")).strip()[:n]


def save(key, card):
    """Check a card's quotes against the paper's text and keep it. Returns the card as kept."""
    data = library.load()
    it = library.get(data, key)
    if not it:
        raise ValueError(f"No reference {key} in the library.")
    text = fulltext.read(it) or ""
    findings = []
    for f in (card.get("findings") or [])[:8]:
        finding, quote = _clip(f.get("finding"), 400), _clip(f.get("quote"), 500)
        if not finding:
            continue
        findings.append({"finding": finding, "quote": quote if quote and quote_in(quote, text) else ""})
    kept = {"question": _clip(card.get("question"), 500), "method": _clip(card.get("method"), 500),
            "findings": findings, "limitations": _clip(card.get("limitations"), 500),
            "keywords": [_clip(k, 40) for k in (card.get("keywords") or [])[:8] if _clip(k, 40)],
            "made": datetime.now(timezone.utc).strftime("%Y-%m-%d")}
    with library.editing() as data:
        it = library.get(data, key)
        if it:
            it["card"] = kept
    return kept
