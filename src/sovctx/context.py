"""Context nodes: one hyperedge-style node that groups the nodes and edges of an answer path, chat turn or saved view.

    from sovctx import context
    context.ensure(conn)                                         # constraints, idempotent
    cid = context.save(conn, "path", "Is this form still current?", members=[("form:fl-150", "anchor"), ("statute:fam-3620", "evidence")],
                       edges=[("form:fl-150", "RESTS_ON", "statute:fam-3620")], tags=["topic:family"])
    bundle = context.get(conn, cid)       # plain dict: shareable across pages, returned by the MCP tool as-is
    context.load(conn2, bundle)           # replay a bundle elsewhere (same ids, same provenance)
    context.verticals(conn, cid)          # {"law": 2} ; len > 1 means it crosses verticals

Rules: ids are content hashes (same members + edges + kind = same Context, so saves are idempotent); members and tags go through MERGE;
every INCLUDES edge carries available_at, license and source_id (the store's required provenance); a Context never changes
the nodes it points at.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
from importlib import resources

import yaml

SPEC = yaml.safe_load(resources.files("sovctx").joinpath("schema_data/context.yaml").read_text())
SRC, LIC = "sovctx-context", "CC0-1.0"
_PROPS = ("id", "name", "title", "cite", "status", "as_of", "kind", "date", "decided", "vertical")


def ensure(conn) -> None:
    """Named constraints so a Context or Tag id cannot repeat. Safe to call on every start."""
    for q in (
        "CREATE CONSTRAINT sovctx_context_key IF NOT EXISTS FOR (n:Context) REQUIRE n.id IS NODE KEY",
        "CREATE CONSTRAINT sovctx_tag_key IF NOT EXISTS FOR (n:Tag) REQUIRE n.id IS NODE KEY",
        "CREATE CONSTRAINT sovctx_includes_src IF NOT EXISTS FOR ()-[r:INCLUDES]-() REQUIRE r.source_id IS NOT NULL",
        "CREATE CONSTRAINT sovctx_includes_lic IF NOT EXISTS FOR ()-[r:INCLUDES]-() REQUIRE r.license IS NOT NULL",
        "CREATE CONSTRAINT sovctx_includes_at IF NOT EXISTS FOR ()-[r:INCLUDES]-() REQUIRE r.available_at IS NOT NULL",
        "CREATE FULLTEXT INDEX sovctx_context_title IF NOT EXISTS FOR (n:Context) ON EACH [n.title]",
        "CREATE CONSTRAINT sovctx_tagged_src IF NOT EXISTS FOR ()-[r:TAGGED]-() REQUIRE r.source_id IS NOT NULL",
    ):
        conn.execute(q)


def vertical_of(label: str | None, nid: str, props: dict | None = None) -> str:
    v = (props or {}).get("vertical")
    if v in SPEC["verticals"]:
        return v
    if label in SPEC["by_label"]:
        return SPEC["by_label"][label]
    return SPEC["by_id_prefix"].get(nid.split(":", 1)[0], "unknown")


def _tag_id(t: str) -> str:
    ns, _, name = t.partition(":")
    if ns not in SPEC["tag_namespaces"] or not name:
        raise ValueError(f"tag {t!r}: use <namespace>:<name>, namespace one of {SPEC['tag_namespaces']}")
    return f"tag:{ns}:{name}"


def context_id(kind: str, members, edges) -> str:
    key = json.dumps([kind, sorted(m[0] for m in members), sorted(map(list, edges))])
    return "ctx:" + hashlib.sha1(key.encode()).hexdigest()[:12]


def _one(conn, q, **p):
    return next(iter(conn.execute(q, p)), None)


def save(conn, kind, title, members, edges=(), tags=(), *, available_at=None, source_id=SRC, license=LIC) -> str:
    """members: [(node_id, role)]; edges: [(src_id, REL_TYPE, dst_id)] already in the store. Returns the Context id."""
    if kind not in SPEC["kinds"]:
        raise ValueError(f"kind {kind!r} not in {SPEC['kinds']}")
    members = [(m, "step") if isinstance(m, str) else tuple(m) for m in members]
    for _, role in members:
        if role not in SPEC["roles"]:
            raise ValueError(f"role {role!r} not in {SPEC['roles']}")
    if not members:
        raise ValueError("a context needs at least one member")
    day = available_at or dt.date.today().isoformat()
    cid = context_id(kind, members, edges)
    found = {}
    for i, (nid, role) in enumerate(members):
        r = _one(conn, "MATCH (n {id:$id}) RETURN labels(n)[0] AS l, n.vertical AS v LIMIT 1", id=nid)
        if r is None:
            raise LookupError(f"member {nid!r} is not in the store")
        found[nid] = vertical_of(r["l"], nid, {"vertical": r["v"]})
    vs = sorted(set(found.values()))
    conn.execute(
        "MERGE (c:Context {id:$id}) SET c.kind=$k, c.title=$t, c.verticals=$vs, c.edges=$e, c.n_members=$n, "
        "c.source_id=$s, c.license=$l, c.available_at=date($d)",
        {
            "id": cid,
            "k": kind,
            "t": title,
            "vs": vs,
            "e": json.dumps(sorted(map(list, edges))),
            "n": len(members),
            "s": source_id,
            "l": license,
            "d": day,
        },
    )
    for i, (nid, role) in enumerate(members):
        conn.execute(
            "MATCH (c:Context {id:$c}) MATCH (n {id:$n}) MERGE (c)-[r:INCLUDES]->(n) "
            "SET r.role=$role, r.ord=$i, r.source_id=$s, r.license=$l, r.available_at=date($d)",
            {"c": cid, "n": nid, "role": role, "i": i, "s": source_id, "l": license, "d": day},
        )
    tag(
        conn,
        cid,
        [*tags, *(f"vertical:{v}" for v in vs if v != "unknown")],
        available_at=day,
        source_id=source_id,
        license=license,
    )
    return cid


def tag(conn, node_id: str, tags, *, available_at=None, source_id=SRC, license=LIC) -> list[str]:
    """Tag a Context or any node. Returns the tag ids."""
    day = available_at or dt.date.today().isoformat()
    out = []
    for t in tags:
        tid = _tag_id(t)
        conn.execute(
            "MERGE (:Tag {id:$id, ns:$ns, name:$nm})", {"id": tid, "ns": tid.split(":")[1], "nm": tid.split(":", 2)[2]}
        )
        conn.execute(
            "MATCH (n {id:$n}) MATCH (t:Tag {id:$t}) MERGE (n)-[r:TAGGED]->(t) SET r.source_id=$s, r.license=$l, r.available_at=date($d)",
            {"n": node_id, "t": tid, "s": source_id, "l": license, "d": day},
        )
        out.append(tid)
    return out


def get(conn, cid: str) -> dict:
    """The shareable bundle: plain JSON types, small node summaries, member order and roles, edge refs, tags."""
    c = _one(
        conn,
        "MATCH (c:Context {id:$id}) RETURN c.kind AS kind, c.title AS title, c.verticals AS vs, c.edges AS e, "
        "c.source_id AS s, c.license AS l, toString(c.available_at) AS d",
        id=cid,
    )
    if c is None:
        raise LookupError(cid)
    members = []
    for r in conn.execute(
        "MATCH (:Context {id:$id})-[r:INCLUDES]->(n) RETURN labels(n)[0] AS label, r.role AS role, r.ord AS ord, "
        "properties(n) AS p ORDER BY r.ord",
        {"id": cid},
    ):
        p = {k: v for k, v in r["p"].items() if k in _PROPS and isinstance(v, (str, int, float, bool))}
        members.append(
            {
                "id": p.get("id"),
                "label": r["label"],
                "role": r["role"],
                "ord": r["ord"],
                "vertical": vertical_of(r["label"], p.get("id", ""), p),
                "props": p,
            }
        )
    tags = [
        r["t"]
        for r in conn.execute("MATCH (:Context {id:$id})-[:TAGGED]->(t:Tag) RETURN t.id AS t ORDER BY t", {"id": cid})
    ]
    return {
        "id": cid,
        "kind": c["kind"],
        "title": c["title"],
        "verticals": list(c["vs"] or []),
        "members": members,
        "edges": json.loads(c["e"] or "[]"),
        "tags": tags,
        "source_id": c["s"],
        "license": c["l"],
        "available_at": c["d"],
        "crosses_verticals": len(c["vs"] or []) > 1,
    }


def load(conn, bundle: dict) -> str:
    """Replay a bundle in another store. Members must already exist there (a bundle carries references, not data)."""
    members = [(m["id"], m["role"]) for m in sorted(bundle["members"], key=lambda m: m["ord"])]
    own = [t for t in bundle.get("tags", []) if not t.startswith("tag:vertical:")]
    return save(
        conn,
        bundle["kind"],
        bundle["title"],
        members,
        [tuple(e) for e in bundle["edges"]],
        [t.removeprefix("tag:") for t in own],
        available_at=bundle["available_at"],
        source_id=bundle["source_id"],
        license=bundle["license"],
    )


def verticals(conn, cid: str) -> dict:
    out: dict = {}
    for m in get(conn, cid)["members"]:
        out[m["vertical"]] = out.get(m["vertical"], 0) + 1
    return out


def search(conn, text: str, limit: int = 10) -> list[dict]:
    """Full-text search over saved path titles (relate SEARCH clause, BM25)."""
    q = (
        "MATCH (c:Context) SEARCH c IN (FULLTEXT INDEX sovctx_context_title FOR $q LIMIT $lim) "
        "RETURN c.id AS id, c.title AS title, c.verticals AS verticals"
    )
    return [dict(r) for r in conn.execute(q, {"q": text, "lim": limit})]


def find(
    conn, *, tag_id: str | None = None, vertical: str | None = None, kind: str | None = None, limit: int = 50
) -> list[dict]:
    """List contexts, newest first, optionally by tag, vertical or kind. For the page's 'saved paths' list and the MCP tool."""
    q = "MATCH (c:Context)"
    if tag_id:
        q += "-[:TAGGED]->(:Tag {id:$tag})"
    q += " WHERE ($v IS NULL OR $v IN c.verticals) AND ($k IS NULL OR c.kind=$k) "
    q += (
        "RETURN c.id AS id, c.kind AS kind, c.title AS title, c.verticals AS verticals, c.n_members AS n, toString(c.available_at) AS at "
        "ORDER BY c.available_at DESC, c.id LIMIT $lim"
    )
    return [
        dict(r) for r in conn.execute(q, {"tag": tag_id and _tag_id(tag_id), "v": vertical, "k": kind, "lim": limit})
    ]


# ---- MCP surface: three small tools, dispatched by mcp_server like templates ----
_S = {"type": "string"}
MCP_TOOLS = {
    "sovctx_context_save": (
        "Save an answer path as a Context: members with roles, edges and tags. Idempotent; returns its id.",
        {"kind": _S, "title": _S, "members": {"type": "array"}, "edges": {"type": "array"}, "tags": {"type": "array"}},
        ["kind", "title", "members"],
    ),
    "sovctx_context_get": (
        "Read a saved Context by id, or find them by tag, vertical or kind.",
        {"id": _S, "find": {"type": "object"}},
        [],
    ),
    "sovctx_add_data": (
        "Check a pack folder against the six gates and load it. Dry run by default; a person confirms the load.",
        {"path": _S, "dry_run": {"type": "boolean"}},
        ["path"],
    ),
}


def lookup(conn, name, a):
    """Dispatch for mcp_server: a zero-argument callable, or None for other tools."""
    if name == "sovctx_context_save":
        a["kind"], a["title"], a["members"]
        members = [(m["id"], m.get("role", "step")) if isinstance(m, dict) else m for m in a["members"]]
        edges = [tuple(e) for e in (a.get("edges") or ())]
        return lambda: {"id": save(conn, a["kind"], a["title"], members, edges, a.get("tags") or ())}
    if name == "sovctx_context_get":
        return lambda: get(conn, a["id"]) if a.get("id") else find(conn, **(a.get("find") or {}))
    if name == "sovctx_add_data":
        a["path"]
        from . import adddata

        return lambda: adddata.add_pack(conn, a["path"], dry_run=a.get("dry_run", True))
    return None
