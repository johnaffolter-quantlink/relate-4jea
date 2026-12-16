"""Ask over the context graph (Relate cookbook: codebase-context-graph, adapted to statutes, decisions and amendments).

Text search finds where to start; the links between nodes carry the answer.
  1 seeds   : citations in the question resolve to statutes (rules + typo-tolerant); every other term gets one full-text SEARCH,
              weighted by IDF = log(N / df) so rare terms count more; a statute-citation hit counts 1.5x a holding hit; BM25 breaks ties.
  2 anchors : every seed scoring >= 85% of the best, at most 5. Optionally logged as Question-[:ANCHOR] so the answer can be replayed.
  3 hops    : structural words (amended, superseded, rests on, relies on) choose a short, bounded hop; they never enter the text search.
  4 evidence: only the nodes on the path, each with a short excerpt, go back to the caller (and to a model).
No model is called here: the result is deterministic and every row carries the ids needed to cite it.
"""

from __future__ import annotations

import math
import re

from . import resolve2

STOP = set(
    "a an and are as at be by did do does for from has have how in is it its of on or that the their there they this to was were what when which who whom whose why with after before since than then them been being".split()
)
STRUCT = {
    "amend": (
        "amend",
        "chang",
        "supersed",
        "overrul",
        "repeal",
        "outdat",
        "stale",
        "revis",
        "modif",
        "replac",
        "updat",
    ),
    "rests": (
        "rest",
        "reli",
        "rely",
        "cite",
        "cit",
        "depend",
        "base",
        "uphold",
        "appli",
        "decis",
        "decid",
        "hold",
        "rul",
    ),
}
ANCHOR_AT, MAX_ANCHORS, W_STATUTE, W_OPINION = 0.85, 5, 1.5, 1.0
INDEXES = (("Statute", "statute_t", W_STATUTE), ("Opinion", "opinion_holding_t", W_OPINION))

_CITE = re.compile(r"((?:[A-Za-z&][A-Za-z.&]*\.?\s+){1,6}§?\s*\d[\d.\-]*\d[a-z]?)", re.I)
_NUM_ONLY = re.compile(r"§\s*(\d[\d.\-]*\d[a-z]?)")


def stem(w: str) -> str:
    for suf in ("ing", "ed", "es", "s", "al", "ly"):
        if w.endswith(suf) and len(w) - len(suf) >= 4:
            return w[: -len(suf)]
    return w


def _query(t: str) -> str:
    """The index does not stem (full-text guide): a stemmed term is searched as a prefix so 'amend' finds 'amended'. Punctuation splits words in the index, so
    split here too and OR the parts; the whole query is plain words, never a quoted phrase (a phrase is a syntax error)."""
    parts = [p for p in re.split(r"[^a-z0-9]+", t.lower()) if p]
    return " ".join(p + "*" if len(p) >= 4 else p for p in parts)


def parse(question: str) -> dict:
    """Split a question into search terms and structural intents. The same function normalizes both sides."""
    words = [w for w in re.findall(r"[a-z0-9][a-z0-9.\-]*", question.lower()) if w not in STOP]
    terms, intents = [], []
    for w in words:
        s = stem(w)
        hit = next((k for k, roots in STRUCT.items() if any(s.startswith(r) or w.startswith(r) for r in roots)), None)
        if hit:
            if hit not in intents:
                intents.append(hit)
        elif not re.fullmatch(r"[\d.\-]+", w):  # bare numbers belong to citations, handled below
            terms.append(s)
    return {"terms": list(dict.fromkeys(terms)), "intents": sorted(intents) or ["amend", "rests"]}


def _windows(span: str) -> list[str]:
    """Longest-to-shortest tails of a span ending at the section number: 'which rely on Tex. Tax Code 151.318' -> 'Tex. Tax Code 151.318', ..."""
    w = span.split()
    return [" ".join(w[i:]) for i in range(len(w) - 1)] or [span]


def citations(conn, question: str, k: int = 3) -> tuple[list[dict], set[str]]:
    """Statutes the question names, by citation (any spelling): scored fuzzy match, best window per span.
    Returns the anchors and the words the citations used, so those words stay out of the text search."""
    spans = [m.group(1).strip() for m in _CITE.finditer(question)]
    spans += [f"§ {m.group(1)}" for m in _NUM_ONLY.finditer(question)]
    out, seen, used = [], set(), set()
    for sp in spans:
        best = None
        for win in _windows(sp):
            try:
                r = resolve2.resolve_fuzzy(conn, win, 3)
            except Exception:
                continue
            for c in r["candidates"]:
                if c["dice"] >= resolve2.MATCH_AT and (best is None or c["dice"] > best[0]["dice"]):
                    best = (c, win)
        if best and best[0]["id"] not in seen:
            c, win = best
            seen.add(c["id"])
            used |= {x.lower() for x in re.findall(r"[A-Za-z0-9.\-]+", win)}
            out.append(
                {
                    "id": c["id"],
                    "kind": "Statute",
                    "score": 99.0,
                    "via": "citation",
                    "dice": c["dice"],
                    "text": c["text"],
                    "matched": [win],
                }
            )
    return out[:k], used


DDL = {
    "statute_t": "CREATE FULLTEXT INDEX statute_t IF NOT EXISTS FOR (n:Statute) ON EACH [n.text]",
    "opinion_holding_t": "CREATE FULLTEXT INDEX opinion_holding_t IF NOT EXISTS FOR (n:Opinion) ON EACH [n.text, n.holding]",
}


def ensure_indexes(conn):
    """The committed store may lack the indexes; creating them needs a writable open, so a read-only caller gets the DDL as the hint."""
    have = {
        r["name"] for r in conn.execute("SHOW INDEXES YIELD name, type WHERE type = 'FULLTEXT' RETURN name").fetchall()
    }
    for name, ddl in DDL.items():
        if name not in have:
            try:
                conn.execute(ddl)
            except Exception as e:
                raise RuntimeError(
                    f"full-text index {name} is missing and this connection cannot create it; run once on a writable store: {ddl}"
                ) from e


def _population(conn) -> int:
    return conn.execute("MATCH (n) WHERE n:Statute OR n:Opinion RETURN count(n) AS n").fetchall()[0]["n"]


def seeds(conn, terms: list[str], k: int = 10) -> list[dict]:
    """One SEARCH per term and index. df = hits; the LIMIT is large because SEARCH cuts before anything else runs."""
    total = max(_population(conn), 2)
    acc: dict[str, dict] = {}
    for label, index, weight in INDEXES:
        for t in terms:
            rows = conn.execute(
                f"MATCH (n:{label}) SEARCH n IN (FULLTEXT INDEX {index} FOR $t LIMIT 2000) SCORE AS s RETURN n.id AS id, s AS s, n.text AS text",
                {"t": _query(t)},
            ).fetchall()
            if not rows:
                continue
            idf = math.log(total / len(rows))
            for r in rows:
                a = acc.setdefault(
                    r["id"],
                    {
                        "id": r["id"],
                        "kind": label,
                        "score": 0.0,
                        "bm25": 0.0,
                        "matched": [],
                        "text": r["text"],
                        "via": "fulltext",
                    },
                )
                a["score"] += idf * weight
                a["bm25"] += r["s"]
                a["matched"].append(t)
    ranked = sorted(acc.values(), key=lambda a: (-a["score"], -a["bm25"], a["id"]))
    return [{**a, "score": round(a["score"], 3), "bm25": round(a["bm25"], 3)} for a in ranked[:k]]


def anchors(found: list[dict]) -> list[dict]:
    if not found:
        return []
    best = max(f["score"] for f in found)
    return [f for f in found if f["score"] >= ANCHOR_AT * best][:MAX_ANCHORS]


_AMEND_STATUTE = (
    "MATCH (s:Statute {id: $id})<-[:AMENDS]-(e:Event) "
    "RETURN e.id AS event, toString(e.start_d) AS at, e.kind AS kind, substring(coalesce(e.evidence, e.text, ''), 0, 160) AS excerpt, "
    "e.source AS source, COUNT { (e)-[:OUTDATES]->(:Opinion) } AS outdates, EXISTS { (e)-[:NEXT]->(:Event) } AS has_next, EXISTS { (:Event)-[:NEXT]->(e) } AS has_prev "
    "ORDER BY e.start_d DESC, e.id LIMIT $n"
)
_RESTS_STATUTE = (
    "MATCH (s:Statute {id: $id})<-[:RESTS_ON]-(o:Opinion) "
    "RETURN o.id AS opinion, o.text AS cite, toString(o.decided_d) AS decided, substring(coalesce(o.holding, ''), 0, 160) AS excerpt, "
    "EXISTS { (:Event)-[:OUTDATES]->(o) } AS outdated ORDER BY o.decided_d DESC, o.id LIMIT $n"
)
_FOR_OPINION = (
    "MATCH (o:Opinion {id: $id}) OPTIONAL MATCH (o)-[:RESTS_ON]->(s:Statute) "
    "OPTIONAL MATCH (e:Event)-[:OUTDATES]->(o) "
    "RETURN o.id AS opinion, o.text AS cite, toString(o.decided_d) AS decided, substring(coalesce(o.holding, ''), 0, 200) AS excerpt, "
    "[x IN collect(DISTINCT {id: s.id, text: s.text}) WHERE x.id IS NOT NULL] AS rests_on, "
    "[x IN collect(DISTINCT {id: e.id, at: toString(e.start_d), kind: e.kind, statute: e.statute}) WHERE x.id IS NOT NULL] AS outdated_by"
)
_CHAIN = (  # supersession chain: bounded in both directions, end checks keep it from running off the edge
    "MATCH p = (a:Event {id: $id})-[:NEXT]->{0,3}(z:Event) WHERE NOT EXISTS { (z)-[:NEXT]->(:Event) } OR length(p) = 3 "
    "RETURN [n IN nodes(p) | n.id] AS chain, length(p) AS hops ORDER BY hops DESC LIMIT 1"
)


def hop(conn, anchor: dict, intents: list[str], n: int = 6) -> dict:
    """Bounded neighborhood of one anchor, chosen by the structural words. Returns evidence rows, nothing outside the path."""
    ev: dict = {"anchor": anchor["id"], "kind": anchor["kind"]}
    if anchor["kind"] == "Statute":
        if "amend" in intents:
            ev["amendments"] = [dict(r) for r in conn.execute(_AMEND_STATUTE, {"id": anchor["id"], "n": n}).fetchall()]
        if "rests" in intents:
            ev["decisions"] = [dict(r) for r in conn.execute(_RESTS_STATUTE, {"id": anchor["id"], "n": n}).fetchall()]
    else:
        rows = conn.execute(_FOR_OPINION, {"id": anchor["id"]}).fetchall()
        ev["opinion"] = dict(rows[0]) if rows else None
    return ev


def ask(conn, question: str, k: int = 5, per_anchor: int = 6) -> dict:
    ensure_indexes(conn)
    p = parse(question)
    cites, used = citations(conn, question)
    p["terms"] = [t for t in p["terms"] if t not in {stem(u) for u in used} and t not in used]
    ft = [s for s in seeds(conn, p["terms"], k=10) if s["id"] not in {c["id"] for c in cites}] if p["terms"] else []
    found = cites + ft
    # a named citation is an anchor by itself; the 85% rule applies among the full-text seeds, so one citation cannot hide the rest
    anc = (cites + anchors(ft))[:k]
    evidence = [hop(conn, a, p["intents"], per_anchor) for a in anc]
    miss = (
        None
        if (found or anc)
        else "Nothing matched. Check this: use a statute or decision name, or words like amended or rests on."
    )
    return {
        **({"hint": miss} if miss else {}),
        "question": question,
        "terms": p["terms"],
        "intents": p["intents"],
        "seeds": found[:10],
        "anchors": anc,
        "evidence": evidence,
        "engine": "relate (full-text seeds, bounded hops)",
        "replay": {"anchors": [a["id"] for a in anc], "intents": p["intents"]},
    }


def log_question(conn, session: str, question: str, result: dict, qid: str | None = None) -> str:
    """Record the question and where its search started (Question-[:ANCHOR]->node) so the answer can be replayed and cited."""
    import hashlib

    qid = qid or "q:" + hashlib.sha1(f"{session}|{question}".encode()).hexdigest()[:12]
    conn.execute(
        "MERGE (q:Question {id: $i}) ON CREATE SET q.text = $t, q.session = $s", {"i": qid, "t": question, "s": session}
    )
    for a in result["anchors"]:
        conn.execute(
            "MATCH (q:Question {id: $i}) MATCH (n {id: $a}) MERGE (q)-[r:ANCHOR]->(n) ON CREATE SET r.score = $sc",
            {"i": qid, "a": a["id"], "sc": a["score"]},
        )
    return qid


S = {"type": "string"}
VERBS = {"ask": (lambda conn, question, k=5: ask(conn, question, int(k)), ["question"], ["k"])}
MCP_TOOLS = {
    "sovctx_ask": (
        "Answer a question over the context graph: citations and rare words pick anchors, structural words (amended, superseded, rests on) pick a bounded hop, only path evidence returns, with ids to cite.",
        {"question": S, "k": {"type": "integer"}},
        ["question"],
    )
}
