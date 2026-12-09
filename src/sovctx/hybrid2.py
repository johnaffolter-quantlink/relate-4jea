"""Hybrid recall with reciprocal rank fusion, then follow to what changed since (Relate cookbook: hybrid-recall).

Court decisions carry the prose (holding), so that is what is searched: a vector SEARCH and a full-text SEARCH run in one
CALL () UNION ALL, each branch is ranked in the database and fused with 1/(60 + rank). The best match can be out of date, so each hit
also returns the statutes it rests on and the latest amendment that took effect after the decision. Statute nodes hold only a citation
string, so they are not searched here. The index is named opinion_holding_t because the build already owns opinion_t (citation text only).
"""

from __future__ import annotations

from .queries import QueryError, _qvec, run

FULLTEXT = "CREATE FULLTEXT INDEX opinion_holding_t IF NOT EXISTS FOR (n:Opinion) ON EACH [n.text, n.holding]"

RRF = (
    "CALL () { "
    "MATCH (n:Opinion) SEARCH n IN (VECTOR INDEX vec_opinion FOR $v LIMIT $k) SCORE AS s "
    "WITH collect(n) AS ns UNWIND range(0, size(ns) - 1) AS i RETURN ns[i] AS n, 1.0 / (60 + i + 1) AS rr "
    "UNION ALL "
    "MATCH (n:Opinion) SEARCH n IN (FULLTEXT INDEX opinion_holding_t FOR $q LIMIT $k) SCORE AS s "
    "WITH collect(n) AS ns UNWIND range(0, size(ns) - 1) AS i RETURN ns[i] AS n, 1.0 / (60 + i + 1) AS rr "
    "} WITH n, sum(rr) AS rrf "
    "WITH n, rrf "
    "CALL (n) { OPTIONAL MATCH (n)-[:RESTS_ON]->(s:Statute) RETURN collect(DISTINCT s.id) AS statutes } "
    "CALL (n) { OPTIONAL MATCH (n)-[:RESTS_ON]->(:Statute)<-[:AMENDS]-(e:Event) WHERE e.start_d > date(n.decided) "
    "WITH e ORDER BY e.start_d DESC, e.id RETURN collect(e)[0] AS latest } "
    "RETURN n.id AS id, round(rrf * 10000) / 10000.0 AS rrf, n.text AS text, n.decided AS decided, statutes, "
    "latest.id AS amended_after, toString(latest.start_d) AS amended_effective "
    "ORDER BY rrf DESC, id"
)


def ensure_fulltext(conn):
    conn.execute(FULLTEXT)


def has_index(conn):
    return bool(conn.execute("SHOW INDEXES YIELD name WHERE name = 'opinion_holding_t' RETURN name").fetchall())


def recall(conn, text, k=5, vec=None, limit=20):
    if not text or not text.strip():
        raise QueryError("empty query", "pass the words to look for")
    if not has_index(conn):
        raise QueryError("no full-text index over decision holdings", f"run once on a writable store: {FULLTEXT}")
    return run(conn, RRF, {"v": vec if vec is not None else _qvec(conn, text), "q": text, "k": int(k)}, limit)
