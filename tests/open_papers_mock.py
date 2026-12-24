"""Three pretend open-access papers for "Find another reference": OpenAlex's answer, their PDFs (as Citrello's server
hands them over) and Crossref's records. page.route() sends the browser's own requests here."""
import json
import re
import urllib.parse

from test_doccheck import make_pdf

# DOI, title, authors, year, what the paper says, found by the first searches (else only by the later ones)
PAPERS = [
    ("10.5555/open.birds", "Seabird collisions at coastal wind farms", ["Omar Finch"], 2020,
     "Seabirds avoided the turbines in most weather, and collisions were rare at every site we watched.", True),
    ("10.5555/open.cables", "Costs of clearing an offshore site", ["Mia Porter", "Jon Wells"], 2022,
     "Removing the export cables was the largest part of the decommissioning cost at each farm.", False),
]


def _work(p):
    doi, title, authors, year, text, _ = p
    words = {}
    for i, w in enumerate(("This paper is about one matter only. " * 8).split()):
        words.setdefault(w, []).append(i)
    return {"id": "https://openalex.org/W1", "ids": {}, "doi": "https://doi.org/" + doi, "display_name": title, "type": "article",
            "publication_year": year, "is_retracted": False, "biblio": {"volume": "4", "first_page": "10", "last_page": "19"},
            "primary_location": {"source": {"display_name": "Open Energy"}}, "abstract_inverted_index": words,
            "authorships": [{"author": {"display_name": a}} for a in authors]}


def install(page, tmp_path, papers=PAPERS):
    """Returns the requests seen: {"searches": [...], "pdfs": [...]}"""
    seen = {"searches": [], "pdfs": []}
    ok = {"Access-Control-Allow-Origin": "*"}

    def openalex(route):
        q = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(route.request.url).query))
        seen["searches"].append(q.get("search", ""))
        first = re.search("cost", q.get("search", "")) is not None  # the pretend Claude's first two searches
        route.fulfill(status=200, headers=ok, content_type="application/json",
                      body=json.dumps({"results": [_work(p) for p in papers if p[5] == first]}))

    def pdf(route):
        doi = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(route.request.url).query)).get("doi")
        seen["pdfs"].append(doi)
        p = next((p for p in papers if p[0] == doi), None)
        if not p:
            return route.fulfill(status=404, headers=ok, body="{}")
        path = str(tmp_path / (doi.rsplit(".", 1)[1] + ".pdf"))
        make_pdf(path, [[p[1], p[4]] + [f"Other matters, number {i}, are described in this part of the paper." for i in range(30)]])
        route.fulfill(status=200, headers=ok, content_type="application/pdf", path=path)

    def crossref(route):
        doi = urllib.parse.unquote(route.request.url.split("/works/")[-1].split("?")[0]).lower()
        p = next((p for p in papers if p[0] == doi), None)
        if not p:
            return route.fulfill(status=404, headers=ok, body="Resource not found.")
        rec = {"type": "journal-article", "title": [p[1]], "container-title": ["Open Energy"], "DOI": doi, "volume": "4",
               "issue": "2", "page": "10-19", "issued": {"date-parts": [[p[3]]]},
               "author": [{"given": a.split()[0], "family": a.split()[1]} for a in p[2]]}
        route.fulfill(status=200, headers=ok, content_type="application/json", body=json.dumps({"message": rec}))

    page.context.route("https://api.openalex.org/**", openalex)
    page.context.route("**/api/oa-pdf?**", pdf)
    page.context.route("https://api.crossref.org/**", crossref)
    return seen
