"""
"Your research map": where a researcher's work sits in their field, built from their own library and OpenAlex's
public data (openalex.org: papers, authors, institutions, topics; free and open). No other user's library is used.

From the DOIs in the library it finds the researcher's topics and niche, the authors and labs their work stands on,
active researchers who could be collaborators, supervisors or reviewers (each with the reason), much-cited papers
in their topics that the library lacks, new papers since the last look, retracted papers they cite, and where their
topics get published. It runs where the library is (the browser for the web app, the computer for the desktop app);
only DOIs and topic ids go to OpenAlex. The result is kept in the library (data["research_map"]).
"""
import json
import os
import re
import urllib.parse
import urllib.request
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone

import citrello_core as core
import library

API = os.environ.get("CITRELLO_OPENALEX", "https://api.openalex.org").rstrip("/")
MAILTO = "hello@citrello.app"   # OpenAlex's polite pool: Citrello's address, never the user's
CHUNK = 50                      # DOIs per request


class MapError(Exception):
    pass


def _get(path, params):
    params = dict(params, mailto=MAILTO)
    url = f"{API}/{path}?" + urllib.parse.urlencode(params, safe=":|,")
    req = urllib.request.Request(url, headers={"User-Agent": f"Citrello/{core.VERSION} (https://citrello.app)",
                                               "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=40) as r:
            return json.loads(r.read() or b"{}")
    except Exception as e:  # noqa: BLE001  (offline, rate limit, OpenAlex down): say so plainly
        raise MapError("OpenAlex (the open database of papers the map uses) couldn't be reached. Check your internet "
                       "connection and try again in a minute.") from e


def _short(oa_id):
    return str(oa_id or "").rsplit("/", 1)[-1]


def _doi(w):
    return core.norm_doi(w.get("doi") or "")


WORK_FIELDS = "id,doi,display_name,publication_year,publication_date,cited_by_count,is_retracted,primary_location,authorships,topics"


def _works(filter_, sort=None, per_page=100, articles=False):
    if articles:  # papers only: no datasets, editorials or paratext
        filter_ += ",type:article|review|preprint|book-chapter"
    params = {"filter": filter_, "per-page": per_page, "select": WORK_FIELDS}
    if sort:
        params["sort"] = sort
    return _get("works", params).get("results") or []


def _library_works(dois):
    out = []
    for i in range(0, len(dois), CHUNK):
        out += _works("doi:" + "|".join(dois[i:i + CHUNK]), per_page=CHUNK)
    return out


def _authors(ids):
    out = {}
    ids = [i for i in ids if i]
    for i in range(0, len(ids), CHUNK):
        for a in _get("authors", {"filter": "openalex:" + "|".join(ids[i:i + CHUNK]), "per-page": CHUNK}).get("results") or []:
            out[_short(a.get("id"))] = a
    return out


def _inst(a):
    """An author's institution: their latest known one, else the one on a paper."""
    lk = (a.get("last_known_institutions") or [{}])[0] if isinstance(a, dict) else {}
    return {"name": lk.get("display_name", ""), "country": lk.get("country_code", "")}


def _source(w):
    s = ((w.get("primary_location") or {}).get("source") or {})
    return s.get("display_name") or ""


STOP = set("a an the of and in on for with to by from at as is are be via using based its their into under over".split())


def _title_words(t):
    return [w for w in re.findall(r"[a-z][a-z0-9-]{3,}", re.sub(r"<[^>]+>", " ", str(t or "")).lower()) if w not in STOP]


def _paper(w, reason=""):
    first = next((a.get("author", {}).get("display_name") for a in w.get("authorships") or []), "") or ""
    return {"title": w.get("display_name") or "", "year": w.get("publication_year"), "doi": _doi(w),
            "venue": _source(w), "cited_by": w.get("cited_by_count") or 0, "first_author": first,
            "openalex": w.get("id") or "", "reason": reason}


def build(data=None, today=None):
    """The research map for the library (data, or the saved library). Raises MapError (too few papers, offline)."""
    data = data or library.load()
    today = today or date.today()
    dois = sorted({core.norm_doi(it["csl"].get("DOI") or "") for it in data["items"]} - {""})
    if len(dois) < 5:
        raise MapError("The map needs at least 5 papers with a DOI in your library.")
    mine = _library_works(dois)
    if len(mine) < 3:
        raise MapError("OpenAlex doesn't know enough of your papers yet to map your field.")
    in_library = {_doi(w) for w in mine} | set(dois)

    # 1. topics and niche: each paper's topics, weighted by how sure OpenAlex is
    topic_w, topic_info, pair = Counter(), {}, Counter()
    for w in mine:
        ts = [t for t in (w.get("topics") or [])[:3] if t.get("id")]
        for t in ts:
            tid = _short(t["id"])
            topic_w[tid] += float(t.get("score") or 0.5)
            topic_info[tid] = {"id": tid, "name": t.get("display_name", ""),
                               "subfield": (t.get("subfield") or {}).get("display_name", ""),
                               "field": (t.get("field") or {}).get("display_name", "")}
        names = sorted({_short(t["id"]) for t in ts})
        for i in range(len(names)):
            for j in range(i + 1, len(names)):
                pair[(names[i], names[j])] += 1
    top = [tid for tid, _ in topic_w.most_common(8)]
    total = sum(topic_w.values()) or 1
    topics = [dict(topic_info[t], share=round(100 * topic_w[t] / total)) for t in top]
    main = top[:3]
    # the niche: the two main topics from different subfields that most often meet in the same paper
    niche = None
    for (a, b), n in pair.most_common():
        if a in main and b in main and topic_info[a]["subfield"] != topic_info[b]["subfield"]:
            niche = {"topics": [topic_info[a]["name"], topic_info[b]["name"]], "papers": n}
            break
    if not niche and len(main) >= 2:
        niche = {"topics": [topic_info[main[0]]["name"], topic_info[main[1]]["name"]], "papers": 0}

    # 2. the authors and labs the library stands on
    lib_auth, lib_auth_name, lib_inst = Counter(), {}, Counter()
    for w in mine:
        for au in w.get("authorships") or []:
            aid = _short((au.get("author") or {}).get("id"))
            if not aid:
                continue
            lib_auth[aid] += 1
            lib_auth_name[aid] = (au.get("author") or {}).get("display_name", "")
            for ins in au.get("institutions") or []:
                if ins.get("display_name"):
                    lib_inst[ins["display_name"]] += 1
    key_authors = [{"id": a, "name": lib_auth_name[a], "in_library": n} for a, n in lib_auth.most_common(12) if n >= 2]
    labs = [{"name": n, "papers": c} for n, c in lib_inst.most_common(10) if c >= 2]

    # 3. the field now: the most cited papers of the last 3 years in the main topics, and where they meet
    since = (today - timedelta(days=3 * 365)).isoformat()
    recent, seen = [], set()
    for tid in main:
        for w in _works(f"topics.id:{tid},from_publication_date:{since}", sort="cited_by_count:desc", articles=True):
            if w.get("id") not in seen:
                seen.add(w.get("id")); recent.append((w, {tid}))
            else:
                next(r for r in recent if r[0].get("id") == w.get("id"))[1].add(tid)
    both = set()
    if len(main) >= 2:
        for w in _works(f"topics.id:{main[0]},topics.id:{main[1]},from_publication_date:{since}", sort="cited_by_count:desc", per_page=50, articles=True):
            both.add(w.get("id"))
            if w.get("id") not in seen:
                seen.add(w.get("id")); recent.append((w, {main[0], main[1]}))

    stat = defaultdict(lambda: {"papers": 0, "last": 0, "both": 0, "topics": set(), "titles": [], "name": "", "inst": ""})
    venues = Counter()
    for w, tids in recent:
        if _source(w):
            venues[_source(w)] += 1
        auths = w.get("authorships") or []
        for k, au in enumerate(auths):
            aid = _short((au.get("author") or {}).get("id"))
            if not aid:
                continue
            s = stat[aid]
            s["papers"] += 1
            s["last"] += 1 if (au.get("author_position") == "last" or (k == len(auths) - 1 and len(auths) > 1)) else 0
            s["both"] += 1 if w.get("id") in both else 0
            s["topics"] |= tids
            s["name"] = (au.get("author") or {}).get("display_name", "")
            s["inst"] = s["inst"] or next((i.get("display_name", "") for i in au.get("institutions") or []), "")
            if len(s["titles"]) < 3:
                s["titles"].append(w.get("display_name") or "")
    for w in mine:
        if _source(w):
            venues[_source(w)] += 1

    # how close someone's recent papers are to the library: the share of their title words that are the library's
    # own distinctive words (OpenAlex topics are broad; the titles say what exactly people work on)
    vocab = Counter(wd for w in mine for wd in set(_title_words(w.get("display_name"))))
    def close(a):
        words = [wd for t in stat[a]["titles"] for wd in _title_words(t)]
        return sum(min(vocab[wd], 3) for wd in words) / (3 * len(words)) if words else 0
    for a in stat:
        stat[a]["close"] = close(a)
    # people: the details of the most active and closest ones (h-index, latest institution)
    score = lambda a: stat[a]["close"] * 10 + stat[a]["both"] * 2 + min(stat[a]["papers"], 6) + len(stat[a]["topics"])  # noqa: E731
    active = sorted((a for a in stat if stat[a]["papers"] >= 2), key=score, reverse=True)[:60]
    info = _authors(active) if active else {}
    tname = lambda tids: " and ".join(topic_info[t]["name"] for t in main if t in tids)  # noqa: E731

    def person(a, reason):
        d, s = info.get(a, {}), stat[a]
        inst = _inst(d)
        return {"id": a, "name": d.get("display_name") or s["name"], "institution": inst["name"] or s["inst"],
                "country": inst["country"], "h_index": (d.get("summary_stats") or {}).get("h_index"),
                "works": d.get("works_count"), "orcid": d.get("orcid") or "", "openalex": f"https://openalex.org/{a}",
                "in_library": lib_auth.get(a, 0), "recent_papers": s["papers"], "reason": reason, "example": (s["titles"] or [""])[0]}

    def prolific(a):  # thousands of papers: a huge consortium or an unusual output; less useful as a contact
        return (info.get(a, {}).get("works_count") or 0) > 1500
    collaborators = []
    for a in sorted(active, key=lambda a: score(a) - (5 if prolific(a) else 0), reverse=True):
        s = stat[a]
        if len(collaborators) >= 10:
            break
        why = (f"{s['both']} recent paper{'s' if s['both'] != 1 else ''} combining {tname(set(main[:2]))}" if s["both"]
               else f"{s['papers']} much-cited papers since {since[:4]} on {tname(s['topics'])}")
        why += f"; you cite {lib_auth[a]} of their papers" if lib_auth.get(a) else "; not in your library yet"
        collaborators.append(person(a, why + "."))

    supervisors = []
    for a in sorted(active, key=lambda a: score(a) + stat[a]["last"] * 2 + min((info.get(a, {}).get("summary_stats") or {}).get("h_index") or 0, 80) / 20, reverse=True):
        s, h = stat[a], (info.get(a, {}).get("summary_stats") or {}).get("h_index") or 0
        if s["last"] < 2 or h < 15:
            continue
        supervisors.append(person(a, f"Leads a group (last author on {s['last']} recent papers on {tname(s['topics'])}), "
                                     f"h-index {h}" + (f"; you cite {lib_auth[a]} of their papers." if lib_auth.get(a) else ".")))
        if len(supervisors) >= 8:
            break

    reviewers, insts = [], set()
    for a in sorted(active, key=score, reverse=True):
        p = person(a, "")
        if p["institution"] in insts or (p["h_index"] or 0) < 8:
            continue
        insts.add(p["institution"])
        p["reason"] = f"{stat[a]['papers']} recent papers on {tname(stat[a]['topics'])}" + (
            ", including your niche" if stat[a]["both"] else "") + "."
        reviewers.append(p)
        if len(reviewers) >= 10:
            break

    # the map's people (globe and constellation): everyone above plus the most active others, with how close each one
    # is to the library (heat), their career stage, where they work now (from their latest papers) and who wrote with whom
    roles = defaultdict(list)
    for role, lst in (("collaborator", collaborators), ("supervisor", supervisors), ("reviewer", reviewers)):
        for p in lst:
            roles[p["id"]].append(role)
    for a in active:
        if lib_auth.get(a):
            roles[a].append("cited")
    chosen = [a for a in active if roles.get(a)] + [a for a in active if not roles.get(a)]
    chosen = chosen[:max(40, len([a for a in active if roles.get(a)]))]
    top_close = max([stat[a]["close"] for a in chosen] + [0.01])
    reasons = {p["id"]: {} for p in collaborators + supervisors + reviewers}
    for role, lst in (("collaborator", collaborators), ("supervisor", supervisors), ("reviewer", reviewers)):
        for p in lst:
            reasons[p["id"]][role] = p["reason"]
    located, pair_works = _locate(chosen, main, since, info)
    people = []
    for a in chosen:
        s, d = stat[a], info.get(a, {})
        h = (d.get("summary_stats") or {}).get("h_index") or 0
        heat = 0.7 * min(1, s["close"] / top_close) + (0.2 if s["both"] else 0) + (0.1 if lib_auth.get(a) else 0)
        stage = ("leader" if s["last"] / max(1, s["papers"]) >= 0.4 and h >= 15 else
                 "established" if h >= 20 else "early")
        p = person(a, "")
        p.update(roles=roles.get(a) or ["field"], reasons=reasons.get(a, {}), heat=round(min(1, heat), 3), stage=stage,
                 topics=[topic_info[t]["name"] for t in main if t in s["topics"]], niche=bool(s["both"]),
                 last_author=s["last"], titles=s["titles"])
        p.update(located.get(a) or {})
        people.append(p)
    ids = {p["id"] for p in people}
    # each work once: recent works may also be among the located ones
    pairs = Counter()
    for w in {w.get("id"): w for w in list(pair_works.values()) + [w for w, _ in recent]}.values():
        au = sorted({_short((x.get("author") or {}).get("id")) for x in w.get("authorships") or []} & ids)
        for i in range(len(au)):
            for j in range(i + 1, len(au)):
                pairs[(au[i], au[j])] += 1
    edges = [{"a": a, "b": b, "papers": n} for (a, b), n in pairs.most_common(150)]

    # 4. papers: much cited in the main topics but not in the library; new ones since the last look
    missing, have = [], set(in_library)
    decade = (today - timedelta(days=10 * 365)).isoformat()
    for tid in main:
        for w in _works(f"topics.id:{tid},from_publication_date:{decade}", sort="cited_by_count:desc", per_page=50, articles=True):
            if _doi(w) and _doi(w) not in have:
                have.add(_doi(w))
                missing.append(_paper(w, f"Cited {w.get('cited_by_count') or 0:,} times; on {topic_info[tid]['name']}."))
    # the ones closest to the library's own subject first (topics are broad), then the most cited
    near = lambda p: sum(min(vocab[wd], 3) for wd in _title_words(p["title"])) / (3 * max(1, len(_title_words(p["title"]))))  # noqa: E731
    missing.sort(key=lambda p: -(near(p) * 2 + min(p["cited_by"], 5000) / 5000))
    last = (data.get("research_map") or {}).get("made", "")[:10]
    news_from = max(last, (today - timedelta(days=30)).isoformat()) if last else (today - timedelta(days=30)).isoformat()
    new_papers = []
    if main:
        for w in _works(f"topics.id:{'|'.join(main)},from_publication_date:{news_from}", sort="publication_date:desc", per_page=50, articles=True):
            if _doi(w) not in in_library:
                new_papers.append(_paper(w, f"New, {w.get('publication_date') or ''}."))
    new_papers.sort(key=lambda p: -sum(min(vocab[wd], 3) for wd in _title_words(p["title"])))
    retracted = [_paper(w, "Retracted: check where you cite it.") for w in mine if w.get("is_retracted")]

    return {
        "made": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "papers_mapped": len(mine), "papers_with_doi": len(dois),
        "topics": topics, "niche": niche, "key_authors": key_authors, "labs": labs,
        "collaborators": collaborators, "supervisors": supervisors, "reviewers": reviewers,
        "missing": missing[:15], "new_papers": new_papers[:15], "news_since": news_from, "retracted": retracted,
        "venues": [{"name": n, "papers": c} for n, c in venues.most_common(10)],
        "people": people, "edges": edges,
    }


def _locate(ids, main, since, info):
    """Where each person works now, from the institutions on their latest papers in the library's topics (not a
    profile page): the most common one on their 5 latest papers. Notes other places that appear twice or more
    ("also at"), a recent move (the 2 latest papers agree on another place), and when the papers disagree. Falls back
    to OpenAlex's profile (its latest known institution). Coordinates come from the institution's record (ROR).
    Returns ({id: location fields}, {work id: work}) - the works also show who wrote with whom."""
    per, works = defaultdict(list), {}
    for i in range(0, len(ids), 25):
        chunk = ids[i:i + 25]
        f = f"author.id:{'|'.join(chunk)},from_publication_date:{since}"
        if main:
            f += f",topics.id:{'|'.join(main)}"
        for w in _works(f, sort="publication_date:desc", per_page=200, articles=True):
            works[w.get("id")] = w
            for au in w.get("authorships") or []:
                aid = _short((au.get("author") or {}).get("id"))
                if aid in chunk:
                    insts = [x for x in au.get("institutions") or [] if x.get("id")]
                    raw = [r for r in au.get("raw_affiliation_strings") or [] if r]
                    if insts or raw:
                        per[aid].append({"date": w.get("publication_date") or str(w.get("publication_year") or ""),
                                         "insts": insts, "raw": raw, "title": w.get("display_name") or "", "doi": _doi(w)})
    out, need = {}, set()
    for a in ids:
        papers = sorted(per.get(a, []), key=lambda p: p["date"], reverse=True)[:5]
        counts, names = Counter(), {}
        for p in papers:
            for x in {_short(x["id"]): x for x in p["insts"]}.values():
                counts[_short(x["id"])] += 1
                names[_short(x["id"])] = x
        loc = {"place_from": "", "also_at": [], "moved": False, "uncertain": False, "evidence": None}
        if counts:
            # ties go to the place on the latest paper
            order = [_short(x["id"]) for p in papers for x in p["insts"]]
            best = max(counts, key=lambda k: (counts[k], -order.index(k)))
            latest2 = [{_short(x["id"]) for x in p["insts"]} for p in papers[:2]]
            if len(latest2) == 2 and (latest2[0] & latest2[1]) and best not in latest2[0]:
                best = sorted(latest2[0] & latest2[1])[0]
                loc["moved"] = True
            loc.update(inst_id=best, institution=names[best].get("display_name", ""),
                       country=names[best].get("country_code", ""), place_from="papers",
                       uncertain=counts[best] / len(papers) < 0.4,
                       also_at=[names[k].get("display_name", "") for k, n in counts.most_common() if k != best and n >= 2][:3])
            ev = next((p for p in papers if best in {_short(x["id"]) for x in p["insts"]}), papers[0])
            loc["evidence"] = {"date": ev["date"], "title": ev["title"], "doi": ev["doi"],
                               "affiliation": _matching(ev["raw"], loc["institution"])}
        else:
            lk = ((info.get(a) or {}).get("last_known_institutions") or [{}])[0]
            if lk.get("id"):
                loc.update(inst_id=_short(lk["id"]), institution=lk.get("display_name", ""),
                           country=lk.get("country_code", ""), place_from="profile")
        if loc.get("inst_id"):
            need.add(loc["inst_id"])
        out[a] = loc
    geo = {}
    need = sorted(need)
    for i in range(0, len(need), CHUNK):
        for ins in _get("institutions", {"filter": "openalex:" + "|".join(need[i:i + CHUNK]), "per-page": CHUNK,
                                         "select": "id,display_name,country_code,geo"}).get("results") or []:
            geo[_short(ins.get("id"))] = ins.get("geo") or {}
    for a, loc in out.items():
        g = geo.get(loc.get("inst_id"), {})
        if g.get("latitude") is not None and g.get("longitude") is not None:
            loc.update(lat=round(g["latitude"], 3), lon=round(g["longitude"], 3), city=g.get("city") or "",
                       country=loc.get("country") or g.get("country_code") or "")
    return out, works


def _matching(raws, name):
    """The paper's affiliation line that names this institution (a paper can list several places), or ""."""
    words = {w for w in re.findall(r"[a-z]{4,}", name.lower()) if w not in ("university", "institute", "national", "college")}
    best = max(raws, key=lambda r: len(words & set(re.findall(r"[a-z]{4,}", r.lower()))), default="")
    return best if best and (not words or words & set(re.findall(r"[a-z]{4,}", best.lower()))) else ""


def find_institutions(q):
    """Institutions matching a name (for "Where are you?" on the map)."""
    res = _get("institutions", {"search": q, "per-page": 8, "select": "id,display_name,country_code,geo"}).get("results") or []
    return [{"id": _short(i.get("id")), "name": i.get("display_name", ""), "country": i.get("country_code", ""),
             "city": (i.get("geo") or {}).get("city") or "", "lat": (i.get("geo") or {}).get("latitude"),
             "lon": (i.get("geo") or {}).get("longitude")} for i in res if (i.get("geo") or {}).get("latitude") is not None]


def set_me(me):
    """The user's own place on the map: {institution, city, country, lat, lon} or {"person": id} ("This is me"),
    or None to clear. Kept in the library, never sent anywhere."""
    with library.editing() as data:
        if me:
            data["research_map_me"] = {k: me.get(k) for k in ("institution", "city", "country", "lat", "lon", "person") if me.get(k) is not None}
        else:
            data.pop("research_map_me", None)
        return data.get("research_map_me")


def me():
    return library.load().get("research_map_me")


def build_and_save():
    m = build()
    with library.editing() as data:
        data["research_map"] = m
    return m


def saved():
    return library.load().get("research_map")
