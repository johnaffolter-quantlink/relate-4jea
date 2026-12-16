"""Minimal MCP server (stdio, newline-delimited JSON-RPC 2.0, protocol 2024-11-05) exposing sovctx queries to coding agents.

Run: python3 -m sovctx.mcp_server [--db store/sovctx.rl]. Each tool call opens and closes the store, so
several agents can share one file. Register in a client with the snippet in mcp.json.
"""

from __future__ import annotations

import argparse
import difflib
import json
import os
import sys
import threading
import time
from pathlib import Path

from . import compact as cp_
from . import context as ctx_
from . import cookbookapi as cb_
from . import coord
from . import decide as dc_
from . import geo as geo_
from . import lookup as lk_
from . import queries as q
from . import reason as rs_
from . import render as rd_
from . import sim as sim_
from . import templates as tpl_
from .db import open_store
from .fork import working_db

DEFAULT_DB = Path(__file__).resolve().parents[2] / "store" / "sovctx.rl"
S = {"type": "string"}
TOOLS = {
    "sovctx_summary": ("Counts of nodes and relationships by label/type.", {}, []),
    "sovctx_impact": ("What depends on a Lean decl (decl:...): dependents and claims at risk.", {"id": S}, ["id"]),
    "sovctx_proof": ("Proof trace for a claim (claim:...): decls, support, axioms.", {"id": S}, ["id"]),
    "sovctx_stale": ("Dangling claims, unproved claims, open tasks, unreached theorems, odd axioms.", {}, []),
    "sovctx_explain": (
        "Shortest path from a claim's proving decls to each axiom (GQL ANY SHORTEST).",
        {"id": S},
        ["id"],
    ),
    "sovctx_blast": ("Rank decls by transitive dependents and claims reached.", {}, []),
    "sovctx_domains": ("Node counts by domain (law, finance, health, assurance) and label.", {}, []),
    "sovctx_at_risk": (
        "Nodes whose support went stale (RESTS_ON stale=true) and everything resting on them. domain: law|finance|health|assurance.",
        {"domain": S},
        [],
    ),
    "sovctx_dependents": (
        "Everything, in any domain, that rests on a node id (statute:..., study:..., decl:...).",
        {"id": S},
        ["id"],
    ),
    "sovctx_rests_on": ("What a node rests on, transitively.", {"id": S}, ["id"]),
    "sovctx_rights": ("Datasets and whether they may leave the machine.", {}, []),
    "sovctx_neighbors": ("1-hop neighbors of any node id.", {"id": S}, ["id"]),
    "sovctx_search": (
        "Vector search over node text. kind: claim|requirement|task|change|decl.",
        {"text": S, "kind": S},
        ["text"],
    ),
    "sovctx_find": (
        "Full-text search over decisions or statutes (works without a model), joined to the graph: how many supports each hit has and how many are stale. label: Opinion|Statute.",
        {"text": S, "label": S},
        ["text"],
    ),
    "sovctx_hybrid": (
        "Vector search for claims, then proof/support counts via graph traversal.",
        {"text": S},
        ["text"],
    ),
    "sovctx_remember": ("Write an agent note onto a node.", {"id": S, "text": S, "author": S}, ["id", "text"]),
    "sovctx_recall": ("Read notes attached to a node.", {"id": S}, ["id"]),
    "sovctx_qpp": (
        "Everything that rests on a node within N hops, by one quantified path pattern (domain, kind, min/max hops).",
        {"id": S, "hops": {"type": "integer"}},
        ["id"],
    ),
    "sovctx_stale_chains": (
        "Nodes that reach a stale link through fresh RESTS_ON steps (quantified path pattern with inline predicate). domain optional.",
        {"domain": S},
        [],
    ),
    "sovctx_timeline": (
        "Amendment events on a provision in time order with decisions outdated and repeal (section, part or null); accepts a statute id or a citation in any spelling.",
        {"id": S},
        ["id"],
    ),
    "sovctx_as_of": (
        "State of reliance on a statute as of an ISO date: decisions in scope, outdated by then, amendments still pending.",
        {"id": S, "date": S},
        ["id", "date"],
    ),
    "sovctx_nearby": (
        "Counties or states whose anchor point is within km of lat/lon (Relate point.distance).",
        {"lat": {"type": "number"}, "lon": {"type": "number"}, "km": {"type": "number"}, "level": S},
        ["lat", "lon"],
    ),
    "sovctx_geoid": (
        "Parse a Census GEOID (state 2, county 5, tract 11 digits...) and walk its ancestors and children.",
        {"value": S},
        ["value"],
    ),
    "sovctx_resolve": (
        "Resolve a citation in any spelling to the statute node, its authority id, aliases and event count.",
        {"text": S},
        ["text"],
    ),
    "sovctx_align_report": ("How many statutes are aligned to a public authority id, by jurisdiction.", {}, []),
    "sovctx_events": (
        "Amendments effective between two ISO dates, with decisions outdated.",
        {"start": S, "end": S},
        ["start", "end"],
    ),
    "sovctx_jurisdictions": ("Per state: decisions, flagged decisions, statutes.", {}, []),
    "sovctx_why": (
        "Proof for a flag on a decision or statute: rule, premises (every amendment after the decision, a repeal marked), the amendment that fired it, strength, evidence basis, reads (interprets or cites the amended statute), reading (what to tell a person: lost-footing, or re-check when the decision only cites the amended statute; null when no rule fires) with verdict_text in words, verdict (the rule outcome: lost-footing whenever a rule fires, else no-derivation), repealed (statutes it rests on repealed after it), prior verdicts and notes. For a statute: statute (its amendments, a repeal, and the flagged decisions resting on it, interpreting first). id: a node id, reporter citation (18 P.3d 1277), case name or statute citation; several matches return candidates.",
        {"id": S},
        ["id"],
    ),
    "sovctx_check": (
        "Every citation in a brief (reporter citations, case names, statute citations), one row each: the node it matched, status (lost footing, re-check, still stands, several matches, not in the graph; a statute shows amended), reading (lost-footing or re-check for a flagged decision, else null), interprets or cites, verdict in words (a statute whose latest change repeals the section reads repealed), the first change after the decision, the lag in days and repealed_on (a section repealed in full after the decision). Counts: decisions, flagged = lost_footing + re_check, still_stands; statutes. Same as `sovctx check -`. text: the brief's text.",
        {"text": S},
        ["text"],
    ),
    "sovctx_agenda": (
        "Review queue: decisions that interpret the amended statute first, then by strength; items with a final verdict are skipped. Use before acting on flagged nodes. domain optional.",
        {"domain": S, "limit": {"type": "integer"}},
        [],
    ),
    "sovctx_review": (
        "Record a verdict (confirmed|dismissed|needs-info) with a reason on a flagged node. Shared memory: later agendas skip settled items.",
        {"id": S, "verdict": S, "reason": S, "author": S, "ask": S},
        ["id", "verdict", "reason"],
    ),
    "sovctx_derive": (
        "Counts of derived conclusions by rule, domain and evidence basis (how much is strongly evidenced).",
        {"domain": S},
        [],
    ),
    "sovctx_audit": (
        "Consistency checks between facts (event before decision, missed outdating, untyped dates); each finding names a repair.",
        {},
        [],
    ),
    "sovctx_schema": (
        "Start here. Labels and relationship types in this graph with counts; then use sovctx_ontology for class mappings.",
        {},
        [],
    ),
    "sovctx_forecast": (
        "Before editing a provision: chance it is amended again within N months (base rate from dated events), how many dependents would flip to stale, and lease collisions if agent is given.",
        {"id": S, "months": {"type": "integer"}, "agent": S},
        ["id"],
    ),
    "sovctx_ontology": (
        "Cross-ontology crosswalk: mappings of a sovctx class to Lex Core, ELI, PROV-O, OWL-Time, GeoSPARQL, schema.org, and which classes share a target.",
        {"term": S},
        [],
    ),
    "sovctx_triage": (
        "Flags grouped by root cause (the provision or study that changed), ranked by strength x reach, with a concrete next action; shows cross-domain fixes. domain optional.",
        {"domain": S, "limit": {"type": "integer"}},
        [],
    ),
    "sovctx_brief": (
        "Markdown reliance brief: top root causes with actions plus the strongest open flags. Hand this to a reviewer.",
        {"domain": S},
        [],
    ),
    "sovctx_claim": (
        "Take a work lease on a node (kind review|edit|build) before working on it. Collisions are found through RESTS_ON/USES within 3 hops; blocking ones refuse the lease and name the holder.",
        {"id": S, "agent": S, "kind": S, "intent": S, "ttl_min": {"type": "integer"}},
        ["id", "agent"],
    ),
    "sovctx_release": ("Release a lease with an outcome note.", {"lease": S, "outcome": S}, ["lease"]),
    "sovctx_leases": ("Active leases: who is working on what, until when.", {}, []),
    "sovctx_plan": (
        "Split open root causes among named agents with no shared flagged node; returns ordered steps per agent. agents is a comma-separated list.",
        {"agents": S, "domain": S},
        [],
    ),
    "sovctx_conflicts": (
        "Nodes where different agents recorded opposite verdicts (stay on the agenda as disputed).",
        {},
        [],
    ),
    "sovctx_render": (
        "Emit a json-render spec (root, elements with props/children/refs/rels/slots, state) for kind brief|why|plan|receipt, using the element catalog; includes validation problems.",
        {"kind": S, "id": S, "domain": S, "agents": S},
        ["kind"],
    ),
    "sovctx_decide": (
        "Ask the cheap-model cascade (rules, then a local OpenAI-compatible model, optionally Haiku) to PROPOSE a verdict for a flagged node. Never settles; a person or agent still reviews. stages comma-separated.",
        {"id": S, "stages": S, "allow_remote": {"type": "boolean"}, "dry_run": {"type": "boolean"}},
        ["id"],
    ),
    "sovctx_sim": (
        "Self-Improvement Memory: past parameter edits per recurring problem with rationale, predicted vs observed gain and evaluation context. Read before proposing a change to the reasoner.",
        {"problem": S},
        [],
    ),
    "sovctx_cypher": (
        "Read-only Cypher (writes rejected). Labels: Project Change Requirement Scenario Task Claim Decl LeanFile Axiom Dataset Note.",
        {"statement": S},
        ["statement"],
    ),
}


TOOLS.update(cb_.MCP_TOOLS)  # cookbook verbs: same names and arguments as the CLI; listed with SOVCTX_TOOLS=all
TOOLS.update(ctx_.MCP_TOOLS)  # saved paths and add-data
TOOLS.update(tpl_.MCP_TOOLS)  # query templates: list, run by id, agent-led ask
TOOLS.update(geo_.MCP_TOOLS)  # geo verbs bbox and stale_near (nearby is above)

CORE = (
    "sovctx_schema",
    "sovctx_agenda",
    "sovctx_why",
    "sovctx_at_risk",
    "sovctx_dependents",
    "sovctx_timeline",
    "sovctx_as_of",
    "sovctx_resolve",
    "sovctx_forecast",
    "sovctx_review",
    "sovctx_claim",
    "sovctx_plan",
)

WRITES = {
    "sovctx_context_save",
    "sovctx_add_data",
    "sovctx_review",
    "sovctx_claim",
    "sovctx_release",
    "sovctx_remember",
    "sovctx_decide",
    "sovctx_sim",
}


# Read tools whose answer depends only on the store file and the arguments (no clock, no leases, no model): safe to cache.
CACHEABLE = frozenset(
    {
        "sovctx_schema",
        "sovctx_summary",
        "sovctx_domains",
        "sovctx_agenda",
        "sovctx_why",
        "sovctx_check",
        "sovctx_at_risk",
        "sovctx_dependents",
        "sovctx_rests_on",
        "sovctx_timeline",
        "sovctx_as_of",
        "sovctx_resolve",
        "sovctx_qpp",
        "sovctx_stale_chains",
        "sovctx_neighbors",
        "sovctx_explain",
    }
)
_CACHE: dict = {}
CACHE_MAX = 64


_CACHE_LOCK = threading.Lock()  # the HTTP server is threaded; the store itself is opened per call
# A file written in the last 2 s is not cached: two writes in one clock tick can keep its size and mtime.
RACY_NS = 2_000_000_000


def _cache_key(path, name, args):
    """(file, inode, size, mtime_ns, ctime_ns, tool, every argument as sorted JSON): any write to, or replacement of, the
    file the call reads changes the key. None = do not cache."""
    if name not in CACHEABLE or os.environ.get("SOVCTX_CACHE") == "0":
        return None
    try:
        st = os.stat(path)
        args_json = json.dumps(args, sort_keys=True, default=str)
    except (OSError, TypeError, ValueError):
        return None
    return (str(path), st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns, name, args_json)


def _cached_call(path, name, args):
    """The tool's result and its JSON text, from the in-process cache when the same read ran on the same file before.
    A result is stored only when the file's key is the same after the call as before it and the file is not freshly written."""
    key = _cache_key(path, name, args)
    if key is not None:
        with _CACHE_LOCK:
            hit = _CACHE.get(key)
        if hit is not None:
            return hit
    with open_store(
        path, read_only=name == "sovctx_cypher"
    ) as conn:  # the engine refuses writes; no keyword list to bypass
        out = call(conn, name, args)
    hit = (out, json.dumps(out, default=str))
    if key is not None and _cache_key(path, name, args) == key and time.time_ns() - key[3] > RACY_NS:
        with _CACHE_LOCK:
            while len(_CACHE) >= CACHE_MAX:
                _CACHE.pop(next(iter(_CACHE)))
            _CACHE[key] = hit
    return hit


FULL_PROP = {
    "type": "boolean",
    "description": "Results are compacted (SOVCTX_COMPACT=1): rows capped, `<key>_cut` counts what was left out. "
    "true returns every row for this call.",
}


def _with_full(name, props):
    """The tool's properties, plus `full` when compaction is on, so an agent can find the way back to every row."""
    if os.environ.get("SOVCTX_COMPACT") != "1" or name in WRITES:
        return props
    return {**props, "full": FULL_PROP}


def _text(out, full_text, full):
    """Full JSON, or with SOVCTX_COMPACT=1 the compacted form (rows capped, nulls and repeats dropped, ids and proof kept)."""
    if full or os.environ.get("SOVCTX_COMPACT") != "1":
        return full_text
    return cp_.dumps(cp_.compact(out, int(os.environ.get("SOVCTX_COMPACT_ROWS", "12")), 8000))


def call(conn, name, a):
    f = {
        "sovctx_summary": lambda: q.summary(conn),
        "sovctx_domains": lambda: q.domains(conn),
        "sovctx_at_risk": lambda: q.at_risk(conn, a.get("domain")),
        "sovctx_dependents": lambda: q.dependents(conn, a["id"]),
        "sovctx_rests_on": lambda: q.rests_on(conn, a["id"]),
        "sovctx_blast": lambda: q.blast(conn),
        "sovctx_explain": lambda: q.explain(conn, a["id"]),
        "sovctx_stale": lambda: q.stale(conn),
        "sovctx_rights": lambda: q.rights(conn),
        "sovctx_impact": lambda: q.impact(conn, a["id"]),
        "sovctx_proof": lambda: q.proof(conn, a["id"]),
        "sovctx_neighbors": lambda: q.neighbors(conn, a["id"]),
        "sovctx_recall": lambda: q.recall(conn, a["id"]),
        "sovctx_search": lambda: q.search(conn, a["text"], a.get("kind", "claim")),
        "sovctx_find": lambda: q.find(conn, a["text"], a.get("label", "Opinion")),
        "sovctx_hybrid": lambda: q.hybrid(conn, a["text"]),
        "sovctx_why": lambda: rs_.explain(conn, lk_.resolve_id(conn, a["id"])),  # id, citation or case name
        "sovctx_check": lambda: lk_.check(conn, a["text"]),  # one row per citation, as `sovctx check -`
        "sovctx_agenda": lambda: rs_.agenda(conn, a.get("domain"), int(a.get("limit", 20))),
        "sovctx_review": lambda: rs_.review(
            conn, a["id"], a["verdict"], a["reason"], "model:" + os.environ.get("SOVCTX_AGENT", "mcp")
        ),
        "sovctx_derive": lambda: rs_.summarize(conn, a.get("domain")),
        "sovctx_audit": lambda: rs_.audit(conn),
        "sovctx_triage": lambda: rs_.triage(conn, a.get("domain"), int(a.get("limit", 20))),
        "sovctx_brief": lambda: rs_.brief(conn, a.get("domain")),
        "sovctx_claim": lambda: coord.claim(
            conn,
            a["agent"],
            a["id"],
            a.get("kind", "review"),
            a.get("intent", ""),
            int(a.get("ttl_min", coord.DEFAULT_TTL_MIN)),
        ),
        "sovctx_release": lambda: coord.release(conn, a["lease"], a.get("outcome", "done")),
        "sovctx_leases": lambda: coord.leases(conn),
        "sovctx_plan": lambda: coord.plan(
            conn, str(a.get("agents", "agent-1,agent-2,agent-3")).split(","), a.get("domain")
        ),
        "sovctx_conflicts": lambda: coord.conflicts(conn),
        "sovctx_render": lambda: rd_.render(
            conn, a["kind"], a.get("id"), a.get("domain"), str(a.get("agents", "agent-1,agent-2")).split(",")
        ),
        "sovctx_decide": lambda: dc_.decide(
            conn,
            a["id"],
            ("rules", "openai") if os.environ.get("SOVCTX_ALLOW_REMOTE") == "1" else ("rules",),
            os.environ.get("SOVCTX_ALLOW_REMOTE") == "1",  # operator-only; the request cannot turn remote on
            not a.get("dry_run", False),
        ),
        "sovctx_sim": lambda: sim_.memory(conn, a.get("problem")),
        "sovctx_forecast": lambda: __import__("sovctx.forecast", fromlist=["x"]).forecast(
            conn, a["id"], int(a.get("months", 12)), agent=a.get("agent")
        ),
        "sovctx_schema": lambda: q.summary(conn),
        "sovctx_ontology": lambda: rs_.ontology(a.get("term")),
        "sovctx_remember": lambda: q.remember(conn, a["id"], a["text"], a.get("author", "mcp-agent")),
        "sovctx_qpp": lambda: q.qpp(conn, a["id"], int(a.get("hops", 4))),
        "sovctx_stale_chains": lambda: q.stale_chains(conn, a.get("domain")),
        "sovctx_timeline": lambda: q.timeline(conn, a["id"]),
        "sovctx_as_of": lambda: q.as_of(conn, a["id"], a["date"]),
        "sovctx_nearby": lambda: q.nearby(conn, a["lat"], a["lon"], a.get("km", 100.0), a.get("level", "county")),
        "sovctx_geoid": lambda: q.geoid(conn, a["value"]),
        "sovctx_bbox": lambda: geo_.bbox(conn, a["south"], a["west"], a["north"], a["east"], a.get("level", "county")),
        "sovctx_stale_near": lambda: geo_.stale_near(conn, a["lat"], a["lon"], a.get("km", 150.0)),
        "sovctx_resolve": lambda: q.resolve(conn, a["text"]),
        "sovctx_align_report": lambda: q.align_report(conn),
        "sovctx_events": lambda: q.event_feed(conn, a["start"], a["end"]),
        "sovctx_jurisdictions": lambda: q.jurisdictions(conn),
        "sovctx_cypher": lambda: q.cypher(conn, a["statement"]),
    }.get(name)
    f = ctx_.lookup(conn, name, a) or f
    f = tpl_.lookup(conn, name, a) or f
    f = cb_.lookup(conn, name, a) or f  # the registry wins: traced review/remember, resolve with fuzzy fallback
    if f is None:
        raise q.QueryError(f"unknown tool {name}", f"one of {sorted(TOOLS)}")
    return f()


LOCK_RETRIES = 3  # reads only; writes never retry
LOCK_WAIT = 0.2  # seconds, grows with each try


def handle(msg, db):
    m, id_ = msg.get("method"), msg.get("id")
    if m == "initialize":
        return {
            "protocolVersion": "2024-11-05",
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "sovctx", "version": "0.2.0"},
        }
    if m == "tools/list":
        return {
            "tools": [
                {
                    "name": n,
                    "description": d,
                    "inputSchema": {"type": "object", "properties": _with_full(n, p), "required": r},
                    "annotations": {
                        "readOnlyHint": n not in WRITES,
                        "destructiveHint": False,
                        "idempotentHint": n not in WRITES,  # a write appends a new node each call: not idempotent
                        "openWorldHint": n == "sovctx_decide",
                    },
                }
                for n, (d, p, r) in TOOLS.items()
                if os.environ.get("SOVCTX_TOOLS") == "all" or n in CORE
            ]
        }
    if m == "tools/call":
        p = msg["params"]
        listed = os.environ.get("SOVCTX_TOOLS") == "all" or p.get("name") in CORE
        if p.get("name") not in TOOLS or (
            p.get("name") in WRITES and not listed
        ):  # hidden write tools cannot run by name
            near = difflib.get_close_matches(str(p.get("name")), sorted(CORE), n=3, cutoff=0.5)
            return {
                "isError": True,
                "content": [
                    {
                        "type": "text",
                        "text": json.dumps(
                            {
                                "error": "unknown tool",
                                "hint": "see tools/list" + (f"; did you mean {', '.join(near)}?" if near else ""),
                                "did_you_mean": near,
                            }
                        ),
                    }
                ],
            }
        args = dict(p.get("arguments") or {})
        full = bool(args.pop("full", False))  # with SOVCTX_COMPACT=1: every row for this one call
        try:
            path = working_db(db, os.environ.get("SOVCTX_AGENT", "mcp"), p["name"] in WRITES)
            for attempt in range(
                LOCK_RETRIES + 1
            ):  # a store opens in one process at a time: wait briefly, then give up
                try:
                    out, text = _cached_call(path, p["name"], args)
                    break
                except Exception as e:
                    if "locked" not in str(e).lower() or p["name"] in WRITES or attempt == LOCK_RETRIES:
                        raise
                    time.sleep(LOCK_WAIT * (attempt + 1))
            return {"content": [{"type": "text", "text": _text(out, text, full)}]}
        except q.QueryError as e:
            return {
                "isError": True,
                "content": [{"type": "text", "text": json.dumps({"error": str(e), "hint": e.hint})}],
            }
        except KeyError as e:
            return {
                "isError": True,
                "content": [
                    {
                        "type": "text",
                        "text": json.dumps(
                            {"error": f"missing argument {e}", "hint": "see inputSchema.required from tools/list"}
                        ),
                    }
                ],
            }
        except Exception as e:  # engine errors become tool errors the agent can read
            err = (
                {
                    "error": "the store is open in another process",
                    "hint": "a Relate store opens in one process at a time; retry when the other process closes it",
                    "fallback": "run the same question from a shell: sovctx ask <question>, or sovctx --db <copy of the store> <command>",
                }
                if "locked" in str(e).lower()
                else {
                    "error": str(e),
                    "hint": "check arguments and Cypher syntax",
                    "fallback": "sovctx_ask takes a plain question and needs no Cypher",
                }
            )
            return {"isError": True, "content": [{"type": "text", "text": json.dumps(err)}]}
    if m == "ping":
        return {}
    if id_ is None:
        return None
    raise ValueError(f"method not found: {m}")


def serve(db, inp=sys.stdin, out=sys.stdout):
    for line in inp:
        line = line.strip()
        if not line:
            continue
        msg = json.loads(line)
        try:
            res = handle(msg, db)
            if res is not None and msg.get("id") is not None:
                out.write(json.dumps({"jsonrpc": "2.0", "id": msg["id"], "result": res}) + "\n")
                out.flush()
        except Exception as e:
            if msg.get("id") is not None:
                out.write(
                    json.dumps({"jsonrpc": "2.0", "id": msg["id"], "error": {"code": -32601, "message": str(e)}}) + "\n"
                )
                out.flush()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=str(DEFAULT_DB))
    serve(Path(ap.parse_args().db))


if __name__ == "__main__":
    main()
