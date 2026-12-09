"""Code mode vs plain tool calling on the same reliance tasks. Deterministic, no LLM: both agents are scripted.

Tool mode ("before"): the shipped 12-tool core profile. Independent calls are batched into one turn (generous to tool calling).
Code mode ("after"): one sovctx_api lookup, then one sovctx_run program. Both answers must be equal or the task fails.
Tokens: cl100k_base over the JSON the model would read (tool list, question, its own calls/programs, every tool result).
Each model request re-reads the whole transcript; cumulative input = sum over requests (no prompt caching assumed),
requests = turns + 1 (the final answer). Claude's tokenizer differs; ratios are what matter.

Run: python3 bench/codemode_bench.py [--db path] -> bench/results/codemode.json + .md
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

H = Path(__file__).resolve().parents[1]
sys.path[:0] = [
    str(H / "src"),
    os.environ.get("SOVCTX_SRC")
    or str(
        next(c for p in H.parents for c in (p / "src", p / "sovctx" / "src") if (c / "sovctx" / "__init__.py").exists())
    ),
]

import tiktoken  # noqa: E402
from sovharness import server as S  # noqa: E402

from sovctx import mcp_server as base  # noqa: E402

ENC = tiktoken.get_encoding("cl100k_base")


def tok(x):
    return len(ENC.encode(x if isinstance(x, str) else json.dumps(x, default=str)))


class Trace:
    def __init__(self, db):
        self.db, self.turns = db, []

    def turn(self):
        self.turns.append([])

    def call(self, name, args):
        r = S.handle({"method": "tools/call", "params": {"name": name, "arguments": args}}, self.db)
        text = r["content"][0]["text"]
        self.turns[-1].append({"call": {"name": name, "arguments": args}, "result": text})
        out = json.loads(text)
        if r.get("isError"):
            raise RuntimeError(f"{name} {args}: {text[:300]}")
        return out


def cost(trace, defs, question, answer):
    ctx = tok(defs) + tok(question)
    cum, out_tok, res_tok, calls = 0, 0, 0, 0
    for t in trace.turns:
        cum += ctx  # request that emits this turn's calls
        c = sum(tok(x["call"]) for x in t)
        r = sum(tok(x["result"]) for x in t)
        out_tok += c
        res_tok += r
        calls += len(t)
        ctx += c + r
    cum += ctx  # final answer request
    out_tok += tok(answer)
    return {
        "requests": len(trace.turns) + 1,
        "calls": calls,
        "result_tokens": res_tok,
        "peak_context": ctx,
        "cumulative_input": cum,
        "output_tokens": out_tok,
    }


# ---------------------------------------------------------------- tasks: (question, tool-mode agent, code-mode program)
CITES = [
    "Tex. Tax Code 151.051",
    "Tex. Tax Code sec. 151.052",
    "C.R.S. 14-10-115",
    "CRS 5-12-102",
    "Tex. Prop. Code § 24.004",
    "Tex. Penal Code 12.42",
    "C.R.S. § 39-26-105",
    "Tex. Fam. Code § 153.007",
]
STAT3 = ["statute:C.R.S. § 14-10-115", "statute:C.R.S. § 5-12-102", "statute:Tex. Penal Code § 12.42"]


def t1(T):
    T.turn()
    r = T.call("sovctx_resolve", {"text": "Tex. Tax Code 151.052"})
    tl = T.call("sovctx_timeline", {"id": "Tex. Tax Code 151.052"})
    return {"decisions": r["decisions"], "last": tl["events"]["rows"][-1]["at"]}


P1 = "s = g.statute('Tex. Tax Code 151.052')\n{'decisions': s['decisions'], 'last': g.last_amended(s['id'])}"


def _top_supports(items, k):
    seen = []
    for i in items:
        if i["support"] not in seen:
            seen.append(i["support"])
    return seen[:k]


def t2(T):
    T.turn()
    a = T.call("sovctx_agenda", {"domain": "law", "limit": 20})
    T.turn()
    return [
        {"s": s, "p": T.call("sovctx_forecast", {"id": s, "months": 12})["p_amended_within"]["probability"]}
        for s in _top_supports(a["items"], 5)
    ]


P2 = """seen = []
for i in g.agenda('law', 20):
    if i['support'] not in seen:
        seen.append(i['support'])
[{'s': s, 'p': g.forecast(s, 12)['p_amended_within']['probability']} for s in seen[:5]]"""


def t3(T):
    T.turn()
    a = T.call("sovctx_agenda", {"domain": "law", "limit": 20})
    return sorted(i["subject"] for i in a["items"] if i["basis"] == "corpus-history" and i["lag_days"] < 365)


P3 = "sorted(i['subject'] for i in g.agenda('law', 20) if i['basis'] == 'corpus-history' and i['lag_days'] < 365)"


def t4(T):
    T.turn()
    ids = [T.call("sovctx_resolve", {"text": c}).get("id") for c in CITES]
    ar = T.call("sovctx_at_risk", {"domain": "law"})
    flagged = {r["id"] for r in ar["directly_stale"]["rows"]}
    T.turn()
    out = []
    for c, i in zip(CITES, ids, strict=True):
        if not i:
            continue
        d = T.call("sovctx_dependents", {"id": i})["rows"]
        n = sum(1 for x in d if x["id"] in flagged)
        if n:
            out.append({"cite": c, "flagged": n})
    return out


P4 = f"""flagged = set(x['id'] for x in g.flagged('law', 50))
out = []
for c in {CITES!r}:
    i = g.resolve(c)
    if i:
        n = sum(1 for x in g.dependents(i, 50) if x['id'] in flagged)
        if n:
            out.append({{'cite': c, 'flagged': n}})
out"""


def t5(T):
    T.turn()
    out = []
    for s in STAT3:
        for d in ("2010-01-01", "2020-01-01"):
            r = T.call("sovctx_as_of", {"id": s, "date": d})
            out.append({"s": s, "on": d, "outdated": r["outdated_by_then"], "of": r["decisions_in_scope"]})
    return out


P5 = f"""[{{'s': s, 'on': d, 'outdated': r['outdated_by_then'], 'of': r['decisions_in_scope']}}
 for s in {STAT3!r} for d in ('2010-01-01', '2020-01-01') for r in [g.as_of(s, d)]]"""


def t6(T):
    T.turn()
    a = T.call("sovctx_agenda", {"domain": "law", "limit": 30})
    sups = sorted({i["support"] for i in a["items"]})
    T.turn()
    n = {s: len(T.call("sovctx_timeline", {"id": s})["events"]["rows"]) for s in sups}
    return sorted((i["subject"], n[i["support"]]) for i in a["items"] if n[i["support"]] >= 3)


P6 = """items = g.agenda('law', 30)
n = {}
for s in sorted(set(i['support'] for i in items)):
    n[s] = len(g.timeline(s))
sorted((i['subject'], n[i['support']]) for i in items if n[i['support']] >= 3)"""


def t7(T):
    T.turn()
    d = T.call("sovctx_dependents", {"id": "statute:Tex. Tax Code § 151.051"})["rows"]
    T.turn()
    by, fl = {}, []
    for x in d:
        by[x["domain"]] = by.get(x["domain"], 0) + 1
        if T.call("sovctx_why", {"id": x["id"]}).get("verdict") == "lost-footing":
            fl.append(x["id"])
    return {"by_domain": by, "flagged": sorted(fl)}


P7 = """d = g.dependents('statute:Tex. Tax Code § 151.051', 50)
by = {}
for x in d:
    by[x['domain']] = by.get(x['domain'], 0) + 1
{'by_domain': by, 'flagged': sorted(x['id'] for x in d if g.why(x['id']).get('verdict') == 'lost-footing')}"""


TASKS = [
    (
        "T1 single lookup",
        "How many decisions rest on Tex. Tax Code 151.052 and when was it last amended?",
        t1,
        P1,
        "statute",
    ),
    (
        "T2 agenda then forecast x5",
        "For the 5 provisions behind the strongest law flags, how likely is each to be amended in 12 months?",
        t2,
        P2,
        "agenda forecast",
    ),
    (
        "T3 filter one big result",
        "Which of the 20 strongest law flags rest on statute history with lag under a year?",
        t3,
        P3,
        "agenda",
    ),
    (
        "T4 resolve x8 then dependents x8",
        "Of these 8 citations, which have flagged decisions resting on them, and how many?",
        t4,
        P4,
        "resolve flagged dependents",
    ),
    (
        "T5 as_of 3 statutes x 2 dates",
        "How many decisions on each of these 3 statutes were outdated as of 2010 and as of 2020?",
        t5,
        P5,
        "as_of",
    ),
    (
        "T6 agenda then timeline per support",
        "Which of the top 30 law flags rest on a statute amended 3 or more times?",
        t6,
        P6,
        "agenda timeline",
    ),
    (
        "T7 dependents then why each",
        "What rests on Tex. Tax Code 151.051, by domain, and which of those lost footing?",
        t7,
        P7,
        "dependents why",
    ),
]


def norm(x):
    return json.loads(json.dumps(x, default=str, sort_keys=True))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=str(base.DEFAULT_DB))
    a = ap.parse_args()
    tmp = Path(tempfile.mkdtemp()) / "sovctx.rl"
    shutil.copy(a.db, tmp)
    defs_tool = json.dumps(base.handle({"method": "tools/list"}, None)["tools"])
    os.environ["SOVCTX_TOOLS"] = "code"
    defs_code = json.dumps(S.tools_list())
    os.environ["SOVCTX_TOOLS"] = ""
    defs_full = json.dumps(S.tools_list())
    rows = []
    for name, q, agent, prog, apiq in TASKS:
        T = Trace(tmp)
        t0 = time.time()
        want = agent(T)
        ms_tool = (time.time() - t0) * 1000
        tool = cost(T, defs_tool, q, want)
        C = Trace(tmp)
        C.turn()
        C.call("sovctx_api", {"query": apiq})
        C.turn()
        t0 = time.time()
        env = C.call("sovctx_run", {"code": prog})
        ms_code = (time.time() - t0) * 1000
        got = env["rows"][0]["result"] if env["columns"] == ["result"] else env["rows"]
        same = norm(got) == norm(want)
        C.turns[-1][0]["call"]["arguments"] = {"code": prog}
        code = cost(C, defs_code, q, got)
        rows.append(
            {
                "task": name,
                "question": q,
                "answers_equal": same,
                "tool": {**tool, "ms": round(ms_tool)},
                "code": {**code, "ms": round(ms_code)},
                "saving_cumulative_input": round(1 - code["cumulative_input"] / tool["cumulative_input"], 3),
            }
        )
    tot = {
        k: {
            m: sum(r[k][m] for r in rows)
            for m in ("requests", "calls", "result_tokens", "cumulative_input", "output_tokens")
        }
        for k in ("tool", "code")
    }
    out = {
        "tokenizer": "cl100k_base",
        "tool_defs_tokens": {
            "tool_mode_12": tok(defs_tool),
            "code_profile_7": tok(defs_code),
            "default_19": tok(defs_full),
        },
        "tasks": rows,
        "totals": tot,
        "all_equal": all(r["answers_equal"] for r in rows),
    }
    res = H / "bench" / "results"
    res.mkdir(parents=True, exist_ok=True)
    (res / "codemode.json").write_text(json.dumps(out, indent=1, ensure_ascii=False))
    md = [
        "| task | equal | tool calls | code calls | tool result tok | code result tok | tool cum. input | code cum. input | saving |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        md.append(
            f"| {r['task']} | {r['answers_equal']} | {r['tool']['calls']} | {r['code']['calls']} | {r['tool']['result_tokens']:,} | {r['code']['result_tokens']:,} | {r['tool']['cumulative_input']:,} | {r['code']['cumulative_input']:,} | {r['saving_cumulative_input']:+.0%} |"
        )
    t, c = tot["tool"], tot["code"]
    md.append(
        f"| **total** | {out['all_equal']} | {t['calls']} | {c['calls']} | {t['result_tokens']:,} | {c['result_tokens']:,} | {t['cumulative_input']:,} | {c['cumulative_input']:,} | {1 - c['cumulative_input'] / t['cumulative_input']:+.0%} |"
    )
    md.append(
        f"\nTool list tokens: 12-tool core (tool mode) {out['tool_defs_tokens']['tool_mode_12']:,}; code profile, 7 tools (code mode) {out['tool_defs_tokens']['code_profile_7']:,}; default 19-tool profile {out['tool_defs_tokens']['default_19']:,}."
    )
    (res / "codemode.md").write_text("\n".join(md) + "\n")
    print("\n".join(md))


if __name__ == "__main__":
    main()
