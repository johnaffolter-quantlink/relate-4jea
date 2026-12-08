"""Ground truth for bench v3, computed from the raw data files only (no sovctx import, no store, no loader code).
   python3 bench/truth_raw.py > bench/truth.json
The only shared artifact with the graph is data/align/authority.json (amendment events parsed from the public corpus); questions that depend on it are Q1, Q2, Q6, Q8, Q12, Q13.
"""

import json
import math
import re
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

D = Path(__file__).resolve().parents[1] / "data"
SNAP = date(2026, 11, 20)
ops = [json.loads(l) for l in (D / "law" / "opinions-sample.jsonl").read_text().splitlines()]
auth = json.loads((D / "align" / "authority.json").read_text())["statutes"]
geo = json.loads((D / "geo" / "jurisdictions.json").read_text())
syn = json.loads((D / "health" / "synthetic.json").read_text())


def sub_strip(c):
    return re.sub(r"\(.*$|,.*$", "", c).strip()


def corpus_key(c):  # minimal, independent mapping of the five code families present in the corpus
    c = sub_strip(c)
    for pat, fmt in (
        (r"^Tex\. Tax Code § (.+)$", "stat:US-TX/tax/{}"),
        (r"^C\.R\.S\. § (.+)$", "stat:US-CO/crs/{}"),
        (r"^Cal\. Rev\. & Tax Code § (.+)$", "stat:US-CA/rtc/{}"),
        (r"^(\d+) U\.S\.C\. § (.+)$", None),
        (r"^(\d+) C\.F\.R\. § (.+)$", None),
    ):
        m = re.match(pat, c)
        if m:
            if fmt:
                return fmt.format(m.group(1))
            return ("usc:" if "U.S.C." in c else "cfr:") + f"{m.group(1)}/{m.group(2)}"
    return None


# events per statute citation: authority events plus year-level decision-data years (a year is skipped if a day-level event exists that year)
years = defaultdict(set)
for o in ops:
    for c, ys in (o.get("amended_after") or {}).items():
        years[sub_strip(c)].update(ys)
cites = {sub_strip(s["canonical"]) for o in ops for s in o["statutes"]} | set(years)


def events(c):
    ev = []
    k = corpus_key(c)
    if k in auth:
        ev += [(e["at"], e["precision"]) for e in auth[k]["events"]]
    have = {a[:4] for a, p in ev if p == "day"}
    ev += [(str(y), "year") for y in years.get(c, ()) if str(y) not in have]
    return ev


def span(at):
    return (date(int(at), 1, 1), date(int(at), 12, 31)) if len(at) == 4 else (date.fromisoformat(at),) * 2


def stat_set(o):
    """statutes a decision rests on: its statute list plus any statute named in its own amended_after field"""
    return {sub_strip(s["canonical"]) for s in o["statutes"]} | {sub_strip(c) for c in (o.get("amended_after") or {})}


def flagged_by(o):
    """statutes that make decision o flagged"""
    d = date.fromisoformat(o["decided"])
    out = set()
    for c in stat_set(o):
        for at, prec in events(c):
            later = int(at[:4]) > d.year if prec == "year" else date.fromisoformat(at) > d
            if later:
                out.add(c)
    return out


def months_before(d, n):
    y, m = divmod(d.year * 12 + d.month - 1 - n, 12)
    return date(y, m + 1, min(d.day, 28))


rates = json.loads((D / "finance" / "state-base-rates.json").read_text())["rates"]
rules = json.loads((D / "finance" / "state-filing-rules.json").read_text())["rules"]
rule_cites = {sub_strip(r["cite"]) for r in rates + rules}
win = months_before(SNAP, 24)
T = {}
T["Q1"] = sorted(
    c for c in rule_cites if any(p == "day" and win <= date.fromisoformat(a) <= SNAP for a, p in events(c))
)
T["Q2"] = sum(1 for o in ops if o["jurisdiction"] == "US-TX" and flagged_by(o))
asof = date(2010, 1, 1)
c = "C.R.S. § 14-10-115"
dec = [o for o in ops if c in stat_set(o) and date.fromisoformat(o["decided"]) <= asof]
out = 0
for o in dec:
    d = date.fromisoformat(o["decided"])
    if any(
        (span(a)[0] > d and span(a)[1] <= asof)
        if p == "year"
        else (date.fromisoformat(a) > d and date.fromisoformat(a) <= asof)
        for a, p in events(c)
    ):
        out += 1
T["Q3"] = [len(dec), out]


def hav(a, b):
    r = 6371.0088
    p1, p2 = math.radians(a["lat"]), math.radians(b["lat"])
    dl = math.radians(b["lon"] - a["lon"])
    h = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(h))


den = next(x for x in geo["counties"] if x["geoid"] == "08031")
ds = sorted(hav(den, x) for x in geo["counties"] if x["geoid"] != "08031")
T["Q4"] = sum(1 for x in ds if x <= 104)
T["_q4_margin_km"] = [x for x in ds if 96 <= x <= 112]
recs = {r["id"]: r for r in syn["recommendations"]}
studies = {s["id"]: s for s in syn["studies"]}
T["Q5"] = sorted(
    o["id"]
    for o in syn["order_sets"]
    if any(any(studies[s]["retracted"] for s in recs[r]["studies"]) for r in o["recs"])
)
cnt = Counter(c for o in ops for c in stat_set(o))
cand = [c for c, n in cnt.items() if n >= 5]
score = {c: len({int(a[:4]) for a, p in events(c) if int(a[:4]) >= 2000}) for c in cand}
best = sorted(score.items(), key=lambda kv: -kv[1])
T["Q6"] = best[0][0]
T["_q6_top3"] = best[:3]
T["Q7"] = ["usc:26/3402", sum(1 for o in ops if "26 U.S.C. § 3402" in stat_set(o))]
fl = Counter()
for o in ops:
    if o["jurisdiction"] == "US-CO":
        for c in flagged_by(o):
            fl[c] += 1
T["Q8"] = [c for c, _ in fl.most_common(3)]
T["_q8_top5"] = fl.most_common(5)
q9 = sorted(c for c in rule_cites if cnt.get(c))
T["Q9"] = q9
dal = next(x for x in geo["counties"] if x["name"] == "Dallas" and x["state"] == "48")
T["Q10"] = [dal["geoid"], sum(1 for x in geo["counties"] if x["state"] == "48")]
nonactive = {r for r, v in recs.items() if v["status"] != "active"}
T["Q11"] = sum(
    1
    for o in syn["order_sets"]
    if any(r in nonactive or any(studies[s]["retracted"] for s in recs[r]["studies"]) for r in o["recs"])
)
ev24 = Counter()
for k, a in auth.items():
    for e in a["events"]:
        if e["precision"] == "day" and win <= date.fromisoformat(e["at"]) <= SNAP:
            ev24[a["citation"]] += 1
T["Q12"] = [sum(ev24.values()), ev24.most_common(1)[0][0]]
T["_q12_top3"] = ev24.most_common(3)
T["Q13"] = sum(1 for o in ops if (stat_set(o) & set(q9)) and flagged_by(o))
print(json.dumps(T, indent=1, ensure_ascii=False))
