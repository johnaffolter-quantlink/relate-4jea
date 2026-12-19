"""Micropredictions: a small honest forecast of the next period of a dataset, committed before the outcome and scored after.

Local and deterministic: last value, drift and a trailing mean, each wrapped in a split-conformal band over its recent absolute
errors. A level series forecasts its change. No model call. See openspec/changes/micropredictions/.
"""

from __future__ import annotations

import hashlib
import json
import math
import time
from pathlib import Path

from . import calls
from . import reason as R

DATASETS = R.ROOT / "ontology" / "datasets.json"
LOG = R.ROOT / "improve" / "forecasts.jsonl"
SCHEMA = "sovctx-forecast/0.1"
COVERAGE = 0.8
CAL = 24  # recent errors the band is built from
MIN_SCORED = 8  # a method needs this many back-test forecasts before it is trusted


def datasets(path=None) -> list[dict]:
    return json.loads(Path(path or DATASETS).read_text())["datasets"]


def read_series(conn, ds: dict) -> tuple[list[int], list[float]]:
    """(periods, values) for a yearly dataset, zero-filled between its first and last year."""
    from . import queries as q

    rows = q.run(conn, ds["cypher"], None, 10_000)["rows"]
    have = {int(r["period"]): float(r["value"]) for r in rows if r.get("period") and str(r["period"]).isdigit()}
    if not have:
        return [], []
    lo, hi = min(have), max(have)
    periods = list(range(lo, hi + 1))
    return periods, [have.get(p, 0.0) for p in periods]


def to_target(values: list[float], kind: str) -> list[float]:
    """A count is forecast as it is; a level is forecast as its change (growth rate), because a band on a trending level fails."""
    if kind == "level":
        return [values[i] / values[i - 1] - 1 if values[i - 1] else 0.0 for i in range(1, len(values))]
    return list(values)


def _drift(h):
    return h[-1] + (h[-1] - h[0]) / (len(h) - 1) if len(h) > 1 else h[-1]


METHODS = {
    "naive": lambda h: h[-1],
    "drift": _drift,
    "mean": lambda h: sum(h[-5:]) / len(h[-5:]),
}


def _quantile(xs, p):
    xs = sorted(xs)
    k = min(len(xs) - 1, max(0, math.ceil(p * (len(xs) + 1)) - 1))
    return xs[k]


def band(y: list[float], t: int, method: str, coverage=COVERAGE, cal=CAL):
    """(point, low, high) for period index t from the history before t."""
    f = METHODS[method]
    errs = [abs(y[i] - f(y[:i])) for i in range(max(2, t - cal), t)]
    r = _quantile(errs, coverage) if errs else 0.0
    p = f(y[:t])
    return p, p - r, p + r


def interval_score(lo, hi, actual, coverage=COVERAGE):
    a = 1 - coverage
    return (hi - lo) + (2 / a) * max(lo - actual, 0) + (2 / a) * max(actual - hi, 0)


def backtest(y: list[float], coverage=COVERAGE, start=None) -> dict:
    """Rolling origin: forecast each period from what came before, score it. Skill is 1 - score/naive score (0 = no better)."""
    start = start if start is not None else max(8, len(y) // 3)
    out = {}
    for m in METHODS:
        hit, width, score = [], [], []
        for t in range(start, len(y)):
            p, lo, hi = band(y, t, m, coverage)
            hit.append(lo <= y[t] <= hi)
            width.append(hi - lo)
            score.append(interval_score(lo, hi, y[t], coverage))
        if hit:
            out[m] = {
                "coverage": sum(hit) / len(hit),
                "width": sum(width) / len(width),
                "score": sum(score) / len(score),
                "scored": len(hit),
            }
    base = out.get("naive", {}).get("score")
    for v in out.values():
        v["skill"] = 0.0 if not base else 1 - v["score"] / base
    return out


def canonical(v) -> str:
    return json.dumps(v, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def make_forecast(ds: dict, periods: list[int], values: list[float], coverage=COVERAGE, now=None) -> dict | None:
    """The next period's forecast from the best back-tested method, hashed. None when there is too little history."""
    y = to_target(values, ds["kind"])
    bt = backtest(y, coverage)
    usable = {m: v for m, v in bt.items() if v["scored"] >= MIN_SCORED}
    if not usable:
        return None
    method = min(usable, key=lambda m: usable[m]["score"])
    p, lo, hi = band(y, len(y), method, coverage)
    if ds["kind"] == "count":
        p, lo, hi = max(p, 0.0), max(lo, 0.0), max(hi, 0.0)  # a count cannot be negative
    if ds["kind"] == "level":  # back from a change to a value
        last = values[-1]
        p, lo, hi = last * (1 + p), last * (1 + lo), last * (1 + hi)
    body = {
        "schema": SCHEMA,
        "dataset": ds["id"],
        "period": periods[-1] + 1,
        "method": method,
        "coverage": coverage,
        "point": round(p, 4),
        "low": round(lo, 4),
        "high": round(hi, 4),
        "backtest": {k: round(v, 4) if isinstance(v, float) else v for k, v in usable[method].items()},
        "undercovers": usable[method]["coverage"]
        < coverage - 0.15,  # the band missed far more than its stated level in back-tests
        "committedAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", now or time.gmtime()),
    }
    h = hashlib.sha256(canonical(body).encode()).hexdigest()
    return {**body, "id": "fc:" + h[:12], "hash": "sha256:" + h}


def verify(rec: dict) -> bool:
    body = {k: v for k, v in rec.items() if k not in ("id", "hash")}
    h = hashlib.sha256(canonical(body).encode()).hexdigest()
    return rec.get("hash") == "sha256:" + h and rec.get("id") == "fc:" + h[:12]


def _read(log) -> list[dict]:
    try:
        return [json.loads(x) for x in Path(log).read_text().splitlines() if x.strip()]
    except FileNotFoundError:
        return []


def commit(rec: dict, log=None) -> bool:
    """Append once per (dataset, period): a later forecast for the same period never replaces the first."""
    log = Path(log or LOG)
    if any(
        r.get("dataset") == rec["dataset"] and r.get("period") == rec["period"] and r.get("type") != "resolution"
        for r in _read(log)
    ):
        return False
    log.parent.mkdir(exist_ok=True)
    with open(log, "a") as f:
        f.write(canonical(rec) + "\n")
    return True


def resolve(ds: dict, periods, values, log=None, now=None) -> list[dict]:
    """Score every committed forecast whose period has arrived. Append-only; a forecast resolves once."""
    log = Path(log or LOG)
    rows = _read(log)
    done = {r["forecast"] for r in rows if r.get("type") == "resolution"}
    actual = dict(zip(periods, values, strict=True))
    new = []
    for r in rows:
        if (
            r.get("type") == "resolution"
            or r.get("dataset") != ds["id"]
            or r["id"] in done
            or r["period"] not in actual
        ):
            continue
        if not verify(r):
            continue  # an edited forecast is never scored
        a = actual[r["period"]]
        res = {
            "type": "resolution",
            "forecast": r["id"],
            "dataset": ds["id"],
            "period": r["period"],
            "actual": a,
            "inBand": r["low"] <= a <= r["high"],
            "score": round(interval_score(r["low"], r["high"], a, r["coverage"]), 4),
            "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", now or time.gmtime()),
        }
        new.append(res)
    if new:
        with open(log, "a") as f:
            for n in new:
                f.write(canonical(n) + "\n")
    return new


def scorecard(log=None, dataset=None) -> dict:
    rows = _read(log or LOG)
    res = [r for r in rows if r.get("type") == "resolution" and (not dataset or r["dataset"] == dataset)]
    return {
        "committed": sum(1 for r in rows if r.get("type") != "resolution" and (not dataset or r["dataset"] == dataset)),
        "resolved": len(res),
        "in_band": sum(1 for r in res if r["inBand"]),
    }


def run(conn, ds_id=None, log=None, commit_it=False, dsfile=None) -> list[dict]:
    """Forecast each dataset (or one). Traced as agent `forecast`; costs nothing."""
    out = []
    with calls.context(agent="forecast", purpose="micro-prediction"):
        for ds in datasets(dsfile):
            if ds_id and ds["id"] != ds_id:
                continue
            t0 = time.monotonic()
            periods, values = read_series(conn, ds)
            rec = make_forecast(ds, periods, values) if periods else None
            resolved = resolve(ds, periods, values, log) if commit_it and periods else []
            fresh = bool(rec) and commit_it and commit(rec, log)
            calls.record_local("forecast", int((time.monotonic() - t0) * 1000), model=rec["method"] if rec else "")
            out.append(
                {"dataset": ds["id"], "title": ds["title"], "forecast": rec, "committed": fresh, "resolved": resolved}
            )
    return out


def cards(conn, dsfile=None, n=40) -> list[dict]:
    """What the page draws: per dataset the last `n` periods, the back-tested band behind them, and the next forecast.
    Computed at build time (sovctx.export) so the page needs no Python. A level series has no drawn band (forecasts a change)."""
    out = []
    for ds in datasets(dsfile):
        periods, values = read_series(conn, ds)
        rec = make_forecast(ds, periods, values) if periods else None
        if not rec:
            out.append({"id": ds["id"], "title": ds["title"], "forecast": None})
            continue
        y = to_target(values, ds["kind"])
        m = rec["method"]
        lo_i = max(2, len(y) - n)
        pts = []
        for t in range(lo_i, len(y)):
            p, lo, hi = band(y, t, m)
            if ds["kind"] == "count":
                lo, hi = max(lo, 0.0), max(hi, 0.0)
            pts.append(
                [periods[-len(y) + t], round(y[t], 4), round(lo, 4), round(hi, 4)]
                if ds["kind"] == "count"
                else [periods[-len(y) + t], round(y[t], 4), None, None]
            )
        out.append(
            {
                "id": ds["id"],
                "title": ds["title"],
                "unit": ds["unit"],
                "cadence": ds["cadence"],
                "kind": ds["kind"],
                "licence": ds["licence"],
                "citation": ds["citation"],
                "points": pts,
                "forecast": {
                    k: rec[k]
                    for k in ("period", "method", "coverage", "point", "low", "high", "backtest", "undercovers", "hash")
                },
            }
        )
    return out


def main(argv) -> int:
    import argparse

    import relate

    ap = argparse.ArgumentParser(prog="sovctx micro")
    ap.add_argument("--db", default=str(R.ROOT / "store" / "sovctx.rl"))
    ap.add_argument("--dataset")
    ap.add_argument(
        "--commit", action="store_true", help="write the forecast and score earlier ones (improve/forecasts.jsonl)"
    )
    a = ap.parse_args(argv)
    conn = relate.connect(a.db, read_only=True)
    for r in run(conn, a.dataset, commit_it=a.commit):
        f = r["forecast"]
        if not f:
            print(f"{r['title']}: not enough history to forecast")
            continue
        bt = f["backtest"]
        print(
            f"{r['title']} {f['period']}: {f['point']:.1f} (likely {f['low']:.1f} to {f['high']:.1f}) · {f['method']} · "
            f"band hit {bt['coverage']:.0%} of {bt['scored']} back-tests · skill vs last value {bt['skill']:+.0%}"
            + (" · band is too narrow here, trust it less" if f["undercovers"] else "")
            + (" · committed" if r["committed"] else "")
        )
    return 0
