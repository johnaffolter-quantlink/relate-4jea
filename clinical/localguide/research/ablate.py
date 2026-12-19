"""A template for ablation experiments: declare the arms, seal the plan, then run it.

The point of this module is to make it cheap to add an arm and expensive to fool yourself. Three things are
fixed before any arm runs, and recorded in a hash:

  the arms          each one a name and a dictionary of knobs, so an arm is data, not code
  the comparison    which arm is the baseline, and which single arm the claim rests on
  the decision      the smallest effect worth believing, and how the interval is built

Then `run` evaluates every arm on every seed, and `report` compares each arm with the baseline using a
*paired* bootstrap over the test units, not over the predictions: two models scored on the same peptides are
not two independent samples, and treating repeated runs over one test set as extra data is the commonest way
to turn noise into a finding. Holm's correction is applied across the arms, because an experiment with eight
arms gets eight chances to be lucky.

`detectable` answers the question a result table should answer first: given this test set, what is the
smallest difference this design could have found? An arm whose effect is below that number has not been
measured, whichever way the point estimate falls.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

import numpy as np

BOOT = 2000


@dataclass(frozen=True)
class Arm:
    """One configuration. `knobs` is handed to the run function unchanged; nothing else reaches it."""

    name: str
    knobs: dict
    note: str = ""


@dataclass
class Design:
    """The plan, written before the results exist.

    question   what the experiment is for, in a sentence
    unit       what one row of the metric is (a peptide, a patient, a requirement)
    arms       the configurations; one of them must be `baseline`
    baseline   the arm every other arm is compared with
    primary    the one arm the headline claim rests on; the others are exploratory and are labelled so
    mde        the smallest effect worth believing, in the metric's own units
    seeds      how many times each arm is run; seeds change initialisation, never the split
    """

    question: str
    unit: str
    metric: str
    arms: list[Arm]
    baseline: str
    primary: str
    mde: float
    seeds: list[int] = field(default_factory=lambda: [11, 23, 37, 51, 67])
    alpha: float = 0.05

    def seal(self) -> str:
        """A hash of the plan as declared. Quote it beside the results: it is what makes them a test of a
        stated hypothesis rather than the best of several stories told afterwards."""
        body = {
            "question": self.question,
            "unit": self.unit,
            "metric": self.metric,
            "arms": [{"name": a.name, "knobs": a.knobs} for a in self.arms],
            "baseline": self.baseline,
            "primary": self.primary,
            "mde": self.mde,
            "seeds": self.seeds,
            "alpha": self.alpha,
        }
        return hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()[:16]

    def check(self) -> None:
        names = [a.name for a in self.arms]
        if len(set(names)) != len(names):
            raise ValueError("two arms share a name")
        for who in (self.baseline, self.primary):
            if who not in names:
                raise ValueError(f"{who} is not one of the arms")


# -------------------------------------------------------------------- running


def run(design: Design, fn: Callable[[dict, int], dict], arms: Sequence[str] | None = None) -> dict:
    """Run every arm on every seed.

    `fn(knobs, seed)` returns {"score": per-unit array, "ids": unit ids}. The per-unit scores are what make a
    paired comparison possible; an arm that returns only a mean cannot be compared honestly.
    """
    design.check()
    out, ids0 = {}, None
    for arm in design.arms:
        if arms is not None and arm.name not in arms:
            continue
        runs = []
        for s in design.seeds:
            r = fn(arm.knobs, s)
            ids = list(r["ids"])
            if ids0 is None:
                ids0 = ids
            elif ids != ids0:
                raise ValueError(f"{arm.name} scored a different set of {design.unit}s; the split must be fixed")
            runs.append(np.asarray(r["score"], dtype=float))
        out[arm.name] = np.vstack(runs)  # seeds x units
    return {"seal": design.seal(), "scores": out, "ids": ids0}


def detectable(n_units: int, sd: float, alpha: float = 0.05, power: float = 0.8) -> float:
    """The smallest difference this many paired units could detect, at the given power."""
    z_a, z_b = 1.959963984540054, 0.8416212335729143
    if alpha != 0.05 or power != 0.8:
        z_a, z_b = _z(1 - alpha / 2), _z(power)
    return (z_a + z_b) * sd / math.sqrt(max(n_units, 1))


def _z(p: float) -> float:
    """Inverse normal CDF, Acklam's rational approximation; good to about 1e-9 over the useful range."""
    a = [
        -39.69683028665376,
        220.9460984245205,
        -275.9285104469687,
        138.3577518672690,
        -30.66479806614716,
        2.506628277459239,
    ]
    b = [-54.47609879822406, 161.5858368580409, -155.6989798598866, 66.80131188771972, -13.28068155288572]
    c = [
        -0.007784894002430293,
        -0.3223964580411365,
        -2.400758277161838,
        -2.549732539343734,
        4.374664141464968,
        2.938163982698783,
    ]
    d = [0.007784695709041462, 0.3224671290700398, 2.445134137142996, 3.754408661907416]
    pl, ph = 0.02425, 1 - 0.02425
    if p < pl:
        q = math.sqrt(-2 * math.log(p))
        return (((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / (
            (((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1
        )
    if p > ph:
        q = math.sqrt(-2 * math.log(1 - p))
        return -(((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / (
            (((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1
        )
    q, r = p - 0.5, (p - 0.5) ** 2
    return (
        (((((a[0] * r + a[1]) * r + a[2]) * r + a[3]) * r + a[4]) * r + a[5])
        * q
        / (((((b[0] * r + b[1]) * r + b[2]) * r + b[3]) * r + b[4]) * r + 1)
    )


# ------------------------------------------------------------------ reporting


def _agg(mat: np.ndarray, take: np.ndarray, metric_fn: Callable | None) -> float:
    """The metric for one arm over a selection of units, averaged across seeds.

    `metric_fn` is given the selected scores *and* the unit positions they came from, because a metric like
    AUC needs the labels of exactly those units, and a bootstrap draw is not the whole test set.
    """
    sub = mat[:, take]
    return float(np.mean([metric_fn(s, take) for s in sub])) if metric_fn else float(sub.mean())


def report(
    design: Design,
    got: dict,
    metric_fn: Callable | None = None,
    strata: dict | None = None,
    boot: int = BOOT,
    seed: int = 101,
) -> dict:
    """Compare each arm with the baseline by a paired bootstrap over units, Holm-corrected.

    `metric_fn(scores, positions)` turns one arm's per-unit scores into the headline number (AUC, say);
    `positions` indexes into the design's unit list, so the labels can be looked up. Without a metric_fn the
    metric is the mean, which is right for accuracy. `strata` optionally splits the units into named groups, which
    is where an ablation usually earns its keep: an effect that lives in one stratum and nowhere else is a
    different finding from an effect spread evenly.
    """
    scores, n = got["scores"], len(got["ids"])
    base = scores[design.baseline]
    rng = np.random.default_rng(seed)
    draws = rng.integers(0, n, size=(boot, n))
    groups = {"all": np.arange(n), **{k: np.asarray(v) for k, v in (strata or {}).items()}}

    rows = []
    for arm in design.arms:
        if arm.name not in scores or arm.name == design.baseline:
            continue
        mat = scores[arm.name]
        per_group = {}
        for gname, gidx in groups.items():
            if len(gidx) < 2:
                continue
            point = _agg(mat, gidx, metric_fn) - _agg(base, gidx, metric_fn)
            mask = np.isin(draws, gidx)
            diffs = np.empty(boot)
            for b in range(boot):
                take = draws[b][mask[b]]
                diffs[b] = (_agg(mat, take, metric_fn) - _agg(base, take, metric_fn)) if len(take) > 1 else np.nan
            diffs = diffs[~np.isnan(diffs)]
            lo, hi = np.percentile(diffs, [2.5, 97.5])
            p = 2 * min((diffs <= 0).mean(), (diffs >= 0).mean())
            per_group[gname] = {
                "n": int(len(gidx)),
                "effect": point,
                "lo": float(lo),
                "hi": float(hi),
                "p": float(min(1.0, max(p, 1 / boot))),
                "sd": float(diffs.std() * math.sqrt(len(gidx))),
            }
        rows.append(
            {
                "arm": arm.name,
                "note": arm.note,
                "primary": arm.name == design.primary,
                **per_group["all"],
                "by_stratum": {k: v for k, v in per_group.items() if k != "all"},
            }
        )

    ps = sorted((r["p"], i) for i, r in enumerate(rows))  # Holm, over the arms, on the whole test set
    m = len(ps)
    worst = 0.0
    for k, (p, i) in enumerate(ps):
        worst = max(worst, min(1.0, p * (m - k)))
        rows[i]["p_holm"] = worst
    for r in rows:
        r["mde"] = detectable(n, r["sd"], design.alpha)
        r["verdict"] = _verdict(r, design)
    return {"seal": got["seal"], "n_units": n, "arms": rows, "baseline_metric": _agg(base, groups["all"], metric_fn)}


def _verdict(r: dict, design: Design) -> str:
    """Three ways to fail and one way to pass, stated so that no result can be rescued by rephrasing."""
    if r["lo"] <= 0 <= r["hi"]:
        return "no effect measured: the interval includes zero"
    if abs(r["effect"]) < design.mde:
        return f"too small to matter: below the {design.mde:g} declared beforehand"
    if r["p_holm"] > design.alpha:
        return "does not survive the correction for trying several arms"
    return "supported" if r["primary"] else "supported, but exploratory: this arm was not the stated claim"


def table(rep: dict) -> str:
    w = max([len(r["arm"]) for r in rep["arms"]] + [8])
    out = [
        f"seal {rep['seal']}  units {rep['n_units']}  baseline {rep['baseline_metric']:.4f}",
        f"{'arm'.ljust(w)}  {'effect':>8}  {'95% interval':>18}  {'p(holm)':>8}  verdict",
    ]
    for r in sorted(rep["arms"], key=lambda r: -abs(r["effect"])):
        out.append(
            f"{r['arm'].ljust(w)}  {r['effect']:+8.4f}  [{r['lo']:+7.4f},{r['hi']:+7.4f}]  "
            f"{r['p_holm']:8.3f}  {r['verdict']}"
        )
    return "\n".join(out)


# --------------------------------------------------------- arms as a template


def from_yaml(path) -> Design:
    """Load a design from YAML, so adding an arm is an edit to data rather than to code.

    The file mirrors `Design`. Every arm is a name, a dictionary of knobs and a note; the knobs go to the run
    function untouched, so the harness never needs to know what an arm means:

        question: ...
        unit: peptide in the held-out set
        metric: AUC
        baseline: logistic
        primary: sage_all
        mde: 0.02
        seeds: [11, 23, 37, 51, 67]
        arms:
          - name: logistic
            note: composition only
            knobs: {model: logistic}
          - name: sage_all
            note: the real graph
            knobs: {model: sage, edges: all}
    """
    import yaml

    d = yaml.safe_load(open(path))
    arms = [Arm(a["name"], a.get("knobs", {}), a.get("note", "")) for a in d["arms"]]
    kw = {k: d[k] for k in ("seeds", "alpha") if k in d}
    return Design(d["question"], d["unit"], d["metric"], arms, d["baseline"], d["primary"], float(d["mde"]), **kw)
