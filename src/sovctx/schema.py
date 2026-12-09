"""The schema `sovctx init` applies. One function, idempotent, no preview flag needed.

    from sovctx import schema
    with open_store(path) as conn:
        report = schema.apply(conn)      # graph type + indexes + required edge provenance
        schema.check(conn)               # {"ok": bool, "missing": [...], ...}

Order matters and is encoded here (found by testing on relate-db 1.6.0):
  1. graph type: unified type over 51 labels (open type: other labels are accepted). If the store already has a type, it is
     cleared first in its own transaction, because relate refuses to drop and re-create similar key constraints in one.
  2. backfill: edges that predate provenance get available_at/license/source_id from a fixed evidence table (no-op on a fresh store)
  3. provenance constraints (named, IF NOT EXISTS) on cross-source relationship types the graph type does not declare
  4. indexes (named, IF NOT EXISTS) and typed constraints
`apply` clears the current graph type, so constraints you added by hand while a type was current are dropped; named
sovctx_* ones are recreated, others are not. `store_ontology` is optional and needs RELATE_PREVIEW=ontology.
"""

from __future__ import annotations

import os
import re
from importlib import resources

PROV_RELS = [
    "RESTS_ON",
    "OUTDATES",
    "AMENDS",
    "ALIGNED_TO",
    "SAME_AS",
    "SUPERSEDES",
    "RECLASSIFIES",
    "ANTICIPATES",
    "RETRACTS",
]
IMPORTED = "2026-11-20"  # build date of the committed store; basis `imported`
EDICT = "US state-government edict/public record (metadata + cite strings only)"
# (rel, existing edge prov note, source_id expr, license expr, available_at expr, basis); a=start node, r=edge
RULES = [
    ("RESTS_ON", "opinions.jsonl:statutes", "'opinions.jsonl'", "a.license", "date(a.decided)", "decision-date"),
    (
        "OUTDATES",
        "event after decision date, decision rests on the amended provision",
        "coalesce(a.source,'amendment-history')",
        f"'{EDICT}'",
        "a.start_d",
        "effective-date",
    ),
    ("AMENDS", "decision-data", "'decision-data'", f"'{EDICT}'", "a.start_d", "effective-date"),
    ("AMENDS", "corpus-history", "'corpus-history'", f"'{EDICT}'", "a.start_d", "effective-date"),
    (
        "ALIGNED_TO",
        "canonical-key match to the public statute corpus",
        "'authority.json'",
        f"'{EDICT}'",
        f"date('{IMPORTED}')",
        "imported",
    ),
    (
        "SUPERSEDES",
        "synthetic.json:supersedes",
        "'synthetic.json'",
        "'synthetic; project-original'",
        f"date('{IMPORTED}')",
        "imported",
    ),
]
FALLBACK = (
    "coalesce(r.prov,'unknown')",
    "'project-original'",
    f"date('{IMPORTED}')",
    "imported",
)  # other RESTS_ON edges


def _data(name: str) -> str:
    return resources.files("sovctx").joinpath("schema_data", name).read_text(encoding="utf-8")


def statements(text: str) -> list[str]:
    body = "\n".join(l for l in text.splitlines() if not l.strip().startswith("//"))
    return [s.strip() for s in re.split(r";\s*\n", body + "\n") if s.strip()]


def _current_type_empty(conn) -> bool:
    rows = list(conn.execute("SHOW CURRENT GRAPH TYPE"))
    return not rows or rows[0]["specification"].strip() in ("{}", "")


def _graph_type(conn, strict: bool) -> str:
    name = "graph_type.strict.cypher.txt" if strict else "graph_type.cypher.txt"
    if not _current_type_empty(conn):
        conn.execute("ALTER CURRENT GRAPH TYPE SET {}")  # own transaction; see module docstring
    for s in statements(_data(name)):
        conn.execute(s)
    return "strict" if strict else "base"


def undeclared_prov_rels(conn) -> list[str]:
    spec = list(conn.execute("SHOW CURRENT GRAPH TYPE"))[0]["specification"]
    return [t for t in PROV_RELS if f"[:`{t}`" not in spec]


def backfill(conn) -> dict:
    """Fill the three provenance properties where missing. Idempotent. Returns coverage per relationship type."""
    for t, prov, sid, lic, av, basis in RULES:
        conn.execute(
            f"MATCH (a)-[r:{t}]->(b) WHERE r.prov = $p AND r.available_at IS NULL "
            f"SET r.source_id = {sid}, r.license = {lic}, r.available_at = {av}, r.available_basis = '{basis}'",
            {"p": prov},
        )
    sid, lic, av, basis = FALLBACK
    conn.execute(
        f"MATCH (a)-[r:RESTS_ON]->(b) WHERE r.available_at IS NULL AND r.prov IS NOT NULL "
        f"SET r.source_id = {sid}, r.license = {lic}, r.available_at = {av}, r.available_basis = '{basis}'"
    )
    out = {}
    for t in PROV_RELS:
        row = list(
            conn.execute(
                f"MATCH ()-[r:{t}]->() RETURN count(*) AS n, count(r.available_at) AS a, count(r.license) AS l, count(r.source_id) AS s"
            )
        )[0]
        out[t] = dict(row)
    return out


def apply(conn, *, strict: bool = False, provenance: bool = True, indexes: bool = True) -> dict:
    """Apply the unified schema. `strict` puts NOT NULL provenance on declared relationship types inside the graph type."""
    rep = {"graph_type": _graph_type(conn, strict)}
    if provenance:
        rep["backfill"] = backfill(conn)
        want = set(undeclared_prov_rels(conn))
        for s in statements(_data("provenance.cypher.txt")):
            m = re.search(r"\[r:(\w+)\]", s)
            if m and m.group(1) in want:
                conn.execute(s)
        rep["provenance_on"] = sorted(want)
    if indexes:
        for s in statements(_data("indexes.cypher.txt")):
            conn.execute(s)
    rep["constraints"] = len(list(conn.execute("SHOW CONSTRAINTS")))
    rep["indexes"] = len(list(conn.execute("SHOW INDEXES")))
    return rep


def check(conn) -> dict:
    """What `apply` should have left behind. `ok` is False when anything is missing. An index counts as present when any
    index (under any name) covers the same entity, label and property, because relate skips a named CREATE INDEX when an
    equivalent one exists."""
    idx = list(conn.execute("SHOW INDEXES"))
    covered = {
        (r["entityType"], tuple(r["labelsOrTypes"] or ()), tuple(r["properties"] or ()))
        for r in idx
        if r["type"] == "RANGE"
    }
    names = {r["name"] for r in idx} | {r["name"] for r in conn.execute("SHOW CONSTRAINTS")}
    missing = []
    for s in statements(_data("indexes.cypher.txt")):
        m = re.match(
            r"CREATE INDEX (sovctx_\w+) IF NOT EXISTS FOR (\(n:(\w+)\)|\(\)-\[r:(\w+)\]-\(\)) ON \(\w\.(\w+)\)", s
        )
        if m:
            key = (
                ("NODE", (m.group(3),), (m.group(5),)) if m.group(3) else ("RELATIONSHIP", (m.group(4),), (m.group(5),))
            )
            if key not in covered and m.group(1) not in names:
                missing.append(m.group(1))
    undeclared = set(undeclared_prov_rels(conn))
    for s in statements(_data("provenance.cypher.txt")):
        m = re.search(r"CONSTRAINT (sovctx_\w+) IF NOT EXISTS FOR \(\)-\[r:(\w+)\]", s)
        if m and m.group(2) in undeclared and m.group(1) not in names:
            missing.append(m.group(1))
    gt = not _current_type_empty(conn)
    return {"ok": not missing and gt, "missing": sorted(missing), "graph_type": gt}


def store_ontology(conn) -> bool:
    """Optional: keep the OGS document with the store so agents can read it with db.ontology.get(). Preview feature."""
    if "ontology" not in os.environ.get("RELATE_PREVIEW", ""):
        return False
    conn.execute("CALL db.ontology.set($o)", {"o": _data("ontology.yaml")})
    return True
