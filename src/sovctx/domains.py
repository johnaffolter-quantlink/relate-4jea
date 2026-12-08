"""Domain packs: law (CC0 case law), finance (public tax rules), health (SYNTHETIC). All feed one RESTS_ON relationship.

RESTS_ON(dependent -> support) carries prov (source field) and, where the source gives a signal, stale=true with stale_reason.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from .ingest import Graph


def norm_cite(c: str) -> str:
    """'Tex. Tax Code § 151.401(a), (b)' -> 'Tex. Tax Code § 151.401' so law and finance share Statute nodes."""
    return re.sub(r"\(.*$|,.*$", "", c).strip()


def _statute(g: Graph, cite: str, **props):
    return g.node("Statute", f"statute:{norm_cite(cite)}", text=norm_cite(cite), **props)


def parse_law(g: Graph, data: Path):
    p = data / "law" / "opinions-sample.jsonl"
    if not p.exists():
        return
    amended: dict[str, int] = {}
    g.amended_years = {}
    for line in p.read_text().splitlines():
        d = json.loads(line)
        year = int(d["decided"][:4]) if d.get("decided") else None
        oid = g.node(
            "Opinion",
            f"opinion:{d['doc_id']}",
            text=d["title"],
            holding=d.get("holding"),
            court=d.get("court"),
            jurisdiction=d.get("jurisdiction"),
            decided=d.get("decided"),
            year=year,
            category=(d.get("categories") or [""])[0],
            license=d.get("license"),
            url=d.get("url"),
            domain="law",
        )
        cites = {norm_cite(s["canonical"]): s for s in d["statutes"]}
        am = {norm_cite(k): max(v) for k, v in (d.get("amended_after") or {}).items() if v}
        for k, v in (d.get("amended_after") or {}).items():
            g.amended_years.setdefault(norm_cite(k), set()).update(v)
        for c in am:
            cites.setdefault(c, {"canonical": c, "interprets": False})
        for c, s in cites.items():
            sid = _statute(g, c, domain="law")
            if c in am:
                amended[c] = max(amended.get(c, 0), am[c])
            stale = c in am and year is not None and am[c] > year
            props = {"prov": "opinions.jsonl:statutes", "interprets": bool(s.get("interprets"))}
            if stale:
                props.update(stale=True, stale_reason=f"{c} amended in {am[c]}, after the {year} decision")
            g.edge(oid, "RESTS_ON", sid, **props)
    for c, y in amended.items():
        g.nodes[f"statute:{c}"][1]["amended_latest"] = y


def parse_finance(g: Graph, data: Path):
    d = data / "finance"
    if not (d / "state-base-rates.json").exists():
        return
    rates = json.loads((d / "state-base-rates.json").read_text())["rates"]
    rules = {r["state"]: r for r in json.loads((d / "state-filing-rules.json").read_text())["rules"]}
    for r in rates:
        st = r["agency"]
        sid = _statute(g, r["cite"], domain="finance", corpus_id=r.get("corpus_id"))
        rid = g.node(
            "Rule",
            f"rule:salestax-rate:{st}",
            text=f"{r['name']}: {r['rate_ppm'] / 10000:g}% (as of {r['as_of']})",
            kind="sales_tax_rate",
            state=st,
            rate_pct=r["rate_ppm"] / 10000,
            as_of=r["as_of"],
            domain="finance",
        )
        g.edge(rid, "RESTS_ON", sid, prov="state-base-rates.json:cite")
        fr = rules.get(st)
        comp = g.node(
            "Computation",
            f"calc:salestax-return:{st}",
            text=f"{st} sales tax return computation",
            state=st,
            domain="finance",
        )
        g.edge(comp, "RESTS_ON", rid, prov="derived: return uses the state base rate")
        if fr:
            fid = g.node(
                "Rule",
                f"rule:salestax-filing:{st}",
                text=f"{st} sales tax return due day {fr['due_day']} ({fr['due_rule']})",
                kind="filing_rule",
                state=st,
                domain="finance",
            )
            fsid = _statute(g, fr["cite"], domain="finance", corpus_id=fr.get("corpus_id"))
            g.edge(fid, "RESTS_ON", fsid, prov="state-filing-rules.json:cite")
            g.edge(comp, "RESTS_ON", fid, prov="derived: return uses the filing rule")
    w = json.loads((d / "us-federal-2026.json").read_text())
    src = w["source"]
    pub = g.node(
        "Source",
        f"source:{src['corpus_id']}",
        text=f"{src['publication']} ({src['year']}), {src['license']}",
        url=src.get("url"),
        domain="finance",
    )
    for name in w.get("schedules", {}):
        sch = g.node(
            "Rule",
            f"rule:withholding:{name}",
            text=f"Federal income tax withholding {name} schedule, {w['year']}",
            kind="withholding_schedule",
            domain="finance",
        )
        g.edge(sch, "RESTS_ON", pub, prov="us-federal-2026.json:source")
    comp = g.node(
        "Computation",
        "calc:withholding:us-federal",
        text="Payroll federal income tax withholding computation",
        domain="finance",
    )
    for name in w.get("schedules", {}):
        g.edge(comp, "RESTS_ON", f"rule:withholding:{name}", prov="derived: computation uses the schedule")


def parse_health(g: Graph, data: Path):
    p = data / "health" / "synthetic.json"
    if not p.exists():
        return
    j = json.loads(p.read_text())
    for code, title in j["icd10"].items():
        g.node("IcdCode", f"icd10:{code}", text=f"{code} {title}", domain="health", synthetic=False)
    for gl in j["guidelines"]:
        gid = g.node(
            "Guideline",
            f"guideline:{gl['id']}",
            text=gl["title"],
            version=gl["version"],
            domain="health",
            synthetic=True,
        )
        g.edge(gid, "ABOUT", f"icd10:{gl['icd10']}")
    studies = {s["id"]: s for s in j["studies"]}
    for s in j["studies"]:
        g.node(
            "Study",
            f"study:{s['id']}",
            text=f"{s['title']} ({s['year']})" + (" RETRACTED" if s["retracted"] else ""),
            retracted=s["retracted"],
            year=s["year"],
            domain="health",
            synthetic=True,
        )
    recs = {r["id"]: r for r in j["recommendations"]}
    for r in j["recommendations"]:
        rid = g.node(
            "Recommendation",
            f"rec:{r['id']}",
            text=r["text"],
            status=r["status"],
            strength=r["strength"],
            domain="health",
            synthetic=True,
        )
        g.edge(rid, "PART_OF", f"guideline:{r['guideline']}")
        for sid in r["studies"]:
            props = {"prov": "synthetic.json:studies"}
            if studies[sid]["retracted"]:
                props.update(stale=True, stale_reason=f"{sid} is retracted")
            g.edge(rid, "RESTS_ON", f"study:{sid}", **props)
    for o in j["order_sets"]:
        oid = g.node("OrderSet", f"orderset:{o['id']}", text=o["title"], domain="health", synthetic=True)
        for rid in o["recs"]:
            props = {"prov": "synthetic.json:order_sets"}
            if recs[rid]["status"] != "active":
                props.update(stale=True, stale_reason=f"{rid} is {recs[rid]['status']}")
            g.edge(oid, "RESTS_ON", f"rec:{rid}", **props)
    for s in j["supersedes"]:
        g.edge(f"rec:{s['new']}", "SUPERSEDES", f"rec:{s['old']}", prov="synthetic.json:supersedes")


def assurance_rests_on(g: Graph):
    """Mirror the proof relationships onto RESTS_ON so one query serves every domain."""
    for n in g.nodes.values():
        if (
            n[0]
            in ("Project", "Change", "Requirement", "Scenario", "Task", "Claim", "Decl", "LeanFile", "Axiom", "Dataset")
            and "domain" not in n[1]
        ):
            n[1]["domain"] = "assurance"
    for s, rel, d, p in list(g.edges):
        if rel in ("PROVEN_BY", "USES"):
            props = {"prov": f"mirror of {rel}"}
            if rel == "PROVEN_BY" and g.nodes[s][1].get("status") != "proved":
                props.update(stale=True, stale_reason=f"claim status is {g.nodes[s][1].get('status')}")
            g.edge(s, "RESTS_ON", d, **props)


def parse_domains(g: Graph, data: Path):
    assurance_rests_on(g)
    parse_law(g, data)
    parse_finance(g, data)
    parse_health(g, data)
    from .events_geo import parse_events_geo

    parse_events_geo(g, data)
