#!/usr/bin/env python3
"""Build the weekly new-papers page from two files:

  data/weekly/YYYY-Www.json      paper list made by collect_lens3.py (GitHub Actions)
  data/weekly/YYYY-Www.ko.json   Korean text made by Muse (format: docs/muse-weekly-format.md)

Output: weekly/YYYY-Www.html (from templates/weekly.html) and one link line in index.html.

Usage:  python scripts/build_weekly.py [--config config/lens3.json] [WEEK ...]
        With no WEEK, every week that has data/weekly/YYYY-Www.ko.json is built (output is the same each time).
Exit code 1 with a list of problems if the Korean file does not match the rules.
"""
import argparse
import glob
import html
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
E = html.escape


class FormatError(Exception):
    pass


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def norm_doi(d):
    if not d:
        return None
    d = d.strip().lower()
    for p in ("https://doi.org/", "http://doi.org/", "doi:"):
        if d.startswith(p):
            d = d[len(p):]
    return d


# ---------- checks ----------

def validate(week, papers, ko):
    errs = []
    total = len(papers)
    if ko.get("week") != week:
        errs.append(f'"week"는 "{week}"이어야 합니다 (지금: {ko.get("week")!r}).')
    kp = ko.get("papers")
    if not isinstance(kp, list):
        errs.append('"papers" 목록이 없습니다.')
        kp = []
    seen = {}
    for i, p in enumerate(kp, 1):
        no = p.get("no")
        if not isinstance(no, int) or not 1 <= no <= total:
            errs.append(f'papers[{i}]: "no"는 1~{total} 사이의 숫자여야 합니다 (지금: {no!r}).')
            continue
        if no in seen:
            errs.append(f"papers: {no}번이 두 번 나옵니다.")
        seen[no] = p
        d = norm_doi(p.get("doi"))
        if d and d != norm_doi(papers[no - 1].get("doi")):
            errs.append(f'papers: {no}번의 "doi"가 목록의 {no}번 논문과 다릅니다.')
        for f in ("ko_title", "ko_summary"):
            if not isinstance(p.get(f), str) or not p[f].strip():
                errs.append(f'papers: {no}번의 "{f}"가 비어 있습니다.')
    missing = [i for i in range(1, total + 1) if i not in seen]
    if missing:
        errs.append(f"papers: 빠진 번호 {missing}. 목록의 {total}편을 모두 넣어야 합니다.")

    th = ko.get("themes")
    if not isinstance(th, list) or not 4 <= len(th) <= 6:
        errs.append(f'"themes"는 4~6개여야 합니다 (지금: {len(th) if isinstance(th, list) else 0}개).')
        th = th if isinstance(th, list) else []
    where = {}
    for i, t in enumerate(th, 1):
        for f in ("emoji", "name", "text"):
            if not isinstance(t.get(f), str) or not t[f].strip():
                errs.append(f'themes[{i}]: "{f}"가 비어 있습니다.')
        ps = t.get("papers")
        if not isinstance(ps, list) or not ps:
            errs.append(f'themes[{i}]: "papers"가 비어 있습니다.')
            continue
        for no in ps:
            if not isinstance(no, int) or not 1 <= no <= total:
                errs.append(f"themes[{i}]: 없는 번호 {no!r}.")
            elif no in where:
                errs.append(f"themes: {no}번이 {where[no]}번째와 {i}번째 갈래에 모두 있습니다. 한 갈래에만 넣어야 합니다.")
            else:
                where[no] = i
    nothemed = [i for i in range(1, total + 1) if i not in where]
    if th and nothemed:
        errs.append(f"themes: 어느 갈래에도 없는 번호 {nothemed}.")

    pk = ko.get("picks")
    if not isinstance(pk, list) or not 3 <= len(pk) <= 6:
        errs.append(f'"picks"는 3~6편이어야 합니다 (지금: {len(pk) if isinstance(pk, list) else 0}편).')
        pk = pk if isinstance(pk, list) else []
    used = set()
    for i, p in enumerate(pk, 1):
        no = p.get("no")
        if not isinstance(no, int) or not 1 <= no <= total:
            errs.append(f"picks[{i}]: 없는 번호 {no!r}.")
        elif no in used:
            errs.append(f"picks: {no}번이 두 번 나옵니다.")
        used.add(no)
        if not isinstance(p.get("reason"), str) or not p["reason"].strip():
            errs.append(f'picks[{i}]: "reason"이 비어 있습니다.')
    if errs:
        raise FormatError("\n".join("- " + e for e in errs))


# ---------- markers ----------

def term_rx(term):
    if re.match(r"[A-Za-z0-9]", term):
        return re.compile(r"(?<![A-Za-z])" + re.escape(term) + r"(?![A-Za-z])", re.I)
    return re.compile(re.escape(term))


def build_markers(cfg):
    own = cfg["page"]["lens_key"]
    out = []
    for key, m in cfg.get("markers", {}).items():
        if key == own:
            continue
        if m.get("source") == "part1_drugs":
            dl = load(os.path.join(ROOT, "config", "part1_drugs.json"))
            skip = set(dl.get("exclude_aliases", []))
            groups = [(d["name"], [term_rx(a) for a in d["aliases"] if a not in skip]) for d in dl["drugs"]]
            out.append((key, m["label"], "drugs", groups))
        else:
            out.append((key, m["label"], m.get("text", ""), [term_rx(t) for t in m["terms"]]))
    return out


def markers_for(text, markers):
    tags = []
    for key, label, kind, rules in markers:
        if kind == "drugs":
            hits = [name for name, rxs in rules if any(r.search(text) for r in rxs)]
            if hits:
                tags.append((key, f"{label} · {', '.join(hits)}"))
        elif any(r.search(text) for r in rules):
            tags.append((key, f"{label} · {kind}"))
    return tags


def onsite_links():
    """DOI -> page (relative to weekly/) for papers already on other pages of this site."""
    found = {}
    for f in sorted(glob.glob(os.path.join(ROOT, "*.html"))):
        name = os.path.basename(f)
        if name == "index.html":
            continue
        with open(f, encoding="utf-8") as fh:
            s = fh.read().lower()
        for d in re.findall(r"10\.\d{4,}/[^\"<> ,;)']+", s):
            found.setdefault(d.rstrip("."), "../" + name)
    return found


# ---------- render ----------

def root_vars(cfg):
    c = cfg["page"]["colors"]
    parts = [f"--{k}:light-dark({v[0]},{v[1]})" for k, v in c.items()]
    for key, m in cfg.get("markers", {}).items():
        parts.append(f"--{key}:light-dark({m['colors']['fg'][0]},{m['colors']['fg'][1]})")
        parts.append(f"--{key}s:light-dark({m['colors']['bg'][0]},{m['colors']['bg'][1]})")
    parts.append("--hot:#d00f56;--onband:#e9e2fb")
    return (":root{color-scheme:light dark;" + ";".join(parts) + "}\n"
            ":root[data-theme=light]{color-scheme:light}:root[data-theme=dark]{color-scheme:dark}")


def authors_line(a):
    a = [x for x in (a or []) if x]
    if not a:
        return ""
    return a[0] + (f" 외 {len(a) - 1}명" if len(a) > 1 else "")


def render(cfg, week, data, ko):
    papers = data["papers"]
    seeds = cfg["seeds"]
    label_of = {f"S{i}": s for i, s in enumerate(seeds, 1)}
    kp = {p["no"]: p for p in ko["papers"]}
    markers = build_markers(cfg)
    onsite = onsite_links()
    pg = cfg["page"]

    def card(no):
        p, k = papers[no - 1], kp[no]
        text = " ".join(filter(None, [p.get("title"), p.get("abstract"), k["ko_title"], k["ko_summary"]]))
        tags = "".join(f'<span class="lz {key}">{E(t)}</span>' for key, t in markers_for(text, markers))
        d = norm_doi(p.get("doi"))
        if d and d in onsite:
            tags += f'<a class="lz onsite" href="{E(onsite[d])}">이 사이트에 실린 논문</a>'
        sd = "".join(f'<span class="sd"><b>{s}</b>{E(label_of[s].get("short", s))}</span>'
                     for s in p.get("cited_seeds") or [] if s in label_of)
        url = f"https://doi.org/{d}" if d else (p.get("url") or "")
        link = f'<p class="nb"><a href="{E(url)}">{E(url.replace("https://", ""))}</a></p>' if url else ""
        meta = " · ".join(filter(None, [f'<time>{E(p.get("publication_date") or "")}</time>',
                                        f'📰 {E(p["venue"])}' if p.get("venue") else "",
                                        f'🌱 씨앗 {len(p.get("cited_seeds") or [])}편']))
        au = authors_line(p.get("authors"))
        return (f'<details class="pp" id="p{no}"><summary><span class="no">{no}</span><span class="tt">'
                f'<b>{E(k["ko_title"])}</b><small>{meta}</small>'
                + (f'<span class="tags">{tags}</span>' if tags else "") + '</span></summary>\n'
                f'<div class="body"><p class="en">{E(p.get("title") or "")}</p>'
                + (f'<p class="meta">👤 {E(au)}</p>' if au else "")
                + f'\n<h4>📝 무엇을 다뤘나</h4><p>{E(k["ko_summary"])}</p>\n'
                f'<h4>🌱 인용한 씨앗 논문</h4><p class="sds">{sd}</p>\n{link}</div></details>')

    themes = ko["themes"]
    mx = max(len(t["papers"]) for t in themes)
    bars = "".join(f'<div class="bar"><span class="bl">{E(t["emoji"])} {E(t["name"])}</span><span class="bt">'
                   f'<i style="width:{len(t["papers"]) / mx * 100:.0f}%"></i></span><span class="bv">{len(t["papers"])}</span></div>'
                   for t in themes)
    flow = "".join(f'<li><a href="#t{i}"><span class="fe">{E(t["emoji"])}</span><span class="fn">{E(t["name"])}</span>'
                   f'<span class="fc">{len(t["papers"])}편</span></a><p>{E(t["text"])}</p></li>'
                   for i, t in enumerate(themes, 1))
    picks = "".join(f'<li><a href="#p{p["no"]}"><span class="no">{p["no"]}</span><b>{E(kp[p["no"]]["ko_title"])}</b></a>'
                    f'<p>📌 {E(p["reason"])}</p></li>' for p in ko["picks"])
    groups = "".join(f'<h3 id="t{i}">{E(t["emoji"])} {E(t["name"])} <span class="cnt">{len(t["papers"])}편</span></h3>'
                     + "".join(card(no) for no in sorted(t["papers"])) for i, t in enumerate(themes, 1))
    seedlist = "".join(f'<li><span class="sd"><b>S{i}</b></span>{E(s.get("short", ""))} · {E(s.get("topic", s["title"]))}</li>'
                       for i, s in enumerate(seeds, 1))
    legend = ", ".join(f'<span class="lz {key}">{E(label)}</span> 표시는 '
                       + ("용도변경 약 이름이" if kind == "drugs" else f"{E(kind)} 관련 말이")
                       for key, label, kind, _ in markers)
    legend = (legend + " 제목·초록에 나온 논문에 붙습니다.") if legend else ""

    count = len(papers)
    vals = {
        "TITLE": f'이번 주 새 논문 · {pg["lens_label"]} {pg["lens_name"]} · {week}',
        "DESCRIPTION": f'{pg["lens_label"]}({pg["lens_name"]}) 씨앗 논문을 인용한 새 논문 {count}편의 한국어 제목과 요약. {week}.',
        "ROOT_VARS": root_vars(cfg),
        "LENS_EMOJI": pg["lens_emoji"], "LENS_LABEL": pg["lens_label"], "LENS_NAME": pg["lens_name"],
        "WEEK": week, "FROM": data["window"]["from"], "TO": data["window"]["to"],
        "N": str(count), "N_SEEDS": str(len(seeds)), "N_THEMES": str(len(themes)),
        "BARS": bars, "FLOW": flow, "PICKS": picks, "GROUPS": groups, "SEEDLIST": seedlist,
        "MARK_LEGEND": legend, "UPDATE_TEXT": pg["update_text"],
    }
    with open(os.path.join(ROOT, "templates", "weekly.html"), encoding="utf-8") as fh:
        tpl = fh.read()
    out = re.sub(r"\{\{([A-Z_]+)\}\}", lambda m: vals[m.group(1)], tpl)
    left = re.findall(r"\{\{[A-Z_]+\}\}", out)
    if left:
        raise RuntimeError(f"template placeholders not filled: {left}")
    return out


def add_index_line(cfg, week, count):
    path = os.path.join(ROOT, "index.html")
    with open(path, encoding="utf-8") as fh:
        s = fh.read()
    if f'weekly/{week}.html' in s:
        return False
    line = cfg["page"]["index_line"].format(week=week, n=count)
    block = f'<div class="nb-wrap"><p style="margin:18px 0 0">{line}</p></div>'
    anchor = cfg["page"].get("index_anchor")
    prev = re.search(r'<div class="nb-wrap"><p[^>]*>[^\n]*?href="weekly/\d{4}-W\d{2}\.html"', s)
    if prev:  # newest week goes on top of the earlier weekly lines
        s = s[:prev.start()] + block + "\n" + s[prev.start():]
    elif anchor and anchor in s:
        s = s.replace(anchor, anchor + "\n" + block, 1)
    else:
        m = re.search(r"</header>", s)
        s = s[:m.end()] + "\n" + block + s[m.end():] if m else s.replace("<body>", "<body>\n" + block, 1)
    with open(path, "w", encoding="utf-8") as f:
        f.write(s)
    return True


def build(cfg, week):
    data = load(os.path.join(ROOT, "data", "weekly", f"{week}.json"))
    ko = load(os.path.join(ROOT, "data", "weekly", f"{week}.ko.json"))
    validate(week, data["papers"], ko)
    page = render(cfg, week, data, ko)
    os.makedirs(os.path.join(ROOT, "weekly"), exist_ok=True)
    with open(os.path.join(ROOT, "weekly", f"{week}.html"), "w", encoding="utf-8") as f:
        f.write(page)
    added = add_index_line(cfg, week, len(data["papers"]))
    print(f"{week}: {len(data['papers'])} papers, {len(ko['themes'])} themes, {len(ko['picks'])} picks; "
          f"index line {'added' if added else 'already there'}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=os.path.join(ROOT, "config", "lens3.json"))
    ap.add_argument("weeks", nargs="*")
    a = ap.parse_args()
    cfg = load(a.config)
    weeks = a.weeks or [os.path.basename(f)[:-len(".ko.json")]
                        for f in sorted(glob.glob(os.path.join(ROOT, "data", "weekly", "*.ko.json")))]
    bad = False
    for w in weeks:
        try:
            build(cfg, w)
        except FormatError as e:
            bad = True
            print(f"{w}.ko.json 형식 오류 (docs/muse-weekly-format.md 참고):\n{e}", file=sys.stderr)
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
