"""Write one measured record per headline claim: docs/measured/<id>.json.

A record names what was measured, the command, the machine, the raw values and `shown`, the exact strings the README and
Devpost text print. `tools/check_measured.py` fails when a number in docs/MEASURED.md is not in the record it cites.

    python tools/measure_record.py headline       # flagged decisions, amendment-history share, from store/sovctx.rl
    python tools/measure_record.py evidence|coordination|codemode   # from the store and the committed bench results
    python tools/measure_record.py interprets     # flagged decisions that interpret the amended statute vs only cite it
    python tools/measure_record.py store-hash     # sha256 of the committed store (see sovctx.integrity)
    python tools/measure_record.py efficiency     # rules-first routing, compact context, check vs why (tools/efficiency.py)
"""

from __future__ import annotations

import json
import platform
import sys
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "src"))
from sovctx import db, integrity  # noqa: E402

OUT = REPO / "docs" / "measured"
STORE = REPO / "store" / "sovctx.rl"


def write(kind: str, what: str, values: dict, shown: dict) -> Path:
    import relate

    rid = f"{datetime.now(timezone.utc):%Y%m%d}-{kind}"
    rec = {
        "id": rid,
        "kind": kind,
        "what": what,
        "command": " ".join(["python", "tools/measure_record.py", *sys.argv[1:]]),
        "machine": {
            "os": platform.platform(),
            "python": platform.python_version(),
            "relate": getattr(relate, "__version__", None),
        },
        "store_sha256_16": integrity.store_hash(STORE),
        "values": values,
        "shown": shown,
    }
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / f"{rid}.json"
    path.write_text(json.dumps(rec, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"id": rid, "shown": shown}, indent=1))
    return path


def one(cur, q: str) -> int:
    cur.execute(q)
    return int(cur.fetchall()[0]["n"])


def headline() -> Path:
    with db.open_store(str(STORE), read_only=True) as c:
        cur = c.cursor()
        total = one(cur, "MATCH (o:Opinion) RETURN count(o) AS n")
        flagged = one(cur, "MATCH (o:Opinion)-[r:RESTS_ON]->() WHERE r.stale = true RETURN count(DISTINCT o) AS n")
    vals = {"opinions": total, "flagged": flagged, "share": round(flagged / total, 2)}
    return write(
        "headline",
        "decisions that rest on a statute amended after they were decided",
        vals,
        {"flagged_of_total": f"{flagged} of {total}", "share": f"{round(100 * flagged / total)}%"},
    )


def evidence() -> Path:
    from sovctx import reason

    with db.open_store(str(STORE), read_only=True) as c:
        rows = reason.summarize(c)["by_rule_domain_basis"]
    law = {r["basis"]: r["n"] for r in rows if r["domain"] == "law" and r["rule"].startswith("R1")}
    direct, total = law.get("corpus-history", 0), sum(law.values())
    return write(
        "evidence",
        "law flags with direct amendment history behind them",
        {"by_basis": law},
        {"direct_of_flags": f"{direct} of {total}"},
    )


INTERPRETS = (
    "MATCH (o:Opinion)-[r:RESTS_ON]->() WHERE r.stale = true "
    "WITH o, max(CASE WHEN r.interprets THEN 1 ELSE 0 END) AS i RETURN i, count(o) AS n ORDER BY i"
)
INTERPRETS_EDGES = (
    "MATCH (:Opinion)-[r:RESTS_ON]->() WHERE r.stale = true "
    "RETURN sum(CASE WHEN r.interprets THEN 1 ELSE 0 END) AS i, count(r) AS n"
)


def interprets_values(cur) -> dict:
    """A flagged decision interprets the amended statute when any stale RESTS_ON edge it has carries interprets = true."""
    cur.execute(INTERPRETS)
    by = {int(r["i"]): int(r["n"]) for r in cur.fetchall()}
    cur.execute(INTERPRETS_EDGES)
    e = cur.fetchall()[0]
    return {
        "flagged": by.get(0, 0) + by.get(1, 0),
        "interprets": by.get(1, 0),
        "cites_only": by.get(0, 0),
        "stale_edges": int(e["n"]),
        "interpreting_edges": int(e["i"]),
        "cypher": [INTERPRETS, INTERPRETS_EDGES],
    }


def interprets() -> Path:
    with db.open_store(str(STORE), read_only=True) as c:
        v = interprets_values(c.cursor())
    return write(
        "interprets",
        "flagged decisions that interpret the amended statute, against those that only cite it",
        v,
        {
            "interprets_of_flagged": f"{v['interprets']} of {v['flagged']}",
            "cites_only": f"{v['cites_only']} of {v['flagged']}",
            "edges": f"{v['interpreting_edges']} of {v['stale_edges']}",
        },
    )


def coordination() -> Path:
    """From bench/coord-results.json, which `python bench/coord_bench.py --seeds 20` wrote."""
    r = json.loads((REPO / "bench" / "coord-results.json").read_text())
    n, l = r["none"], r["leases"]
    return write(
        "coordination",
        "root causes taken twice by 3 simulated agents, 20 seeds",
        r,
        {
            "none": f"{n['root_causes_twice']:.2f} of {n['root_causes_taken']:.0f}",
            "leases": f"{l['root_causes_twice']:.0f} of {l['root_causes_taken']:.0f}",
            "claim_calls": f"{l['tool_calls']:.1f}",
            "seeds": "20",
            "agents": "3",
        },
    )


def codemode() -> Path:
    """From harness/bench/results/codemode.json."""
    r = json.loads((REPO / "harness" / "bench" / "results" / "codemode.json").read_text())
    tot = r["totals"]
    tool, code = tot["tool"], tot["code"]
    saved = round(100 * (1 - code["cumulative_input"] / tool["cumulative_input"]))
    return write(
        "codemode",
        "tool calling against code mode, 7 scripted tasks",
        r,
        {
            "calls": f"{tool['calls']} to {code['calls']}",
            "input_tokens": f"{tool['cumulative_input']:,} to {code['cumulative_input']:,} (-{saved}%)",
            "answers_equal": str(r["all_equal"]),
            "tasks": str(len(r["tasks"])),
        },
    )


def efficiency_shown(v: dict) -> dict:
    """The strings docs/MEASURED.md, docs/EFFICIENCY.md and the README print, recomputed from the raw values."""
    r, c, t = v["routing"], v["context"], v["time"]
    tb, m = c["total_bytes"], c["mcp"]

    def pair(a, b):
        return f"{a:,} to {b:,} (-{round(100 * (1 - b / a))}%)"

    return {
        "model_calls": f"{r['model_calls_before']} to {r['model_calls_after']} of {r['questions']}",
        "by_rules": f"{r['answered_by_rules']} of {r['questions']}, {r['rules_correct']} correct, {r['rules_wrong']} wrong",
        "split": f"{r['bench_by_rules']} of {r['bench_questions']} benchmark, "
        f"{r['answered_by_rules'] - r['bench_by_rules']} of {r['chip_questions']} chips",
        "router_ms": f"median {r['router_ms_median']} ms, p95 {r['router_ms_p95']} ms over {r['router_runs']} runs",
        "context_bytes": pair(tb["before"], tb["after"]),
        "invalid_json": f"{c['before_invalid_json']} of {r['questions']} to {c['after_invalid_json']}",
        "mcp_agenda": pair(m["sovctx_agenda"]["full"]["bytes"], m["sovctx_agenda"]["compact"]["bytes"]),
        "mcp_why": pair(m["sovctx_why"]["full"]["bytes"], m["sovctx_why"]["compact"]["bytes"]),
        "mcp_check": pair(m["sovctx_check"]["full"]["bytes"], m["sovctx_check"]["compact"]["bytes"]),
        "history": f"{c['history_chars_synthetic_20x2000']['before']:,} to {c['history_chars_synthetic_20x2000']['after']:,}",
        "check_vs_why_mcp": f"{t['mcp_check_ms']} ms and {t['mcp_check_bytes']:,} bytes against "
        f"{t['mcp_9_why_ms']} ms and {t['mcp_9_why_bytes']:,} bytes",
        "check_vs_why_cli": f"{t['cli_check_ms']:,} ms and {t['cli_check_bytes']:,} bytes against "
        f"{t['cli_9_why_ms']:,} ms and {t['cli_9_why_bytes']:,} bytes",
        "citations": str(t["citations"]),
        "agenda_cli": f"{t['agenda_table_bytes']:,} bytes table against {t['agenda_json_bytes']:,} bytes JSON",
        "cache": f"{t['mcp_agenda_ms_no_cache_median']} ms to {t['mcp_agenda_ms_cache_hit_median']} ms",
        "tokenizer": v["tokenizer"] or "none (bytes and characters only)",
    }


def efficiency() -> Path:
    sys.path.insert(0, str(REPO / "tools"))
    import efficiency as eff

    v = eff.main()
    return write(
        "efficiency",
        "rules-first routing, compact tool results and one check call instead of nine, on this machine, no model",
        v,
        efficiency_shown(v),
    )


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "headline"
    if cmd == "headline":
        headline()
    elif cmd == "evidence":
        evidence()
    elif cmd == "interprets":
        interprets()
    elif cmd == "codemode":
        codemode()
    elif cmd == "coordination":
        coordination()
    elif cmd == "efficiency":
        efficiency()
    elif cmd == "store-hash":
        write(
            "store-hash",
            "content hash of the committed store",
            {"sha256_16": integrity.store_hash(STORE)},
            {"hash": integrity.store_hash(STORE)},
        )
    else:
        sys.exit(__doc__)
