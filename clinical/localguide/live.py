"""Reason over a person's records as of a date, with no database: the same engine the graph path
uses, packaged so it runs unchanged in CPython and in the browser (Pyodide).

snapshot(patient, asof, rb) -> base facts, conclusions with plain-language explanations and checked
proofs, Decision Cards, determinism results, a hash-chained ledger and the full trace of the run.
"""

from __future__ import annotations

import hashlib
import json

from .reasoning import (
    SCALE,
    Proof,
    RuleBase,
    _show,
    check_partition,
    check_proof,
    evaluate,
    partitions,
    to_int,
    to_lean,
)
from .trace import Tracer, event, span

AVG3 = {"sbp", "dbp"}  # home readings are averaged; single lab results are not

UNAVAILABLE = {  # Decision Cards for conclusions that need data the record lacks
    "egfr_cat": ("Kidney stage unavailable", "No eGFR result on or before this date."),
    "uacr_cat": (
        "Albuminuria category unavailable",
        "No urine albumin-to-creatinine ratio (UACR) on or before this date.",
    ),
}


MM_DX_INPUTS = (
    "mspike",
    "bmpc",
    "plasmacytoma",
    "calcium",
    "creatinine",
    "crcl",
    "hgb",
    "lytic_lesions",
    "flc_ratio",
    "flc_involved",
    "mri_focal",
)


def _myeloma_unavailable(base: list[tuple], have: set[str]) -> list[tuple[str, str, str]]:
    """Cards for myeloma conclusions the record cannot reach yet, naming what is missing."""
    dx = {f[1]: f[2] for f in base if f[0] == "dx"}
    out = []
    if "mm_dx" not in have:
        miss = [m for m in MM_DX_INPUTS if m not in dx]
        if "hgb" in dx and dx["hgb"] < 10 * SCALE and "anemia_attr" not in dx:
            why = (
                f"Hemoglobin {_num(dx['hgb'])} g/dL is under 10, and no reviewer has attributed it to the "
                "plasma-cell disorder or to another cause, so it cannot be counted for or against a myeloma-defining event."
            )
        else:
            why = "Missing on or before this date: " + ", ".join(miss) + "." if miss else "Inputs incomplete."
        out.append(("mm_dx", "Diagnosis unavailable", why))
    lines = [f for f in base if f[0] == "mm_line"]
    if lines and "mm_resp_2016" not in have and not any(f[0] == "mm_track" and f[2] < SCALE for f in base):
        out.append(
            (
                "mm_resp_2016",
                "Response unavailable",
                "A treatment line has started but there is no M-spike after it, or immunofixation, marrow or MRD is missing.",
            )
        )
    return out


def _num(x: int) -> str:
    return format(x / SCALE, "g")


def facts_from_records(
    observations: list[dict], events: list[dict], shared: list[str], asof: str, cpms: list[str] = ()
) -> tuple[list[tuple], dict]:
    """Base facts from plain records. Each observation: {id, measure, value, date, lo?, hi?}.
    Returns facts and a map fact -> observation ids it was read from."""
    by_m: dict[str, list[dict]] = {}
    for o in observations:
        if o["date"] <= asof:
            by_m.setdefault(o["measure"], []).append(o)
    facts, src = [], {}

    def put(f, ids):
        facts.append(f)
        src[f] = [str(i) for i in ids]

    for m, rows in sorted(by_m.items()):
        rows.sort(key=lambda o: (o["date"], str(o["id"])))
        last = rows[-1]
        put(("latest", m, to_int(last["value"])), [last["id"]])
        if last.get("lo") is not None and last.get("hi") is not None:
            put(("latest_ranged", m, to_int(last["value"]), to_int(last["lo"]), to_int(last["hi"])), [last["id"]])
        if len(rows) >= 2:
            put(("delta", m, to_int(last["value"]) - to_int(rows[-2]["value"])), [rows[-2]["id"], last["id"]])
        if len(rows) >= 3 and m in AVG3:
            three = rows[-3:]
            put(("avg3", m, round(sum(to_int(o["value"]) for o in three) / 3)), [o["id"] for o in three])
    _myeloma_facts(by_m, events, asof, put)
    for m in sorted(set(shared)):
        if m in by_m:
            put(("shared_measure", m), [])
    for e in sorted(events, key=lambda e: e["date"]):
        if e["date"] <= asof and e.get("factor") and e.get("kind") == "genotype":
            put(("genotype", e["factor"]), [f"event:{e['id']}"])
        if e["date"] <= asof and e.get("factor") and e.get("kind", "start") == "start":
            if ("med", e["factor"]) not in src:
                put(("med", e["factor"]), [f"event:{e['id']}"])
    for c in cpms:
        put(("cpm_active", c), [])
    return facts, src


MM_TRACK = ("mspike", "dflc")


def _myeloma_facts(by_m: dict, events: list[dict], asof: str, put) -> None:
    """Treatment line and M-protein course since the first line started.
    mm_line(L): highest treatment line started on or before the date.
    mm_track(m, B, N, R, Q, A): baseline B (last value on or before the current line started), lowest value N since
    then (baseline included), reduction R% from baseline, rise Q% and absolute rise A from the lowest value.
    When the lowest value is zero and the M-protein reappears, Q is recorded as 999."""
    lines = [e for e in events if e.get("line") and e["date"] <= asof]
    first = min((e["date"] for e in lines), default=None)
    if not ({"mspike", "flc_ratio"} & set(by_m)):
        return  # not a plasma-cell disorder record
    for m, rows in sorted(by_m.items()):
        at = [o for o in rows if first is None or o["date"] <= first]
        if at:
            o = at[-1]
            put(("dx", m, to_int(o["value"])), [o["id"]])
            if o.get("lo") is not None and o.get("hi") is not None:
                put(("dx_ranged", m, to_int(o["value"]), to_int(o["lo"]), to_int(o["hi"])), [o["id"]])
    if not lines:
        return
    put(("mm_line", to_int(max(int(e["line"]) for e in lines))), [f"event:{e['id']}" for e in lines])
    cur = max(int(e["line"]) for e in lines)
    start = min(e["date"] for e in lines if int(e["line"]) == cur)
    for m in MM_TRACK:
        rows = by_m.get(m, [])
        pre = [o for o in rows if o["date"] <= start]
        post = [o for o in rows if o["date"] > start]
        if not post:
            continue
        b = pre[-1] if pre else rows[0]
        last = post[-1]
        nad = min([b, *post], key=lambda o: (float(o["value"]), o["date"]))
        B, N, X = float(b["value"]), float(nad["value"]), float(last["value"])
        red = round((B - X) / B * 100, 3) if B > 0 else 0.0
        rise = round(X - N, 3)
        q = round(rise / N * 100, 3) if N > 0 else (999.0 if rise > 0 else 0.0)
        put(
            ("mm_track", m, to_int(B), to_int(N), to_int(red), to_int(q), to_int(rise)),
            sorted({b["id"], nad["id"], last["id"]}, key=str),
        )


def explain(rb: RuleBase, p: Proof, labels: dict) -> str:
    tpl = rb.meta.get(p.rule, {}).get("explain")
    if not tpl:
        return _show(p.fact)
    out = tpl
    for k, v in p.bindings.items():
        val = _num(v) if isinstance(v, int) else labels.get(v, v)
        out = out.replace("{" + k[1:] + "}", str(val))
    return out[:1].upper() + out[1:] if out[:1].islower() and not out[1:2].isupper() else out


def _evidence(p: Proof, src: dict) -> list[str]:
    if p.rule.startswith("base:"):
        return list(src.get(p.fact, []))
    return sorted({x for q in p.premises for x in _evidence(q, src)})


def snapshot(
    patient: dict,
    asof: str,
    rb: RuleBase,
    labels: dict | None = None,
    overrides: list[dict] | None = None,
    lean: bool = False,
    trace: bool = True,
) -> dict:
    """Reason over `patient` as of `asof`. `overrides` are what-if observations added to the record."""
    labels = labels or {}
    tr = Tracer(f"{patient['id']}@{asof}")
    obs = list(patient["observations"]) + [dict(o, whatif=True) for o in (overrides or [])]
    cm = tr.active() if trace else _nullctx()
    with cm:
        with span("phase", f"Reason over {patient['name']}'s record as of {asof}", subject=patient["id"]):
            with span("reason.facts", "read base facts from the record"):
                base, src = facts_from_records(
                    obs, patient.get("events", []), patient.get("shared", []), asof, patient.get("cpms", [])
                )
                for f in sorted(base, key=repr):
                    event(
                        "fact.base",
                        _show(f),
                        uses=[f"obs:{i}" if not str(i).startswith("event:") else i for i in src[f]],
                        produces=[f"fact:{_show(f)}"],
                    )
            facts = evaluate(rb, base)
            derived = {f: p for f, p in facts.items() if not p.rule.startswith("base:")}
            with span("proof.check", f"re-verify {len(derived)} proofs independently"):
                for p in derived.values():
                    check_proof(p, rb, set(base))
                    event("proof.ok", _show(p.fact), uses=[f"fact:{_show(p.fact)}", f"rule:{p.rule}"])
            with span("determinism", "decision points: exhaustive and exclusive"):
                groups = partitions(rb)
                parts = [check_partition(g) for g in groups]
            lean_text = to_lean(rb, base, list(derived.values()), groups) if lean else None

    layer_of = {r.id: r.layer for r in rb.rules}
    concl = []
    for f, p in sorted(derived.items(), key=lambda kv: (layer_of[kv[1].rule], repr(kv[0]))):
        blob = json.dumps(p.to_dict(), sort_keys=True)
        concl.append(
            {
                "fact": _show(f),
                "pred": f[0],
                "layer": layer_of[p.rule],
                "rule": p.rule,
                "explain": explain(rb, p, labels),
                "evidence": [f"obs:{i}" if not i.startswith("event:") else i for i in _evidence(p, src)],
                "proof": p.to_dict(),
                "hash": hashlib.sha256(blob.encode()).hexdigest()[:16],
            }
        )

    # Decision Cards: flags (review/decided) plus anything unavailable for lack of data.
    cards = []
    for c in concl:
        if c["pred"] == "flag":
            name = c["fact"][5:-1]
            meta = rb.flags.get(name, {})
            why = [x for x in concl if x["fact"] in _premise_facts(c["proof"])]
            chain = [x["explain"] for x in concl if x["fact"] in _all_facts(c["proof"]) and x["fact"] != c["fact"]]
            cards.append(
                {
                    "id": name,
                    "title": meta.get("title", name),
                    "verdict": meta.get("verdict", "review"),
                    "order": meta.get("order", 99),
                    "because": chain,
                    "evidence": c["evidence"],
                    "fact": c["fact"],
                    "hash": c["hash"],
                    "direct": [w["fact"] for w in why],
                }
            )
    have = {c["pred"] for c in concl}
    if patient.get("domain") == "myeloma":
        todo = _myeloma_unavailable(base, have)
    else:
        todo = [(pred, t, w) for pred, (t, w) in UNAVAILABLE.items() if pred not in have]
    for pred, title, why in todo:
        if True:
            cards.append(
                {
                    "id": f"missing_{pred}",
                    "title": title,
                    "verdict": "unavailable",
                    "order": 50,
                    "because": [why],
                    "evidence": [],
                    "fact": None,
                    "hash": None,
                    "direct": [],
                }
            )
    stage = next((c for c in concl if c["pred"] == "ckd_stage"), None)
    risk = next((c for c in concl if c["pred"] == "ckd_risk"), None)
    if stage and risk and not any(c["verdict"] == "review" and c["id"].startswith("risk") for c in cards):
        cards.append(
            {
                "id": "stage",
                "title": f"Stage {stage['fact'][10:-1].replace(', ', ' ')}, {risk['fact'][9:-1].replace('_', ' ')} risk",
                "verdict": "decided",
                "order": 60,
                "because": [x["explain"] for x in concl if x["fact"] in _all_facts(risk["proof"])],
                "evidence": stage["evidence"],
                "fact": risk["fact"],
                "hash": risk["hash"],
                "direct": [stage["fact"]],
            }
        )
    cards.sort(key=lambda c: ({"review": 0, "unavailable": 1, "decided": 2}[c["verdict"]], c["order"]))

    # Agent Ledger: hash chain over conclusions in a fixed order.
    prev, ledger = "0" * 16, []
    for c in concl:
        h = hashlib.sha256((prev + c["fact"] + c["hash"]).encode()).hexdigest()[:16]
        ledger.append({"fact": c["fact"], "proof": c["hash"], "prev": prev, "hash": h})
        prev = h
    return {
        "patient": patient["id"],
        "asof": asof,
        "rulebase": rb.version,
        "base_facts": [{"fact": _show(f), "from": src[f]} for f in sorted(base, key=repr)],
        "conclusions": concl,
        "cards": cards,
        "partitions": parts,
        "deterministic": all(p["exhaustive"] and p["exclusive"] for p in parts),
        "proofs_checked": len(derived),
        "ledger": ledger,
        "head": prev,
        "spans": tr.to_list() if trace else [],
        "lean": lean_text,
        "whatif": [o["measure"] for o in overrides or []],
    }


def _premise_facts(pd: dict) -> set[str]:
    return {_show(tuple(q["fact"])) for q in pd["premises"]}


def _all_facts(pd: dict) -> set[str]:
    out = {_show(tuple(pd["fact"]))}
    for q in pd["premises"]:
        out |= _all_facts(q)
    return out


class _nullctx:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def run_json(payload: str) -> str:
    """Browser entry point: JSON in, JSON out."""
    d = json.loads(payload)
    rb = RuleBase.from_dict(d["rules"], [_rule_from_json(r) for r in d.get("extra_rules", [])])
    out = snapshot(d["patient"], d["asof"], rb, d.get("labels"), d.get("overrides"), trace=True)
    return json.dumps(out)


def _rule_from_json(r: dict):
    from .reasoning import Guard, Rule

    return Rule(
        r["id"],
        int(r["layer"]),
        tuple(r["head"]),
        tuple(tuple(b) for b in r["body"]),
        tuple(Guard(g[0], g[1], g[2]) for g in r.get("guards", [])),
    )


def rule_to_json(r) -> dict:
    return {
        "id": r.id,
        "layer": r.layer,
        "head": list(r.head),
        "body": [list(b) for b in r.body],
        "guards": [[g.left, g.op, g.right] for g in r.guards],
    }
