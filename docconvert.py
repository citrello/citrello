"""
Citrello for Word: turning a document's other citations into Citrello's own.

This is a stand-in. The Word add-in's panel and this module aren't part of this copy: they're developed privately and
put in place when citrello.app is deployed. Everything else (the checker, the web app, the connector) works without them.
"""

WHY = "Citrello for Word isn't part of this copy. Add it at citrello.app/word."


def look(path):
    return {"foreign": False, "own": False}


def _missing(*args, **kwargs):
    raise ValueError(WHY)


make_plan = from_file = retag = convert_ooxml = fixes = notes = add_papers = _missing
