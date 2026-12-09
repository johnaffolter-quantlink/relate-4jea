"""Replay a recorded live run: prints the two agents' timeline in the terminal (optionally paced) and writes frames for the page.

frames.json: [{"t", "seed", "condition", "agent", "tool", "target", "event", "detail"}], event in
plan | claim-granted | claim-refused | query-found | query-reused | cypher | cypher-error | finding | publish | publish-refused | finish | invalid.
Usage: python3 live/replay.py live/runs/qwen3b-cpu/replay.jsonl [--seed 1] [--condition coord] [--pace 0.3] [--frames out.json]
"""

from __future__ import annotations

import argparse
import json
import sys
import time


def event(d):
    tool, res = d["tool"], d.get("result", "")
    a = d.get("args") or {}
    target = a.get("id") if isinstance(a, dict) else None
    try:
        r = json.loads(res)
    except Exception:
        r = {}
    if isinstance(r, dict) and "error" in r:
        ev = "cypher-error" if tool in ("cypher", "save_query") else "invalid"
        return ev, target, (r["error"].get("message", "") if isinstance(r["error"], dict) else str(r["error"]))[:120]
    if tool == "claim":
        return (
            ("claim-granted", target, "")
            if r.get("granted")
            else ("claim-refused", target, "held by " + ",".join(r.get("held_by", [])))
        )
    if tool == "publish":
        if r.get("refused"):
            return (
                "publish-refused",
                ",".join(r["refused"]),
                f"merged {r.get('merged', 0)}, lease held by another agent",
            )
        return "publish", None, f"merged {r.get('merged', 0)}"
    if tool == "record_finding":
        return "finding", target, str(a.get("text", ""))[:160]
    if tool == "run_query":
        return (
            "query-reused",
            (a.get("params") or {}).get("id") if isinstance(a.get("params"), dict) else None,
            r.get("cache", ""),
        )
    if tool == "find_query":
        return "query-found", None, f"{len(r.get('queries', []))} saved"
    if tool == "plan_work":
        return "plan", None, ", ".join((r.get("next_free") or [])[:3])
    return (
        {"cypher": "cypher", "finish": "finish"}.get(tool, "invalid" if tool not in ("save_query",) else "query-saved"),
        target,
        "",
    )


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("log")
    ap.add_argument("--seed", type=int)
    ap.add_argument("--condition")
    ap.add_argument("--pace", type=float, default=0.0)
    ap.add_argument("--frames")
    a = ap.parse_args()
    frames, meta = [], None
    for line in open(a.log):
        d = json.loads(line)
        if "meta" in d:
            meta = d["meta"]
            continue
        if (a.seed and d["seed"] != a.seed) or (a.condition and d["condition"] != a.condition):
            continue
        ev, target, detail = event(d)
        frames.append(
            {
                "t": d["t"],
                "seed": d["seed"],
                "condition": d["condition"],
                "agent": d["agent"],
                "tool": d["tool"],
                "target": target,
                "event": ev,
                "detail": detail,
            }
        )
    if meta:
        print(f"replay of {meta.get('model')} ({meta.get('backend')}), {len(frames)} steps")
    for f in frames:
        col = "    " if f["agent"].endswith("a") else "                                        "
        print(
            f"[s{f['seed']} {f['condition']:<8} {f['t']:>6.0f}s]{col}{f['agent']}: {f['event']} {f['target'] or ''} {f['detail']}".rstrip()
        )
        sys.stdout.flush()
        if a.pace:
            time.sleep(a.pace)
    if a.frames:
        json.dump({"meta": meta, "frames": frames}, open(a.frames, "w"), indent=0)


if __name__ == "__main__":
    main()
