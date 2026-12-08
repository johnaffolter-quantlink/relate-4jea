"""Real-time forecast for a provision: how likely it is to be amended again, and what would flip if it is.

Hazard is the observed amendment rate (events per year over the span the graph has seen for that provision), turned into the
chance of at least one amendment in the next `months` months: p = 1 - exp(-rate * months / 12). It is a base-rate model, not a
legislative forecast. `backtest` measures it: rank provisions by rate using only events before a cutoff and compare with the
amendments that actually followed.
"""

from __future__ import annotations

import datetime as dt
import math

from . import coord
from . import queries as q


def _years(a: str, b: str) -> float:
    return max((dt.date.fromisoformat(b) - dt.date.fromisoformat(a)).days / 365.25, 1.0)


def forecast(conn, statute: str, months: int = 12, today: str | None = None, agent: str | None = None):
    q.require(conn, statute)
    today = today or dt.date.today().isoformat()
    ev = [
        r["d"]
        for r in q.run(
            conn,
            "MATCH (e:Event)-[:AMENDS]->(s {id: $s}) WHERE e.start_d IS NOT NULL RETURN toString(e.start_d) AS d ORDER BY d",
            {"s": statute},
            10**6,
        )["rows"]
    ]
    rate = (len(ev) / _years(ev[0], today)) if ev else 0.0
    p = 1 - math.exp(-rate * months / 12)
    dep = q.run(
        conn,
        "MATCH (o)-[r:RESTS_ON]->(s {id: $s}) RETURN o.id AS id, coalesce(r.stale, false) AS stale",
        {"s": statute},
        10**6,
    )["rows"]
    fresh = [d["id"] for d in dep if not d["stale"]]
    out = {
        "statute": statute,
        "amendments_seen": len(ev),
        "first": ev[0] if ev else None,
        "last": ev[-1] if ev else None,
        "rate_per_year": round(rate, 3),
        "p_amended_within": {"months": months, "probability": round(p, 3)},
        "dependents": len(dep),
        "already_stale": len(dep) - len(fresh),
        "would_flip": len(fresh),
        "expected_flips": round(p * len(fresh), 2),
        "model": "base rate (Poisson) from this graph's events; not a legislative forecast",
    }
    if agent:
        out["lease_collisions"] = coord.check(conn, agent, statute, "edit")
    return out


def backtest(conn, cutoff: str = "2020-01-01", end: str | None = None, k: int = 20):
    """Rank statutes by pre-cutoff amendment rate; precision@k against amendments after the cutoff. Compared with a no-model baseline."""
    end = end or dt.date.today().isoformat()
    rows = q.run(
        conn,
        "MATCH (e:Event)-[:AMENDS]->(s:Statute) WHERE e.start_d IS NOT NULL RETURN s.id AS s, toString(e.start_d) AS d",
        {},
        10**7,
    )["rows"]
    by: dict = {}
    for r in rows:
        by.setdefault(r["s"], []).append(r["d"])
    cands = {s: d for s, d in by.items() if any(x < cutoff for x in d)}
    later = {s for s, d in cands.items() if any(cutoff <= x <= end for x in d)}
    rate = {s: sum(1 for x in d if x < cutoff) / _years(min(d), cutoff) for s, d in cands.items()}
    ranked = sorted(cands, key=lambda s: (-rate[s], s))
    top = ranked[:k]
    hits = sum(1 for s in top if s in later)
    base = len(later) / len(cands) if cands else 0.0
    return {
        "cutoff": cutoff,
        "end": end,
        "candidates": len(cands),
        "amended_after_cutoff": len(later),
        "base_rate": round(base, 3),
        "k": k,
        "precision_at_k": round(hits / k, 3) if k else None,
        "lift_over_base": round((hits / k) / base, 2) if base and k else None,
    }
