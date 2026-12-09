"""Build the finance-holders-13f pack from a knowable store (SEC Forms 3/4/5 and 13F, as of the day each was public).

The source store (built from the public SEC data sets by tools/sec_holders_store.py) keeps every fact with the day
the SEC made it public (`known_at`). This tool reads its single .rl file with relate-db and writes the sovctx pack shape (nodes.jsonl, edges.jsonl, pack.json):

- 13F restatements as lost footing. A 13F-HR/A marked RESTATEMENT replaces the manager's original report for that
  quarter. Each position in the original is a Fact that RESTS_ON the original Filing; the restatement is a dated Event
  that AMENDS that filing and OUTDATES the facts; the restated position SUPERSEDES the original one. Evidence classes
  match finance-sec-nonreliance: confirmed (shares changed or the position was dropped, stale, 1.0) and
  scope_value_held (re-reported unchanged, review, 0.5). A per-report Analysis (universe value) rests on the facts.
- Positions (HOLDS_13F) for one complete quarter, after restatements: manager -> issuer, with the filing and the day
  it was public. A quarterly 13F snapshot, not a live portfolio, and not a 13D/13G stake (OWNS_STAKE_IN).
- Board and officer seats (INSIDER_OF, role-qualified) with the first filing that showed each seat.

Ids are the shared SEC ids (`sec:cik/<cik without zeros>`, `sec:accn/<accession>`), so a manager that also files
Schedule 13D/13G in finance-affiliates is the same Company node in a union build.

    python3 tools/knowable_pack.py --store /tmp/holders.rl \
        --universe packs/finance-holders-13f/universe.csv --out packs/finance-holders-13f --quarter 2026-06-30

Reads only. Copies the store first, because a Relate file has one opener at a time.
"""

from __future__ import annotations

import argparse
import csv
import json
import shutil
import tempfile
from collections import defaultdict
from pathlib import Path

import relate

LICENSE = "US public record (EDGAR); facts only"
DOMAIN = "finance"


def cik_id(cik: str) -> str:
    return "sec:cik/" + (cik.lstrip("0") or "0")


def accn_id(acc: str) -> str:
    return "sec:accn/" + acc


def rows(conn, q, p=None):
    return [r if isinstance(r, dict) else r.data() for r in conn.execute(q, p or {}).fetchall()]


def d(v) -> str | None:
    return None if v is None else str(v)[:10]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--store", required=True)
    ap.add_argument("--universe", required=True)
    ap.add_argument("--out", default="packs/finance-holders-13f")
    ap.add_argument(
        "--quarter", default=None, help="also write HOLDS_13F edges for this complete 13F quarter (about 24k edges)"
    )
    a = ap.parse_args()

    tmp = Path(tempfile.mkdtemp()) / "knowable.rl"
    shutil.copy(a.store, tmp)
    conn = relate.connect(str(tmp), read_only=True)

    nodes: dict[str, dict] = {}
    edges: list[dict] = []

    def node(n):
        nodes.setdefault(n["id"], n)

    def edge(src, typ, dst, **p):
        edges.append({"src": src, "type": typ, "dst": dst, **{k: v for k, v in p.items() if v is not None}})

    # Issuers: the fixed universe, CIK and CUSIPs pinned in knowable's data/universe.csv.
    by_ticker = {}
    for c in csv.DictReader(open(a.universe)):
        cik = c["ciks"].split(";")[0]
        by_ticker[c["ticker"]] = cik_id(cik)
        node(
            {
                "id": cik_id(cik),
                "label": "Company",
                "name": c["name"],
                "cik": cik.lstrip("0"),
                "tickers": [c["ticker"]],
                "ticker": c["ticker"],
                "cusips": c["cusips"].replace(";", " "),
                "role": "issuer (knowable universe)",
                "source": f"https://data.sec.gov/submissions/CIK{cik.zfill(10)}.json",
                "license": LICENSE,
                "prov": "knowable universe.csv",
                "domain": DOMAIN,
            }
        )

    # 13F managers are legal persons: Company, so they join finance-affiliates' 13D/13G filers on the same id.
    managers = {}
    for r in rows(conn, "MATCH (m:Manager) RETURN m.cik AS cik, m.name AS name, toString(m.manager_known_at) AS since"):
        managers[r["cik"]] = cik_id(r["cik"])
        node(
            {
                "id": cik_id(r["cik"]),
                "label": "Company",
                "name": r["name"],
                "cik": r["cik"].lstrip("0"),
                "role": "investment manager (Form 13F)",
                "first_13f_public_d": d(r["since"]),
                "source": f"https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK={r['cik']}&type=13F",
                "license": LICENSE,
                "prov": "knowable: SEC Form 13F data sets",
                "domain": DOMAIN,
            }
        )
    for r in rows(
        conn,
        "MATCH (o:Owner) WHERE NOT o:Manager RETURN o.cik AS cik, o.name AS name, toString(o.owner_known_at) AS since",
    ):
        node(
            {
                "id": cik_id(r["cik"]),
                "label": "Insider",
                "name": r["name"],
                "cik": r["cik"].lstrip("0"),
                "role": "Section 16 reporting owner (Forms 3/4/5)",
                "first_filing_public_d": d(r["since"]),
                "source": f"https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK={r['cik']}&type=4",
                "license": LICENSE,
                "prov": "knowable: SEC insider transactions data sets",
                "domain": DOMAIN,
            }
        )

    # Seats, each with the first filing that showed it (role-qualified: owner CIK -> issuer, never a bare cik join).
    seats = rows(
        conn,
        """
        MATCH (o:Owner)-[r:INSIDER_OF]->(c:Company)
        MATCH (o)-[:FILED]->(f:Filing)-[:ABOUT]->(c)
        WITH o, r, c, f ORDER BY f.known_at, f.accession
        WITH o, r, c, collect(f)[0] AS first
        RETURN o.cik AS owner, c.ticker AS t, r.role AS role, r.title AS title, toString(r.known_at) AS known,
               first.accession AS acc, first.form AS form, first.url AS url""",
    )
    for s in seats:
        src = managers.get(s["owner"], cik_id(s["owner"]))
        edge(
            src,
            "INSIDER_OF",
            by_ticker[s["t"]],
            role=s["role"],
            title=s["title"] or None,
            available_d=d(s["known"]),
            first_accn=s["acc"],
            first_form=s["form"],
            source=s["url"],
            prov="Forms 3/4/5",
        )

    # 13F reports: every original and restatement for managers with a restatement, plus the quarter's reports.
    reports = rows(
        conn,
        """
        MATCH (m:Manager)-[:FILED]->(f:Filing) WHERE f.form STARTS WITH '13F'
        OPTIONAL MATCH (m)-[h:HELD {accession: f.accession}]->()
        WITH m, f, collect(DISTINCT h.kind)[0] AS kind
        RETURN m.cik AS m, f.accession AS acc, f.form AS form, toString(f.known_at) AS filed,
               toString(f.period) AS period, f.url AS url, kind""",
    )
    rep = {r["acc"]: r for r in reports}
    held = defaultdict(dict)  # accession -> ticker -> (shares, value)
    for r in rows(
        conn,
        """MATCH (m:Manager)-[h:HELD]->(c:Company)
                           RETURN h.accession AS acc, c.ticker AS t, h.shares AS sh, h.value_usd AS v""",
    ):
        held[r["acc"]][r["t"]] = (r["sh"], r["v"])

    def filing_node(acc):
        r = rep[acc]
        node(
            {
                "id": accn_id(acc),
                "label": "Filing",
                "form": r["form"],
                "accn": acc,
                "filed_d": d(r["filed"]),
                "period_d": d(r["period"]),
                "amendment": r["kind"] or "original",
                "source": r["url"],
                "license": LICENSE,
                "prov": "knowable: SEC Form 13F data sets",
                "domain": DOMAIN,
            }
        )
        edge(accn_id(acc), "FILED_BY", managers[r["m"]], prov="13F filer (manager) cik")

    def fact(acc, t):
        r = rep[acc]
        sh, v = held[acc][t]
        fid = f"fact:13f:{acc}:{t}"
        node(
            {
                "id": fid,
                "label": "Fact",
                "concept": "13f:shares_held",
                "unit": "shares",
                "val": sh,
                "value_usd": v,
                "end_d": d(r["period"]),
                "domain": DOMAIN,
                "prov": "13F",
            }
        )
        edge(fid, "ABOUT", by_ticker[t], prov="CUSIP")
        return fid

    # Restatements: per manager and quarter, originals and restatements in filing order.
    chains = defaultdict(list)
    for r in reports:
        if r["kind"] in ("original", "restatement"):
            chains[(r["m"], d(r["period"]))].append(r)
    counts = defaultdict(int)
    for (_m, _p), rs in chains.items():
        rs.sort(key=lambda r: (r["filed"], r["acc"]))
        if not any(r["kind"] == "restatement" for r in rs):
            continue
        for prev, cur in zip(rs, rs[1:]):
            if cur["kind"] != "restatement":
                continue
            filing_node(prev["acc"])
            filing_node(cur["acc"])
            ev = f"event:sec:{cur['acc']}"
            node(
                {
                    "id": ev,
                    "label": "Event",
                    "kind": "13f-restatement",
                    "form": cur["form"],
                    "start_d": d(cur["filed"]),
                    "issue_date": d(cur["filed"]),
                    "precision": "day",
                    "substantive": True,
                    "period": d(cur["period"]),
                    "source": cur["url"],
                    "license": LICENSE,
                    "prov": "13F-HR/A, amendment type RESTATEMENT",
                    "domain": DOMAIN,
                }
            )
            edge(ev, "ABOUT", managers[cur["m"]], prov="restating manager cik")
            edge(
                ev, "AMENDS", accn_id(prev["acc"]), prov="a 13F restatement replaces the earlier report for the quarter"
            )
            old, new = held[prev["acc"]], held[cur["acc"]]
            olds = {t: fact(prev["acc"], t) for t in old}
            news = {t: fact(cur["acc"], t) for t in new}
            for t, fid in olds.items():
                edge(fid, "RESTS_ON", accn_id(prev["acc"]), prov="reported in")
                edge(ev, "OUTDATES", fid, prov="restated")
                if t not in new:
                    ev_class, why = "confirmed", f"dropped in the {d(cur['filed'])} restatement"
                elif round(new[t][0]) != round(old[t][0]):
                    ev_class, why = (
                        "confirmed",
                        f"restated {old[t][0]:.0f} -> {new[t][0]:.0f} shares on {d(cur['filed'])}",
                    )
                    if old[t][0] > 0 and old[t][1] / old[t][0] < 2.0 <= new[t][1] / max(new[t][0], 1):
                        why += f" (the original's shares column held the dollar value: implied price ${old[t][1] / old[t][0]:.2f})"
                else:
                    ev_class, why = "scope_value_held", "re-reported unchanged in the restatement"
                counts[ev_class] += 1
                e = edges[-2]  # the RESTS_ON just written
                if ev_class == "confirmed":
                    e.update(stale=True, evidence="confirmed", strength=1.0, stale_reason=f"13F {why}")
                else:
                    e.update(stale=False, evidence=ev_class, strength=0.5, review=True, review_reason=why)
                if t in news:
                    edge(news[t], "SUPERSEDES", fid, prov="restated")
            for t in set(new) - set(old):
                counts["added_in_restatement"] += 1
                edge(news[t], "RESTS_ON", accn_id(cur["acc"]), prov="reported in", evidence="added_in_restatement")
            for t, fid in news.items():
                if t in old:
                    edge(fid, "RESTS_ON", accn_id(cur["acc"]), prov="reported in")
            an = f"analysis:13f:{prev['m'].lstrip('0')}:universe_value:{d(prev['period'])}:{prev['acc']}"
            node(
                {
                    "id": an,
                    "label": "Analysis",
                    "metric": "universe_value_usd",
                    "val": sum(v for _, v in old.values()),
                    "period": d(prev["period"]),
                    "domain": DOMAIN,
                    "text": f"value of {len(old)} universe positions in report {prev['acc']}",
                    "prov": "derived: sum of 13F value over the 130-company universe (this tool)",
                    "license": LICENSE,
                }
            )
            for fid in olds.values():
                edge(an, "RESTS_ON", fid, prov="input")
            counts["restatements"] += 1

    # One complete quarter of positions after restatements (the latest restatement, else the original).
    q = a.quarter
    best = {}
    if not q:
        reports = []
    for r in reports:
        if d(r["period"]) == q and r["kind"] in ("original", "restatement"):
            key = r["m"]
            rank = (r["kind"] == "restatement", r["filed"], r["acc"])
            if key not in best or rank > best[key][0]:
                best[key] = (rank, r)
    for _, r in best.values():
        filing_node(r["acc"])
        for t, (sh, v) in held[r["acc"]].items():
            edge(
                managers[r["m"]],
                "HOLDS_13F",
                by_ticker[t],
                period_d=q,
                shares=sh,
                value_usd=v,
                accn=r["acc"],
                available_d=d(r["filed"]),
                prov="13F",
            )
            counts["holds_13f"] += 1

    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "nodes.jsonl").write_text("".join(json.dumps(n) + "\n" for n in nodes.values()))
    (out / "edges.jsonl").write_text("".join(json.dumps(e) + "\n" for e in edges))
    print(json.dumps({"nodes": len(nodes), "edges": len(edges), **counts}))


if __name__ == "__main__":
    main()
