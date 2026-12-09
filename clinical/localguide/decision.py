"""Decision analysis: the person supplies options, scenarios, probabilities and payoffs; this computes.

It never invents probabilities or payoffs. Every scenario probability needs a `source`
(e.g. "my clinician", "lender quote", "my guess"), and the source travels with the result.

Spec shape (YAML or dict):
  question: Pay down the card or the car loan first?
  domain: finance
  scenarios:  [{name: rates_rise, p: 0.4, source: "my guess"}, {name: rates_flat, p: 0.6, source: "my guess"}]
  options:    [{name: card, payoffs: {rates_rise: 900, rates_flat: 700}, factor: extra_payment}, ...]
  higher_is_better: true
"""

from __future__ import annotations


class InvalidSpec(ValueError):
    pass


def validate(spec: dict) -> None:
    sc, opts = spec.get("scenarios") or [], spec.get("options") or []
    if len(opts) < 2:
        raise InvalidSpec("need at least two options")
    if not sc:
        raise InvalidSpec("need at least one scenario")
    names = [s["name"] for s in sc]
    if len(set(names)) != len(names):
        raise InvalidSpec("scenario names must be unique")
    for s in sc:
        if not s.get("source"):
            raise InvalidSpec(f"scenario {s['name']!r} needs a probability source")
        if not 0 <= float(s["p"]) <= 1:
            raise InvalidSpec(f"probability out of range for {s['name']!r}")
    if abs(sum(float(s["p"]) for s in sc) - 1.0) > 1e-6:
        raise InvalidSpec("scenario probabilities must sum to 1")
    for o in opts:
        missing = set(names) - set(o.get("payoffs", {}))
        if missing:
            raise InvalidSpec(f"option {o['name']!r} lacks payoffs for {sorted(missing)}")


def analyze(spec: dict) -> dict:
    from .trace import span

    with span(
        "decision.analyze",
        spec.get("question", "decision"),
        uses=[f"factor:{o['factor']}" for o in spec.get("options", []) if o.get("factor")],
    ) as sp:
        r = _analyze(spec)
        if isinstance(sp, dict):
            sp["attrs"] = {
                "best": r["best"],
                "evpi": r["evpi"],
                "minimax_regret": r["minimax_regret"],
                "expected_values": r["expected_values"],
                "sources": r["probability_sources"],
            }
        return r


def _analyze(spec: dict) -> dict:
    validate(spec)
    sign = 1.0 if spec.get("higher_is_better", True) else -1.0
    sc = spec["scenarios"]
    p = {s["name"]: float(s["p"]) for s in sc}
    pay = {o["name"]: {s: sign * float(v) for s, v in o["payoffs"].items()} for o in spec["options"]}

    ev = {o: sum(p[s] * pay[o][s] for s in p) for o in pay}
    best = max(ev, key=ev.get)

    # Value of perfect information: what knowing the scenario in advance would be worth.
    ev_perfect = sum(p[s] * max(pay[o][s] for o in pay) for s in p)
    evpi = ev_perfect - ev[best]

    # Regret: shortfall versus the best option in each scenario.
    regret = {o: max(max(pay[k][s] for k in pay) - pay[o][s] for s in p) for o in pay}
    mm = min(regret, key=regret.get)

    dominated = sorted(
        o
        for o in pay
        if any(all(pay[k][s] >= pay[o][s] for s in p) and any(pay[k][s] > pay[o][s] for s in p) for k in pay if k != o)
    )

    # One-way sensitivity: vary each scenario's probability (others rescaled), find where the best option flips.
    sensitivity = {}
    for s in p:
        flips, prev = [], None
        for i in range(0, 1001):
            q = i / 1000
            rest = 1 - p[s]
            pp = {k: (q if k == s else (p[k] / rest * (1 - q) if rest > 0 else (1 - q) / (len(p) - 1))) for k in p}
            b = max(pay, key=lambda o: sum(pp[k] * pay[o][k] for k in p))
            if prev is not None and b != prev:
                flips.append({"p": q, "from": prev, "to": b})
            prev = b
        sensitivity[s] = flips

    def unsign(x):
        return round(sign * x, 6)

    return {
        "question": spec["question"],
        "expected_values": {o: unsign(v) for o, v in ev.items()},
        "best": best,
        "evpi": round(evpi, 6),  # always >= 0, in payoff units
        "minimax_regret": mm,
        "max_regret": {o: round(r, 6) for o, r in regret.items()},
        "dominated": dominated,
        "sensitivity": sensitivity,
        "robust": all(not f for f in sensitivity.values()),
        "probability_sources": {s["name"]: s["source"] for s in sc},
        "caveat": "Computed only from the probabilities and payoffs supplied; it is not advice.",
    }


def monitor_plan(store, spec: dict) -> dict:
    """For options tied to a causal factor: what the DAG says could move, so it can be watched."""
    out = {}
    for o in spec["options"]:
        if o.get("factor"):
            out[o["name"]] = [
                {"factor": d["id"], "label": d["label"], "direction": _direction(d["signs"]), "hops": d["hops"]}
                for d in store.downstream(o["factor"])
            ]
    return out


def _direction(signs: list[int]) -> str:
    s = set(signs)
    return "up" if s == {1} else "down" if s == {-1} else "mixed (paths disagree)"
