"""Refuse model-written Cypher that is not grounded in the store's real schema, before it runs.

A text-to-Cypher model invents labels, relationship types and properties. `check()` catches that without executing anything:

  static   write clauses (unless allowed), APOC/GDS calls, `USE` of any name but neo4j/system
  engine   EXPLAIN in relate-db: parse and semantic errors, deprecations, cartesian products
  grounded every label, relationship type and property key must exist in this store (`db.schema.*`),
           with the closest real names offered, so the model can repair the query instead of guessing again

`q.cypher()` (CLI, MCP, chat, harness code mode) calls `enforce()`; the harness can call `check()` for the structured report.
The report also lists what the statement touched and how much of it is grounded, as plain facts for whoever scores it.
"""

from __future__ import annotations

import difflib
import re
import weakref
from dataclasses import dataclass, field

STRIP_STR = re.compile(r"'(?:\\.|[^'\\])*'|\"(?:\\.|[^\"\\])*\"|`[^`]*`")
WRITE = re.compile(r"\b(CREATE|MERGE|DELETE|DETACH|SET|REMOVE|DROP|LOAD|FOREACH)\b", re.I)
APOC_GDS = re.compile(r"\b(?:apoc|gds)\.[A-Za-z_][\w.]*", re.I)
USE = re.compile(r"^\s*(?:EXPLAIN\s+|PROFILE\s+)?USE\s+(`[^`]+`|[\w.]+)", re.I)
NODE = re.compile(r"\(\s*(\w*)\s*:\s*([\w|&!%]+)\s*(?:\{([^{}]*)\})?")
REL = re.compile(r"\[\s*(\w*)\s*:\s*([\w|]+)\s*(?:\*[\d.]*)?\s*(?:\{([^{}]*)\})?")
PROP_ACCESS = re.compile(r"\b(\w+)\.(\w+)\b")
MAP_KEY = re.compile(r"(\w+)\s*:")
# properties the engine adds or every graph here relies on, even if no node of that label has set them yet
ALWAYS = {"id"}


@dataclass
class Schema:
    labels: set[str]
    rel_types: set[str]
    node_props: dict[str, set[str]]
    rel_props: dict[str, set[str]]


@dataclass
class Issue:
    code: str
    message: str
    suggest: list[str] = field(default_factory=list)


@dataclass
class Report:
    ok: bool
    errors: list[Issue]
    warnings: list[Issue]
    used: dict[str, list[str]]
    grounded: dict[str, int]

    def as_dict(self) -> dict:
        return {
            "ok": self.ok,
            "errors": [vars(i) for i in self.errors],
            "warnings": [vars(i) for i in self.warnings],
            "used": self.used,
            "grounded": self.grounded,
        }

    def hint(self) -> str:
        parts = []
        for i in self.errors:
            s = f" Did you mean: {', '.join(i.suggest)}?" if i.suggest else ""
            parts.append(f"{i.code}: {i.message}.{s}")
        return " ".join(parts)


def read_schema(conn) -> Schema:
    def rows(q):
        cur = conn.execute(q)
        return [r.data() if hasattr(r, "data") else dict(r) for r in cur]

    node_props: dict[str, set[str]] = {}
    for r in rows("CALL db.schema.nodeTypeProperties()"):
        for lab in r.get("nodeLabels") or []:
            node_props.setdefault(lab, set())
            if r.get("propertyName"):
                node_props[lab].add(r["propertyName"])
    rel_props: dict[str, set[str]] = {}
    for r in rows("CALL db.schema.relTypeProperties()"):
        t = re.sub(r"[\[\]:]", "", r.get("relType", ""))
        rel_props.setdefault(t, set())
        if r.get("propertyName"):
            rel_props[t].add(r["propertyName"])
    labels = {r["label"] for r in rows("CALL db.labels()")} | set(node_props)
    rels = {r["relationshipType"] for r in rows("CALL db.relationshipTypes()")} | set(rel_props)
    return Schema(labels, rels, node_props, rel_props)


def _close(name: str, pool) -> list[str]:
    low = {p.lower(): p for p in pool}
    hits = difflib.get_close_matches(name.lower(), list(low), n=3, cutoff=0.5)
    return [low[h] for h in hits]


_CACHE: weakref.WeakKeyDictionary = weakref.WeakKeyDictionary()


def schema_of(conn, refresh: bool = False) -> Schema:
    """Schema of the store behind `conn`, cached per connection (28 ms to read); writes refresh it."""
    try:
        if not refresh and conn in _CACHE:
            return _CACHE[conn]
        _CACHE[conn] = sch = read_schema(conn)
        return sch
    except TypeError:  # connection type without weakref support
        return read_schema(conn)


def invalidate(conn) -> None:
    try:
        _CACHE.pop(conn, None)
    except TypeError:
        pass


def check(
    conn,
    stmt: str,
    params: dict | None = None,
    write: bool = False,
    schema: Schema | None = None,
    names: bool | None = None,
) -> Report:
    """`names` checks labels, types and properties against `schema` (default: the store); default is on for reads only.
    A generator of write statements (an importer) passes its declared `Schema` with write=True, names=True."""
    names = (not write) if names is None else names
    errors: list[Issue] = []
    warnings: list[Issue] = []
    used: dict[str, list[str]] = {"labels": [], "relationships": [], "properties": []}
    bare = STRIP_STR.sub("''", stmt)

    if not write and WRITE.search(bare):
        errors.append(Issue("WRITE", "statement contains a write clause; this path is read-only"))
    for m in APOC_GDS.finditer(bare):
        errors.append(Issue("NO_LIBRARY", f"{m.group(0)}: relate has no APOC or GDS library; use a built-in function"))
    u = USE.match(bare)
    if u and u.group(1).strip("`").lower() not in {"neo4j", "system"}:
        errors.append(Issue("USE_NAMESPACE", f"USE {u.group(1)}: the only namespaces are neo4j and system"))

    sch = schema or schema_of(conn, refresh=write)
    from .queries import LABELS

    sch = Schema(
        sch.labels | set(LABELS), sch.rel_types, sch.node_props, sch.rel_props
    )  # labels the importers add later
    var_label: dict[str, str] = {}
    prop_checks: list[tuple[str, str, str]] = []  # (kind, owner, property)

    for m in NODE.finditer(bare):
        var, expr, props = m.group(1), m.group(2), m.group(3)
        labs = [x for x in re.split(r"[|&!%]", expr) if x]
        for lab in labs:
            used["labels"].append(lab)
            if names and lab not in sch.labels:
                errors.append(
                    Issue("UNKNOWN_LABEL", f"label {lab} does not exist in this store", _close(lab, sch.labels))
                )
        if len(labs) == 1 and labs[0] in sch.labels:
            if var:
                var_label[var] = labs[0]
            for k in MAP_KEY.findall(props or ""):
                prop_checks.append(("node", labs[0], k))
    for m in REL.finditer(bare):
        var, expr, props = m.group(1), m.group(2), m.group(3)
        types = [x for x in expr.split("|") if x]
        for t in types:
            used["relationships"].append(t)
            if names and t not in sch.rel_types:
                errors.append(
                    Issue(
                        "UNKNOWN_REL", f"relationship type {t} does not exist in this store", _close(t, sch.rel_types)
                    )
                )
        if len(types) == 1 and types[0] in sch.rel_types:
            if var:
                var_label["rel:" + var] = types[0]
            for k in MAP_KEY.findall(props or ""):
                prop_checks.append(("rel", types[0], k))
    for m in PROP_ACCESS.finditer(bare):
        owner, prop = m.group(1), m.group(2)
        if owner in var_label:
            prop_checks.append(("node", var_label[owner], prop))
        elif "rel:" + owner in var_label:
            prop_checks.append(("rel", var_label["rel:" + owner], prop))

    seen = set()
    for kind, owner, prop in prop_checks:
        if (kind, owner, prop) in seen:
            continue
        seen.add((kind, owner, prop))
        used["properties"].append(f"{owner}.{prop}")
        known = (sch.node_props if kind == "node" else sch.rel_props).get(owner, set())
        if (
            names and known and prop not in known | ALWAYS
        ):  # no known properties: label not populated, nothing to compare
            errors.append(
                Issue("UNKNOWN_PROPERTY", f"{owner} has no property {prop}", _close(prop, known) or sorted(known)[:8])
            )

    if not errors:  # the engine pass: only worth running once the names are real
        try:
            cur = conn.execute("EXPLAIN " + re.sub(r"^\s*EXPLAIN\s+", "", stmt, flags=re.I), params or {})
            cur.fetchall()
            for n in cur.consume().notifications or []:
                code = n.get("gql_status", "")
                if n.get("category") == "DEPRECATION":
                    warnings.append(Issue("DEPRECATED", f"{n.get('description', '')} {n.get('remedy', '')}".strip()))
                elif code == "03N90":
                    warnings.append(Issue("CARTESIAN", "the MATCH patterns share no join anchor"))
        except Exception as e:  # relate.Error and subclasses
            errors.append(Issue("PARSE", str(e).splitlines()[0][:240]))

    total = sum(len(v) for v in used.values())
    bad = sum(1 for e in errors if e.code.startswith("UNKNOWN"))
    grounded = {"names": total, "grounded": max(total - bad, 0), "refused": bad}
    return Report(not errors, errors, warnings, used, grounded)


def check_many(
    conn, stmts: list[str], write: bool = False, schema: Schema | None = None, names: bool | None = None
) -> dict:
    """Check a batch (generated importer output). Returns {ok, checked, failed: [{statement, errors}], warnings}."""
    failed, warnings = [], []
    for st in stmts:
        rep = check(conn, st, None, write, schema, names)
        if not rep.ok:
            failed.append({"statement": st[:200], "errors": [vars(e) for e in rep.errors]})
        warnings += [{"statement": st[:200], **vars(w)} for w in rep.warnings]
    return {"ok": not failed, "checked": len(stmts), "failed": failed, "warnings": warnings}


def enforce(conn, stmt: str, params: dict | None = None, write: bool = False) -> Report:
    """Raise QueryError (exit code 6, "rejected") when the statement is not grounded; otherwise return the report."""
    from .queries import QueryError

    rep = check(conn, stmt, params, write)
    if not rep.ok:
        first = rep.errors[0]
        if first.code == "WRITE":
            raise QueryError(
                "statement contains a write clause", "re-run with --write, or use a read-only MATCH/RETURN statement", 6
            )
        raise QueryError(first.message, rep.hint() + " Schema: `CALL db.schema.nodeTypeProperties()`.", code=6)
    return rep
