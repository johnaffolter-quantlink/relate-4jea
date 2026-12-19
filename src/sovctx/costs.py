"""Cost analysis over the call log: who spent what, on which model, in which run. Reads improve/model-calls.jsonl.

`summarise` groups rows; `trace` prints one run as a tree (agent, purpose, span, parent). Rows written before tracing have no
agent and show as `unknown`. See openspec/changes/micropredictions/cost-tracing.md.
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from . import calls

BY = ("agent", "provider", "model", "stage", "day", "run", "host")


def rows(log=None, month: str | None = None, since: str | None = None):
    log = Path(log or calls.LOG)
    try:
        lines = log.read_text().splitlines()
    except FileNotFoundError:
        return []
    out = []
    for ln in lines:
        try:
            r = json.loads(ln)
        except ValueError:
            continue
        at = str(r.get("at", ""))
        if month and not at.startswith(month):
            continue
        if since and at < since:
            continue
        out.append(r)
    return out


def _key(r, by):
    if by == "day":
        return str(r.get("at", ""))[:10]
    if by in ("agent", "run"):
        return r.get(by) or ("unknown" if by == "agent" else "-")
    return r.get(by) or "-"


def summarise(rs, by="agent"):
    """One row per group: calls, failures, tokens, ms, cost, and how much of the cost is only an estimate."""
    if by not in BY:
        raise ValueError(f"by must be one of {BY}")
    g: dict[str, dict] = {}
    for r in rs:
        k = _key(r, by)
        x = g.setdefault(
            k,
            {
                by: k,
                "calls": 0,
                "failed": 0,
                "tokens_in": 0,
                "tokens_out": 0,
                "ms": 0,
                "cost_usd": 0.0,
                "estimated_usd": 0.0,
            },
        )
        x["calls"] += 1
        x["failed"] += 0 if r.get("ok", True) else 1
        x["tokens_in"] += int(r.get("tokens_in") or r.get("chars_in") or 0)
        x["tokens_out"] += int(r.get("tokens_out") or r.get("chars_out") or 0)
        x["ms"] += int(r.get("ms") or 0)
        c = float(r.get("cost_usd") or 0)
        x["cost_usd"] += c
        if r.get("estimated"):
            x["estimated_usd"] += c
    out = sorted(g.values(), key=lambda x: (-x["cost_usd"], -x["calls"], x[by]))
    for x in out:
        x["cost_usd"] = round(x["cost_usd"], 6)
        x["estimated_usd"] = round(x["estimated_usd"], 6)
    return out


def totals(rs):
    s = summarise(rs, "agent")
    return {
        "calls": sum(x["calls"] for x in s),
        "cost_usd": round(sum(x["cost_usd"] for x in s), 6),
        "estimated_usd": round(sum(x["estimated_usd"] for x in s), 6),
        "agents": len(s),
    }


def budgets(rs, table=None):
    """Per agent: spent this month against its cap (None = only the global cap)."""
    out = []
    for x in summarise(rs, "agent"):
        cap = calls.agent_budget(x["agent"], table)
        out.append(
            {
                "agent": x["agent"],
                "spent_usd": x["cost_usd"],
                "cap_usd": cap,
                "over": cap is not None and x["cost_usd"] > cap,
            }
        )
    return out


def trace(rs, run: str):
    """The calls of one run as an indented tree, parents before children, in time order."""
    mine = [r for r in rs if r.get("run") == run]
    by_parent: dict = {}
    for r in sorted(mine, key=lambda r: r.get("at", "")):
        by_parent.setdefault(r.get("parent"), []).append(r)
    known = {r.get("span") for r in mine}
    lines = []

    def walk(parent, depth):
        for r in by_parent.get(parent, []):
            lines.append(
                f"{'  ' * depth}{r.get('agent') or 'unknown'} · {r.get('purpose') or r.get('stage') or '-'} · {r.get('provider', '-')}/"
                f"{r.get('model') or '-'} · {r.get('ms', 0)} ms · ${float(r.get('cost_usd') or 0):.4f}{'' if r.get('ok', True) else ' · FAILED'}"
            )
            if r.get("span"):
                walk(r["span"], depth + 1)

    for p in by_parent:
        if p is None or p not in known:
            walk(p, 0)
    return lines


def main(argv) -> int:
    ap = argparse.ArgumentParser(prog="sovctx costs")
    ap.add_argument("--by", choices=BY, default="agent")
    ap.add_argument("--month", default=time.strftime("%Y-%m", time.gmtime()), help="YYYY-MM, or all")
    ap.add_argument("--run", help="print one run as a tree")
    ap.add_argument("--budgets", action="store_true", help="each agent against its cap")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--log", default=None)
    a = ap.parse_args(argv)
    rs = rows(a.log, None if a.month == "all" else a.month)
    if a.run:
        print("\n".join(trace(rs, a.run)) or f"no calls recorded for run {a.run}")
        return 0
    res = budgets(rs) if a.budgets else summarise(rs, a.by)
    if a.json:
        print(json.dumps({"month": a.month, "totals": totals(rs), "rows": res}, indent=2))
        return 0
    t = totals(rs)
    print(
        f"{a.month}: {t['calls']} calls, ${t['cost_usd']:.4f} (${t['estimated_usd']:.4f} of it estimated), {t['agents']} agents"
    )
    for x in res:
        print("  " + "  ".join(f"{k}={v}" for k, v in x.items()))
    return 0
