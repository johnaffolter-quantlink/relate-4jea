"""Measure routing, context size and time saved, on this machine, against the committed store. No model is called.

    python tools/efficiency.py            # prints the values as JSON
    python tools/measure_record.py efficiency   # writes docs/measured/<date>-efficiency.json from the same values

1 Routing. The 13 benchmark questions (bench/questions.json, truth in bench/truth.json) and the 3 guided-check chips
  (explorer/door.js DOOR_CHIPS, truth = the node id each chip names) go through `agent.chat` with a mocked model that only
  counts calls. Before this change `chat` sent every question to the model when one was configured, so "before" is one
  call per question. A rules answer counts as correct when the value it returns equals the truth (bench, scored with
  bench/score.py) or it resolved the chip's own node with the expected tool (a routing check: the chips were written for
  the router, and the record says how many of the rules answers are chips); one that cannot be scored counts as wrong. Router time is the wall time of the rules
  answer (route + one read tool + the confidence test), REPEAT runs per question.
2 Context. For each question, the result of the router's tool as the model would get it: before, `json.dumps(result)` cut
  at 3,500 characters (as the code did; the cut can leave invalid JSON); after, `sovctx.compact` (rows capped at 12, nulls
  and repeats dropped, ids and proof kept, always valid JSON). Same for MCP sovctx_agenda, sovctx_why and sovctx_check on
  the README examples, full against SOVCTX_COMPACT=1. Bytes are UTF-8; tokens only if a tiktoken encoding loads offline.
3 Time. `sovctx check examples/brief.txt` (one call, 9 citations) against 9 `sovctx why` calls, as CLI processes and as
  in-process MCP calls; agenda default table against --mode json; repeated MCP calls with and without the in-process cache.
"""

from __future__ import annotations

import json
import os
import platform
import re
import statistics
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(REPO / "src"), str(REPO / "harness" / "src"), str(REPO / "bench")]
from sovctx import agent  # noqa: E402
from sovctx import compact as cp  # noqa: E402
from sovctx import mcp_server as M  # noqa: E402
from sovctx.db import open_store  # noqa: E402

REPEAT = 20
BRIEF = REPO / "examples" / "brief.txt"
CHIP_TOOL = {"good law": "sovctx_why", "depends on": "sovctx_dependents"}


def chips() -> list[dict]:
    src = (REPO / "explorer" / "door.js").read_text(encoding="utf-8")
    block = src.split("const DOOR_CHIPS = [", 1)[1].split("];", 1)[0]
    out = []
    for label, ask, nid in re.findall(r"\['([^']*)', '([^']*)', '([^']*)'\]", block):
        kind = next(k for k in CHIP_TOOL if k in ask.lower())
        out.append({"id": label, "text": ask, "want_id": nid, "want_tool": CHIP_TOOL[kind]})
    return out


def tokenizer():
    try:
        import tiktoken

        enc = tiktoken.get_encoding("cl100k_base")
        return "cl100k_base", lambda s: len(enc.encode(s))
    except Exception:  # not installed, or the encoding file cannot be fetched offline
        return None, None


def pct(xs, p):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, max(0, round(p / 100 * (len(xs) - 1))))]


def size(s: str, tok) -> dict:
    d = {"bytes": len(s.encode("utf-8")), "chars": len(s)}
    if tok:
        d["tokens"] = tok(s)
    return d


def valid(s: str) -> bool:
    try:
        json.loads(s)
        return True
    except ValueError:
        return False


def routing(conn, tok):
    import score

    bench = json.loads((REPO / "bench" / "questions.json").read_text())["questions"]
    qs = [{"id": q["id"], "text": q["text"]} for q in bench] + chips()
    calls = []
    real = (agent.endpoint, agent.answer_model)
    agent.endpoint = lambda: "http://mock.invalid/v1"
    agent.answer_model = lambda c, t, u, h=None: calls.append(t) or {"mode": "model", "answer": "", "steps": []}
    rows, times, ctx = [], [], []
    try:
        for q in qs:
            out = agent.chat(conn, q["text"])
            for _ in range(REPEAT):
                t0 = time.perf_counter()
                r = agent.answer_router(conn, q["text"])
                s = r["steps"][0]
                agent.confident(conn, q["text"], s["tool"], s["args"], s)
                times.append((time.perf_counter() - t0) * 1000)
            step = r["steps"][0]
            correct = None
            if out["route"] == "rules":
                correct = False  # a rules answer that cannot be scored counts as wrong, never as right
                res = step["result"]
                if "want_id" in q:
                    correct = step["args"].get("id") == q["want_id"] and step["tool"] == q["want_tool"]
                elif step["tool"] == "sovctx_as_of":
                    correct = score.ok(
                        q["id"], [res["decisions_in_scope"], res["outdated_by_then"]], score.truth[q["id"]]
                    )
            rows.append(
                {"q": q["id"], "route": out["route"], "tool": step["tool"], "why": out["route_why"], "correct": correct}
            )
            raw = json.dumps(step["result"], default=str)
            old, new = raw[:3500], cp.dumps(cp.compact(step["result"], agent.PREVIEW_ROWS, agent.TOOL_BUDGET))
            ctx.append({"q": q["id"], "full": size(raw, tok), "before": size(old, tok), "after": size(new, tok)})
            ctx[-1]["before_valid_json"], ctx[-1]["after_valid_json"] = valid(old), valid(new)
    finally:
        agent.endpoint, agent.answer_model = real
    by_rules = [r for r in rows if r["route"] == "rules"]
    return {
        "questions": len(qs),
        "bench_questions": len(bench),
        "chip_questions": len(qs) - len(bench),
        "model_calls_before": len(qs),
        "model_calls_after": len(calls),
        "answered_by_rules": len(by_rules),
        "rules_correct": sum(1 for r in by_rules if r["correct"]),
        "rules_wrong": sum(1 for r in by_rules if r["correct"] is False),
        "bench_by_rules": sum(1 for r in by_rules if r["q"] in {q["id"] for q in bench}),
        "router_ms_median": round(statistics.median(times), 2),
        "router_ms_p95": round(pct(times, 95), 2),
        "router_runs": len(times),
        "rows": rows,
    }, ctx


def mcp(name, args, compact=False, cache=False):
    env = {k: os.environ.get(k) for k in ("SOVCTX_COMPACT", "SOVCTX_CACHE")}
    os.environ["SOVCTX_COMPACT"] = "1" if compact else "0"
    os.environ["SOVCTX_CACHE"] = "1" if cache else "0"
    try:
        t0 = time.perf_counter()
        r = M.handle({"method": "tools/call", "id": 1, "params": {"name": name, "arguments": args}}, M.DEFAULT_DB)
        return r["content"][0]["text"], (time.perf_counter() - t0) * 1000
    finally:
        for k, v in env.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)


def cli(*args) -> tuple[str, float]:
    env = {**os.environ, "PYTHONPATH": str(REPO / "src")}
    t0 = time.perf_counter()
    p = subprocess.run([sys.executable, "-m", "sovctx.cli", *args], capture_output=True, text=True, cwd=REPO, env=env)
    return p.stdout, (time.perf_counter() - t0) * 1000


def med(f, n=3):
    runs = [f() for _ in range(n)]
    return runs[-1][0], statistics.median(r[1] for r in runs)


def main() -> dict:
    name, tok = tokenizer()
    with open_store(str(M.DEFAULT_DB)) as conn:
        route, ctx = routing(conn, tok)
        cites = [r["citation"] for r in agent.lk.check(conn, BRIEF.read_text())["rows"]]
    brief = BRIEF.read_text()
    examples = {
        "sovctx_agenda": {"domain": "law"},
        "sovctx_why": {"id": "18 P.3d 1277"},
        "sovctx_check": {"text": brief},
    }
    mcp_sizes = {}
    for n, a in examples.items():
        full, _ = mcp(n, a)
        small, _ = mcp(n, a, compact=True)
        mcp_sizes[n] = {"full": size(full, tok), "compact": size(small, tok), "compact_valid_json": valid(small)}

    # one check against nine why calls: MCP in-process (no cache) and CLI processes
    check_text, check_ms = med(lambda: mcp("sovctx_check", {"text": brief}))
    whys = [med(lambda c=c: mcp("sovctx_why", {"id": c})) for c in cites]
    cli_check, cli_check_ms = med(lambda: cli("check", str(BRIEF)))
    cli_whys = [med(lambda c=c: cli("why", c)) for c in cites]
    agenda_table, _ = cli("agenda", "--domain", "law")
    agenda_json, _ = cli("--mode", "json", "agenda", "--domain", "law")

    # repeated MCP calls: the same agenda call 10 times, cache off then on (first call fills it)
    off = [mcp("sovctx_agenda", {"domain": "law"})[1] for _ in range(10)]
    M._CACHE.clear()
    on = [mcp("sovctx_agenda", {"domain": "law"}, cache=True)[1] for _ in range(10)]

    hist = [{"role": ("user", "assistant")[i % 2], "content": "x" * 2000} for i in range(20)]
    old_hist = sum(len(h["content"][:2000]) for h in hist[-6:])
    new_hist = sum(len(h["content"]) for h in agent.trim_history(hist))

    tot = {k: sum(c[k]["bytes"] for c in ctx) for k in ("full", "before", "after")}
    return {
        "routing": route,
        "context": {
            "per_question": ctx,
            "total_bytes": tot,
            "before_invalid_json": sum(1 for c in ctx if not c["before_valid_json"]),
            "after_invalid_json": sum(1 for c in ctx if not c["after_valid_json"]),
            "mcp": mcp_sizes,
            "history_chars_synthetic_20x2000": {"before": old_hist, "after": new_hist},
        },
        "time": {
            "citations": len(cites),
            "mcp_check_ms": round(check_ms, 1),
            "mcp_check_bytes": len(check_text.encode()),
            "mcp_9_why_ms": round(sum(w[1] for w in whys), 1),
            "mcp_9_why_bytes": sum(len(w[0].encode()) for w in whys),
            "cli_check_ms": round(cli_check_ms),
            "cli_check_bytes": len(cli_check.encode()),
            "cli_9_why_ms": round(sum(w[1] for w in cli_whys)),
            "cli_9_why_bytes": sum(len(w[0].encode()) for w in cli_whys),
            "agenda_table_bytes": len(agenda_table.encode()),
            "agenda_json_bytes": len(agenda_json.encode()),
            "mcp_agenda_ms_no_cache_median": round(statistics.median(off), 1),
            "mcp_agenda_ms_cache_first": round(on[0], 1),
            "mcp_agenda_ms_cache_hit_median": round(statistics.median(on[1:]), 2),
        },
        "tokenizer": name,
        "machine": f"{platform.platform()}, Python {platform.python_version()}, {os.cpu_count()} CPUs",
    }


if __name__ == "__main__":
    print(json.dumps(main(), indent=1, default=str))
