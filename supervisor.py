"""
Paper cards: a paper's question, method and findings.

This is a stand-in. That part of Citrello is developed privately and put in place when citrello.app is deployed.
Everything else (the library, the checker, citation styles, LaTeX, the connector, the web app) works without it.
"""

WHY = "Making paper cards isn't part of this copy. It's in the web app at citrello.app/app."


def _missing(*args, **kwargs):
    raise ValueError(WHY)


def needing(keys=None):
    return []


def inputs(keys, limit=4):
    return []


save = _missing
