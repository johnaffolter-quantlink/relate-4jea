"""What the agents cost, from the records the repo already keeps.

Three meters exist today, and they measure different things, so each row says which it is:
  decide-ledger  improve/model-calls.jsonl: one row per decision stage, characters in and out (tokens are estimated as chars/4)
  bench-live     bench/runs/agents-live-*.json: model calls, wasted calls, tokens, wasted tokens per mode (measured)
  harness-runs   harness/live/runs/*/results.json: per-condition means over runs: turns, tokens in and out, query errors (measured)
  agent-calls    improve/agent-calls.jsonl, written by sovctx.meter: the chat agent's model calls, MCP tool calls and code-mode runs

Agents with no meter (see ontology/agents.json) are reported as unmetered: their cost is unknown, not zero. Dollars come only from
ontology/pricing.json; an unpriced model gets tokens and no dollar figure. `wasted` is what a run says it spent on calls that
produced nothing (a duplicate, a killed agent, a failed request); where a meter does not say, it is None and not guessed.

  python -m sovctx.cost [--json]
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _load(p: Path):
    return json.loads(p.read_text()) if p.exists() else None


def _decide(root: Path) -> list[dict]:
    p = root / "improve" / "model-calls.jsonl"
    if not p.exists():
        return []
    by: dict[tuple, dict] = {}
    for line in p.read_text().splitlines():
        r = json.loads(line)
        k = (r["stage"], r["model"])
        a = by.setdefault(k, {"calls": 0, "wasted_calls": 0, "ci": 0, "co": 0, "wasted_ci": 0})
        a["calls"] += 1
        a["ci"] += r["chars_in"]
        a["co"] += r["chars_out"]
        if not r["ok"]:  # a failed request sent its prompt and got nothing back
            a["wasted_calls"] += 1
            a["wasted_ci"] += r["chars_in"]
    return [
        {
            "agent": "decide",
            "run": "ledger",
            "mode": stage,
            "model": model,
            "meter": "decide-ledger",
            "measured": False,
            "calls": a["calls"],
            "wasted_calls": a["wasted_calls"],
            "tokens_in": round(a["ci"] / 4),
            "tokens_out": round(a["co"] / 4),
            "wasted_tokens": round(a["wasted_ci"] / 4),
            "errors": None,
        }
        for (stage, model), a in sorted(by.items())
    ]


def _bench(root: Path) -> list[dict]:
    out = []
    for p in sorted((root / "bench" / "runs").glob("agents-live-*.json")):
        d = _load(p)
        for mode in ("blind", "leases"):
            m = d.get(mode)
            if m:
                out.append(
                    {
                        "agent": "desk-agents",
                        "run": p.stem,
                        "mode": mode,
                        "model": d.get("model"),
                        "meter": "bench-live",
                        "measured": True,
                        "calls": m["model_calls"],
                        "wasted_calls": m["wasted_calls"],
                        "tokens_in": m["tokens"],
                        "tokens_out": None,
                        "wasted_tokens": m["wasted_tokens"],
                        "errors": None,
                    }
                )
    return out


def _harness(root: Path) -> list[dict]:
    out = []
    for p in sorted((root / "harness" / "live" / "runs").glob("*/results.json")):
        d = _load(p)
        n = len(d.get("runs", [])) or 1
        for cond, s in d["summary"].items():

            def g(k, s=s):
                return (s.get(k) or {}).get("mean")

            if g("tokens_in") is None:
                continue
            out.append(
                {
                    "agent": "harness-agents",
                    "run": p.parent.name,
                    "mode": cond,
                    "model": d.get("model"),
                    "meter": "harness-runs",
                    "measured": True,
                    "calls": round(g("turns") * n),
                    "wasted_calls": None,
                    "tokens_in": round(g("tokens_in") * n),
                    "tokens_out": round((g("tokens_out") or 0) * n),
                    "wasted_tokens": None,
                    "errors": round((g("cypher_errors") or 0) * n),
                }
            )
    return out


def _calls(root: Path) -> list[dict]:
    """improve/agent-calls.jsonl: the meter for the chat agent, the MCP server and the code-mode runner (see sovctx.meter)."""
    p = root / "improve" / "agent-calls.jsonl"
    if not p.exists():
        return []
    by: dict[tuple, dict] = {}
    for line in p.read_text().splitlines():
        r = json.loads(line)
        a = by.setdefault(
            (r["agent"], r["kind"], r.get("model")),
            {"calls": 0, "failed": 0, "ti": 0, "to": 0, "ci": 0, "co": 0, "ms": 0.0, "reported": True},
        )
        a["calls"] += 1
        a["failed"] += 0 if r["ok"] else 1
        a["ms"] += r.get("ms") or 0
        if r.get("tokens_in") is not None or r.get("tokens_out") is not None:
            a["ti"] += r.get("tokens_in") or 0
            a["to"] += r.get("tokens_out") or 0
        else:  # no reported tokens for this row: characters / 4 stands in, and the group says so
            a["reported"] = False
            a["ti"] += round((r.get("chars_in") or 0) / 4)
            a["to"] += round((r.get("chars_out") or 0) / 4)
    out = []
    for (agent, kind, model), a in sorted(by.items(), key=lambda kv: tuple(str(x) for x in kv[0])):
        has_model = model is not None
        ti, to = a["ti"], a["to"]
        out.append(
            {
                "agent": agent,
                "run": "agent-calls",
                "mode": kind,
                "model": model,
                "meter": "agent-calls",
                "measured": a["reported"] or not has_model,
                "calls": a["calls"],
                "wasted_calls": a["failed"],
                "tokens_in": ti if has_model else 0,
                "tokens_out": to if has_model else 0,
                "wasted_tokens": None,
                "errors": a["failed"],
                "ms": round(a["ms"], 1),
                "has_model": has_model,
            }
        )
    return out


def _price(models: list[dict], model: str | None, r: dict):
    if r.get("has_model") is False:
        return 0.0  # no model was called, so there is no per-token charge
    for m in models:
        if m["match"] == model:
            if m["usd_per_mtok_in"] == 0 and m["usd_per_mtok_out"] == 0:
                return 0.0
            if r["tokens_out"] is None:
                return None  # a priced model needs the in/out split
            return (r["tokens_in"] * m["usd_per_mtok_in"] + r["tokens_out"] * m["usd_per_mtok_out"]) / 1e6
    return None


def collect(root: Path = ROOT) -> dict:
    rows = _decide(root) + _bench(root) + _harness(root) + _calls(root)
    pricing = (_load(root / "ontology" / "pricing.json") or {}).get("models", [])
    for r in rows:
        r["usd"] = _price(pricing, r["model"], r)
    agents = {}
    declared = (_load(root / "ontology" / "agents.json") or {}).get("agents", [])
    for a in declared:
        mine = [r for r in rows if r["agent"] == a["id"]]

        def tot(k, mine=mine):
            return sum(r[k] for r in mine if r[k] is not None)

        calls, wasted = tot("calls"), sum(r["wasted_calls"] for r in mine if r["wasted_calls"] is not None)
        known = [r for r in mine if r["wasted_calls"] is not None]
        agents[a["id"]] = {
            "id": a["id"],
            "name": a["name"],
            "file": a["file"],
            "meter": a["meter"],
            "metered": bool(mine),
            "calls": calls,
            "wasted_calls": wasted if known else None,
            "waste_share": round(wasted / sum(r["calls"] for r in known), 3)
            if known and sum(r["calls"] for r in known)
            else None,
            "tokens": tot("tokens_in") + tot("tokens_out"),
            "wasted_tokens": tot("wasted_tokens") if any(r["wasted_tokens"] is not None for r in mine) else None,
            "estimated": any(not r["measured"] for r in mine),
            "usd": (sum(r["usd"] for r in mine) if mine and all(r["usd"] is not None for r in mine) else None),
            "models": sorted({r["model"] for r in mine if r["model"]}),
            "ms": round(sum(r.get("ms") or 0 for r in mine), 1),
            "model_calls": sum(r["calls"] for r in mine if r.get("has_model", True)),
        }
    return {"rows": rows, "agents": list(agents.values())}


def render(c: dict) -> str:
    lines = [f"{'agent':<16}{'calls':>7}{'wasted':>8}{'waste%':>8}{'tokens':>10}{'usd':>10}  meter"]
    for a in c["agents"]:
        w = "-" if a["wasted_calls"] is None else a["wasted_calls"]
        sh = "-" if a["waste_share"] is None else f"{a['waste_share'] * 100:.0f}%"
        usd = "unpriced" if a["usd"] is None and a["metered"] else ("-" if not a["metered"] else f"{a['usd']:.2f}")
        lines.append(
            f"{a['id']:<16}{a['calls']:>7}{str(w):>8}{sh:>8}{a['tokens']:>10}{usd:>10}  "
            + (
                a["meter"] + (" (tokens estimated from characters)" if a["estimated"] else "")
                if a["metered"]
                else "UNMETERED: cost unknown"
            )
        )
    return "\n".join(lines)


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    c = collect()
    print(json.dumps(c, indent=1) if "--json" in argv else render(c))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
