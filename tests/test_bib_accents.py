"""Accents in .bib files: every way LaTeX writes them gives the real letter, and a second import repairs names that an
older version spoiled."""
import pytest

import library


def one(author, title="T", extra=""):
    return library.parse_bibtex("@article{k, author = %s, title = {%s}%s}" % (author, title, extra))[0]


@pytest.mark.parametrize("tex, name", [
    (r'M{\"u}ller', "Müller"), (r'M\"{u}ller', "Müller"), (r'M\"uller', "Müller"), (r'{M{\"u}ller}', "Müller"),
    (r'M{\"{u}}ller', "Müller"), ("Müller", "Müller"), (r"{\"O}zt{\"u}rk", "Öztürk"), (r"Garc{\'\i}a", "García"),
    (r"Garc\'{\i}a", "García"), (r"Garc{\'{\i}}a", "García"), (r"Garc\'ia", "García"), (r"Dvo{\v{r}}{\'a}k", "Dvořák"),
    (r"Dvo\v{r}\'ak", "Dvořák"), (r"Milo{\v s}", "Miloš"), (r"Fran{\c c}ois", "François"), (r"Fran\c{c}ois", "François"),
    (r"{\O}stergaard", "Østergaard"), (r"\O stergaard", "Østergaard"), (r"Wa{\l}{\k e}sa", "Wałęsa"), (r"Erd{\H o}s", "Erdős"),
    (r"{\AA}str{\"o}m", "Åström"), (r"Stra{\ss}e", "Straße"), (r"Yıld{\i}z", "Yıldız"), (r"{\c S}ahin", "Şahin"),
    (r"Nguy{\~{\^e}}n", "Nguyễn"), (r"{\'E}cole", "École"), (r"O'Brien", "O'Brien"), (r"Krist{\'o}f", "Kristóf"),
])
def test_accents_in_names(tex, name):
    for author in ("{%s, Eva}" % tex, '"%s, Eva"' % tex if r'\"' not in tex or "{" in tex else "{%s, Eva}" % tex, "{Eva %s}" % tex):
        assert one(author)["author"] == [{"family": name, "given": "Eva"}], author


def test_titles_formulas_and_links():
    c = one("{A, B}", r"The {\em Schr{\"o}dinger} equation: 50\% \& \emph{more}, CO$_2$ and $\alpha$ at {\textmu} 5--10",
            r", url = {https://x.org/~me/a\_b--c}, doi = {10.1000/a\_b}")
    assert c["title"] == "The Schrödinger equation: 50% & more, CO$_2$ and $\\alpha$ at textmu 5–10"
    assert c["URL"] == "https://x.org/~me/a_b--c" and c["DOI"] == "10.1000/a_b"


def test_importing_again_brings_the_accents_back(tmp_path, monkeypatch):
    monkeypatch.setenv("CITRELLO_HOME", str(tmp_path))
    old = [[{"family": 'M"uller', "given": "Eva"}, {"family": "Garc'\\ia", "given": "Jos"}], [{"family": "Muller", "given": "Eva"}]]
    library.import_items([{"type": "article-journal", "title": f"Paper number {i} about wind", "DOI": f"10.1000/{i}", "author": a}
                          for i, a in enumerate(old + [old[1]])])
    with library.editing() as data:
        data["items"][2]["hand_fields"] = ["author"]                                    # typed by the person: stays
    new = [r"M{\"u}ller, Eva and Garc{\'\i}a, Jos", r"M{\"u}ller, Eva", r"M{\"u}ller, Eva"]
    bib = "".join("@article{k%d, author = {%s}, title = {Paper number %d about wind}, doi = {10.1000/%d}}\n" % (i, a, i, i) for i, a in enumerate(new))
    assert library.import_items(library.parse_bibtex(bib)) == (0, 3)
    assert [[p["family"] for p in it["csl"]["author"]] for it in library.load()["items"]] == [["Müller", "García"], ["Müller"], ["Muller"]]
    library.import_items([{"type": "article-journal", "title": "Paper number 1 about wind", "DOI": "10.1000/1", "author": old[1]}])
    assert library.load()["items"][1]["csl"]["author"][0]["family"] == "Müller"         # never the other way
