"""Typed, read-only graph API for code mode. Agents write short Python against `g` instead of making one tool call per step.

Every method wraps an existing sovctx query and returns plain lists/dicts (no envelopes) so programs stay short.
Nothing here writes. `cypher` goes through sovctx.queries.cypher, which rejects write clauses.
API_DOC is generated from the signatures and first doc lines; `search_api` serves it in slices (progressive disclosure).
"""

from __future__ import annotations

import inspect
from typing import Any

from sovctx import queries as q
from sovctx import reason as rs
from sovctx.forecast import forecast as _forecast

Row = dict[str, Any]


def _rows(env) -> list[Row]:
    return env["rows"] if isinstance(env, dict) and "rows" in env else env


class GraphAPI:
    """Read-only facade bound to one open store."""

    def __init__(self, conn):
        self._c = conn

    # ---- entities
    def resolve(self, citation: str) -> str | None:
        """Statute id for a citation in any spelling ('Tex. Tax Code 151.052', 'CRS 14-10-115'), or None."""
        r = q.resolve(self._c, citation)
        return r.get("id") if r.get("matched") else None

    def statute(self, id_or_citation: str) -> Row | None:
        """Statute card: id, text, jurisdiction, authority, events, decisions, aliases. Accepts an id or a citation."""
        sid = id_or_citation if id_or_citation.startswith("statute:") else self.resolve(id_or_citation)
        if not sid:
            return None
        canon = q.run(self._c, "MATCH (s:Statute {id: $i}) RETURN s.text AS text", {"i": sid}, 1)["rows"]
        if not canon:
            return None
        r = q.resolve(self._c, canon[0]["text"])
        return (
            {k: r.get(k) for k in ("id", "text", "jurisdiction", "authority", "events", "decisions", "aliases")}
            if r.get("matched")
            else {"id": sid, "text": canon[0]["text"]}
        )

    def node(self, id: str) -> Row | None:
        """Any node: id, label, domain, text."""
        r = q.run(
            self._c,
            "MATCH (n {id: $i}) RETURN n.id AS id, labels(n)[0] AS label, n.domain AS domain, coalesce(n.text, n.id) AS text",
            {"i": id},
            1,
        )["rows"]
        return r[0] if r else None

    # ---- reliance
    def dependents(self, id: str, limit: int = 200) -> list[Row]:
        """Everything resting on a node (any domain): domain, label, id, text, hops."""
        return _rows(q.dependents(self._c, id, limit))

    def rests_on(self, id: str, limit: int = 200) -> list[Row]:
        """What a node rests on, transitively."""
        return _rows(q.rests_on(self._c, id, limit))

    def stale_support(self, id: str) -> list[Row]:
        """Stale RESTS_ON edges leaving a node: support id, reason. Empty list = no stale support."""
        return q.run(
            self._c,
            "MATCH (a {id: $i})-[r:RESTS_ON {stale: true}]->(b) RETURN b.id AS support, r.stale_reason AS reason ORDER BY support",
            {"i": id},
            100,
        )["rows"]

    def flagged(self, domain: str | None = None, limit: int = 500) -> list[Row]:
        """Nodes whose direct support went stale: domain, label, id, text, why."""
        return _rows(q.at_risk(self._c, domain, limit)["directly_stale"])

    def why(self, id: str) -> Row:
        """Proof that a node lost footing: verdict, strength, derivations (rule, premises, basis), prior verdicts."""
        return rs.explain(self._c, id)

    # ---- time
    def timeline(self, id_or_citation: str) -> list[Row]:
        """Amendment events on a provision in order: at, precision, source, decisions_outdated."""
        return _rows(q.timeline(self._c, id_or_citation)["events"])

    def last_amended(self, id_or_citation: str) -> str | None:
        """ISO date of the latest recorded amendment, or None."""
        ev = self.timeline(id_or_citation)
        return ev[-1]["at"] if ev else None

    def as_of(self, id: str, date: str) -> Row:
        """Reliance on a statute as of an ISO date: decisions_in_scope, outdated_by_then, amendments_after_date (list of dates)."""
        r = q.as_of(self._c, id, date)
        return {
            "as_of": r["as_of"],
            "decisions_in_scope": r["decisions_in_scope"],
            "outdated_by_then": r["outdated_by_then"],
            "amendments_after_date": [e["at"] for e in r["amendments_after_date"]["rows"]],
        }

    def events(self, start: str, end: str, limit: int = 200) -> list[Row]:
        """Amendments effective between two ISO dates with decisions outdated."""
        return _rows(q.event_feed(self._c, start, end, limit))

    def forecast(self, id: str, months: int = 12) -> Row:
        """Base-rate chance a statute is amended within N months, dependents, would_flip."""
        return _forecast(self._c, id, months)

    # ---- queues
    def agenda(self, domain: str | None = None, limit: int = 20) -> list[Row]:
        """Open review items ranked by strength: id, rule, subject, text, strength, basis, lag_days, support."""
        return [{k: v for k, v in i.items() if k != "premises"} for i in rs.agenda(self._c, domain, limit)["items"]]

    def triage(self, domain: str | None = None, limit: int = 20) -> list[Row]:
        """Flags grouped by root cause: root_cause, what, flags, mean_strength, priority, last_change, action."""
        return rs.triage(self._c, domain, limit)["groups"]

    def jurisdictions(self) -> list[Row]:
        """Per state: state, geoid, decisions, flagged, statutes."""
        return _rows(q.jurisdictions(self._c))

    def counts(self) -> list[Row]:
        """Node counts by label."""
        return _rows(q.summary(self._c)["nodes"])

    def cypher(self, statement: str, limit: int = 200) -> list[Row]:
        """Read-only Cypher (write clauses rejected). Use when no method fits."""
        return _rows(q.cypher(self._c, statement, limit=limit))


METHODS = [n for n, f in inspect.getmembers(GraphAPI, inspect.isfunction) if not n.startswith("_")]


def _sig(name):
    f = getattr(GraphAPI, name)
    sig = str(inspect.signature(f)).replace("self, ", "").replace("(self)", "()")
    return f"g.{name}{sig}", (inspect.getdoc(f) or "").splitlines()[0]


API = {n: _sig(n) for n in METHODS}
API_DOC = "\n".join(f"{s}  # {d}" for s, d in API.values())


def search_api(query: str = "", detail: bool = False) -> dict:
    """Signatures whose name or doc contains any query word; empty query lists names only (cheapest)."""
    words = [w.lower() for w in query.split() if w]
    if not words:
        return {"methods": METHODS, "hint": "call again with a word (e.g. 'amend', 'depend', 'flag') for signatures"}
    hits = [(s, d) for n, (s, d) in API.items() if any(w in (n + " " + d).lower() for w in words)]
    return {"matches": [f"{s}  # {d}" if detail or len(hits) <= 6 else s for s, d in hits] or [], "of": len(METHODS)}
