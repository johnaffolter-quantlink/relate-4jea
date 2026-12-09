"""Agent provenance and recall verbs for the canonical interface: one registry behind CLI, MCP and chat.

VERBS maps a verb to (function, required args, optional args); MCP_TOOLS gives the matching `sovctx_<verb>` schemas, so the three surfaces
share names and arguments. `demo()` is `sovctx demo agents`: it builds its own scratch store from a small seed (no committed store, no
model download) and runs every use case, returning plain data that the CLI, chat and page render the same way.
"""

from __future__ import annotations

import datetime as dt
import os
import tempfile
import time
from pathlib import Path

from . import bitemporal, ctxask, hybrid2, rehearse, resolve2, selfmap, timeline, trace
from . import queries as q

S = {"type": "string"}
_START = int(time.time())


def session():
    return f"mcp:{os.environ.get('SOVCTX_AGENT', 'mcp')}:{_START}"


def review(conn, id, verdict, reason, author="mcp-agent", ask=""):
    """Record a verdict; the call that wrote it is stored in the same statement."""
    trace.ensure_schema(conn)
    return trace.review(conn, session(), ask, id, verdict, reason, author)


def remember(conn, id, text, author="mcp-agent", ask=""):
    trace.ensure_schema(conn)
    return trace.remember(conn, session(), ask, id, text, author)


def calls(conn, session=None, n=20):
    return trace.calls(conn, session or globals()["session"](), int(n))


def lineage(conn, id):
    return trace.lineage(conn, id)


def believed(conn, id, date):
    return bitemporal.believed(conn, id, date)


def decisions(conn, text, k=5):
    return hybrid2.recall(conn, text, int(k))


def resolve(conn, text):
    """Citation in any spelling: the rules first, scored typo-tolerant candidates in the same answer when they find nothing."""
    out = q.resolve(conn, text)
    if not out.get("matched"):
        try:
            out["fuzzy"] = resolve2.resolve_fuzzy(conn, text)["candidates"]
        except q.QueryError:
            pass  # no section number to block on: the rule-based hint already says what to pass
    return out


# verb -> (function, required, optional); same names and arguments in CLI, MCP and chat
VERBS = {
    "review": (review, ["id", "verdict", "reason"], ["author", "ask"]),
    "remember": (remember, ["id", "text"], ["author", "ask"]),
    "calls": (calls, [], ["session", "n"]),
    "lineage": (lineage, ["id"], []),
    "believed": (believed, ["id", "date"], []),
    "decisions": (decisions, ["text"], ["k"]),
    "resolve": (resolve, ["text"], []),
}

_P = {
    "id": S,
    "verdict": S,
    "reason": S,
    "author": S,
    "ask": S,
    "text": S,
    "session": S,
    "date": S,
    "n": {"type": "integer"},
    "k": {"type": "integer"},
}
_DOC = {
    "review": "Record a verdict (confirmed|dismissed|needs-info) with a reason on a flagged node. The call that wrote it is stored in the same statement (see calls, lineage).",
    "remember": "Write an agent note onto a node; traced like review.",
    "calls": "The newest tool calls of this agent session (newest first) with the node labels each touched. Failed calls show as rolled_back.",
    "lineage": "Which committed call first wrote a node (a verdict or note id), the question that led to it, and which reads returned it since.",
    "believed": "What the review log believed about a node on a date (ISO): latest verdict per author, plus verdicts learned later. Record time, not valid time.",
    "decisions": "Court decisions by meaning and by words together (rank-fused), each with the statutes it rests on and the latest amendment after the decision date.",
    "resolve": "Resolve a citation in any spelling to the statute node; when the rules find nothing, scored typo-tolerant candidates come back as `fuzzy` (band match or review, never merged).",
}
MCP_TOOLS = {f"sovctx_{v}": (_DOC[v], {k: _P[k] for k in req + opt}, req) for v, (_f, req, opt) in VERBS.items()}
VERBS.update(timeline.VERBS)
MCP_TOOLS.update(timeline.MCP_TOOLS)
VERBS.update(ctxask.VERBS)
MCP_TOOLS.update(ctxask.MCP_TOOLS)
VERBS.update(selfmap.VERBS)
MCP_TOOLS.update(selfmap.MCP_TOOLS)


def lookup(conn, name, a):
    """Dispatch for mcp_server: returns a zero-argument callable or None."""
    verb = name.removeprefix("sovctx_")
    if name.startswith("sovctx_") and verb in VERBS:
        fn, req, opt = VERBS[verb]
        for r in req:
            a[r]  # KeyError names the missing argument, as mcp_server expects
        return lambda: fn(conn, **{k: a[k] for k in req + opt if k in a})
    return None


# ---- from scratch -------------------------------------------------------------------------------------------------

SEED = {  # synthetic, three domains; ids follow sovctx conventions so every tool reads them
    "nodes": [
        (
            "Statute",
            {
                "id": "statute:Tex. Tax Code § 151.052",
                "text": "Tex. Tax Code § 151.052",
                "domain": "law",
                "canon": "stat:US-TX/tax/151.052",
                "aliases": ["Tex. Tax Code § 151.052", "Texas Tax Code § 151.052", "TX Tex. Tax Code 151.052"],
            },
        ),
        (
            "Statute",
            {
                "id": "statute:C.R.S. § 39-26-105",
                "text": "C.R.S. § 39-26-105",
                "domain": "law",
                "canon": "stat:US-CO/crs/39-26-105",
                "aliases": ["C.R.S. § 39-26-105", "Colorado Revised Statutes § 39-26-105"],
            },
        ),
        (
            "Opinion",
            {
                "id": "opinion:demo:1",
                "text": "Allen v. People (2015)",
                "holding": "grocery food items are exempt from the sales tax",
                "decided": "2015-01-01",
                "domain": "law",
            },
        ),
        (
            "Opinion",
            {
                "id": "opinion:demo:2",
                "text": "Baker v. State (2021)",
                "holding": "the franchise report deadline is strictly enforced",
                "decided": "2021-06-01",
                "domain": "law",
            },
        ),
        ("Event", {"id": "event:demo:amend-2024", "domain": "law"}),
        (
            "Filing",
            {
                "id": "filing:demo:8k-402",
                "text": "8-K Item 4.02: prior financials should no longer be relied on (synthetic)",
                "domain": "finance",
            },
        ),
        (
            "Fact",
            {"id": "fact:demo:revenue-q1", "text": "Revenue Q1 as first reported (synthetic)", "domain": "finance"},
        ),
        (
            "Variant",
            {
                "id": "variant:demo:rs0001",
                "text": "Variant reclassified from pathogenic to uncertain (synthetic)",
                "domain": "health",
            },
        ),
        (
            "Study",
            {"id": "study:demo:st-7", "text": "Study citing the variant as pathogenic (synthetic)", "domain": "health"},
        ),
    ],
    "edges": [
        ("opinion:demo:1", "RESTS_ON", "statute:Tex. Tax Code § 151.052", {}),
        ("opinion:demo:2", "RESTS_ON", "statute:C.R.S. § 39-26-105", {}),
        ("event:demo:amend-2024", "AMENDS", "statute:Tex. Tax Code § 151.052", {}),
        (
            "fact:demo:revenue-q1",
            "RESTS_ON",
            "filing:demo:8k-402",
            {"stale": True, "stale_reason": "8-K Item 4.02 non-reliance"},
        ),
        ("study:demo:st-7", "RESTS_ON", "variant:demo:rs0001", {"stale": True, "stale_reason": "variant reclassified"}),
    ],
}
PACK = {  # a second, additive load for the rehearsal
    "nodes": [
        (
            "Statute",
            {"id": "statute:Cal. Rev. & Tax. Code § 6359", "text": "Cal. Rev. & Tax. Code § 6359", "domain": "law"},
        )
    ],
    "edges": [("opinion:demo:2", "RESTS_ON", "statute:Cal. Rev. & Tax. Code § 6359", {})],
}


def load(conn, data):
    for label, props in data["nodes"]:
        conn.execute(f"CREATE (n:{label}) SET n = $p", {"p": props})
    for a, t, b, p in data["edges"]:
        conn.execute(
            f"MATCH (x {{id: $a}}) MATCH (y {{id: $b}}) CREATE (x)-[r:{t}]->(y) SET r = $p", {"a": a, "b": b, "p": p}
        )


def init(conn, vectors=True):
    """Start from scratch: schema, seed, vectors (hash backend, 256-d, offline), full-text. Returns counts."""
    from .embed import hash_embed

    trace.ensure_schema(conn)
    load(conn, SEED)
    conn.execute("MATCH (e:Event {id: 'event:demo:amend-2024'}) SET e.start_d = date('2024-07-01')")
    conn.execute("CREATE (:Meta {id: 'meta:embed', backend: 'hash-256', dim: 256})")
    if vectors:
        for r in conn.execute("MATCH (o:Opinion) RETURN o.id AS id, o.text AS t, o.holding AS h").fetchall():
            conn.execute(
                "MATCH (o:Opinion {id: $i}) SET o.vec = vector($v, 256, FLOAT32)",
                {"i": r["id"], "v": hash_embed(f"{r['t']}. {r['h']}")},
            )
        conn.execute(
            "CREATE VECTOR INDEX vec_opinion IF NOT EXISTS FOR (n:Opinion) ON (n.vec) OPTIONS {indexConfig: {`vector.dimensions`: 256, `vector.similarity_function`: 'cosine'}}"
        )
        conn.execute(hybrid2.FULLTEXT)
    return {"nodes": len(SEED["nodes"]), "edges": len(SEED["edges"])}


def demo(conn=None):
    """`sovctx demo agents`: from scratch to every use case, on a scratch store this function owns. All checks are booleans a CLI can turn into an exit code."""
    import relate

    with tempfile.TemporaryDirectory(prefix="sovctx-demo-") as d:
        c = relate.connect(str(Path(d) / "demo.rl"))
        out = {
            "story": "Two agents share one graph: what went stale, who decided what, and can every verdict be traced?",
            "init": init(c),
        }
        ck = out["checks"] = {}
        # 1. any spelling resolves; typos go to a person, never merged
        ok = resolve(c, "Tex. Tax Code § 151.052")
        typo = resolve(c, "Texs Tax Cod 151.052")
        out["resolve"] = {"exact": ok.get("id"), "typo": typo.get("fuzzy", [])[:1]}
        ck["resolve exact"] = bool(ok.get("matched")) and "fuzzy" not in ok
        ck["resolve typo is a candidate, not a merge"] = (
            bool(typo.get("fuzzy")) and typo["fuzzy"][0]["id"] == "statute:Tex. Tax Code § 151.052"
        )
        # 2. what went stale in each domain
        out["at_risk"] = {
            dom: [r["id"] for r in q.at_risk(c, dom)["directly_stale"]["rows"]] for dom in ("finance", "health")
        }
        ck["stale found in finance and health"] = all(out["at_risk"].values())
        # 3. two agents decide; every call is traced; belief is queryable by date
        target = "fact:demo:revenue-q1"
        r1 = trace.review(
            c, "agent-a", "Is Q1 revenue still reliable?", target, "needs-info", "8-K 4.02 filed", author="agent-a"
        )
        time.sleep(1.1)
        r2 = trace.review(
            c, "agent-b", "second opinion", target, "confirmed", "restatement confirms it is stale", author="agent-b"
        )
        trace.remember(c, "agent-b", "", target, "re-pull Q1 from the amended 10-K/A", author="agent-b")
        now = dt.datetime.now(dt.UTC).isoformat()
        out["agents"] = {
            "calls_b": trace.calls(c, "agent-b"),
            "lineage": trace.lineage(c, r2["created"]),
            "believed_before": bitemporal.believed(c, target, "2000-01-01")["state"],
            "believed_now": bitemporal.believed(c, target, now)["state"],
        }
        ck["traced: two calls with touched labels"] = [x["status"] for x in out["agents"]["calls_b"]] == [
            "committed",
            "committed",
        ]
        ck["lineage names the question"] = out["agents"]["lineage"]["ask"] == "second opinion"
        ck["belief changes with the date"] = (out["agents"]["believed_before"], out["agents"]["believed_now"]) == (
            "no-verdict",
            "confirmed",
        )
        _ = r1
        # 4. a retried call is refused and leaves nothing behind
        try:
            trace.review(c, "agent-b", "retry", target, "dismissed", "x", seq=1)
            refused = False
        except Exception:
            refused = True
        ck["retry refused, no extra verdict"] = (
            refused and c.execute("MATCH (d:Disposition) RETURN count(*) AS n").fetchall()[0]["n"] == 2
        )
        # 5. decisions by meaning + words, then the amendment after the decision
        d = hybrid2.recall(c, "grocery food sales tax exemption", k=3)["rows"]
        out["decisions"] = [(r["id"], r["amended_after"]) for r in d[:2]]
        ck["hybrid finds the decision and its later amendment"] = (
            bool(d) and d[0]["id"] == "opinion:demo:1" and d[0]["amended_after"] == "event:demo:amend-2024"
        )
        # 6. a pack load that must not lose anything, then a bad one
        before = rehearse.fingerprint(c)
        load(c, PACK)
        good = rehearse.compare(
            before, rehearse.fingerprint(c), may_add_labels=("Statute",), may_add_types=("RESTS_ON",)
        )
        mid = rehearse.fingerprint(c)
        c.execute("MATCH (:Opinion {id: 'opinion:demo:1'})-[r:RESTS_ON]->() DELETE r")
        c.execute(
            "MATCH (a:Opinion {id: 'opinion:demo:1'}) MATCH (b:Statute {id: 'statute:C.R.S. § 39-26-105'}) CREATE (a)-[:RESTS_ON]->(b)"
        )
        bad = rehearse.compare(mid, rehearse.fingerprint(c), may_add_types=("RESTS_ON",))
        out["rehearsal"] = {
            "additive_pack": good["verdict"],
            "rewired_pack": bad["verdict"],
            "lost_edges": bad["lost_edges"],
        }
        ck["additive pack passes"] = good["verdict"] == "PASS"
        ck["rewired pack fails, counts alone would not show it"] = bad["verdict"] == "FAIL" and bad["lost_edges"] == 1
        c.close()
    out["ok"] = all(ck.values())
    return out
