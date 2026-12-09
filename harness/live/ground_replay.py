"""Re-score a recorded live run with the grounding gate, offline and deterministic (no model).

For every record_finding in replay.jsonl, rebuild what that agent had seen up to that turn (the rows in its earlier tool
results), ground the finding text against the source store, and report what the gate would have done:
invented-number rate, how many findings it would refuse, and precision of what it would let through.

  python3 harness/live/ground_replay.py runs/qwen3b-cpu/replay.jsonl --db /tmp/sovctx-finance.rl
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

H = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(H / "src"))
sys.path.insert(0, str(H / "live"))

from agents import accurate, truth  # noqa: E402
from sovharness import grounding  # noqa: E402

from sovctx.db import open_store  # noqa: E402


def rows_of(result_text):
    try:
        r = json.loads(result_text)
    except (json.JSONDecodeError, TypeError):
        return None
    if isinstance(r, dict):
        if isinstance(r.get("rows"), list):
            return r["rows"]
        if isinstance(r.get("filings"), list):
            return r["filings"]
    return None


def rescore(replay, db):
    events = [json.loads(x) for x in open(replay) if x.strip()]
    events = [e for e in events if "tool" in e]
    led, out = {}, []
    ids = sorted({e["args"].get("id") for e in events if e["tool"] == "record_finding" and e["args"].get("id")})
    tr = truth(db, ids)
    with open_store(db) as c:
        for e in sorted(events, key=lambda e: (e["seed"], e["condition"], e["turn"], e["agent"])):
            key = (e["seed"], e["condition"], e["agent"])
            if e["tool"] in ("run_query", "cypher", "plan_work"):
                rows = rows_of(e["result"])
                led.setdefault(key, grounding.Ledger()).add(
                    e["tool"], rows, e["args"].get("id") or e["tool"], e["args"].get("params")
                )
            if e["tool"] == "record_finding":
                fid, text = e["args"].get("id"), e["args"].get("text") or ""
                g = grounding.ground(c, text, fid, led.get(key, grounding.Ledger()))
                nums = [x["status"] for x in g["claims"] if x["kind"] in ("count", "date")]
                out.append(
                    {
                        "seed": e["seed"],
                        "condition": e["condition"],
                        "agent": e["agent"],
                        "id": fid,
                        "text": text,
                        "accurate": accurate(text, tr.get(fid)),
                        "score": g["score"],
                        "verdict": g["verdict"],
                        "counts": g["counts"],
                        "numbers": nums,
                        "badge": grounding.badge(g),
                        "reasons": g["reasons"],
                    }
                )
    return out


def perturb(text, others):
    """Planted single errors on a correct finding: each must be refused."""
    import re

    out = []
    nums = [
        m for m in re.finditer(r"(?<![\w.\-/])(\d{1,4})(?![\w\-/]|\.\d)", text) if not re.match(r"\d{4}$", m.group(1))
    ]
    for m in nums[:2]:
        for d in (1, -1):
            v = int(m.group(1)) + d
            if v >= 0:
                out.append((f"number{d:+d}", text[: m.start()] + str(v) + text[m.end() :]))
    for m in list(re.finditer(r"\d{4}-\d{2}-(\d{2})", text))[:1]:
        dd = int(m.group(1)) % 28 + 1
        out.append(("date", text[: m.start(1)] + f"{dd:02d}" + text[m.end(1) :]))
    for o in others[:1]:
        out.append(("company swap", text.replace(text.split(" reported")[0].split(" (")[0].split(" filed")[0], o, 1)))
    out.append(("extra claim", text.rstrip(".") + ", and 7 directors resigned."))
    return [(k, t) for k, t in out if t != text]


def adversarial(rows, db):
    good = [r for r in rows if r["accurate"] and r["verdict"] == "accept"]
    companies = sorted({r["text"].split(" reported")[0].split(" (")[0].split(" filed")[0] for r in good})
    res = []
    with open_store(db) as c:
        for r in good:
            led = grounding.Ledger()
            led.add(
                "run_query", [{"filing": r["id"], **x} for x in _rows_for(c, r["id"])], "query:align", {"id": r["id"]}
            )
            others = [x for x in companies if x not in r["text"]]
            for kind, t in perturb(r["text"], others):
                g = grounding.ground(c, t, r["id"], led)
                res.append({"kind": kind, "text": t, "verdict": g["verdict"], "badge": grounding.badge(g)})
            g0 = grounding.ground(c, r["text"], r["id"], led)
            res.append({"kind": "original", "text": r["text"], "verdict": g0["verdict"], "badge": grounding.badge(g0)})
    return res


def _rows_for(c, fid):
    from agents import ALIGN_QUERY

    from sovctx import queries as q

    return q.run(c, ALIGN_QUERY, {"id": fid}, 5)["rows"]


def summarize(rows):
    res = {}
    for cond in sorted({r["condition"] for r in rows}):
        xs = [r for r in rows if r["condition"] == cond]
        nums = [s for r in xs for s in r["numbers"]]
        kept = [r for r in xs if r["verdict"] == "accept"]
        acc = [r for r in xs if r["accurate"]]
        res[cond] = {
            "findings": len(xs),
            "accurate": len(acc),
            "precision_without_gate": round(len(acc) / len(xs), 3) if xs else 0.0,
            "numbers_and_dates": len(nums),
            "invented_number_rate": round(sum(s != "grounded" for s in nums) / len(nums), 3) if nums else 0.0,
            "contradicted_numbers": sum(s == "contradicted" for s in nums),
            "gate_accepts": len(kept),
            "gate_refuses": len(xs) - len(kept),
            "precision_with_gate": round(sum(r["accurate"] for r in kept) / len(kept), 3) if kept else None,
            "accurate_refused_by_gate": sum(r["accurate"] for r in xs if r["verdict"] != "accept"),
            "inaccurate_let_through": sum(not r["accurate"] for r in kept),
            "mean_score": round(sum(r["score"] for r in xs) / len(xs), 3) if xs else 0.0,
        }
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("replay")
    ap.add_argument("--db", default="/tmp/sovctx-finance.rl")
    ap.add_argument("--out", help="directory for grounding_rescore.{json,md}; default: next to the replay")
    a = ap.parse_args()
    rows = rescore(a.replay, a.db)
    s = summarize(rows)
    out = Path(a.out or Path(a.replay).parent)
    (out / "grounding_rescore.json").write_text(json.dumps({"summary": s, "findings": rows}, indent=1, default=str))
    keys = list(next(iter(s.values())).keys())
    md = [
        "Recorded run re-scored by the grounding gate (offline, deterministic; same findings, same store).",
        "",
        "| metric | " + " | ".join(s) + " |",
        "|---|" + "---|" * len(s),
    ]
    md += [f"| {k} | " + " | ".join(str(s[c][k]) for c in s) + " |" for k in keys]
    md += ["", "Examples:"]
    for r in rows[:: max(1, len(rows) // 6)][:6]:
        md.append(
            f'- {r["condition"]} `{r["id"]}`: "{r["text"][:110]}" -> {r["badge"]}'
            + (f"; {r['reasons'][0]}" if r["reasons"] else "")
        )
    adv = adversarial(rows, a.db)
    planted = [x for x in adv if x["kind"] != "original"]
    orig = [x for x in adv if x["kind"] == "original"]
    by = {}
    for x in planted:
        by.setdefault(x["kind"], [0, 0])
        by[x["kind"]][0] += x["verdict"] == "abstain"
        by[x["kind"]][1] += 1
    md += [
        "",
        f"Planted single errors on the correct findings (each should be refused): {sum(x['verdict'] == 'abstain' for x in planted)}/{len(planted)} refused; "
        f"originals accepted {sum(x['verdict'] == 'accept' for x in orig)}/{len(orig)}.",
        "",
        "| planted error | refused |",
        "|---|---|",
    ] + [f"| {k} | {v[0]}/{v[1]} |" for k, v in sorted(by.items())]
    missed = [x for x in planted if x["verdict"] != "abstain"]
    md += [f'- missed: {x["kind"]}: "{x["text"][:120]}" -> {x["badge"]}' for x in missed[:5]]
    (out / "grounding_adversarial.json").write_text(json.dumps(adv, indent=1))
    (out / "grounding_rescore.md").write_text("\n".join(md) + "\n")
    print("\n".join(md))


if __name__ == "__main__":
    main()
