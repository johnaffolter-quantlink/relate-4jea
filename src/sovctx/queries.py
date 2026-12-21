"""Agent-ready queries. Every function returns an envelope dict; errors carry a `hint` that says how to fix them."""

from __future__ import annotations

import datetime as dt
import re

WRITE_RE = re.compile(r"\b(CREATE|MERGE|DELETE|DETACH|SET|REMOVE|DROP|LOAD)\b", re.I)
LABELS_SHARED = (
    "Opinion",
    "Statute",
    "Event",
    "Authority",
    "Jurisdiction",
    "Rule",
    "Study",
    "Recommendation",
    "OrderSet",
    "Claim",
    "Decl",
    "Disposition",
)
LABELS = [
    "Project",
    "Change",
    "Requirement",
    "Scenario",
    "Task",
    "Claim",
    "Decl",
    "LeanFile",
    "Axiom",
    "Dataset",
    "Note",
    "Disposition",
    "Lease",
    "Fork",
    "Problem",
    "Edit",
    "Rationale",
    "Prediction",
    "Observation",
    "EvalContext",
    "Opinion",
    "Statute",
    "Rule",
    "Computation",
    "Source",
    "Guideline",
    "Recommendation",
    "Study",
    "OrderSet",
    "IcdCode",
    "Event",
    "Authority",
    "Jurisdiction",
    "Meta",
]


class QueryError(Exception):
    def __init__(self, msg, hint, code=1):
        super().__init__(msg)
        self.hint, self.code = hint, code


def run(conn, cypher, params=None, limit=50):
    cur = conn.execute(cypher, params or {})
    rows, cols = [], None
    for i, r in enumerate(cur):
        if i >= limit:
            return {"columns": cols, "rows": rows, "truncated": True, "limit": limit}
        d = r.data()
        cols = list(d.keys())
        rows.append(d)
    return {"columns": cols or [], "rows": rows, "truncated": False, "limit": limit}


def _exists(conn, id_):
    return bool(run(conn, "MATCH (n {id: $i}) RETURN n.id AS id", {"i": id_}, 1)["rows"])


def _close(conn, id_, n=5):
    frag = re.split(r"[:.]", id_)[-1][:12]
    rows = run(conn, "MATCH (n) WHERE n.id CONTAINS $f RETURN n.id AS id LIMIT $n", {"f": frag, "n": n})["rows"]
    return [r["id"] for r in rows]


def require(conn, id_):
    if not _exists(conn, id_):
        raise QueryError(
            f"no node with id {id_!r}",
            "ids look like opinion:cap:9488519 or statute:Tex. Tax Code § 151.052; `sovctx why` and `sovctx receipt` also take "
            f"a citation (52 S.W.3d 171) or a case name (Williams v. Lara). Close matches: {_close(conn, id_)}",
        )


def summary(conn, limit=50):
    nodes = run(conn, "MATCH (n) RETURN labels(n)[0] AS label, count(*) AS n ORDER BY n DESC", limit=limit)
    rels = run(conn, "MATCH ()-[r]->() RETURN type(r) AS rel, count(*) AS n ORDER BY n DESC", limit=limit)
    return {"nodes": nodes, "relationships": rels}


def impact(conn, id_, limit=50):
    """Who depends on id_: dependent declarations (by depth), claims they prove, projects touched."""
    require(conn, id_)
    deps = run(
        conn,
        "MATCH p=(x:Decl)-[:USES*1..12]->(t:Decl {id: $i}) "
        "RETURN x.id AS id, x.project AS project, min(length(p)) AS depth ORDER BY depth, id",
        {"i": id_},
        limit,
    )
    claims = run(
        conn,
        "MATCH (c:Claim)-[:PROVEN_BY]->(d:Decl) WHERE d.id = $i OR (d)-[:USES*1..12]->(:Decl {id: $i}) "
        "RETURN DISTINCT c.id AS id, c.status AS status, c.text AS text ORDER BY id",
        {"i": id_},
        limit,
    )
    return {
        "target": id_,
        "edge_provenance": "USES edges are name-matched from Lean source (heuristic), PROVEN_BY from claims.yaml",
        "dependent_decls": deps,
        "claims_at_risk": claims,
    }


def proof(conn, claim_id, limit=50):
    require(conn, claim_id)
    c = run(
        conn,
        "MATCH (c:Claim {id: $i}) RETURN c.text AS text, c.status AS status, c.blocker AS blocker, c.dangling AS dangling",
        {"i": claim_id},
        1,
    )
    decls = run(
        conn,
        "MATCH (c:Claim {id: $i})-[:PROVEN_BY]->(d:Decl)-[:DEFINED_IN]->(f:LeanFile) "
        "RETURN d.id AS decl, f.path AS file ORDER BY decl",
        {"i": claim_id},
        limit,
    )
    support = run(
        conn,
        "MATCH (:Claim {id: $i})-[:PROVEN_BY]->(:Decl)-[:USES*1..12]->(s:Decl) "
        "RETURN DISTINCT s.id AS id, s.kind AS kind ORDER BY id",
        {"i": claim_id},
        limit,
    )
    axioms = run(
        conn,
        "MATCH (:Claim {id: $i})-[:PROVEN_BY]->(:Decl)-[:USES*0..12]->(:Decl)-[:USES_AXIOM]->(a:Axiom) "
        "RETURN DISTINCT a.name AS axiom, a.standard AS standard",
        {"i": claim_id},
        limit,
    )
    return {"claim": c, "proved_by": decls, "supporting_decls": support, "axioms": axioms}


def stale(conn, limit=50):
    dangling = run(conn, "MATCH (c:Claim) WHERE c.dangling = true RETURN c.id AS id, c.missing AS missing", limit=limit)
    unproved = run(
        conn,
        "MATCH (c:Claim) WHERE c.status <> 'proved' RETURN c.id AS id, c.status AS status, c.blocker AS blocker ORDER BY status, id",
        limit=limit,
    )
    open_tasks = run(
        conn,
        "MATCH (ch:Change)-[:HAS_TASK]->(t:Task) WHERE t.done = false RETURN ch.id AS change, t.text AS task",
        limit=limit,
    )
    reach = {
        r["id"]
        for r in run(
            conn,
            "MATCH (:Claim)-[:PROVEN_BY]->(p:Decl)-[:USES*0..12]->(u:Decl) RETURN DISTINCT u.id AS id",
            limit=10**6,
        )["rows"]
    }
    allt = run(
        conn,
        "MATCH (d:Decl) WHERE d.kind IN ['theorem','lemma'] RETURN d.id AS id, d.project AS project ORDER BY id",
        limit=10**6,
    )["rows"]
    orphans = [r for r in allt if r["id"] not in reach]
    bad_ax = run(
        conn,
        "MATCH (d:Decl)-[:USES_AXIOM]->(a:Axiom) WHERE a.standard = false RETURN d.id AS decl, a.name AS axiom",
        limit=limit,
    )
    return {
        "dangling_claims": dangling,
        "claims_not_proved": unproved,
        "open_tasks": open_tasks,
        "theorems_not_reaching_any_claim": {
            "rows": orphans[:limit],
            "truncated": len(orphans) > limit,
            "total": len(orphans),
        },
        "nonstandard_axioms": bad_ax,
    }


def rights(conn, limit=50):
    return run(
        conn,
        "MATCH (p:Project)-[:HAS_DATASET]->(d:Dataset) "
        "RETURN d.id AS id, p.id AS project, d.legal_basis AS legal_basis, d.third_party_personal_data AS third_party_pii, "
        "d.permitted_uses AS permitted_uses, "
        "CASE WHEN d.legal_basis = 'unknown' OR d.third_party_personal_data = 'present' THEN 'BLOCKED for external use' ELSE 'review' END AS verdict",
        limit=limit,
    )


def neighbors(conn, id_, limit=50):
    require(conn, id_)
    out = run(
        conn,
        "MATCH (a {id: $i})-[r]->(b) RETURN 'out' AS dir, type(r) AS rel, b.id AS id LIMIT $l",
        {"i": id_, "l": limit},
        limit,
    )
    inn = run(
        conn,
        "MATCH (a {id: $i})<-[r]-(b) RETURN 'in' AS dir, type(r) AS rel, b.id AS id LIMIT $l",
        {"i": id_, "l": limit},
        limit,
    )
    return {"id": id_, "outgoing": out, "incoming": inn}


def projects(conn, limit=50):
    return run(
        conn,
        "MATCH (p:Project) OPTIONAL MATCH (p)-[:HAS_CLAIM]->(c:Claim) OPTIONAL MATCH (p)-[:REFERENCES]->(q:Project) "
        "RETURN p.id AS id, p.external AS external, count(DISTINCT c) AS claims, collect(DISTINCT q.id) AS references ORDER BY id",
        limit=limit,
    )


def remember(conn, target, text, author="agent"):
    require(conn, target)
    if not text.strip():
        raise QueryError("empty note", "pass non-empty text")
    nid = f"note:{dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%S%f')}"
    conn.execute(
        "MATCH (t {id: $t}) CREATE (n:Note {id: $n, text: $x, author: $a, at: $at})-[:NOTE_ON]->(t)",
        {"t": target, "n": nid, "x": text, "a": author, "at": dt.datetime.now(dt.timezone.utc).isoformat()},
    )
    return {"created": nid, "on": target}


def recall(conn, target, limit=50):
    require(conn, target)
    return run(
        conn,
        "MATCH (n:Note)-[:NOTE_ON]->(t {id: $t}) RETURN n.id AS id, n.author AS author, n.at AS at, n.text AS text ORDER BY at",
        {"t": target},
        limit,
    )


def cypher(conn, stmt, params=None, write=False, limit=50):
    """Run one statement. Refused before it runs when it writes (without `write`), calls APOC/GDS, or names a label,
    relationship type or property that does not exist in the store (see cypher_guard)."""
    from .cypher_guard import enforce, invalidate

    enforce(conn, stmt, params, write)
    try:
        return run(conn, stmt, params, limit)
    finally:
        if write:
            invalidate(conn)  # the statement may have created labels, types or properties


SEARCHABLE = {
    "claim": "Claim",
    "requirement": "Requirement",
    "task": "Task",
    "change": "Change",
    "decl": "Decl",
    "opinion": "Opinion",
    "statute": "Statute",
    "recommendation": "Recommendation",
    "rule": "Rule",
}


def search(conn, text, kind="claim", k=5):
    """Vector nearest neighbors of `text` among nodes of one kind (offline lexical embedding, see embed.py)."""
    from .embed import split_ident

    if kind not in SEARCHABLE:
        raise QueryError(f"unknown kind {kind!r}", f"use one of {sorted(SEARCHABLE)}")
    label = SEARCHABLE[kind]
    try:
        vec = _qvec(conn, split_ident(text) if kind == "decl" else text)
    except QueryError as e:
        if "fastembed" not in e.args[0]:
            raise
        return _keyword_search(conn, text, label, k)
    return run(
        conn,
        f"MATCH (n:{label}) SEARCH n IN (VECTOR INDEX vec_{label.lower()} FOR $v LIMIT $k) SCORE AS score "
        "RETURN n.id AS id, round(score, 3) AS score, coalesce(n.text, n.title, n.name) AS text ORDER BY score DESC",
        {"v": vec, "k": k},
        k,
    )


def _keyword_search(conn, text, label, k):
    """Fallback when the store's embedding model is not installed: rank by how many query words the text contains."""
    words = sorted({w.lower() for w in re.findall(r"[A-Za-z0-9]{3,}", text)})
    if not words:
        raise QueryError("nothing to search for", "give at least one word")
    score = " + ".join(
        f"CASE WHEN toLower(coalesce(n.text, n.name, '')) CONTAINS $w{i} THEN 1 ELSE 0 END" for i in range(len(words))
    )
    params = {f"w{i}": w for i, w in enumerate(words)}
    params["k"] = k
    out = run(
        conn,
        f"MATCH (n:{label}) WITH n, {score} AS score WHERE score > 0 "
        "RETURN n.id AS id, score, coalesce(n.text, n.name) AS text ORDER BY score DESC, id LIMIT $k",
        params,
        k,
    )
    out["note"] = (
        "keyword match (fastembed not installed, so no semantic ranking); pip install fastembed for vector search"
    )
    return out


def find(conn, text, label="Opinion", k=8):
    """Full-text search (no model, no extra install) joined to the graph in one statement: hits plus how many of their supports went stale."""
    if label not in ("Opinion", "Statute"):
        raise QueryError(f"no full-text index on {label!r}", "use Opinion or Statute")
    words = re.findall(r"[A-Za-z0-9]{2,}", text)
    if not words:
        raise QueryError("nothing to search for", "give at least one word")
    return run(
        conn,
        f"MATCH (node:{label}) SEARCH node IN (FULLTEXT INDEX {label.lower()}_t FOR $q LIMIT $k) SCORE AS score "
        "OPTIONAL MATCH (node)-[r:RESTS_ON]->(s) "
        "RETURN node.id AS id, round(score, 3) AS score, substring(coalesce(node.text, ''), 0, 120) AS text, "
        "count(r) AS supports, count(CASE WHEN r.stale = true THEN 1 END) AS stale_supports ORDER BY score DESC LIMIT $k",
        {"q": " ".join(words), "k": k},
        k,
    )


def hybrid(conn, text, k=3, limit=50):
    """One Cypher statement: vector SEARCH over claims, then traversal to proving decls and their transitive support."""
    return run(
        conn,
        "MATCH (c:Claim) SEARCH c IN (VECTOR INDEX vec_claim FOR $v LIMIT $k) SCORE AS score "
        "OPTIONAL MATCH (p:Project)-[:HAS_CLAIM]->(c) "
        "OPTIONAL MATCH (c)-[:PROVEN_BY]->(d:Decl) "
        "OPTIONAL MATCH (d)-[:USES*1..12]->(s:Decl) "
        "RETURN c.id AS id, round(score, 3) AS score, c.text AS text, c.status AS status, p.id AS project, "
        "count(DISTINCT d) AS proving_decls, count(DISTINCT s) AS supporting_decls ORDER BY score DESC",
        {"v": _qvec(conn, text), "k": k},
        limit,
    )


def explain(conn, claim_id, limit=50):
    """Shortest USES/USES_AXIOM path from each proving decl of a claim to every axiom it rests on (GQL ANY SHORTEST with a quantified path pattern)."""
    require(conn, claim_id)
    return run(
        conn,
        "MATCH (:Claim {id: $i})-[:PROVEN_BY]->(d:Decl) "
        "MATCH p = ANY SHORTEST (d)-[:USES|USES_AXIOM]->{1,13}(a:Axiom) "
        "RETURN d.id AS from_decl, a.name AS axiom, length(p) AS hops, [n IN nodes(p) | n.id] AS path ORDER BY from_decl, axiom",
        {"i": claim_id},
        limit,
    )


def blast(conn, limit=20):
    """Rank declarations by number of transitive dependents and the claims those reach."""
    return run(
        conn,
        "MATCH (d:Decl) OPTIONAL MATCH (x:Decl)-[:USES*1..12]->(d) "
        "WITH d, count(DISTINCT x) AS dependents WHERE dependents > 0 "
        "OPTIONAL MATCH (c:Claim)-[:PROVEN_BY]->(y:Decl) WHERE y = d OR (y)-[:USES*1..12]->(d) "
        "RETURN d.id AS decl, dependents, count(DISTINCT c) AS claims_reached ORDER BY dependents DESC, claims_reached DESC",
        limit=limit,
    )


def propagate_stale(conn, decl_id, reason="decl changed"):
    """One transaction: mark every claim resting on decl_id as 'stale' and record a Note on each (the audit trail)."""
    require(conn, decl_id)
    ids = [
        r["id"]
        for r in run(
            conn,
            "MATCH (c:Claim)-[:PROVEN_BY]->(y:Decl) WHERE y.id = $i OR (y)-[:USES*1..12]->(:Decl {id: $i}) "
            "RETURN DISTINCT c.id AS id",
            {"i": decl_id},
            10**6,
        )["rows"]
    ]
    conn.autocommit = False
    try:
        for cid in ids:
            conn.execute(
                "MATCH (c:Claim {id: $c}) SET c.stale = true, c.stale_reason = $r",
                {"c": cid, "r": f"{reason}: {decl_id}"},
            )
            remember(conn, cid, f"marked stale: {reason} ({decl_id})", "propagate_stale")
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.autocommit = True
    return {"marked_stale": ids}


def neo4j_cypher(conn, path):
    """Write a Cypher script that recreates the graph in Neo4j 5 (no vectors). Node and edge properties are kept; typed date and point values are rebuilt by the same statements the loader uses."""
    from .events_geo import TYPED_STATEMENTS

    lines = ["// sovctx export for Neo4j 5.9+: cypher-shell < file"]
    for lab in LABELS:
        if lab != "Meta":
            lines.append(f"CREATE INDEX idx_{lab.lower()}_id IF NOT EXISTS FOR (n:{lab}) ON (n.id);")
    for lab in LABELS:
        for r in run(conn, f"MATCH (n:{lab}) RETURN properties(n) AS p", limit=10**7)["rows"]:
            p = {k: v for k, v in r["p"].items() if k != "vec" and k != "loc" and not k.endswith("_d")}
            lines.append(f"CREATE (:{lab} {_lit(p)});")
    for r in run(
        conn,
        "MATCH (a)-[e]->(b) RETURN labels(a)[0] AS la, a.id AS a, type(e) AS t, labels(b)[0] AS lb, b.id AS b, properties(e) AS p",
        limit=10**7,
    )["rows"]:
        lines.append(
            f"MATCH (a:{r['la']} {{id: {_s(r['a'])}}}) MATCH (b:{r['lb']} {{id: {_s(r['b'])}}}) CREATE (a)-[:{r['t']} {_lit(r['p'])}]->(b);"
        )
    lines += [t + ";" for t in TYPED_STATEMENTS]
    path.write_text("\n".join(lines) + "\n")
    return {"written": str(path), "statements": len(lines) - 1}


def _s(v):
    return "'" + str(v).replace("\\", "\\\\").replace("'", "\\'").replace("\n", "\\n").replace("\r", "") + "'"


def _v(v):
    return (
        _s(v)
        if isinstance(v, str)
        else str(v).lower()
        if isinstance(v, bool)
        else "[" + ", ".join(_v(x) for x in v) + "]"
        if isinstance(v, (list, tuple))
        else str(v)
    )


def _lit(p):
    return "{" + ", ".join(f"{k}: {_v(v)}" for k, v in p.items() if v is not None) + "}"


def _qvec(conn, text):
    from . import embed as E

    meta = run(conn, "MATCH (m:Meta {id: 'meta:embed'}) RETURN m.backend AS b", limit=1)["rows"]
    backend = meta[0]["b"] if meta else "hash-256"
    if backend == E.MODEL and not E.have_fastembed():
        raise QueryError(
            "store was built with bge-small embeddings but fastembed is not installed",
            "pip install fastembed (downloads BAAI/bge-small-en-v1.5 once), or rebuild with SOVCTX_EMBED=hash",
        )
    return E.embed(text, backend)


def domains(conn, limit=50):
    return run(
        conn,
        "MATCH (n) WHERE n.domain IS NOT NULL RETURN n.domain AS domain, labels(n)[0] AS label, count(*) AS n ORDER BY domain, n DESC",
        limit=limit,
    )


def at_risk(conn, domain=None, limit=50):
    """Nodes whose support went stale (RESTS_ON edge with stale=true), plus everything resting on them, ranked by chain length."""
    where = "WHERE a.domain = $d" if domain else ""
    p = {"d": domain} if domain else {}
    direct = run(
        conn,
        f"MATCH (a)-[r:RESTS_ON {{stale: true}}]->(b) {where} RETURN a.domain AS domain, labels(a)[0] AS label, a.id AS id, "
        "coalesce(a.text, a.id) AS text, r.stale_reason AS why ORDER BY domain, label, id",
        p,
        limit,
    )
    counts = run(
        conn,
        f"MATCH (a)-[r:RESTS_ON {{stale: true}}]->(b) {where} RETURN a.domain AS domain, labels(a)[0] AS label, count(*) AS stale_edges ORDER BY stale_edges DESC",
        p,
        limit,
    )
    indirect = run(
        conn,
        f"MATCH p = (x)-[:RESTS_ON*1..6]->(a)-[r:RESTS_ON {{stale: true}}]->(b) {where} "
        "RETURN x.domain AS domain, labels(x)[0] AS label, x.id AS id, coalesce(x.text, x.id) AS text, min(length(p)) AS hops, "
        "collect(DISTINCT r.stale_reason)[0] AS root_cause ORDER BY hops, id",
        p,
        limit,
    )
    review = run(
        conn,
        f"MATCH (a)-[r:RESTS_ON {{review: true}}]->(b) {where} RETURN a.domain AS domain, labels(a)[0] AS label, a.id AS id, "
        "coalesce(a.text, a.id) AS text, r.review_reason AS why ORDER BY id",
        p,
        limit,
    )
    return {"summary": counts, "directly_stale": direct, "resting_on_stale": indirect, "needs_review": review}


def dependents(conn, id_, limit=50):
    """Everything that rests on id_ (any domain), with hops and domain."""
    require(conn, id_)
    return run(
        conn,
        "MATCH p = (x)-[:RESTS_ON*1..8]->(t {id: $i}) RETURN x.domain AS domain, labels(x)[0] AS label, x.id AS id, "
        "coalesce(x.text, x.id) AS text, min(length(p)) AS hops ORDER BY hops, domain, id",
        {"i": id_},
        limit,
    )


def rests_on(conn, id_, limit=50):
    """What id_ rests on, transitively (any domain)."""
    require(conn, id_)
    return run(
        conn,
        "MATCH p = (t {id: $i})-[:RESTS_ON*1..8]->(x) RETURN labels(x)[0] AS label, x.id AS id, coalesce(x.text, x.id) AS text, "
        "min(length(p)) AS hops ORDER BY hops, id",
        {"i": id_},
        limit,
    )


# ---- events, geo, alignment, quantified path patterns -------------------------------------------------------------------------------------------

_ISO = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _iso(d: str) -> str:
    if not _ISO.match(d or ""):
        raise QueryError(f"bad date {d!r}", "use ISO-8601 YYYY-MM-DD, e.g. 2015-01-01")
    return d


def _hops(n) -> int:
    n = int(n)
    if not 1 <= n <= 8:
        raise QueryError(f"hops {n} out of range", "use 1..8")
    return n


def qpp(conn, id_, hops=4, limit=50):
    """Everything that rests on id_ within `hops` RESTS_ON steps, found with one quantified path pattern; reports domain, kind and the hop count of the shortest path."""
    require(conn, id_)
    return run(
        conn,
        f"MATCH (d) (()-[r:RESTS_ON]->()){{1,{_hops(hops)}}} (t {{id: $i}}) "
        "RETURN d.domain AS domain, labels(d)[0] AS kind, count(DISTINCT d) AS nodes, min(size(r)) AS min_hops, max(size(r)) AS max_hops ORDER BY min_hops, domain, kind",
        {"i": id_},
        limit,
    )


def stale_chains(conn, domain=None, pre=3, limit=50):
    """Nodes that reach a stale link only through current ones: `pre` fresh RESTS_ON steps, then a stale edge. One quantified path pattern with an inline predicate."""
    w = "WHERE x.domain = $d" if domain else ""
    return run(
        conn,
        f"MATCH (x) (()-[r:RESTS_ON WHERE r.stale IS NULL]->()){{0,{_hops(pre) if pre else 1}}} ()-[s:RESTS_ON {{stale: true}}]->(z) {w} "
        "RETURN x.domain AS domain, labels(x)[0] AS kind, size(r) AS fresh_hops, count(DISTINCT x) AS nodes, collect(DISTINCT s.stale_reason)[0] AS example_reason "
        "ORDER BY domain, fresh_hops",
        {"d": domain} if domain else {},
        limit,
    )


def repeal_kind(evidence):
    """'section' when an amendment's evidence repeals the whole section, 'part' when it repeals a part, else None."""
    t = (evidence or "").lower()
    if re.search(r"entire section repealed|section (?:is |was )?repealed", t):
        return "section"
    return "part" if "repealed" in t else None


def timeline(conn, id_, limit=200):
    """Amendment events on one provision in time order, with how many decisions each one outdates and whether it repeals
    the section ('section') or a part of it ('part')."""
    if not _exists(conn, id_):
        r = resolve(conn, id_)
        if not r.get("id"):
            raise QueryError(
                f"no statute for {id_!r}",
                "pass a statute id (statute:Tex. Tax Code § 151.401) or a citation in any common spelling",
            )
        id_ = r["id"]
    ev = run(
        conn,
        "MATCH (e:Event)-[:AMENDS]->(s:Statute {id: $i}) OPTIONAL MATCH (e)-[o:OUTDATES]->(:Opinion) OPTIONAL MATCH (p:Event)-[:NEXT]->(e) "
        "RETURN e.at AS at, e.precision AS precision, e.source AS source, count(o) AS decisions_outdated, p.at AS after, substring(e.evidence, 0, 110) AS evidence, e.evidence AS full "
        "ORDER BY at",
        {"i": id_},
        limit,
    )
    first = {}
    for r in ev["rows"]:  # the repeal is read from the whole evidence text, which can be longer than the excerpt shown
        full = r.pop("full")
        r["repeal"] = repeal_kind(full)
        # one session-law note often lists several effective dates: print it once, then point back to it
        if full and full in first:
            r["evidence"] = f"(same source as {first[full]})"
        elif full:
            first[full] = r["at"]
    if ev["columns"]:
        ev["columns"] = [c for c in ev["columns"] if c != "full"] + ["repeal"]
    a = run(
        conn,
        "MATCH (s:Statute {id: $i}) OPTIONAL MATCH (s)-[:ALIGNED_TO]->(a:Authority) RETURN s.text AS statute, s.canon AS canon, a.corpus_id AS authority, a.retrieved AS authority_read",
        {"i": id_},
        1,
    )
    return {"statute": a["rows"][0] if a["rows"] else None, "events": ev}


def as_of(conn, id_, on, limit=100):
    """The state of a provision's reliance on a date: decisions already decided, which of them a recorded amendment had outdated by then, and amendments still pending."""
    on = _iso(on)
    require(conn, id_)
    dec = run(
        conn,
        "MATCH (s:Statute {id: $i}) MATCH (o:Opinion)-[:RESTS_ON]->(s) WHERE o.decided_d <= date($d) "
        "OPTIONAL MATCH (e:Event)-[:AMENDS]->(s) WHERE e.end_d <= date($d) AND e.start_d > o.decided_d "
        "WITH o, count(e) AS amendments_since, max(e.at) AS latest RETURN o.id AS id, o.text AS decision, o.decided AS decided, amendments_since, latest "
        "ORDER BY amendments_since DESC, decided",
        {"i": id_, "d": on},
        limit,
    )
    pend = run(
        conn,
        "MATCH (e:Event)-[:AMENDS]->(:Statute {id: $i}) WHERE e.end_d > date($d) RETURN e.at AS at, e.precision AS precision ORDER BY at",
        {"i": id_, "d": on},
        limit,
    )
    rows = dec["rows"]
    return {
        "as_of": on,
        "decisions_in_scope": len(rows),
        "outdated_by_then": sum(1 for r in rows if r["amendments_since"]),
        "decisions": dec,
        "amendments_after_date": pend,
    }


def nearby(conn, lat, lon, km=100.0, level="county", limit=50):
    """Jurisdictions whose anchor point is within km of (lat, lon); the point-index-eligible form lives in geo.py."""
    from . import geo

    return geo.nearby(conn, lat, lon, km, level, limit)


def geoid(conn, value, limit=50):
    """Parse a Census GEOID (state 2, county 5, tract 11, block group 12, block 15 digits) and walk its ancestors and children in the graph."""
    v = str(value).strip()
    levels = {2: "state", 5: "county", 11: "tract", 12: "block group", 15: "block"}
    if not v.isdigit() or len(v) not in levels:
        raise QueryError(
            f"not a GEOID: {value!r}",
            "digits only; lengths 2 (state), 5 (county), 11 (tract), 12 (block group), 15 (block)",
        )
    parts = (
        {"state": v[:2]}
        | ({"county": v[2:5]} if len(v) >= 5 else {})
        | ({"tract": v[5:11]} if len(v) >= 11 else {})
        | ({"block_group": v[11]} if len(v) >= 12 else {})
        | ({"block": v[11:]} if len(v) == 15 else {})
    )
    node = run(
        conn,
        "MATCH (j:Jurisdiction {geoid: $g}) RETURN j.id AS id, j.text AS name, j.level AS level, j.lat AS lat, j.lon AS lon",
        {"g": v},
        1,
    )["rows"]
    anc = run(
        conn,
        "MATCH (j:Jurisdiction {geoid: $g})-[:PART_OF*1..3]->(p) RETURN p.id AS id, p.text AS name, p.geoid AS geoid ORDER BY size(coalesce(p.geoid, ''))",
        {"g": v},
        limit,
    )
    kids = run(
        conn,
        "MATCH (c:Jurisdiction)-[:PART_OF]->(j:Jurisdiction {geoid: $g}) RETURN c.geoid AS geoid, c.text AS name ORDER BY geoid",
        {"g": v},
        limit,
    )
    return {
        "geoid": v,
        "level": levels[len(v)],
        "parts": parts,
        "in_graph": node[0] if node else None,
        "ancestors": anc,
        "children": kids,
        "note": "tract, block group and block are parsed but not loaded; the graph holds states and the counties of TX, CO and CA",
    }


def jurisdictions(conn, limit=60):
    """Per state: decisions, share flagged, statutes, rules. The choropleth in the explorer draws this."""
    return run(
        conn,
        "MATCH (j:Jurisdiction {level: 'state'}) OPTIONAL MATCH (o:Opinion)-[:IN_JURISDICTION]->(j) OPTIONAL MATCH (o)-[r:RESTS_ON {stale: true}]->(:Statute) "
        "WITH j, o, count(r) AS k WITH j, count(o) AS decisions, sum(CASE WHEN k > 0 THEN 1 ELSE 0 END) AS flagged "
        "OPTIONAL MATCH (s:Statute)-[:IN_JURISDICTION]->(j) WITH j, decisions, flagged, count(s) AS statutes WHERE decisions > 0 OR statutes > 0 "
        "RETURN j.usps AS state, j.geoid AS geoid, decisions, flagged, statutes ORDER BY decisions DESC",
        limit=limit,
    )


def resolve(conn, text):
    """Entity resolution: free-text citation -> canonical key -> statute node, with its aliases, authority id and event count."""
    from .align import canon_key

    k = canon_key(text)
    if k is None:
        out = {
            "matched": False,
            "reason": "unrecognized citation form",
            "hint": "try 'Tex. Tax Code § 151.051', '26 USC 3402' or 'C.R.S. 39-26-105'",
        }
        sec = re.search(r"(\d[\d.\-]*\d|\d)\s*(?:\([^)]*\))*\s*$", text.strip())
        if sec:  # ambiguous or partial: offer the provisions that end in this section number, never guess one
            cand = run(
                conn,
                "MATCH (s:Statute) WHERE s.id ENDS WITH $tail RETURN s.id AS id, s.text AS text ORDER BY s.id LIMIT 8",
                {"tail": " " + sec.group(1)},
                8,
            )["rows"]
            if cand:
                out["candidates"] = cand
        return out
    r = run(
        conn,
        "MATCH (s:Statute {canon: $k}) OPTIONAL MATCH (s)-[:ALIGNED_TO]->(a:Authority) OPTIONAL MATCH (e:Event)-[:AMENDS]->(s) OPTIONAL MATCH (o:Opinion)-[:RESTS_ON]->(s) "
        "RETURN s.id AS id, s.text AS text, s.aliases AS aliases, s.jur AS jurisdiction, a.corpus_id AS authority, count(DISTINCT e) AS events, count(DISTINCT o) AS decisions",
        {"k": k},
        1,
    )["rows"]
    if not r:
        return {"matched": False, "key": k, "reason": "well-formed citation that is not in this graph"}
    return {"matched": True, "key": k, "method": "canonical-key", **r[0]}


def align_report(conn):
    """How much of the statute layer is tied to a public authority id, by jurisdiction. Unaligned is stated, not guessed."""
    by = run(
        conn,
        "MATCH (s:Statute) RETURN s.jur AS jurisdiction, count(*) AS statutes, sum(CASE WHEN s.aligned THEN 1 ELSE 0 END) AS aligned ORDER BY statutes DESC",
        limit=50,
    )
    for r in by["rows"]:
        r["unaligned"] = r["statutes"] - r["aligned"]
    ev = run(
        conn,
        "MATCH (e:Event) RETURN e.source AS source, e.precision AS precision, count(*) AS events ORDER BY events DESC",
        limit=20,
    )
    return {
        "by_jurisdiction": by,
        "events": ev,
        "reading": "aligned = the provision exists in the public statute corpus (TX tax code, C.R.S. title 39, Cal. Rev. & Tax Code, 26 USC, 26 CFR); other codes are canonical-keyed but have no authority record",
    }


def event_feed(conn, start, end, limit=50):
    """Amendments effective in [start, end], newest first, with the decisions each outdates."""
    return run(
        conn,
        "MATCH (e:Event)-[:AMENDS]->(s:Statute) WHERE e.start_d >= date($a) AND e.start_d <= date($b) AND e.precision = 'day' OPTIONAL MATCH (e)-[o:OUTDATES]->(:Opinion) "
        "RETURN e.at AS at, s.text AS statute, s.domain AS domain, count(o) AS decisions_outdated ORDER BY at DESC",
        {"a": _iso(start), "b": _iso(end)},
        limit,
    )
