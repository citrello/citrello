"""
Checking claims against the cited papers, and finding another reference.

This is a stand-in. That part of Citrello is developed privately and put in place when citrello.app is deployed.
Everything else (the library, the checker, citation styles, LaTeX, the connector, the web app) works without it.
"""

WHY = "The claim check isn't part of this copy. It's in the web app at citrello.app/app."


def _missing(*args, **kwargs):
    raise ValueError(WHY)


check = ai_items = library_candidates = open_candidates = open_read = open_keep = word_paper_text = word_texts = word_claim_item = _missing
