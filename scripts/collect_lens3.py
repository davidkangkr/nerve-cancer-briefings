#!/usr/bin/env python3
"""Lens 3 weekly paper collector (cancer neuroscience).

Searches Semantic Scholar and OpenAlex for papers published in the last
N days that match the lens 3 search rule, merges them by DOI, drops papers
already published in an earlier weekly list, and writes:

  data/weekly/YYYY-Www.json   the week's list (max_per_week papers)
  data/seen.json              key -> week it was published
  data/backlog.json           matched papers carried over to later weeks

API keys come only from the environment (S2_API_KEY, OPENALEX_API_KEY)
and are never printed or written.
"""

import datetime as dt
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from zoneinfo import ZoneInfo

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG_PATH = os.path.join(ROOT, "config", "lens3.json")
DATA_DIR = os.path.join(ROOT, "data")
WEEKLY_DIR = os.path.join(DATA_DIR, "weekly")
SEEN_PATH = os.path.join(DATA_DIR, "seen.json")
BACKLOG_PATH = os.path.join(DATA_DIR, "backlog.json")

S2_BULK = "https://api.semanticscholar.org/graph/v1/paper/search/bulk"
S2_PAPER = "https://api.semanticscholar.org/graph/v1/paper/"
OA_WORKS = "https://api.openalex.org/works"
S2_FIELDS = "paperId,externalIds,title,abstract,venue,publicationDate,year,authors,url"
OA_SELECT = ("id,doi,display_name,publication_date,authorships,"
             "primary_location,abstract_inverted_index,ids")
S2_MAX_PAGES = int(os.environ.get("S2_MAX_PAGES", "20"))      # 1000 per page
OA_MAX_PAGES = int(os.environ.get("OA_MAX_PAGES", "50"))      # 200 per page
TZ = ZoneInfo("Australia/Sydney")
USER_AGENT = "nerve-cancer-briefings-lens3/1.0"


# ---------- helpers ----------

def load_json(path, default):
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    return default


def save_json(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
        f.write("\n")


def http_get(url, headers=None, retries=5):
    headers = dict(headers or {})
    headers.setdefault("User-Agent", USER_AGENT)
    delay = 2.0
    for attempt in range(retries):
        req = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code in (429, 500, 502, 503, 504) and attempt < retries - 1:
                time.sleep(delay)
                delay *= 2
                continue
            # Never echo the URL: OpenAlex carries the key in the query string.
            raise RuntimeError(f"HTTP {e.code} from {urllib.parse.urlsplit(url).netloc}") from None
        except urllib.error.URLError as e:
            if attempt < retries - 1:
                time.sleep(delay)
                delay *= 2
                continue
            raise RuntimeError(f"network error for {urllib.parse.urlsplit(url).netloc}: {e.reason}") from None


def norm_doi(doi):
    if not doi:
        return None
    d = doi.strip().lower()
    for p in ("https://doi.org/", "http://doi.org/", "doi:"):
        if d.startswith(p):
            d = d[len(p):]
    return d or None


def norm_title(t):
    return re.sub(r"[^a-z0-9]+", "", (t or "").lower())


def term_regex(term):
    words = [re.escape(w) for w in term.lower().split()]
    return re.compile(r"\b" + r"[\s\-]+".join(words) + r"\b", re.I)


def iso_week_label(d):
    y, w, _ = d.isocalendar()
    return f"{y}-W{w:02d}"


# ---------- queries ----------

def s2_query(nerve, cancer):
    def q(t):
        return f'"{t}"' if " " in t else t
    return "(" + " | ".join(q(t) for t in nerve) + ") + (" + " | ".join(q(t) for t in cancer) + ")"


def oa_query(nerve, cancer):
    def q(t):
        return f'"{t}"' if " " in t else t
    return "(" + " OR ".join(q(t) for t in nerve) + ") AND (" + " OR ".join(q(t) for t in cancer) + ")"


# ---------- Semantic Scholar ----------

def s2_search(query, start, end, key, stats):
    headers = {"x-api-key": key} if key else {}
    params = {
        "query": query,
        "fields": S2_FIELDS,
        "publicationDateOrYear": f"{start.isoformat()}:{end.isoformat()}",
    }
    out, token, pages = [], None, 0
    while True:
        p = dict(params)
        if token:
            p["token"] = token
        data = http_get(S2_BULK + "?" + urllib.parse.urlencode(p), headers)
        pages += 1
        if pages == 1:
            stats["s2_total_reported"] = data.get("total")
        out.extend(data.get("data") or [])
        token = data.get("token")
        time.sleep(1.1)  # 1 request per second across all endpoints
        if not token or pages >= S2_MAX_PAGES:
            stats["s2_pages"] = pages
            stats["s2_truncated"] = bool(token)
            break
    recs = []
    for x in out:
        ext = x.get("externalIds") or {}
        recs.append({
            "title": x.get("title"),
            "authors": [a.get("name") for a in (x.get("authors") or []) if a.get("name")],
            "venue": x.get("venue") or None,
            "publication_date": x.get("publicationDate") or (str(x["year"]) if x.get("year") else None),
            "doi": norm_doi(ext.get("DOI")),
            "s2_paper_id": x.get("paperId"),
            "openalex_id": None,
            "abstract": x.get("abstract"),
            "url": x.get("url"),
            "sources": ["semanticscholar"],
        })
    return recs


def s2_citing_keys(seeds, start, key):
    """Stub for seed citation tracking: returns DOI/S2 keys of papers citing a seed.
    Seeds without an s2_paper_id are skipped (all of them for now)."""
    keys = set()
    headers = {"x-api-key": key} if key else {}
    for s in seeds:
        sid = s.get("s2_paper_id")
        if not sid:
            continue
        url = (S2_PAPER + urllib.parse.quote(sid) + "/citations?" +
               urllib.parse.urlencode({"fields": "paperId,externalIds,publicationDate", "limit": 1000}))
        data = http_get(url, headers)
        time.sleep(1.1)
        for c in data.get("data") or []:
            p = c.get("citingPaper") or {}
            pd = p.get("publicationDate")
            if pd and pd < start.isoformat():
                continue
            doi = norm_doi((p.get("externalIds") or {}).get("DOI"))
            if doi:
                keys.add("doi:" + doi)
            if p.get("paperId"):
                keys.add("s2:" + p["paperId"])
    return keys


# ---------- OpenAlex ----------

def oa_abstract(inv):
    if not inv:
        return None
    pos = []
    for word, idxs in inv.items():
        for i in idxs:
            pos.append((i, word))
    pos.sort()
    return " ".join(w for _, w in pos) or None


def oa_search(query, start, end, key, stats):
    filt = (f"title_and_abstract.search:{query},"
            f"from_publication_date:{start.isoformat()},to_publication_date:{end.isoformat()}")
    out, cursor, pages = [], "*", 0
    while cursor:
        p = {"filter": filt, "select": OA_SELECT, "per-page": 200, "cursor": cursor}
        if key:
            p["api_key"] = key
        data = http_get(OA_WORKS + "?" + urllib.parse.urlencode(p))
        pages += 1
        if pages == 1:
            stats["openalex_total_reported"] = (data.get("meta") or {}).get("count")
        out.extend(data.get("results") or [])
        cursor = (data.get("meta") or {}).get("next_cursor")
        if not data.get("results"):
            cursor = None
        time.sleep(0.2)
        if pages >= OA_MAX_PAGES:
            stats["openalex_truncated"] = bool(cursor)
            break
    stats["openalex_pages"] = pages
    stats.setdefault("openalex_truncated", False)
    recs = []
    for x in out:
        loc = x.get("primary_location") or {}
        src = loc.get("source") or {}
        recs.append({
            "title": x.get("display_name"),
            "authors": [(a.get("author") or {}).get("display_name")
                        for a in (x.get("authorships") or []) if (a.get("author") or {}).get("display_name")],
            "venue": src.get("display_name"),
            "publication_date": x.get("publication_date"),
            "doi": norm_doi(x.get("doi")),
            "s2_paper_id": None,
            "openalex_id": x.get("id"),
            "abstract": oa_abstract(x.get("abstract_inverted_index")),
            "url": x.get("doi") or loc.get("landing_page_url") or x.get("id"),
            "sources": ["openalex"],
        })
    return recs


# ---------- merge / filter ----------

def key_of(r):
    if r.get("doi"):
        return "doi:" + r["doi"]
    if r.get("s2_paper_id"):
        return "s2:" + r["s2_paper_id"]
    if r.get("openalex_id"):
        return "oa:" + r["openalex_id"].rsplit("/", 1)[-1]
    return "title:" + norm_title(r.get("title"))


def alt_keys(r):
    ks = {key_of(r)}
    if r.get("s2_paper_id"):
        ks.add("s2:" + r["s2_paper_id"])
    if r.get("openalex_id"):
        ks.add("oa:" + r["openalex_id"].rsplit("/", 1)[-1])
    if r.get("doi"):
        ks.add("doi:" + r["doi"])
    return ks


def merge_into(a, b):
    for f in ("title", "venue", "publication_date", "doi", "s2_paper_id", "openalex_id", "abstract", "url"):
        if not a.get(f) and b.get(f):
            a[f] = b[f]
    if len(b.get("authors") or []) > len(a.get("authors") or []):
        a["authors"] = b["authors"]
    a["sources"] = sorted(set(a.get("sources", [])) | set(b.get("sources", [])))
    return a


def merge(s2, oa, stats):
    by_doi, by_title, merged = {}, {}, []
    for r in s2:
        merged.append(r)
        if r["doi"]:
            by_doi.setdefault(r["doi"], r)
        by_title.setdefault(norm_title(r["title"]), r)
    doi_overlap = title_overlap = 0
    for r in oa:
        if r["doi"] and r["doi"] in by_doi:
            merge_into(by_doi[r["doi"]], r)
            doi_overlap += 1
        elif not r["doi"] and norm_title(r["title"]) in by_title and norm_title(r["title"]):
            merge_into(by_title[norm_title(r["title"])], r)
            title_overlap += 1
        else:
            merged.append(r)
            if r["doi"]:
                by_doi.setdefault(r["doi"], r)
    # collapse duplicates inside a single source
    uniq = {}
    for r in merged:
        k = key_of(r)
        if k in uniq:
            merge_into(uniq[k], r)
        else:
            uniq[k] = r
    stats["overlap_by_doi"] = doi_overlap
    stats["overlap_by_title_no_doi"] = title_overlap
    return list(uniq.values())


def annotate(r, nerve_rx, cancer_rx, exclude_rx):
    text = " ".join(filter(None, [r.get("title"), r.get("abstract")]))
    r["matched_terms"] = sorted({t for t, rx in nerve_rx + cancer_rx if rx.search(text)})
    r["excluded_by"] = sorted({t for t, rx in exclude_rx if rx.search(text)})
    r["local_match"] = any(rx.search(text) for _, rx in nerve_rx) and any(rx.search(text) for _, rx in cancer_rx)
    return r


# ---------- main ----------

def main():
    cfg = load_json(CONFIG_PATH, None)
    if not cfg:
        sys.exit("config/lens3.json missing")
    s2_key = os.environ.get("S2_API_KEY", "").strip()
    oa_key = os.environ.get("OPENALEX_API_KEY", "").strip()

    now = dt.datetime.now(TZ)
    today = now.date()
    week = os.environ.get("WEEK_LABEL") or iso_week_label(today)
    start = today - dt.timedelta(days=int(cfg.get("window_days", 30)))
    stats = {"s2_key_present": bool(s2_key), "openalex_key_present": bool(oa_key)}

    nerve, cancer = cfg["nerve_terms"], cfg["cancer_terms"]
    q_s2, q_oa = s2_query(nerve, cancer), oa_query(nerve, cancer)

    s2 = s2_search(q_s2, start, today, s2_key, stats)
    oa = oa_search(q_oa, start, today, oa_key, stats)
    stats["s2_fetched"] = len(s2)
    stats["openalex_fetched"] = len(oa)
    candidates = merge(s2, oa, stats)
    stats["merged_unique"] = len(candidates)

    # idempotent re-run of the same week: treat that week's papers as unseen again
    weekly_path = os.path.join(WEEKLY_DIR, f"{week}.json")
    seen = load_json(SEEN_PATH, {})
    seen = {k: v for k, v in seen.items() if v != week}
    previous_same_week = load_json(weekly_path, {}).get("papers", [])
    backlog = load_json(BACKLOG_PATH, {"papers": []}).get("papers", [])

    pool = {}
    for r in candidates:
        pool[key_of(r)] = r
    for r in previous_same_week + backlog:
        k = key_of(r)
        if k in pool:
            merge_into(pool[k], r)
            if r.get("first_seen_week"):
                pool[k]["first_seen_week"] = min(r["first_seen_week"], pool[k].get("first_seen_week") or r["first_seen_week"])
        else:
            pool[k] = r

    nerve_rx = [(t, term_regex(t)) for t in nerve]
    cancer_rx = [(t, term_regex(t)) for t in cancer]
    exclude_rx = [(t, term_regex(t)) for t in cfg.get("exclude_terms", [])]

    cite_keys = s2_citing_keys(cfg.get("seeds", []), start, s2_key)
    stats["seeds_with_s2_id"] = sum(1 for s in cfg.get("seeds", []) if s.get("s2_paper_id"))

    fresh, already_seen, excluded = [], 0, 0
    for k, r in pool.items():
        if alt_keys(r) & set(seen):
            already_seen += 1
            continue
        annotate(r, nerve_rx, cancer_rx, exclude_rx)
        if r["excluded_by"]:
            excluded += 1
            continue
        r["cites_seed"] = bool(alt_keys(r) & cite_keys)
        r.setdefault("first_seen_week", week)
        fresh.append(r)
    stats["already_seen"] = already_seen
    stats["excluded"] = excluded
    stats["new_candidates"] = len(fresh)

    # priority: cites a seed > found in both sources > more matched terms > newest
    fresh.sort(key=lambda r: r.get("publication_date") or "", reverse=True)
    fresh.sort(key=lambda r: (not r["cites_seed"], len(r.get("sources", [])) < 2,
                              -len(r.get("matched_terms", []))))

    cap = int(cfg.get("max_per_week", 50))
    kept, rest = fresh[:cap], fresh[cap:]

    # backlog: carried papers, dropped after backlog_max_weeks
    max_weeks = int(cfg.get("backlog_max_weeks", 8))
    y, w = map(int, week.split("-W"))
    this_monday = dt.date.fromisocalendar(y, w, 1)
    def fresh_enough(r):
        try:
            fy, fw = map(int, r["first_seen_week"].split("-W"))
            return (this_monday - dt.date.fromisocalendar(fy, fw, 1)).days < max_weeks * 7
        except Exception:
            return True
    aged = [r for r in rest if fresh_enough(r)]
    backlog_cap = int(cfg.get("backlog_max_size", 200))
    new_backlog = aged[:backlog_cap]
    stats["kept"] = len(kept)
    stats["carried_to_backlog"] = len(new_backlog)
    stats["not_carried"] = len(rest) - len(new_backlog)

    public_fields = ("title", "authors", "venue", "publication_date", "doi", "s2_paper_id",
                     "openalex_id", "abstract", "url", "sources", "matched_terms",
                     "cites_seed", "first_seen_week")
    def clean(r):
        return {f: r.get(f) for f in public_fields}

    for r in kept:
        for k in alt_keys(r):
            seen[k] = week

    out = {
        "lens": cfg.get("lens"),
        "lens_name": cfg.get("name"),
        "week": week,
        "generated_at": now.isoformat(timespec="seconds"),
        "window": {"from": start.isoformat(), "to": today.isoformat()},
        "query": {"semanticscholar": q_s2, "openalex": q_oa, "exclude_terms": cfg.get("exclude_terms", [])},
        "counts": stats,
        "attribution": "Data from Semantic Scholar (https://www.semanticscholar.org) and OpenAlex (https://openalex.org).",
        "papers": [clean(r) for r in kept],
    }
    save_json(weekly_path, out)
    save_json(SEEN_PATH, dict(sorted(seen.items())))
    save_json(BACKLOG_PATH, {"updated_week": week, "papers": [clean(r) for r in new_backlog]})

    print(json.dumps({"week": week, **stats}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
