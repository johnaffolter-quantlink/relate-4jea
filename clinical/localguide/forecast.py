"""Point-in-time (PIT) prediction trials: agents forecast, a sealed ledger commits, a checker scores, calibration aligns.

Protocol, per patient, cutoff date C and target measure m:
  1. Cut: the agent receives only records dated on or before C (asserted, and recorded as a leakage check).
  2. Predict: each agent returns a point and an 80% interval for the next result after C.
  3. Seal: sha256(prediction + nonce) goes into a hash chain before any outcome is read.
  4. Check: the outcome is revealed; the checker verifies the seal and scores error and coverage.
  5. Align: split-conformal calibration widens or narrows each agent's interval using only that agent's
     residuals from cutoffs strictly before C (so alignment is point-in-time too).

Blinding arms:
  open          the agent sees values, medication and diet events, genotype, conditions and real dates.
  blind         the agent sees values only (no events, conditions or identity); the checker sees agent codes.
  double_blind  as blind, plus dates are shifted by a secret per-patient offset and the patient is a code;
                the checker scores coded agents in coded arms, and the code book is revealed only after
                every score is sealed.

Agents are deterministic so trials are reproducible. A local model (MedGemma, Gemma) plugs in as another
agent with the same `predict(view) -> (point, lo, hi, rationale)` signature.
"""

from __future__ import annotations

import hashlib
import json
import math
import random
from statistics import median

Z80 = 1.2816
NOMINAL = 0.8
ARMS = ("open", "blind", "double_blind")


def _days(d: str) -> int:
    y, m, dd = map(int, d.split("-"))
    return y * 372 + m * 31 + dd  # monotone day index; exact calendar spacing is not needed here


def _shift(d: str, k: int) -> str:
    """Shift an ISO date by k days with a proper calendar (for double-blind views)."""
    import datetime as _dt

    return (_dt.date.fromisoformat(d) + _dt.timedelta(days=k)).isoformat()


def _q(xs: list[float], p: float) -> float:
    xs = sorted(xs)
    if not xs:
        return float("nan")
    k = min(len(xs) - 1, max(0, math.ceil(p * (len(xs) + 1)) - 1))
    return xs[k]


def _sd(xs: list[float]) -> float:
    if len(xs) < 2:
        return 0.0
    mu = sum(xs) / len(xs)
    return math.sqrt(sum((x - mu) ** 2 for x in xs) / (len(xs) - 1))


# ---------------------------------------------------------------------------------------------- agents
class Agent:
    id = "agent"
    name = "Agent"
    uses_events = False
    desc = ""
    steps: list[str] = []

    def predict(self, view: dict) -> tuple[float, float, float, str]:
        raise NotImplementedError


class Persistence(Agent):
    desc = "Says the next result equals the last one; the bar every other agent must beat"
    steps = [
        "Takes the newest result before the cutoff",
        "Uses it as the forecast",
        "Sets the 80% band from past step sizes",
    ]
    id, name = "persistence", "Persistence: next equals last"

    def predict(self, v):
        xs = [x for _, x in v["series"]]
        steps = [abs(b - a) for a, b in zip(xs, xs[1:])]
        w = _q(steps, NOMINAL) if len(steps) >= 2 else abs(xs[-1]) * 0.1
        return (
            xs[-1],
            xs[-1] - w,
            xs[-1] + w,
            f"last value {xs[-1]:g}; interval from the 80th percentile step ({w:.3g})",
        )


class Trend(Agent):
    desc = "Fits a line through the last four results and extends it to the next date"
    steps = [
        "Takes the last four results",
        "Fits a least-squares line",
        "Extends it to the target date",
        "Widens the band with distance",
    ]
    id, name = "trend", "Trend: line through the last 4"

    def predict(self, v):
        pts = v["series"][-4:]
        if len(pts) < 3:
            return Persistence().predict(v)
        t = [_days(d) for d, _ in pts]
        y = [x for _, x in pts]
        tm, ym = sum(t) / len(t), sum(y) / len(y)
        sxx = sum((a - tm) ** 2 for a in t) or 1
        b = sum((a - tm) * (c - ym) for a, c in zip(t, y)) / sxx
        a0 = ym - b * tm
        h = _days(v["target_date"])
        p = a0 + b * h
        res = [c - (a0 + b * a) for a, c in zip(t, y)]
        s = max(_sd(res), _sd([x for _, x in v["series"]]) * 0.25, 1e-6)
        w = Z80 * s * math.sqrt(1 + 1 / len(t) + (h - tm) ** 2 / sxx)
        return p, p - w, p + w, f"slope {b * 31:+.3g}/month over {len(t)} points"


class Mechanistic(Agent):
    """Regime-aware: if an intervention with a causal edge into the target started inside the series
    window, fit only the points after it (the old regime no longer applies). If it started after the last
    result, shift the last value one typical step in the edge's direction. Blinded, it is plain Trend."""

    desc = "Refits the trend after a treatment or diet change that the causal graph says moves this measure"
    steps = [
        "Looks for started treatments with an edge into the measure",
        "Refits on results after the latest one",
        "Holds the new level if there are few",
        "Falls back to trend when blinded",
    ]
    id, name = "mechanistic", "Mechanistic: regime-aware trend using causal edges"
    uses_events = True

    def predict(self, v):
        base = Trend().predict(v)
        ev = v.get("events")
        if not ev:
            return (*base[:3], base[3] + "; no events visible (blinded), so trend only")
        rel = [e for e in ev if e["factor"] in v["edges"] and e["date"] <= v["cutoff"]]
        if not rel:
            return (
                *base[:3],
                base[3] + "; no intervention with an edge into this measure",
            )
        e = max(rel, key=lambda e: e["date"])
        sign = v["edges"][e["factor"]]
        xs = [x for _, x in v["series"]]
        size = median([abs(b - a) for a, b in zip(xs, xs[1:])] or [0]) or abs(xs[-1]) * 0.05
        post = [(d, x) for d, x in v["series"] if d > e["date"]]
        pre_n = len(v["series"]) - len(post)
        if len(post) >= 3:
            p, lo, hi, _ = Trend().predict(dict(v, series=post))
            return (
                p,
                lo,
                hi,
                f"refit on {len(post)} results after {e['factor']} started {e['date']} ({'+' if sign > 0 else '-'} edge)",
            )
        if len(post) == 2 or (len(post) == 1 and pre_n):
            last = post[-1][1]
            w = base[2] - base[1]
            return (
                last,
                last - w / 2,
                last + w / 2,
                f"{e['factor']} started {e['date']}: hold the post-start level {last:g}",
            )
        p = xs[-1] + sign * size
        w = base[2] - base[1]
        return (
            p,
            p - w / 2,
            p + w / 2,
            f"{e['factor']} started {e['date']} after the last result: one step {'up' if sign > 0 else 'down'} ({sign * size:+.3g})",
        )


class Ensemble(Agent):
    desc = "Averages the three other agents' forecasts and bands"
    steps = [
        "Asks persistence, trend and mechanistic",
        "Averages their points",
        "Averages their bands",
    ]
    id, name = "ensemble", "Ensemble: mean of the three"

    def __init__(self, members):
        self.members = members

    def predict(self, v):
        outs = [m.predict(v) for m in self.members]
        n = len(outs)
        return (
            sum(o[0] for o in outs) / n,
            sum(o[1] for o in outs) / n,
            sum(o[2] for o in outs) / n,
            "mean of persistence, trend and mechanistic",
        )


def agents(only: list[str] | None = None) -> list[Agent]:
    base = [Persistence(), Trend(), Mechanistic()]
    allv = [*base, Ensemble(base)]
    return [a for a in allv if not only or a.id in only]


# ---------------------------------------------------------------------------------------------- trials
TARGETS = {  # measure -> cadence label; monthly targets forecast the next monthly result after the cutoff
    "egfr": "quarterly lab",
    "uacr": "quarterly lab",
    "potassium": "quarterly lab",
    "hba1c": "quarterly lab",
    "ldl": "quarterly lab",
    "hgb": "quarterly lab",
    "homocysteine": "semiannual lab",
    "sbp": "home readings, mean of the next session",
    "phq9": "monthly questionnaire",
    "hrv_rmssd": "monthly wearable",
    "diet_sodium": "monthly food record",
}


def _series(p: dict, m: str) -> list[tuple[str, float]]:
    rows = sorted(
        (o for o in p["observations"] if o["measure"] == m),
        key=lambda o: (o["date"], str(o["id"])),
    )
    if m == "sbp":  # one point per home session (3 days, 2 readings a day) = monthly mean
        by: dict[str, list[float]] = {}
        for o in rows:
            by.setdefault(o["date"][:7], []).append(o["value"])
        return [(k + "-20", sum(v) / len(v)) for k, v in sorted(by.items())]
    return [(o["date"], float(o["value"])) for o in rows]


def _view(p, m, series, cutoff, target_date, arm, edges, shift):
    past = [(d, x) for d, x in series if d <= cutoff]
    v = {
        "measure": m,
        "cutoff": cutoff,
        "target_date": target_date,
        "series": past,
        "edges": edges,
    }
    if arm == "open":
        v["events"] = [e for e in p["events"] if e["date"] <= cutoff]
        v["patient"] = p["name"]
        v["conditions"] = p.get("concerns", [])
    if arm == "double_blind":
        v["series"] = [(_shift(d, shift), x) for d, x in past]
        v["cutoff"], v["target_date"] = (
            _shift(cutoff, shift),
            _shift(target_date, shift),
        )
        v["patient"] = None
    leak = max((d for d, _ in v["series"]), default="") <= v["cutoff"]
    return v, leak


def seal(obj: dict, nonce: str) -> str:
    """sha256 over canonical text (numbers fixed to 3 decimals, keys sorted, no spaces), checkable in any language."""
    canon = json.dumps(
        {k: f"{float(v):.3f}" for k, v in obj.items()},
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256((canon + nonce).encode()).hexdigest()[:16]


def _r(x):
    return round(x, 3) if isinstance(x, float) else x


def run_trials(
    cohort: dict,
    causal: list[dict],
    seed: int = 2026,
    keep_rows: bool = True,
    agent_ids: list[str] | None = None,
) -> dict:
    """All PIT trials for the cohort. Returns predictions, the sealed chain, scores and the code book."""
    rnd = random.Random(seed)
    ags = agents(agent_ids)
    into: dict[str, dict[str, int]] = {}
    for e in causal:
        into.setdefault(e["to"], {})[e["from"]] = int(e["sign"])
    # code book: patient codes, agent codes per arm (shuffled), date shifts; hidden from the checker
    book = {
        "patients": {
            p["id"]: f"S{i + 1:02d}" for i, p in enumerate(rnd.sample(cohort["patients"], len(cohort["patients"])))
        },
        "shift_days": {p["id"]: rnd.randint(200, 900) * rnd.choice((-1, 1)) for p in cohort["patients"]},
        "agents": {},
    }
    for arm in ARMS:
        codes = [f"{'XYZW'[i]}" for i in range(len(ags))] if arm != "open" else [a.id for a in ags]
        perm = rnd.sample(range(len(ags)), len(ags)) if arm != "open" else list(range(len(ags)))
        book["agents"][arm] = {ags[i].id: codes[j] for j, i in enumerate(perm)}
    rows, chain, prev = [], [], "0" * 16
    cutoffs = cohort["lab_dates"][3:-1]
    for p in cohort["patients"]:
        for m in TARGETS:
            ser = _series(p, m)
            if len(ser) < 4:
                continue
            for c in cutoffs:
                nxt = [(d, x) for d, x in ser if d > c]
                past = [(d, x) for d, x in ser if d <= c]
                if not nxt or len(past) < 3:
                    continue
                td, actual = nxt[0]
                for arm in ARMS:
                    v, leak_ok = _view(
                        p,
                        m,
                        ser,
                        c,
                        td,
                        arm,
                        into.get(m, {}),
                        book["shift_days"][p["id"]],
                    )
                    for a in ags:
                        pt, lo, hi, why = a.predict(v)
                        pred = {
                            "point": round(pt, 3),
                            "lo": round(lo, 3),
                            "hi": round(hi, 3),
                        }
                        nonce = f"{rnd.getrandbits(48):012x}"
                        commit = seal(pred, nonce)
                        link = hashlib.sha256((prev + commit).encode()).hexdigest()[:16]
                        chain.append({"commit": commit, "prev": prev, "hash": link})
                        prev = link
                        rows.append(
                            {
                                "pid": p["id"],
                                "m": m,
                                "cutoff": c,
                                "target": td,
                                "arm": arm,
                                "agent": a.id,
                                "code": book["agents"][arm][a.id],
                                "point": pred["point"],
                                "lo": pred["lo"],
                                "hi": pred["hi"],
                                "why": why,
                                "nonce": nonce,
                                "commit": commit,
                                "chain": link,
                                "actual": round(actual, 4),
                                "leak_ok": leak_ok,
                                "n_inputs": len(v["series"]),
                                "saw_events": bool(v.get("events")),
                            }
                        )
    head_before_reveal = prev
    # check: verify every seal against the revealed prediction, then score
    scale: dict[tuple[str, str], float] = {}
    for p in cohort["patients"]:
        for m in TARGETS:
            xs = [x for _, x in _series(p, m)]
            steps = [abs(b - a) for a, b in zip(xs, xs[1:])]
            scale[(p["id"], m)] = (sum(steps) / len(steps)) if steps else 1.0
    for r in rows:
        r["verified"] = seal({"point": r["point"], "lo": r["lo"], "hi": r["hi"]}, r["nonce"]) == r["commit"]
        r["err"] = round(r["point"] - r["actual"], 4)
        r["scaled_err"] = round(abs(r["err"]) / (scale[(r["pid"], r["m"])] or 1), 4)
        r["covered"] = r["lo"] <= r["actual"] <= r["hi"]
    # align: split conformal on strictly earlier cutoffs of the same agent, arm, patient and measure
    hist: dict[tuple, list[tuple[str, float]]] = {}
    for r in sorted(rows, key=lambda r: r["cutoff"]):
        k = (r["pid"], r["m"], r["arm"], r["agent"])
        past = [s for c, s in hist.get(k, []) if c < r["cutoff"]]
        if len(past) >= 4:
            q = _q(past, NOMINAL)
            r["lo_al"], r["hi_al"] = round(r["point"] - q, 4), round(r["point"] + q, 4)
            r["aligned"] = True
        else:
            r["lo_al"], r["hi_al"], r["aligned"] = r["lo"], r["hi"], False
        r["covered_al"] = r["lo_al"] <= r["actual"] <= r["hi_al"]
        hist.setdefault(k, []).append((r["cutoff"], abs(r["err"])))
    # score by coded agent within each arm, the way the blinded checker sees it
    board = []
    for arm in ARMS:
        for a in ags:
            rs = [r for r in rows if r["arm"] == arm and r["agent"] == a.id]
            al = [r for r in rs if r["aligned"]]
            board.append(
                {
                    "arm": arm,
                    "code": book["agents"][arm][a.id],
                    "agent": a.id,
                    "name": a.name,
                    "n": len(rs),
                    "scaled_mae": round(sum(r["scaled_err"] for r in rs) / len(rs), 3),
                    "coverage": round(sum(r["covered"] for r in rs) / len(rs), 3),
                    "coverage_aligned": round(sum(r["covered_al"] for r in al) / max(1, len(al)), 3),
                    "coverage_raw_on_aligned": round(sum(r["covered"] for r in al) / max(1, len(al)), 3),
                    "width": round(median(r["hi"] - r["lo"] for r in rs), 4),
                    "verified": sum(r["verified"] for r in rs),
                    "leak_ok": all(r["leak_ok"] for r in rs),
                }
            )
    score_seal = hashlib.sha256(json.dumps(board, sort_keys=True).encode()).hexdigest()[:16]
    cols = [
        "scaled_err",
        "pid",
        "m",
        "cutoff",
        "target",
        "arm",
        "agent",
        "code",
        "point",
        "lo",
        "hi",
        "lo_al",
        "hi_al",
        "actual",
        "covered",
        "scaled_err",
        "covered_al",
        "aligned",
        "verified",
        "leak_ok",
        "saw_events",
        "n_inputs",
        "commit",
        "nonce",
        "chain",
        "why",
    ]
    return {
        "cols": cols,
        "table": [[_r(r[c]) for c in cols] for r in rows],
        "protocol": __doc__.split("\n\n", 1)[1].strip(),
        "nominal": NOMINAL,
        "targets": TARGETS,
        "agents": [
            {
                "id": a.id,
                "name": a.name,
                "uses_events": a.uses_events,
                "desc": a.desc,
                "steps": a.steps,
            }
            for a in ags
        ],
        "rows": rows if keep_rows else None,
        "chain_head": head_before_reveal,
        "board": board,
        "score_seal": score_seal,
        "code_book": book,
    }
