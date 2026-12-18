"""A pretend OpenAlex (api.openalex.org) for the research map's tests: a small field of metalens and solar
concentrator papers. answer(url) -> the JSON OpenAlex would give for that request."""
import urllib.parse

T_META = {"id": "https://openalex.org/T1", "display_name": "Metalenses", "score": 0.9,
          "subfield": {"display_name": "Optics"}, "field": {"display_name": "Physics"}}
T_SOLAR = {"id": "https://openalex.org/T2", "display_name": "Solar concentrators", "score": 0.8,
           "subfield": {"display_name": "Energy engineering"}, "field": {"display_name": "Energy"}}


# institutions with their places (OpenAlex takes them from ROR)
INSTS = {"Univ A": ("I1", "GB", "Oxford", 51.75, -1.25), "Univ B": ("I2", "GB", "Cambridge", 52.2, 0.12),
         "Univ C": ("I3", "GB", "London", 51.5, -0.12), "Univ D": ("I4", "GB", "Leeds", 53.8, -1.55),
         "Univ Big": ("I9", "NL", "Delft", 52.0, 4.36), "Univ E": ("I10", "DE", "Berlin", 52.52, 13.4),
         "Univ F": ("I11", "FR", "Paris", 48.85, 2.35), "Univ G": ("I12", "US", "Boston", 42.36, -71.06),
         "Univ E2": ("I13", "CH", "Zurich", 47.37, 8.54)}


def _ins(name):
    i = INSTS[name]
    return {"id": f"https://openalex.org/{i[0]}", "display_name": name, "country_code": i[1]}


def _auth(aid, name, inst, pos):
    return {"author_position": pos, "author": {"id": f"https://openalex.org/{aid}", "display_name": name},
            "institutions": [_ins(inst)], "raw_affiliation_strings": [f"Department of Physics, {inst}"]}


def _work(n, doi, title, topics, authors, year=2024, cited=100, source="Optics Express", retracted=False):
    return {"id": f"https://openalex.org/W{n}", "doi": f"https://doi.org/{doi}", "display_name": title,
            "publication_year": year, "publication_date": f"{year}-06-01", "cited_by_count": cited, "is_retracted": retracted,
            "primary_location": {"source": {"display_name": source}}, "topics": topics, "authorships": authors}


# the library: 6 papers on metalenses, solar concentrators, and both
LIBRARY = [
    _work(1, "10.1/lib1", "Metalens concentrator for photovoltaic cells", [T_META, T_SOLAR],
          [_auth("A1", "Ana Lens", "Univ A", "first"), _auth("A9", "Prof Big", "Univ Big", "last")]),
    _work(2, "10.1/lib2", "Achromatic metalens design", [T_META], [_auth("A1", "Ana Lens", "Univ A", "first")]),
    _work(3, "10.1/lib3", "Concentrator photovoltaic tracking optics", [T_SOLAR], [_auth("A2", "Bo Sun", "Univ B", "first")]),
    _work(4, "10.1/lib4", "Metalens solar concentrator efficiency", [T_META, T_SOLAR],
          [_auth("A2", "Bo Sun", "Univ B", "first"), _auth("A9", "Prof Big", "Univ Big", "last")]),
    _work(5, "10.1/lib5", "Planar optics for solar energy", [T_SOLAR, T_META], [_auth("A3", "Cy Plane", "Univ C", "first")]),
    _work(6, "10.1/lib6", "A retracted metalens paper", [T_META], [_auth("A4", "Di Gone", "Univ D", "first")], retracted=True),
]
# the field now: recent papers by people not in the library (and Prof Big)
FIELD = [
    _work(20 + i, f"10.2/f{i}", t, tp, [_auth(a, n, ins, "first"), _auth("A9", "Prof Big", "Univ Big", "last")], cited=500 - i)
    for i, (t, tp, a, n, ins) in enumerate([
        ("Metalens concentrators for photovoltaic modules", [T_META, T_SOLAR], "A10", "Eve Close", "Univ E"),
        ("Metalens arrays for solar concentration", [T_META, T_SOLAR], "A10", "Eve Close", "Univ E"),
        ("Broadband metalens for concentrator photovoltaics", [T_META, T_SOLAR], "A11", "Fay Near", "Univ F"),
        ("Achromatic metalens imaging", [T_META], "A11", "Fay Near", "Univ F"),
        ("Wireless intelligent surfaces for networks", [T_META], "A12", "Gus Far", "Univ G"),
        ("Wireless reflecting surfaces beamforming", [T_META], "A12", "Gus Far", "Univ G"),
    ])
]
NEW = [_work(40, "10.3/new1", "New metalens concentrator photovoltaic result", [T_META, T_SOLAR],
             [_auth("A10", "Eve Close", "Univ E", "first")], year=2026, cited=0)]
AUTHORS = {
    "A9": {"id": "https://openalex.org/A9", "display_name": "Prof Big", "works_count": 300, "summary_stats": {"h_index": 40},
           "last_known_institutions": [{"display_name": "Univ Big", "country_code": "NL"}], "orcid": ""},
    "A10": {"id": "https://openalex.org/A10", "display_name": "Eve Close", "works_count": 30, "summary_stats": {"h_index": 12},
            "last_known_institutions": [{"display_name": "Univ E", "country_code": "DE"}]},
    "A11": {"id": "https://openalex.org/A11", "display_name": "Fay Near", "works_count": 50, "summary_stats": {"h_index": 18},
            "last_known_institutions": [{"id": "https://openalex.org/I11", "display_name": "Univ F", "country_code": "FR"}]},
    "A12": {"id": "https://openalex.org/A12", "display_name": "Gus Far", "works_count": 40, "summary_stats": {"h_index": 20},
            "last_known_institutions": [{"display_name": "Univ G", "country_code": "US"}]},
}
# each person's latest papers in the field (for where they work now): Eve Close moved from Univ E to Univ E2 and
# her two latest papers say so; Fay Near's papers carry no affiliation (so her profile is used)
LATEST = [
    _work(60, "10.4/l1", "Metalens concentrator outdoor test", [T_META, T_SOLAR],
          [_auth("A10", "Eve Close", "Univ E2", "first"), _auth("A9", "Prof Big", "Univ Big", "last")], year=2026),
    _work(61, "10.4/l2", "Metalens concentrator arrays at scale", [T_META, T_SOLAR],
          [_auth("A10", "Eve Close", "Univ E2", "first"), _auth("A12", "Gus Far", "Univ G", "last")], year=2025),
    _work(62, "10.4/l3", "Metalens concentrators revisited", [T_META, T_SOLAR], [_auth("A10", "Eve Close", "Univ E", "first")], year=2024),
    _work(63, "10.4/l4", "Achromatic metalens arrays", [T_META],
          [{"author_position": "first", "author": {"id": "https://openalex.org/A11", "display_name": "Fay Near"},
            "institutions": [], "raw_affiliation_strings": []}], year=2025),
]
SEEN = []


def answer(url):
    u = urllib.parse.urlsplit(url)
    q = dict(urllib.parse.parse_qsl(u.query))
    SEEN.append((u.path, q))
    f = q.get("filter", "")
    if u.path.endswith("/institutions"):
        if q.get("search"):
            hits = [n for n in INSTS if q["search"].lower() in n.lower()]
        else:
            ids = set(f.split("openalex:")[1].split(",")[0].split("|"))
            hits = [n for n, i in INSTS.items() if i[0] in ids]
        return {"results": [dict(_ins(n), geo={"city": INSTS[n][2], "country_code": INSTS[n][1], "latitude": INSTS[n][3],
                                                "longitude": INSTS[n][4]}) for n in hits]}
    if f.startswith("author.id:"):
        ids = set(f[10:].split(",")[0].split("|"))
        res = [w for w in LATEST + FIELD if any(a["author"]["id"].rsplit("/", 1)[-1] in ids for a in w["authorships"])]
        return {"results": sorted(res, key=lambda w: w["publication_date"], reverse=True)}
    if u.path.endswith("/authors"):
        ids = f.split("openalex:")[1].split(",")[0].split("|")
        return {"results": [AUTHORS[i] for i in ids if i in AUTHORS]}
    if f.startswith("doi:"):
        dois = set(f[4:].split(",")[0].split("|"))
        return {"results": [w for w in LIBRARY if w["doi"].replace("https://doi.org/", "") in dois]}
    if "from_publication_date:2026" in f or (q.get("sort") == "publication_date:desc"):
        return {"results": NEW + [LIBRARY[0]]}
    if "topics.id:" in f:
        want = [t for t in ("T1", "T2") if f"topics.id:{t}" in f or f"|{t}" in f]
        res = [w for w in FIELD + LIBRARY[:2] if all(any(tp["id"].endswith(t) for tp in w["topics"]) for t in want)]
        return {"results": sorted(res, key=lambda w: -w["cited_by_count"])}
    return {"results": []}
