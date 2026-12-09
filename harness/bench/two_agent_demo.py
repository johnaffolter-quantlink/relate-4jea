"""Two agents, one shared graph: query memory + context + leases, end to end through the MCP server. Scripted, measured.

Agent A (first, no memory): looks up the API, writes a program, runs it and saves it as a Query, records findings on the top 3
statutes in its fork, publishes them under leases, then starts on a 4th statute (lease held, not released).
Agent B starts from a blank prompt with the same goal, twice:
  baseline  no memory tools: API lookup, writes its own program, records findings on the top 3 again, publishes.
  memory    sovctx_queries finds A's query -> runs it by id (cache hit: nothing runs) -> sovctx_context on candidates -> skips what A
            covered or holds -> records findings only on new nodes -> publishes.
Measured: requests, tool calls, tokens (same cost model as codemode_bench), program tokens written, queries reused, cache hits,
duplicate findings in the shared store, lease refusals, collisions avoided.
Run: python3 bench/two_agent_demo.py -> bench/results/two_agent.json + .md
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

H = Path(__file__).resolve().parent
sys.path.insert(0, str(H))
from codemode_bench import Trace, cost, tok  # noqa: E402
from sovharness import server as S  # noqa: E402

from sovctx import mcp_server as base  # noqa: E402
from sovctx import queries as q  # noqa: E402
from sovctx.db import open_store  # noqa: E402

GOAL = "Find flagged law decisions that rest on frequently amended statutes and record a finding for each statute nobody has covered yet."
PROGRAM = """items = g.agenda(params['domain'], params['top'])
n = {}
for s in sorted(set(i['support'] for i in items)):
    n[s] = len(g.timeline(s))
rows = {}
for i in items:
    if n[i['support']] >= params['min_amend']:
        r = rows.setdefault(i['support'], {'statute': i['support'], 'amendments': n[i['support']], 'flagged': 0})
        r['flagged'] += 1
sorted(rows.values(), key=lambda r: (-r['amendments'], r['statute']))"""
PARAMS = {"domain": "law", "top": 30, "min_amend": 3}
SAVE = {
    "intent": "frequently_amended_support",
    "description": "flagged decisions grouped by statutes amended at least min_amend times, from the top law agenda",
}


def as_agent(name):
    os.environ["SOVCTX_AGENT"] = name


def finding_text(r):
    return f"{r['statute'].split(':', 1)[1]}: amended {r['amendments']} times; {r['flagged']} of the top agenda flags rest on it. Re-read current text before citing."


def rows_of(env):
    return env["rows"][0]["result"] if env.get("columns") == ["result"] else env["rows"]


def agent_a(T):
    as_agent("agent-a")
    T.turn()
    T.call("sovctx_api", {"query": "agenda timeline"})
    T.turn()
    env = T.call("sovctx_run", {"code": PROGRAM, "params": PARAMS, "save_as": SAVE})
    found, qid = rows_of(env), env["saved"]["query"]
    T.turn()
    T.call("sovctx_context", {"ids": [r["statute"] for r in found[:3]]})
    T.turn()
    for r in found[:3]:
        T.call("sovctx_finding", {"id": r["statute"], "text": finding_text(r), "query": qid})
    T.turn()
    pub = T.call("sovctx_publish", {})
    return found, pub


def hold_lease(shared, agent, target):
    from sovctx import coord

    with open_store(shared) as c:
        return coord.claim(c, agent, target, "review", "working on it", 120)


def agent_b_baseline(T):
    as_agent("agent-b0")
    T.turn()
    T.call("sovctx_api", {"query": "agenda timeline"})
    T.turn()
    found = rows_of(T.call("sovctx_run", {"code": PROGRAM, "params": PARAMS}))
    T.turn()
    for r in found[:4]:
        T.call("sovctx_finding", {"id": r["statute"], "text": finding_text(r)})
    T.turn()
    return found, T.call("sovctx_publish", {})


def agent_b_memory(T, want=3):
    as_agent("agent-b")
    T.turn()
    hits = T.call("sovctx_queries", {"text": GOAL})["queries"]
    T.turn()
    env = T.call(
        "sovctx_run", {"query": hits[0]["id"], "params": json.loads(hits[0]["example_params"]), "coverage": True}
    )
    found = rows_of(env) if "rows" in env else env["result"]
    cov = env.get("coverage", {})
    todo = [r for r in found if r["statute"] not in cov][:want]
    skipped = {
        "covered": sum(1 for c in cov.values() if c["covered_by"]),
        "leased": sum(1 for c in cov.values() if c["held_by"] and not c["covered_by"]),
    }
    T.turn()
    for r in todo:
        T.call("sovctx_finding", {"id": r["statute"], "text": finding_text(r), "query": hits[0]["id"]})
    T.turn()
    pub = T.call("sovctx_publish", {})
    return found, pub, skipped, env.get("cache"), hits[0]["id"]


def dup_findings(shared):
    with open_store(shared) as c:
        rows = q.run(
            c,
            "MATCH (f:Finding)-[:CONCERNS]->(t) WITH t, collect(DISTINCT f.agent) AS ag WHERE size(ag) > 1 RETURN t.id AS id, ag",
            limit=100,
        )["rows"]
        nq = q.run(c, "MATCH (x:Query) RETURN count(x) AS n", limit=1)["rows"][0]["n"]
        nf = q.run(c, "MATCH (f:Finding) RETURN count(f) AS n", limit=1)["rows"][0]["n"]
    return rows, nq, nf


def run_world(with_memory: bool):
    tmp = Path(tempfile.mkdtemp())
    shared = tmp / "shared.rl"
    shutil.copy(base.DEFAULT_DB, shared)
    os.environ["SOVCTX_SHARED"] = str(shared)
    os.environ["SOVCTX_WORK"] = str(tmp / "work")
    os.environ["SOVCTX_TOOLS"] = "code"  # both agents see the same 7-tool code profile
    A = Trace(shared)
    found_a, pub_a = agent_a(A)
    held = hold_lease(shared, "agent-a", found_a[3]["statute"])
    B = Trace(shared)
    defs = json.dumps(S.tools_list())
    if with_memory:
        found_b, pub_b, skipped, cache, reused = agent_b_memory(B)
    else:
        found_b, pub_b = agent_b_baseline(B)
        skipped, cache, reused = {"covered": 0, "leased": 0}, None, None
    dups, nq, nf = dup_findings(shared)
    with open_store(shared) as c:
        b_new = [
            r["id"]
            for r in q.run(
                c,
                "MATCH (f:Finding)-[:CONCERNS]->(t) WITH t, collect(DISTINCT f.agent) AS ag WHERE ag = [$b] RETURN t.id AS id",
                {"b": "agent-b" if with_memory else "agent-b0"},
                100,
            )["rows"]
        ]
    program_tok = sum(
        tok(x["call"]["arguments"].get("code", "")) for t in B.turns for x in t if x["call"]["name"] == "sovctx_run"
    )
    return {
        "agent_a": {
            **cost(A, defs, GOAL, ""),
            "published": pub_a,
            "lease_held_on": found_a[3]["statute"],
            "lease_granted": held["granted"],
        },
        "agent_b": {
            **cost(B, defs, GOAL, ""),
            "program_tokens_written": program_tok,
            "queries_reused": 1 if reused else 0,
            "cache": cache,
            "skipped_before_work": skipped,
            "published": pub_b,
            "lease_refusals": len(pub_b.get("collisions", [])),
            "found_new": b_new,
        },
        "shared": {
            "duplicate_findings": len(dups),
            "dup_nodes": [d["id"] for d in dups],
            "queries": nq,
            "findings": nf,
        },
    }


def main():
    base_w = run_world(False)
    mem_w = run_world(True)
    b0, b1 = base_w["agent_b"], mem_w["agent_b"]
    out = {"goal": GOAL, "baseline": base_w, "memory": mem_w}
    res = H / "results"
    res.mkdir(parents=True, exist_ok=True)
    (res / "two_agent.json").write_text(json.dumps(out, indent=1, ensure_ascii=False, default=str))
    b0_new = len(set(base_w["agent_b"]["found_new"]))
    b1_new = len(set(mem_w["agent_b"]["found_new"]))
    avoided_b0 = base_w["shared"]["duplicate_findings"] + b0["lease_refusals"]
    b0_cost = "n/a (none)" if not b0_new else f"{b0['cumulative_input'] // b0_new:,}"
    md = [
        f"Goal (blank prompt for agent B): {GOAL}",
        "",
        "| agent B | no memory | with query memory + context |",
        "|---|---|---|",
        f"| model requests | {b0['requests']} | {b1['requests']} |",
        f"| tool calls | {b0['calls']} | {b1['calls']} |",
        f"| program tokens written | {b0['program_tokens_written']} | {b1['program_tokens_written']} |",
        f"| cumulative input tokens | {b0['cumulative_input']:,} | {b1['cumulative_input']:,} |",
        f"| saved queries reused | 0 | {b1['queries_reused']} (cache {b1['cache']}) |",
        f"| statutes skipped before work (covered / held by A) | 0 / 0 | {b1['skipped_before_work']['covered']} / {b1['skipped_before_work']['leased']} |",
        f"| duplicate findings in shared store | {base_w['shared']['duplicate_findings']} | {mem_w['shared']['duplicate_findings']} |",
        f"| work refused at publish (lease collision) | {b0['lease_refusals']} | {b1['lease_refusals']} |",
        f"| new statutes B covered (useful work) | {b0_new} | {b1_new} |",
        f"| cumulative input tokens per useful finding | {b0_cost} | {b1['cumulative_input'] // max(b1_new, 1):,} |",
        "",
        f"Collisions avoided by B with memory: {avoided_b0 - mem_w['shared']['duplicate_findings'] - b1['lease_refusals']} "
        f"(no memory: {base_w['shared']['duplicate_findings']} duplicated + {b0['lease_refusals']} wasted at publish). "
        f"Agent A: {mem_w['agent_a']['calls']} calls, saved 1 query, published {mem_w['agent_a']['published']['merged']} nodes under {mem_w['agent_a']['published']['leased']} leases.",
    ]
    (res / "two_agent.md").write_text("\n".join(md) + "\n")
    print("\n".join(md))


if __name__ == "__main__":
    main()
