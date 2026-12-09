"""Benchmarks and regression checks in one command, cheap enough to run every night.

    make bench                     fast tier (about 2-4 min): Trust badge refusal set, intent set, coordination bench,
                                   recorded live runs, keys setup, UI probe (if Playwright is installed)
    make bench ARGS=--full         also the judge-path checks (canonical_check, fresh_run) when their scripts are present
    make bench ARGS=--live         also one real two-agent episode per condition on a local model (GGUF or local server);
                                   with SOVCTX_ALLOW_REMOTE=1 and SOVCTX_PROVIDER=openrouter it can use a free model you name
    make bench ARGS=--accept       save this run as the baseline (commit harness/bench/scorecard-baseline.json)

Each run writes harness/bench/scorecards/<date>/scorecard.{json,md} and compares every number with the last run
(or the committed baseline). It exits 1 if a number got worse by more than its tolerance or a suite that passed before
now fails. Skipped suites (missing Playwright, no model) are listed as skipped, never as passed.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

H = Path(__file__).resolve().parents[1]  # harness/
REPO = H.parent
sys.path[:0] = [str(H / "src"), str(REPO / "src")]
OUT = H / "bench" / "scorecards"
BASELINE = H / "bench" / "scorecard-baseline.json"
PY = sys.executable
ENV = dict(os.environ, PYTHONPATH=f"{REPO / 'src'}:{H / 'src'}")

# metric -> (direction, tolerance). +1 higher is better, -1 lower is better, 0 shown only.
RULES = {
    "badge.correct_accepted": (+1, 0.0),
    "badge.planted_refused": (+1, 0.0),
    "badge.uncited_refused": (+1, 0.0),
    "badge.items": (0, 0),
    "intent.intent_acc": (+1, 0.02),
    "intent.complete_on_answerable": (+1, 0.02),
    "intent.declines_or_asks": (+1, 0.02),
    "intent.verifier_detected": (+1, 0.0),
    "coord.leases_duplicate": (-1, 0.0),
    "coord.none_duplicate": (0, 0),
    "coord.leases_calls": (-1, 2.0),
    "coord.leases_overlap": (-1, 0.0),
    "coord.leases_covered": (+1, 2.0),
    "live.coord_duplicate_filings": (-1, 0.0),
    "live.coord_accurate_findings": (+1, 0.5),
    "live.grounded_published_invented_numbers": (-1, 0.0),
    "live.replay_frames": (0, 0),
    "setup.rows_ok": (+1, 0.0),
    "ui.failures": (-1, 0.0),
    "canonical.fail": (-1, 0.0),
    "fresh_run.fail": (-1, 0.0),
}


def sh(cmd, timeout=900, env=None):
    t0 = time.monotonic()
    p = subprocess.run(cmd, cwd=REPO, env=env or ENV, capture_output=True, text=True, timeout=timeout)
    return p.returncode, p.stdout, p.stderr, round(time.monotonic() - t0, 1)


def store_copy():
    from sovctx import mcp_server

    d = Path(tempfile.mkdtemp(prefix="bench.")) / "sovctx.rl"
    shutil.copy(mcp_server.DEFAULT_DB, d)
    return d


# ---------------------------------------------------------------------------------------------------------- suites
def suite_badge():
    """Trust badge refusal set, generated from the committed store (deterministic): for each statute with amendments,
    one correct claim built from the ledger row (must be accepted) and planted errors (must be refused)."""
    from sovharness import grounding as G

    from sovctx import queries as q
    from sovctx.db import open_store

    db = store_copy()
    items = []
    with open_store(db) as c:
        rows = q.run(
            c,
            "MATCH (e:Event)-[:AMENDS]->(s:Statute) WITH s, collect(DISTINCT e.at) AS dates "
            "OPTIONAL MATCH (o:Opinion)-[:RESTS_ON]->(s) WITH s, dates, count(DISTINCT o) AS n "
            "RETURN s.id AS id, dates, n ORDER BY s.id LIMIT 40",
            {},
            40,
        )["rows"]
        for r in rows:
            years = sorted({str(d)[:4] for d in r["dates"] if d})
            if not years:
                continue
            y, n = years[-1], r["n"]
            led = G.Ledger()
            led.add("sovctx_run", [{"id": r["id"], "amended": r["dates"], "dependents": n}], "program", {})
            bad_year = next(str(int(y) + k) for k in range(1, 50) if str(int(y) + k) not in years)
            cases = [
                ("correct", f"This statute was last amended in {y} and {n} opinions rest on it.", led, "accept"),
                (
                    "wrong_year",
                    f"This statute was last amended in {bad_year} and {n} opinions rest on it.",
                    led,
                    "abstain",
                ),
                (
                    "wrong_count",
                    f"This statute was last amended in {y} and {n + 1} opinions rest on it.",
                    led,
                    "abstain",
                ),
                ("uncited", f"This statute was last amended in {y}.", G.Ledger(), "abstain"),
                ("unclear_number", f"This statute was last amended in {y} and has 7 subsections.", led, "abstain"),
                ("money", f"This statute was last amended in {y}; fines reach $5,000.", led, "abstain"),
            ]
            for kind, text, L, want in cases:
                g = G.ground(c, text, r["id"], L)
                items.append({"kind": kind, "id": r["id"], "want": want, "got": g["verdict"]})
    shutil.rmtree(db.parent, ignore_errors=True)

    def rate(xs):
        return round(sum(x["want"] == x["got"] for x in xs) / len(xs), 3) if xs else 0.0

    planted = [x for x in items if x["kind"] not in ("correct", "uncited")]
    misses = [x for x in items if x["want"] != x["got"]][:5]
    return {
        "items": len(items),
        "correct_accepted": rate([x for x in items if x["kind"] == "correct"]),
        "planted_refused": rate(planted),
        "uncited_refused": rate([x for x in items if x["kind"] == "uncited"]),
    }, misses


def suite_intent():
    qs = H / "bench" / "intent_questions_blind2.json"
    rc, out, err, s = sh([PY, str(H / "bench" / "intent_bench.py"), "--questions", str(qs), "--tag", "regress-intent"])
    if rc:
        raise RuntimeError(err[-400:])
    summ = json.loads((H / "bench" / "results" / "regress-intent.json").read_text())["summary"]
    return {
        "intent_acc": summ["new"]["intent_acc"],
        "complete_on_answerable": summ["new"]["complete_on_answerable"],
        "declines_or_asks": summ["new"]["declines_or_asks"],
        "verifier_detected": summ["verifier"]["detected"],
    }, [
        "questions written blind by a separate model, but the intent rules were tuned on them since: a regression check, not a held-out score"
    ]


def suite_coord():
    db = store_copy()
    rc, out, err, s = sh([PY, str(REPO / "bench" / "coord_bench.py"), "--seeds", "5", "--store", str(db)])
    shutil.rmtree(db.parent, ignore_errors=True)
    if rc:
        raise RuntimeError(err[-400:])
    j = json.loads(out)

    def pick(arm, *names):
        return next((j[arm][k] for k in names if k in j[arm]), None)

    return {
        "none_duplicate": pick("none", "root_causes_twice"),
        "leases_duplicate": pick("leases", "root_causes_twice"),
        "leases_overlap": pick("leases", "decisions_touched_by_2plus_agents"),
        "leases_covered": pick("leases", "unique_decisions_covered"),
        "leases_calls": pick("leases", "tool_calls"),
    }, ["5 seeds, 3 agents; duplicate = root causes taken twice"]


def suite_live(live=False):
    """Recorded runs always (and the replay must still play); one fresh episode per condition with --live and a model."""
    runs = H / "live" / "runs"
    rec = json.loads((runs / "qwen3b-cpu" / "results.json").read_text())["summary"]
    grd = json.loads((runs / "qwen3b-cpu-grounded" / "results.json").read_text())["summary"]
    frames = Path(tempfile.mkdtemp()) / "frames.json"
    rc, out, err, s = sh(
        [
            PY,
            str(H / "live" / "replay.py"),
            str(runs / "qwen3b-cpu" / "replay.jsonl"),
            "--seed",
            "1",
            "--pace",
            "0",
            "--frames",
            str(frames),
        ]
    )
    if rc:
        raise RuntimeError("replay failed: " + err[-300:])
    m = {
        "coord_duplicate_filings": rec["coord"]["duplicate_filings"]["mean"],
        "coord_accurate_findings": rec["coord"]["accurate_findings"]["mean"],
        "grounded_published_invented_numbers": grd["grounded"]["published_invented_numbers"]["mean"],
        "replay_frames": len(json.loads(frames.read_text()).get("frames", [])),
    }
    notes = ["recorded run (qwen3b-cpu, 3 seeds)"]
    if live:
        from sovharness import providers

        p = providers.choose()
        if p is None:
            notes.append("--live asked but no model found: kept the recorded numbers")
        else:
            fin = os.environ.get("SOVCTX_FIN_DB", "/tmp/sovctx-finance.rl")
            if not Path(fin).exists():
                sh([PY, str(H / "live" / "build_finance_store.py"), "--out", fin], timeout=1200)
            out_dir = Path(tempfile.mkdtemp(prefix="live."))
            rc, out, err, s = sh(
                [
                    PY,
                    str(H / "live" / "agents.py"),
                    "--db",
                    fin,
                    "--seeds",
                    "1",
                    "--conditions",
                    "coord,grounded",
                    "--out",
                    str(out_dir),
                ],
                timeout=7200,
            )
            if rc:
                raise RuntimeError("live run failed: " + err[-300:])
            fresh = json.loads((out_dir / "results.json").read_text())["summary"]
            m.update(
                coord_duplicate_filings=fresh["coord"]["duplicate_filings"]["mean"],
                coord_accurate_findings=fresh["coord"]["accurate_findings"]["mean"],
                grounded_published_invented_numbers=fresh["grounded"]["published_invented_numbers"]["mean"],
            )
            notes = [f"fresh run on {p.name} (1 seed, {round(s)} s); output in {out_dir}"]
    return m, notes


def suite_setup():
    rc, out, err, s = sh(
        [PY, "-m", "sovharness.setup", "test", "--offline", "--json"], env=dict(ENV, HOME=tempfile.mkdtemp())
    )
    if rc:
        raise RuntimeError(err[-300:])
    rows = json.loads(out)
    return {"rows_ok": round(sum(bool(r.get("ok")) for r in rows) / len(rows), 3)}, [f"{len(rows)} rows, zero keys"]


def suite_ui():
    try:
        import playwright  # noqa: F401
    except ImportError:
        return None, ["skipped: Playwright not installed (pip install playwright && playwright install chromium)"]
    page = REPO / "explorer" / "standalone.html"
    if not page.exists():
        return None, ["skipped: explorer/standalone.html not built"]
    tmp = Path(tempfile.mkdtemp()) / "ui.json"
    rc, out, err, s = sh([PY, str(REPO / "tools" / "ui_probe.py"), str(page), "--json", str(tmp)])
    rows = json.loads(tmp.read_text()) if tmp.exists() else []  # [view, size, check, ok, note]
    fails = [r for r in rows if isinstance(r, list) and len(r) > 3 and r[3] is False]
    names = sorted({f"{r[0]}/{r[1]}: {r[2]}" for r in fails})[:3]
    return {"failures": len(fails) if rows else (0 if rc == 0 else 1)}, [
        f"{len(rows)} checks (rubric rows 3, 4, 5, 7)",
        *names,
    ]


def _script_suite(name, cmd_for):
    for p in (REPO / "tools" / name, REPO.parent / "audit" / name):
        if p.exists():
            rc, out, err, s = sh(cmd_for(p), timeout=1800)
            if rc:
                raise RuntimeError(f"{p.name} exited {rc}: {(err or out)[-400:]}")
            fails = sum(1 for line in out.splitlines() if line.startswith(("FAIL", "MISSING")))
            return {"fail": fails}, [f"{p.name}: {s} s, exit {rc}"]
    return None, [f"skipped: {name} not in tools/"]


SUITES = {
    "badge": lambda a: suite_badge(),
    "intent": lambda a: suite_intent(),
    "coord": lambda a: suite_coord(),
    "live": lambda a: suite_live(a.live),
    "setup": lambda a: suite_setup(),
    "ui": lambda a: suite_ui(),
    "canonical": lambda a: (
        _script_suite("canonical_check.py", lambda p: [PY, str(p), str(REPO)])
        if a.full
        else (None, ["full tier only (--full)"])
    ),
    "fresh_run": lambda a: (
        _script_suite("fresh_run.sh", lambda p: ["bash", str(p), str(REPO)])
        if a.full
        else (None, ["full tier only (--full)"])
    ),
}


# ------------------------------------------------------------------------------------------------------- compare
def previous(full_only=True):
    """Last run that covered the same suites (a --only run is not a fair baseline), else the committed baseline."""
    runs = sorted(p for p in OUT.glob("*/scorecard.json")) if OUT.exists() else []
    runs = [p for p in runs if not full_only or not json.loads(p.read_text()).get("partial")]
    if runs:
        return json.loads(runs[-1].read_text()), str(runs[-1].parent.name)
    if BASELINE.exists():
        return json.loads(BASELINE.read_text()), "committed baseline"
    return None, None


def compare(cur, prev):
    rows, regressions = [], []
    for suite, r in cur["suites"].items():
        p = (prev or {}).get("suites", {}).get(suite, {})
        if r["status"] == "failed" and p.get("status") == "passed":
            regressions.append(f"{suite}: passed last time, failed now ({r['notes'][0] if r['notes'] else ''})")
        for k, v in (r.get("metrics") or {}).items():
            key = f"{suite}.{k}"
            d, tol = RULES.get(key, (0, 0))
            old = (p.get("metrics") or {}).get(k)
            delta = None if old is None or v is None else round(v - old, 3)
            worse = delta is not None and d != 0 and d * delta < -tol
            rows.append({"metric": key, "now": v, "before": old, "change": delta, "worse": worse})
            if worse:
                regressions.append(f"{key}: {old} -> {v} (allowed change {tol})")
    return rows, regressions


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--only", help="comma-separated suites: " + ",".join(SUITES))
    ap.add_argument("--full", action="store_true")
    ap.add_argument("--live", action="store_true")
    ap.add_argument("--accept", action="store_true", help="save this run as the committed baseline")
    a = ap.parse_args(argv)
    names = a.only.split(",") if a.only else list(SUITES)
    cur = {
        "partial": bool(a.only),
        "date": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H%M%SZ"),
        "python": sys.version.split()[0],
        "suites": {},
    }
    for n in names:
        t0 = time.monotonic()
        try:
            m, notes = SUITES[n](a)
            status = "skipped" if m is None else "passed"
        except Exception as e:  # a crashed suite is a result, not a crash of the bench
            m, notes, status = None, [f"{type(e).__name__}: {str(e)[:300]}"], "failed"
        cur["suites"][n] = {
            "status": status,
            "metrics": m,
            "notes": [str(x) for x in notes],
            "seconds": round(time.monotonic() - t0, 1),
        }
        print(
            f"{status.upper():<8} {n:<10} {json.dumps(m) if m else ''} {('; '.join(map(str, notes)))[:160]}", flush=True
        )
    prev, prev_name = previous()
    rows, regressions = compare(cur, prev)
    cur["compared_with"], cur["regressions"] = prev_name, regressions
    d = OUT / cur["date"]
    d.mkdir(parents=True, exist_ok=True)
    (d / "scorecard.json").write_text(json.dumps(cur, indent=1, default=str))
    md = [
        f"# Scorecard {cur['date']}",
        "",
        f"Compared with: {prev_name or 'nothing yet (first run)'}",
        "",
        "| suite | status | seconds | notes |",
        "|---|---|---|---|",
    ]
    md += [
        f"| {n} | {r['status']} | {r['seconds']} | {'; '.join(r['notes'])[:140]} |" for n, r in cur["suites"].items()
    ]
    md += ["", "| metric | now | before | change | |", "|---|---|---|---|---|"]
    md += [
        f"| {r['metric']} | {r['now']} | {r['before']} | {r['change']} | {'WORSE' if r['worse'] else ''} |"
        for r in rows
    ]
    md += ["", "Regressions: " + ("none" if not regressions else ""), *[f"- {x}" for x in regressions]]
    (d / "scorecard.md").write_text("\n".join(md) + "\n")
    if a.accept:
        BASELINE.write_text(json.dumps(cur, indent=1, default=str))
    print(f"\nScorecard: {d / 'scorecard.md'}")
    print("No regressions." if not regressions else "REGRESSIONS:\n  " + "\n  ".join(regressions))
    failed = [n for n, r in cur["suites"].items() if r["status"] == "failed"]
    if failed:
        print("Failed suites: " + ", ".join(failed))
    return 1 if regressions or failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
