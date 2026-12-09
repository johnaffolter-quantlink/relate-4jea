"""What the agents believed on a date versus what is true now (Relate cookbook: bitemporal-decisions).

Valid time lives on Event (start_d, end_d); record time lives on Disposition (at, ts) and Event (recorded_d).
A verdict is visible from its record time on, never earlier, and nothing is deleted: a newer verdict supersedes by being later.
"""

from __future__ import annotations

import datetime as dt

from .queries import QueryError, require


def _iso(t):
    try:
        d = dt.datetime.fromisoformat(str(t).replace("Z", "+00:00"))
    except ValueError as e:
        raise QueryError(f"not a date: {t!r}", "use ISO 8601, e.g. 2026-12-01 or 2026-12-01T09:00:00Z") from e
    if d.tzinfo is None:
        d = d.replace(tzinfo=dt.UTC)
    return d.astimezone(dt.UTC).isoformat()


def believed(conn, target, known_at, amended_by=None):
    """Verdicts on a node as the log knew them at `known_at` (ISO), the latest per author, and what has changed since."""
    require(conn, target)
    t = _iso(known_at)
    rows = [
        dict(r)
        for r in conn.execute(
            "MATCH (d:Disposition)-[:DISPOSES]->(n {id: $i}) RETURN d.id AS id, d.author AS author, d.verdict AS verdict, d.reason AS reason, d.at AS at ORDER BY d.at, d.id",
            {"i": target},
        ).fetchall()
    ]
    known = [r for r in rows if _iso(r["at"]) <= t]
    latest = {}
    for r in known:
        latest[r["author"]] = r
    verdicts = {r["verdict"] for r in latest.values()}
    state = "no-verdict" if not latest else ("disputed" if len(verdicts - {"needs-info"}) > 1 else sorted(verdicts)[0])
    later = [r for r in rows if _iso(r["at"]) > t]
    return {"node": target, "known_at": t, "state": state, "verdicts": list(latest.values()), "learned_later": later}


def timeline(conn, target):
    """Every verdict in record order: the audit trail of how belief changed."""
    require(conn, target)
    return [
        dict(r)
        for r in conn.execute(
            "MATCH (d:Disposition)-[:DISPOSES]->(n {id: $i}) RETURN d.at AS at, d.author AS author, d.verdict AS verdict, d.reason AS reason ORDER BY d.at, d.id",
            {"i": target},
        ).fetchall()
    ]


def lag_days(valid_d, recorded_d):
    """Cookbook lag: positive means learned after it took effect (a late correction); negative means planned ahead."""
    a, b = dt.date.fromisoformat(valid_d[:10]), dt.date.fromisoformat(recorded_d[:10])
    return (b - a).days
