#!/usr/bin/env python3
"""One-off comparison helper (read-only for the repo).

Fetches ALL citing papers (no date limit) of the seeds named in SEED_LABELS
from Semantic Scholar and OpenAlex and writes one JSON file to OUT_PATH
(default: compare_out/all_citations.json). Nothing in data/ is touched.
"""
import json
import os
import sys
import time
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import collect_lens3 as c  # noqa: E402

LABELS = [x.strip() for x in os.environ.get("SEED_LABELS", "S5,S6,S7,S8,S9").split(",") if x.strip()]
OUT = os.environ.get("OUT_PATH", os.path.join(c.ROOT, "compare_out", "all_citations.json"))
S2_FIELDS = "paperId,externalIds,title,year,publicationDate"


def s2_all(seed_id, key, log):
    headers = {"x-api-key": key} if key else {}
    out, offset = [], 0
    while True:
        url = (c.S2_PAPER + urllib.parse.quote(seed_id) + "/citations?" +
               urllib.parse.urlencode({"fields": S2_FIELDS, "limit": 1000, "offset": offset}))
        data = c.http_get(url, headers)
        time.sleep(1.1)
        rows = data.get("data") or []
        for r in rows:
            p = r.get("citingPaper") or {}
            ext = p.get("externalIds") or {}
            out.append({"s2_paper_id": p.get("paperId"), "title": p.get("title"), "year": p.get("year"),
                        "publication_date": p.get("publicationDate"), "doi": c.norm_doi(ext.get("DOI")),
                        "pmid": str(ext["PubMed"]) if ext.get("PubMed") else None})
        nxt = data.get("next")
        if not rows or nxt is None:
            break
        if nxt + 1000 > 10000:
            log.append(f"S2 {seed_id}: stopped at offset limit")
            break
        offset = nxt
    return out


def oa_all(work_id, key):
    wid = work_id.rsplit("/", 1)[-1]
    out, cursor = [], "*"
    while cursor:
        p = {"filter": f"cites:{wid}", "select": "id,doi,display_name,publication_year,publication_date,ids",
             "per-page": 200, "cursor": cursor}
        if key:
            p["api_key"] = key
        data = c.http_get(c.OA_WORKS + "?" + urllib.parse.urlencode(p))
        res = data.get("results") or []
        for x in res:
            pm = (x.get("ids") or {}).get("pmid")
            out.append({"openalex_id": x.get("id"), "title": x.get("display_name"), "year": x.get("publication_year"),
                        "publication_date": x.get("publication_date"), "doi": c.norm_doi(x.get("doi")),
                        "pmid": pm.rsplit("/", 1)[-1] if pm else None})
        cursor = (data.get("meta") or {}).get("next_cursor") if res else None
        time.sleep(0.2)
    return out


def main():
    cfg = c.load_json(c.CONFIG_PATH, {})
    s2_key = os.environ.get("S2_API_KEY", "").strip()
    oa_key = os.environ.get("OPENALEX_API_KEY", "").strip()
    seeds = {f"S{i}": s for i, s in enumerate(cfg.get("seeds", []), 1)}
    result, log = {"seeds": {}}, []
    for lab in LABELS:
        s = seeds[lab]
        s2 = s2_all(s["s2_paper_id"], s2_key, log) if s.get("s2_paper_id") else []
        oa = oa_all(s["openalex_id"], oa_key) if s.get("openalex_id") else []
        result["seeds"][lab] = {"title": s["title"], "s2": s2, "openalex": oa}
        print(lab, "s2", len(s2), "openalex", len(oa))
    result["log"] = log
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False)
    if os.environ.get("PRINT_B64"):
        import base64, gzip
        blob = base64.b64encode(gzip.compress(json.dumps(result, ensure_ascii=False).encode("utf-8"))).decode()
        for i in range(0, len(blob), 4000):
            print("B64:" + blob[i:i + 4000])
        print("B64END")


if __name__ == "__main__":
    main()
