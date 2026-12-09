"""sovctx MCP server plus code mode, intent alignment, resources, prompts and Relate's agent contract.

Wraps sovctx.mcp_server (does not change it). Adds:
  sovctx_api   search the typed graph API (progressive disclosure: names, then matching signatures)
  sovctx_run   run a Python program against `g` in a read-only, rlimited child; returns only the result (envelope)
  sovctx_ask   question -> intent + slots -> plan -> answer -> verify; returns the plan so an agent can edit and re-run it
Every tool answers with structuredContent (mirrored as JSON text); failures are Relate-style error objects with isError.
Resources: sovctx://api, sovctx://intents, sovctx://contract. Prompt: reliance-question.
Run: python3 -m sovharness.server [--db store/sovctx.rl]
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from sovctx import mcp_server as base
from sovctx import queries as sq
from sovctx import reliance
from sovctx.db import open_store
from sovctx.fork import working_db

from . import codemode, envelope, graphapi, grounding, intent, intent_graph, qmem
from . import setup as kp

VERSIONS = ("2026-07-28", "2025-11-25", "2025-06-18", "2024-11-05")
STATELESS = "2026-07-28"  # no initialize; version + capabilities ride in each request's _meta
META_V = "io.modelcontextprotocol/protocolVersion"
LIST_TTL_MS = 300_000  # tool/resource/prompt lists only change with a new build
SERVER_INFO = {"name": "sovctx", "version": "0.4.0"}
INSTRUCTIONS = (
    "Call sovctx_ask first for plain-language questions; sovctx_api then sovctx_run for multi-step work. "
    "Results follow Relate's envelope; errors carry code/exit_code/retryable."
)


class UnsupportedVersion(Exception):
    code = -32022  # MCP 2026-07-28 UnsupportedProtocolVersionError


S = {"type": "string"}
ENVELOPE_SCHEMA = {
    "type": "object",
    "properties": {
        "columns": {"type": "array", "items": S},
        "columnTypes": {"type": "array", "items": S},
        "rows": {"type": "array", "items": {"type": "object"}},
        "truncated": {"type": "boolean"},
        "rowCap": {"type": "object", "properties": {"kept": {"type": "integer"}, "total": {"type": "integer"}}},
        "notifications": {"type": "array", "items": S},
        "timings": {"type": "object"},
    },
    "required": ["columns", "columnTypes", "rows", "truncated", "notifications"],
}
ASK_SCHEMA = {
    "type": "object",
    "properties": {
        "intent": S,
        "why": S,
        "slots": {"type": "object"},
        "plan": S,
        "answer": {"type": "object"},
        "problems": {"type": "array", "items": S},
        "aligned": {"type": "boolean"},
        "facts": {"type": "object"},
    },
    "required": ["intent", "answer", "problems", "aligned"],
}
NEW = {
    "sovctx_api": (
        "Search the typed read-only Python graph API used by sovctx_run. Empty query lists method names; a word returns matching signatures.",
        {"query": S, "detail": {"type": "boolean"}},
        [],
        None,
    ),
    "sovctx_run": (
        "Code mode: run a short Python program against `g` (read-only graph API) and get back only its result as rows. Use for "
        "fan-out (loop over ids, join, filter, aggregate) instead of many tool calls. Last expression or `result` is returned. "
        "No imports or dunders. Example: [dict(s=t['root_cause'], p=g.forecast(t['root_cause'])['p_amended_within']['probability']) for t in g.triage('law', 5)]",
        {
            "code": S,
            "params": {"type": "object"},
            "query": S,
            "coverage": {"type": "boolean"},
            "save_as": {"type": "object", "properties": {"intent": S, "description": S}},
            "timeout_s": {"type": "number"},
            "max_rows": {"type": "integer"},
        },
        [],
        ENVELOPE_SCHEMA,
    ),
    "sovctx_queries": (
        "Before writing a program or Cypher: find queries other agents saved, by intent or by words. Returns their text, parameter names, "
        "example params and use counts; run one with sovctx_run(query=<id>, params={...}).",
        {"intent": S, "text": S},
        [],
        None,
    ),
    "sovctx_context": (
        "Before working on a node: findings other agents recorded about it, saved queries that touched it, and active leases. "
        "covered=true means someone already reported on it. Pass ids (list) instead of id for a compact batch check before splitting work.",
        {"id": S, "ids": {"type": "array", "items": S}},
        [],
        None,
    ),
    "sovctx_finding": (
        "Record what you learned about a node (one or two sentences, cite numbers and dates) in your private fork; link the query that found it. "
        "An accepted finding returns a receipt. Pass an earlier receipt to refuse the finding if what it relied on changed since.",
        {"id": S, "text": S, "query": S, "receipt": {"type": "object"}},
        ["id", "text"],
        None,
    ),
    "sovctx_publish": (
        "Merge your fork's findings and saved queries into the shared store, taking a lease on each node you wrote about. "
        "Nodes another agent holds are skipped and returned as collisions.",
        {},
        [],
        None,
    ),
    "sovctx_setup": (
        "Keys and providers: which model and data sources are live, which fallback is in use (local file, local server, recorded run; "
        "live API, cached pack), how to get a key and the rate limit. cmd=status (default), test (one cheap check per row; falls back "
        "to real cached data with no key) or steps with id. Never accepts or returns keys.",
        {"cmd": {"type": "string", "enum": ["status", "test", "steps"]}, "id": S},
        [],
        None,
    ),
    "sovctx_ground": (
        "Trust badge for text about one node (an answer, a finding, a draft). Every number, date and name must appear in a result you "
        "got this session and match a fresh re-check in the graph; otherwise the verdict is abstain ('Check this') with what to fix. "
        "Returns the badge, its parts, each claim's status, and 'why trust this' (claim -> result -> graph path -> source, As of date).",
        {"text": S, "subject": S, "evidence": {"type": "array", "items": {"type": "object"}}},
        ["text", "subject"],
        None,
    ),
    "sovctx_trace": (
        "Trace one answer end to end, in plain words: what was asked, which kind of question it is (a score for each candidate and "
        "the rule that chose), the program and every query it ran (each checked read-only with known names), the evidence, seven gates "
        "(clear, safe, found, covers, Trust badge, receipt, aligned) each with pass or not and why, the Trust badge rubric per "
        "criterion, the receipt and its re-check, the ontology and link-rule checks, and the verdict (answer, check_this, ask_back, "
        "out_of_scope). Pass draft to trace your own wording. save=true stores it on this session's ToolCall in your working copy. "
        "view=true adds a json-render spec.",
        {
            "question": S,
            "draft": S,
            "receipt": {"type": "object"},
            "save": {"type": "boolean"},
            "view": {"type": "boolean"},
        },
        ["question"],
        None,
    ),
    "sovctx_ask": (
        "Start here for a plain-language question about whether something is still reliable. Maps it to one intent (good_law, "
        "what_changed, blast_radius, as_of, review_queue, forecast, jurisdiction, out_of_scope), runs that intent's plan, and verifies the "
        "answer covers the intent (required fields, ids exist, staleness stated). Returns the plan for sovctx_run if you need more. "
        "Pass draft to check your own prose answer against the computed facts.",
        {"question": S, "draft": S},
        ["question"],
        ASK_SCHEMA,
    ),
}
EXTRA_CORE = (
    "sovctx_ask",
    "sovctx_trace",
    "sovctx_api",
    "sovctx_run",
    "sovctx_ground",
    "sovctx_setup",
    "sovctx_queries",
    "sovctx_context",
    "sovctx_finding",
    "sovctx_publish",
)
LEDGERS: dict = {}  # agent -> grounding.Ledger: rows this server returned to that agent in this process (session evidence)


def _ledger(agent):
    return LEDGERS.setdefault(agent, grounding.Ledger())


def _note(agent, tool, out, query=None, params=None):
    if isinstance(out, dict) and isinstance(out.get("rows"), list) and "error" not in out:
        rows = out["rows"]
        if out.get("columns") == ["result"] and rows and isinstance(rows[0].get("result"), (dict, list)):
            r = rows[0]["result"]
            rows = r if isinstance(r, list) else [r]
        _ledger(agent).add(tool, [x for x in rows if isinstance(x, dict)], query, params)


def _ask_rows(out):
    ans, subj = out.get("answer") or {}, (out.get("slots") or {}).get("subject")
    rows = (
        [{**{k: v for k, v in ans.items() if not isinstance(v, (list, dict))}, "id": subj}]
        if isinstance(ans, dict)
        else []
    )
    rows += [x for x in (ans.get("supports") or []) if isinstance(x, dict)] if isinstance(ans, dict) else []
    rows += [{**out.get("facts", {}), "id": subj}] if isinstance(out.get("facts"), dict) else []
    return rows


def _ground(conn, agent, text, subject, evidence=None):
    led = _ledger(agent)
    if evidence:  # caller-supplied rows (e.g. from another tool) are evidence too, labelled as such
        led = grounding.Ledger(list(led.entries))
        led.add("caller-evidence", [x for x in evidence if isinstance(x, dict)])
    g = grounding.ground(conn, text, subject, led)
    g["badge"] = grounding.badge(g)
    return g


NEW_WRITES = {"sovctx_finding", "sovctx_publish"}
CONTRACT = {
    "envelope": ENVELOPE_SCHEMA["required"] + ["rowCap (only when cut)", "timings"],
    "error": {"fields": ["code", "exit_code", "kind", "message", "retryable", "hint"], "codes": envelope.EXIT},
    "row_cap": envelope.ROW_CAP,
    "read_only": "reads open the store with relate.connect(read_only=True); writes need a write tool and run in the agent's fork",
    "engine_cli": "for the Relate CLI contract of the installed binary run `relate agent-context` (and `relate agent-context query`)",
    "source": "https://relatedb.ai/docs/guides/agents/drive-relate-from-an-agent/",
}
RESOURCES = {
    "sovctx://api": (
        "Graph API for code mode",
        "text/plain",
        lambda: graphapi.API_DOC + "\n# engine CLI contract: run `relate agent-context`",
    ),
    "sovctx://intents": (
        "Intent catalogue",
        "application/json",
        lambda: json.dumps(
            {k: {"classes": v.classes, "slots": v.slots, "fields": v.fields} for k, v in intent.CATALOGUE.items()},
            indent=1,
        ),
    ),
    "sovctx://setup": (
        "Keys and providers status (no keys, only whether set)",
        "application/json",
        lambda: json.dumps(kp.status(), indent=1),
    ),
    "sovctx://contract": (
        "Output and error contract (Relate 1.6 agent mode)",
        "application/json",
        lambda: json.dumps(CONTRACT, indent=1),
    ),
}
PROMPTS = {
    "reliance-question": (
        "Answer a reliance question with a verified answer",
        [{"name": "question", "required": True}],
        lambda a: (
            f"Question: {a.get('question', '')}\n1. Call sovctx_ask with the question. 2. If intent is unclear, ask the user for the missing slot. "
            "3. If you need more, edit the returned plan and call sovctx_run. 4. Write <=120 words citing node ids and last amendment dates; "
            "call sovctx_ask again with draft=<your answer> and fix anything it lists. A flag means re-check, not wrong. No advice."
        ),
    ),
}


def _profile(name):
    """SOVCTX_TOOLS: unset = 12 core + 8 harness tools; code = the 7 harness tools only (code mode + memory); all = everything."""
    mode = os.environ.get("SOVCTX_TOOLS")
    if mode == "all":
        return True
    if mode == "code":
        return name in EXTRA_CORE
    return name in base.CORE or name in EXTRA_CORE


def _profile_as(mode, name):
    if mode == "all":
        return True
    if mode == "code":
        return name in EXTRA_CORE
    return name in base.CORE


def tools_list():
    saved = os.environ.get("SOVCTX_TOOLS")
    os.environ["SOVCTX_TOOLS"] = "all"
    try:
        out = [
            t for t in base.handle({"method": "tools/list", "id": 0}, None)["tools"] if _profile_as(saved, t["name"])
        ]
    finally:
        os.environ.pop("SOVCTX_TOOLS") if saved is None else os.environ.__setitem__("SOVCTX_TOOLS", saved)
    for n, (d, p, r, osch) in NEW.items():
        t = {
            "name": n,
            "title": n.removeprefix("sovctx_").replace("_", " "),
            "description": d,
            "inputSchema": {"type": "object", "properties": p, "required": r},
            "annotations": {
                "readOnlyHint": n not in NEW_WRITES and n != "sovctx_run",
                "destructiveHint": False,
                "idempotentHint": n not in NEW_WRITES,
                "openWorldHint": False,
            },
        }
        if osch:
            t["outputSchema"] = osch
        out.append(t)
    return out


def _result(obj, is_error=False):
    r = {
        "content": [{"type": "text", "text": json.dumps(obj, default=str)}],
        "structuredContent": json.loads(json.dumps(obj, default=str)),
    }
    if is_error:
        r["isError"] = True
    return r


def _with_coverage(out, db, agent):
    """Annotate a result with who already covered or holds each node it names, so an agent can split work in the same turn."""
    ids = qmem._ids_in(out.get("rows") if "rows" in out else out.get("result"))
    if ids:
        with open_store(working_db(db, agent, False)) as conn:
            out["coverage"] = {
                c["id"]: {"covered_by": c["covered_by"], "held_by": c["held_by"]}
                for c in qmem.coverage(conn, ids)
                if c["covered_by"] or c["held_by"]
            }
            out["notifications"] = list(out.get("notifications", [])) + [
                f"{len(out['coverage'])} of {len(ids)} nodes already covered or held; see coverage"
            ]
    return out


def call_new(name, a, db):
    if name == "sovctx_api":
        return graphapi.search_api(a.get("query", ""), bool(a.get("detail")))
    agent = os.environ.get("SOVCTX_AGENT", "mcp")
    if name == "sovctx_run":
        params = a.get("params") or {}
        if a.get("query"):
            out = qmem.run_saved(
                working_db(db, agent, False), a["query"], params or None, int(a.get("max_rows", envelope.ROW_CAP))
            )
            _note(agent, "sovctx_run", out, a["query"], params)
            return _with_coverage(out, db, agent) if a.get("coverage") else out
        if not a.get("code"):
            return envelope.err(
                "validation_error",
                "argument",
                "pass code, or query=<saved id>",
                "find saved queries with sovctx_queries; g methods with sovctx_api",
            )
        out = codemode.run(
            a["code"],
            working_db(db, agent, False),
            a.get("timeout_s", codemode.WALL_S),
            int(a.get("max_rows", envelope.ROW_CAP)),
            params,
        )
        _note(agent, "sovctx_run", out, "code", params)
        if a.get("coverage") and "error" not in out:
            out = _with_coverage(out, db, agent)
        sv = a.get("save_as")
        if sv and "error" not in out:  # saving writes: it goes to this agent's fork, never the shared file
            with open_store(working_db(db, agent, True)) as conn:
                value = out["rows"][0]["result"] if out["columns"] == ["result"] else out["rows"]
                out["saved"] = qmem.save_query(
                    conn, agent, sv.get("intent", "adhoc"), sv.get("description", ""), a["code"], params, value
                )
        return out
    if name == "sovctx_queries":
        with open_store(working_db(db, agent, False)) as conn:
            return qmem.find_queries(conn, a.get("intent"), a.get("text", ""))
    if name == "sovctx_context":
        with open_store(working_db(db, agent, False)) as conn:
            return {"coverage": qmem.coverage(conn, list(a["ids"]))} if a.get("ids") else qmem.context(conn, a["id"])
    if name == "sovctx_setup":
        cmd = a.get("cmd", "status")
        if cmd == "test":
            return {"results": kp.test(a.get("id"), live=os.environ.get("SOVCTX_SETUP_OFFLINE") != "1")}
        if cmd == "steps":
            s = kp.BY_ID.get(a.get("id") or "")
            if not s:
                return envelope.err(
                    "validation_error",
                    "argument",
                    "id must be one of " + ", ".join(kp.BY_ID),
                    "call with cmd=status to list rows",
                )
            return {
                "id": s.id,
                "title": s.title,
                "signup": s.signup,
                "steps": list(s.steps),
                "key_env": s.key_env,
                "limit": s.limit_note,
                "sends_off_machine": s.remote,
                "store_key": f"python3 -m sovharness.setup set {s.id} (hidden input; never through MCP)",
            }
        return kp.status()
    if name == "sovctx_trace":
        from . import answer_trace

        with open_store(working_db(db, agent, False)) as conn:
            t = answer_trace.build(conn, a["question"], a.get("draft"), a.get("receipt"))
        if a.get("save"):
            with open_store(working_db(db, agent, True)) as conn:
                t["saved"] = answer_trace.save(conn, t, agent)
        if a.get("view"):
            t["view"] = answer_trace.spec(t)
        return t
    if name == "sovctx_ground":
        with open_store(working_db(db, agent, False)) as conn:
            return _ground(conn, agent, a["text"], a["subject"], a.get("evidence"))
    if name == "sovctx_finding":  # citation or abstain: an ungrounded finding is never written
        if a.get("receipt"):  # recheck first: reliance that moved is refused before any grounding work
            with open_store(working_db(db, agent, False)) as conn:
                rc = reliance.recheck(conn, a["receipt"])
            if rc["verdict"] != "same":
                return envelope.err(
                    "validation_error",
                    "stale",
                    f"finding refused: {rc['say']}",
                    "re-read the source, then make a new receipt",
                    recheck=rc,
                )
        with open_store(working_db(db, agent, False)) as conn:
            g = _ground(conn, agent, a["text"], a["id"])
        if g["verdict"] != "accept":
            return envelope.err(
                "validation_error",
                "ungrounded",
                f"finding refused: {g['badge']}",
                "; ".join(g["reasons"][:3]) or "run a query about this node first",
                grounding={k: g[k] for k in ("score", "parts", "grade", "verdict", "counts", "reasons")},
            )
        with open_store(working_db(db, agent, True)) as conn:
            r = qmem.add_finding(conn, agent, a["id"], a["text"], a.get("query"))
            conn.execute(
                "MATCH (f:Finding {id: $f}) SET f.grounding_score = $s, f.grounding_grade = $g",
                {"f": r["finding"], "s": g["score"], "g": g["grade"]},
            )
        with open_store(working_db(db, agent, False)) as conn:
            try:
                rec = reliance.receipt(conn, a["id"], note=a["text"][:200])
            except sq.QueryError:
                rec = None  # nodes the reasoner cannot explain get no receipt
        return {
            **r,
            "grounding": {k: g[k] for k in ("score", "parts", "grade", "badge", "why_trust", "as_of")},
            "receipt": rec,
        }
    if name == "sovctx_publish":
        shared = os.environ.get("SOVCTX_SHARED")
        if not shared:
            return envelope.err(
                "usage_error",
                "config",
                "no shared store configured",
                "set SOVCTX_SHARED to the shared .rl path; the committed store is never written",
            )
        fdb = working_db(db, agent, False)
        if fdb == str(db):
            return {"merged": 0, "note": "nothing to publish: no fork yet (no writes)"}
        return qmem.publish(fdb, shared, agent)
    if name == "sovctx_ask":
        if not a.get("question"):
            return envelope.err(
                "validation_error", "argument", "missing argument 'question'", "pass the user's question verbatim"
            )
        with open_store(working_db(db, os.environ.get("SOVCTX_AGENT", "mcp"), False)) as conn:
            out = intent.ask(conn, a["question"])
            r = intent_graph.Router(conn).route(
                a["question"]
            )  # where to open it in the page, and the helper card to show
            out["open"] = {k: r[k] for k in ("view", "hash", "helper", "ask", "leaning", "plan_query", "source")}
            _ledger(agent).add("sovctx_ask", _ask_rows(out), "intent:" + str(out.get("intent")), out.get("slots"))
            if a.get("draft"):
                out["draft_missing"] = intent.verify_text(out["facts"], a["draft"])
                subj = (out.get("slots") or {}).get("subject")
                if subj:
                    g = _ground(conn, agent, a["draft"], subj)
                    out["grounding"] = {
                        k: g[k]
                        for k in (
                            "score",
                            "parts",
                            "grade",
                            "verdict",
                            "badge",
                            "counts",
                            "reasons",
                            "why_trust",
                            "as_of",
                        )
                    }
                out["draft_aligned"] = (
                    not out["draft_missing"] and out.get("grounding", {}).get("verdict", "accept") == "accept"
                )
        return out
    raise KeyError(name)


CAPABILITIES = {"tools": {"listChanged": False}, "resources": {}, "prompts": {}}
CACHEABLE = {"tools/list", "resources/list", "resources/read", "prompts/list"}


def handle(msg, db):
    """Version-aware front door. Stateful clients (<= 2025-11-25) initialize once; stateless clients (2026-07-28)
    send the version in params._meta on every request and get resultType, serverInfo and cache hints back."""
    p = msg.get("params") or {}
    want = (p.get("_meta") or {}).get(META_V)
    if want is not None and want not in VERSIONS:
        raise UnsupportedVersion(f"unsupported protocol version {want}; supported: {', '.join(VERSIONS)}")
    res = _handle(msg, db)
    if want == STATELESS and isinstance(res, dict):
        res = {
            **res,
            "resultType": "complete",
            "_meta": {**res.get("_meta", {}), "io.modelcontextprotocol/serverInfo": SERVER_INFO},
        }
        if msg.get("method") in CACHEABLE:
            res.update(ttlMs=LIST_TTL_MS, cacheScope="public")
    return res


def _handle(msg, db):
    m = msg.get("method")
    p = msg.get("params") or {}
    if m == "server/discover":
        return {
            "supportedVersions": list(VERSIONS),
            "capabilities": CAPABILITIES,
            "serverInfo": SERVER_INFO,
            "instructions": INSTRUCTIONS,
        }
    if m == "initialize":
        want = p.get("protocolVersion")
        return {
            "protocolVersion": want
            if want in VERSIONS and want != STATELESS
            else VERSIONS[1]
            if want == STATELESS
            else VERSIONS[-1],
            "capabilities": CAPABILITIES,
            "serverInfo": SERVER_INFO,
            "instructions": INSTRUCTIONS,
        }
    if m == "tools/list":
        return {
            "tools": sorted(tools_list(), key=lambda t: t["name"])
        }  # deterministic order keeps client prompt caches warm
    if m == "tools/call":
        name, a = p.get("name"), p.get("arguments") or {}
        if not _profile(name) and name not in NEW:
            return _result(
                envelope.err(
                    "usage_error",
                    "unknown-tool",
                    f"tool {name!r} is not in this profile",
                    "tools/list shows the profile; SOVCTX_TOOLS=all exposes every tool",
                ),
                True,
            )
        if name in NEW:
            try:
                out = call_new(name, a, db)
            except KeyError as e:
                out = envelope.err(
                    "validation_error", "argument", f"missing argument {e}", "see inputSchema.required from tools/list"
                )
            except Exception as e:
                out = envelope.classify_exception(e)
            return _result(out, isinstance(out, dict) and "error" in out)
        try:
            with open_store(working_db(db, os.environ.get("SOVCTX_AGENT", "mcp"), name in base.WRITES)) as conn:
                out = base.call(conn, name, a)
            return _result(out if isinstance(out, dict) else {"result": out})
        except KeyError as e:
            return _result(
                envelope.err(
                    "validation_error", "argument", f"missing argument {e}", "see inputSchema.required from tools/list"
                ),
                True,
            )
        except Exception as e:  # engine and query errors become Relate-style error objects
            return _result(envelope.classify_exception(e), True)
    if m == "resources/list":
        return {"resources": [{"uri": u, "name": n, "mimeType": t} for u, (n, t, _) in RESOURCES.items()]}
    if m == "resources/read":
        u = p.get("uri")
        if u not in RESOURCES:
            raise ValueError(f"unknown resource {u}")
        n, t, f = RESOURCES[u]
        return {"contents": [{"uri": u, "mimeType": t, "text": f()}]}
    if m == "prompts/list":
        return {"prompts": [{"name": n, "description": d, "arguments": args} for n, (d, args, _) in PROMPTS.items()]}
    if m == "prompts/get":
        n = p.get("name")
        if n not in PROMPTS:
            raise ValueError(f"unknown prompt {n}")
        d, _, f = PROMPTS[n]
        return {
            "description": d,
            "messages": [{"role": "user", "content": {"type": "text", "text": f(p.get("arguments") or {})}}],
        }
    return base.handle(msg, db)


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
        except Exception as e:
            if msg.get("id") is not None:
                out.write(
                    json.dumps(
                        {
                            "jsonrpc": "2.0",
                            "id": msg["id"],
                            "error": {
                                "code": getattr(e, "code", -32602 if "unknown" in str(e) else -32601),
                                "message": str(e),
                                **(
                                    {"data": {"supported": list(VERSIONS)}} if isinstance(e, UnsupportedVersion) else {}
                                ),
                            },
                        }
                    )
                    + "\n"
                )
        out.flush()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=str(base.DEFAULT_DB))
    serve(Path(ap.parse_args().db))


if __name__ == "__main__":
    main()
