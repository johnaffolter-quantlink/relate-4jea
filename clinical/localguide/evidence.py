"""Population match: does a study's population describe this person? Each condition is met, not met or unknown.

A study record is context for a Decision Card, never a rule. The match is shown so nobody reads a trial result
as if it were measured in this person: an exclusion the record fails, or a condition the record cannot answer,
is listed next to the result.
"""

from __future__ import annotations

from datetime import date

from .reasoning import SCALE


def _age(patient: dict, asof: str) -> float | None:
    if "age" not in patient:
        return None
    return patient["age"] - (2026 - int(asof[:4]))


def match(ev: dict, facts: set[str], latest: dict[str, float], patient: dict, asof: str) -> dict:
    rows = []
    for c in ev.get("population", []):
        if "fact" in c:
            ok = c["fact"] in facts
            st = "met" if ok else "not met"
            why = f"{c['fact']} {'derived' if ok else 'not derived'} on {asof}"
        elif "measure" in c:
            v = latest.get(c["measure"])
            if v is None:
                st, why = "unknown", f"no {c['measure']} on record"
            else:
                ok = {">=": v >= c["value"], ">": v > c["value"], "<": v < c["value"], "<=": v <= c["value"]}[c["op"]]
                st, why = ("met" if ok else "not met"), f"{c['measure']} {v:g} on record"
        elif "age" in c:
            a = _age(patient, asof)
            lo, hi = c["age"]
            st = "unknown" if a is None else "met" if lo <= a <= hi else "not met"
            why = "no age on record" if a is None else f"age {a} on {asof}"
        else:
            st, why = "unknown", "the record does not say"
        rows.append({"label": c.get("label") or c.get("unknown") or c.get("fact"), "status": st, "why": why})
    n = {k: sum(r["status"] == k for r in rows) for k in ("met", "not met", "unknown")}
    verdict = "outside" if n["not met"] else "partial" if n["unknown"] else "inside"
    return {"id": ev["id"], "rows": rows, "counts": n, "verdict": verdict}


def latest_values(patient: dict, asof: str) -> dict[str, float]:
    out: dict[str, tuple[str, float]] = {}
    for o in patient["observations"]:
        if o["date"] <= asof and (o["measure"] not in out or o["date"] >= out[o["measure"]][0]):
            out[o["measure"]] = (o["date"], float(o["value"]))
    return {k: v for k, (_, v) in out.items()}


__all__ = ["SCALE", "date", "latest_values", "match"]
