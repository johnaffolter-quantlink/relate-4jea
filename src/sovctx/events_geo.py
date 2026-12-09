"""Event knowledge graph, authority alignment, and GEOID/GIS layers.

Nodes   Event (amendment, typed dates, precision, bitemporal), Authority (public-corpus provision), Jurisdiction (state/county, GEOID, point)
Edges   AMENDS (event->statute), NEXT (event->event, time order per provision), OUTDATES (event->decision resting on that provision),
        ALIGNED_TO (statute->authority), SAME_AS (variant spellings), IN_JURISDICTION, PART_OF
Typed values (date/point) are created after load by TYPED_STATEMENTS; the graph carries ISO strings so every exporter stays JSON.
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from .align import aliases, canon_key, jurisdiction_of
from .ingest import Graph

REVIEW_MONTHS = 24

TYPED_STATEMENTS = [
    "MATCH (e:Event) SET e.start_d = date(e.at_start), e.end_d = date(e.at_end), e.recorded_d = date(e.recorded)",
    "MATCH (o:Opinion) WHERE o.decided IS NOT NULL SET o.decided_d = date(o.decided)",
    "MATCH (j:Jurisdiction) WHERE j.lat IS NOT NULL SET j.loc = point({latitude: j.lat, longitude: j.lon})",
]

# Named point index: serves point.distance(...) < r and point.withinBBox when that is the only WHERE predicate (see geo.py).
# Kept out of TYPED_STATEMENTS because the page and the Neo4j export replay that list; the index matters for the store file.
POINT_INDEX_STATEMENT = "CREATE POINT INDEX jurisdiction_loc IF NOT EXISTS FOR (j:Jurisdiction) ON (j.loc)"


def _span(at: str) -> tuple[str, str, str]:
    """ISO-8601 value of any precision -> (precision, first day, last day)."""
    if len(at) == 4:
        return "year", f"{at}-01-01", f"{at}-12-31"
    if len(at) == 7:
        y, m = int(at[:4]), int(at[5:])
        last = (date(y + (m == 12), m % 12 + 1, 1) - date(y, m, 1)).days
        return "month", f"{at}-01", f"{at}-{last:02d}"
    return "day", at, at


def _months_before(d: date, n: int) -> date:
    y, m = divmod(d.year * 12 + d.month - 1 - n, 12)
    return date(y, m + 1, min(d.day, 28))


def parse_events_geo(g: Graph, data: Path):
    auth_p, geo_p = data / "align" / "authority.json", data / "geo" / "jurisdictions.json"
    authority = json.loads(auth_p.read_text())["statutes"] if auth_p.exists() else {}
    _align(g, authority)
    _events(g, authority)
    if geo_p.exists():
        _geo(g, json.loads(geo_p.read_text()))


def _align(g: Graph, authority: dict):
    by_canon: dict[str, list[str]] = {}
    for sid, (label, props) in list(g.nodes.items()):
        if label != "Statute":
            continue
        cite = props["text"]
        key = canon_key(cite)
        props.update(
            canon=key, aliases=aliases(cite), jur=jurisdiction_of(cite), aligned=key in authority if key else False
        )
        if key:
            by_canon.setdefault(key, []).append(sid)
        a = authority.get(key or "")
        if a:
            aid = g.node(
                "Authority",
                f"auth:{key}",
                text=a["citation"],
                corpus_id=a["corpus_id"],
                status=a["status"],
                chars=a["chars"],
                source=a["source"],
                retrieved=a["retrieved"],
                domain=props.get("domain"),
            )
            g.edge(
                sid,
                "ALIGNED_TO",
                aid,
                prov="canonical-key match to the public statute corpus",
                method="canonical-key",
                confidence=1.0,
            )
    for key, ids in by_canon.items():
        for other in sorted(ids)[1:]:
            g.edge(
                other,
                "SAME_AS",
                sorted(ids)[0],
                prov="canonical-key: same provision, different spelling",
                method="canonical-key",
            )


def _events(g: Graph, authority: dict):
    stat_by_canon = {p["canon"]: sid for sid, (lab, p) in g.nodes.items() if lab == "Statute" and p.get("canon")}
    years = getattr(g, "amended_years", {})
    stat_years = {}
    for cite, ys in years.items():
        sid = f"statute:{cite}"
        if sid in g.nodes:
            stat_years[sid] = ys
    per_statute: dict[str, list[dict]] = {}
    for key, a in authority.items():
        sid = stat_by_canon.get(key)
        if sid:
            for e in a["events"]:
                per_statute.setdefault(sid, []).append({**e, "source": "corpus-history", "recorded": a["retrieved"]})
    for sid, ys in stat_years.items():
        have = {e["at"][:4] for e in per_statute.get(sid, []) if e["precision"] == "day"}
        for y in sorted(ys):
            if str(y) not in have:
                per_statute.setdefault(sid, []).append(
                    {
                        "at": str(y),
                        "precision": "year",
                        "kind": "amended",
                        "evidence": "decision-data status signal: statute amended in " + str(y),
                        "source": "decision-data",
                        "recorded": None,
                    }
                )
    opinions: dict[str, list[tuple[str, str, dict]]] = {}
    for s, rel, d, props in g.edges:
        if rel == "RESTS_ON" and d in g.nodes and g.nodes[d][0] == "Statute" and g.nodes[s][0] == "Opinion":
            opinions.setdefault(d, []).append((s, g.nodes[s][1].get("decided"), props))
    for sid, evs in per_statute.items():
        evs.sort(key=lambda e: _span(e["at"])[1])
        prev = None
        cite = g.nodes[sid][1]["text"]
        for e in evs:
            prec, a0, a1 = _span(e["at"])
            eid = g.node(
                "Event",
                f"event:{g.nodes[sid][1].get('canon') or cite}:{e['at']}",
                text=f"{cite} amended {e['at']}",
                kind=e["kind"],
                at=e["at"],
                precision=prec,
                at_start=a0,
                at_end=a1,
                recorded=e.get("recorded"),
                source=e["source"],
                evidence=e["evidence"],
                domain=g.nodes[sid][1].get("domain"),
                statute=sid,
            )
            g.edge(eid, "AMENDS", sid, prov=e["source"])
            if prev:
                g.edge(prev, "NEXT", eid, prov="time order on one provision")
            prev = eid
            g.nodes[sid][1]["amended_latest"] = max(g.nodes[sid][1].get("amended_latest") or 0, int(e["at"][:4]))
            for oid, decided, props in opinions.get(sid, []):
                if not decided:
                    continue
                later = (e["at"][:4] > decided[:4]) if prec == "year" else (a0 > decided)
                if later:
                    lag = (date.fromisoformat(a0) - date.fromisoformat(decided)).days
                    g.edge(
                        eid,
                        "OUTDATES",
                        oid,
                        prov="event after decision date, decision rests on the amended provision",
                        lag_days=lag,
                    )
                    if not props.get("stale"):
                        props.update(stale=True, stale_reason=f"{cite} amended {e['at']}, after the {decided} decision")
    # finance review: an amendment effective within REVIEW_MONTHS before the corpus snapshot
    for s, rel, d, props in g.edges:
        if rel != "RESTS_ON" or g.nodes[s][0] != "Rule" or g.nodes[d][0] != "Statute":
            continue
        a = authority.get(g.nodes[d][1].get("canon") or "")
        if not a or not a.get("retrieved"):
            continue
        snap = date.fromisoformat(a["retrieved"])
        recent = [
            e
            for e in a["events"]
            if e["precision"] == "day" and _months_before(snap, REVIEW_MONTHS) <= date.fromisoformat(e["at"]) <= snap
        ]
        if recent:
            latest = max(e["at"] for e in recent)
            props.update(
                review=True,
                review_reason=f"{g.nodes[d][1]['text']} has {len(recent)} amendment(s) effective in the {REVIEW_MONTHS} months before the {a['retrieved']} snapshot, latest {latest}; re-verify the rule",
            )


def _geo(g: Graph, geo: dict):
    nat = g.node("Jurisdiction", "jur:US", text="United States (federal)", level="nation", domain="geo")
    for s in geo["states"]:
        if not s["usps"]:
            continue
        sid = g.node(
            "Jurisdiction",
            f"jur:US-{s['usps']}",
            text=f"{s['name']} ({s['usps']})",
            level="state",
            geoid=s["geoid"],
            usps=s["usps"],
            name=s["name"],
            lat=s["lat"],
            lon=s["lon"],
            px=s["px"],
            py=s["py"],
            domain="geo",
        )
        g.edge(sid, "PART_OF", nat, prov="us-atlas")
    state_by_fips = {s["geoid"]: f"jur:US-{s['usps']}" for s in geo["states"] if s["usps"]}
    for c in geo["counties"]:
        cid = g.node(
            "Jurisdiction",
            f"geo:{c['geoid']}",
            text=f"{c['name']} County, {geo_usps(geo, c['state'])}",
            level="county",
            geoid=c["geoid"],
            name=c["name"],
            lat=c["lat"],
            lon=c["lon"],
            px=c["px"],
            py=c["py"],
            domain="geo",
        )
        g.edge(cid, "PART_OF", state_by_fips[c["state"]], prov="GEOID prefix: county GEOID starts with the state GEOID")
    for sid, (label, p) in list(g.nodes.items()):
        jur = (
            p.get("jurisdiction")
            if label == "Opinion"
            else p.get("jur")
            if label == "Statute"
            else (p.get("state") if label == "Rule" else None)
        )
        if jur and f"jur:{jur}" in g.nodes:
            g.edge(
                sid, "IN_JURISDICTION", f"jur:{jur}", prov="citation prefix" if label == "Statute" else "source field"
            )


def geo_usps(geo: dict, fips: str) -> str:
    return next(s["usps"] for s in geo["states"] if s["geoid"] == fips)
