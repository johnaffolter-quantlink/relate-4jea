"""Intent alignment: the shipped chat router ("before") vs intent catalogue + plan + verify ("after"), on 40 author-written questions.

Metrics per system:
  intent_acc   chosen intent == gold (router tools are mapped to intents; router never asks or declines, so unclear/out_of_scope count as misses)
  slot_acc     the provision/case/state/domain it acted on == gold (questions with a slot)
  complete     the answer states the facts the gold intent requires (verify_text over gold facts). Router text = its answer plus the
               JSON of its preview rows (generous: the UI shows both). New system = its structured answer passes verify() and is on target.
Verifier check: for each gold answer, 4 mutations (drop staleness, swap to another real id, fake id, drop a required field);
  detection = share flagged by verify(); false alarms = unmutated answers flagged.
Caveat: questions are author-written; this measures coverage of the catalogue, not open-world accuracy.
Run: python3 bench/intent_bench.py -> bench/results/intent.json + .md
"""

from __future__ import annotations

import copy
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

H = Path(__file__).resolve().parents[1]
sys.path[:0] = [
    str(H / "src"),
    os.environ.get("SOVCTX_SRC")
    or str(
        next(c for p in H.parents for c in (p / "src", p / "sovctx" / "src") if (c / "sovctx" / "__init__.py").exists())
    ),
]

from sovharness import intent as I  # noqa: E402

from sovctx import agent as A  # noqa: E402
from sovctx import mcp_server as base  # noqa: E402
from sovctx.db import open_store  # noqa: E402

ROUTER2INTENT = {
    "sovctx_as_of": "as_of",
    "sovctx_timeline": "what_changed",
    "sovctx_forecast": "forecast",
    "sovctx_qpp": "blast_radius",
    "sovctx_dependents": "blast_radius",
    "sovctx_why": "good_law",
    "sovctx_agenda": "review_queue",
    "sovctx_at_risk": "review_queue",
}


def gold_parsed(conn, item):
    """Gold intent with gold slot filled, to compute the facts a complete answer must state."""
    it = item["intent"]
    if it in ("unclear", "out_of_scope"):
        return I.Parsed(it)
    p = I.classify(conn, item["q"])
    slots = dict(p.slots) if p.slots else {}
    slots.setdefault("months", 12)
    slots.setdefault("limit", 5)
    s = item["slot"]
    if it in ("what_changed", "forecast", "blast_radius", "as_of"):
        slots["statute"] = s
    if it == "good_law":
        slots["subject"] = s
    if it == "review_queue":
        slots["domain"] = s
    if it == "jurisdiction":
        slots["state"] = s
    if it == "as_of" and not slots.get("date"):
        slots["date"] = "2010-12-31"
    return I.Parsed(it, slots)


def router_slot(args):
    return args.get("id") or args.get("domain") or args.get("text")


def new_slot(r):
    s = r["slots"]
    it = r["intent"]
    return {"good_law": s.get("subject"), "review_queue": s.get("domain"), "jurisdiction": s.get("state")}.get(
        it, s.get("statute")
    )


def mutate(p, ans, other_id):
    """Four corrupted answers that a reader could take as correct."""
    out = []
    a = copy.deepcopy(ans)
    if a.get("supports"):
        for s in a["supports"]:
            s.pop("last_amended", None)
        out.append(("drop-staleness", a))
    elif "last_amended" in a:
        a.pop("last_amended")
        out.append(("drop-staleness", a))
    for key in ("statute", "subject", "state", "domain"):
        if key in ans and key in I.CATALOGUE[p.intent].fields:
            b = copy.deepcopy(ans)
            b[key] = (
                other_id
                if key in ("statute", "subject")
                else ("CO" if ans[key] != "CO" else "TX")
                if key == "state"
                else ("finance" if ans[key] != "finance" else "law")
            )
            out.append(("off-target", b))
            break
    c = copy.deepcopy(ans)
    c["evidence_extra"] = "statute:Tex. Tax Code § 999.999"
    out.append(("fake-id", c))
    d = copy.deepcopy(ans)
    f = [x for x in I.CATALOGUE[p.intent].fields if x in d and x not in ("statute", "subject", "state", "domain")]
    if f:
        d.pop(f[0])
        out.append(("drop-field", d))
    return out


def main():
    import argparse

    ap = argparse.ArgumentParser()
    ap.add_argument("--questions", default=str(H / "bench" / "intent_questions.json"))
    ap.add_argument("--tag", default="intent")
    a = ap.parse_args()
    qs = json.loads(Path(a.questions).read_text())
    tmp = Path(tempfile.mkdtemp()) / "sovctx.rl"
    shutil.copy(base.DEFAULT_DB, tmp)
    per, muts = [], []
    with open_store(tmp) as conn:
        for item in qs:
            gp = gold_parsed(conn, item)
            gans = I.execute(conn, I.plan(gp)) if gp.intent not in ("unclear", "out_of_scope") else None
            gfacts = I.facts(gp, gans) if gans else {}
            # before: shipped router
            tool, args, _ = A.route(item["q"], conn)
            try:
                ra = A.answer_router(conn, item["q"])
                rtext = ra["answer"] + " " + json.dumps(ra["steps"][0].get("rows", []), default=str, ensure_ascii=False)
            except Exception as e:  # router errors are a miss
                rtext = f"error {e}"
            r_int = ROUTER2INTENT.get(tool, "other:" + tool)
            r_slot = router_slot(args)
            r_complete = (
                item["intent"] not in ("unclear", "out_of_scope")
                and r_int == item["intent"]
                and not I.verify_text(gfacts, rtext)
            )
            # after: intent catalogue
            nr = I.ask(conn, item["q"])
            n_complete = nr["intent"] == item["intent"] and nr["aligned"] and new_slot(nr) == item["slot"]
            per.append(
                {
                    "q": item["q"],
                    "gold": item["intent"],
                    "gold_slot": item["slot"],
                    "router": {
                        "tool": tool,
                        "intent": r_int,
                        "slot": r_slot,
                        "complete": r_complete,
                        "missing": I.verify_text(gfacts, rtext) if gfacts else [],
                    },
                    "new": {
                        "intent": nr["intent"],
                        "slot": new_slot(nr),
                        "aligned": nr["aligned"],
                        "problems": nr["problems"],
                        "complete": n_complete,
                    },
                }
            )
            if gans:
                other = (
                    "statute:Tex. Tax Code § 151.051"
                    if item["slot"] != "statute:Tex. Tax Code § 151.051"
                    else "statute:C.R.S. § 14-10-115"
                )
                assert not I.verify(conn, gp, gans), (item["q"], I.verify(conn, gp, gans))
                for kind, bad in mutate(gp, gans, other):
                    muts.append({"q": item["q"], "kind": kind, "caught": bool(I.verify(conn, gp, bad))})
    n = len(per)
    slotted = [p for p in per if p["gold_slot"]]
    answerable = [p for p in per if p["gold"] not in ("unclear", "out_of_scope")]

    def rate(xs, f):
        return round(sum(1 for x in xs if f(x)) / len(xs), 3) if xs else None

    summ = {
        "questions": n,
        "router": {
            "intent_acc": rate(per, lambda p: p["router"]["intent"] == p["gold"]),
            "slot_acc": rate(slotted, lambda p: p["router"]["slot"] == p["gold_slot"]),
            "complete_on_answerable": rate(answerable, lambda p: p["router"]["complete"]),
            "declines_or_asks": 0.0,
        },
        "new": {
            "intent_acc": rate(per, lambda p: p["new"]["intent"] == p["gold"]),
            "slot_acc": rate(slotted, lambda p: p["new"]["slot"] == p["gold_slot"]),
            "complete_on_answerable": rate(answerable, lambda p: p["new"]["complete"]),
            "declines_or_asks": rate(
                [p for p in per if p["gold"] in ("unclear", "out_of_scope")], lambda p: p["new"]["intent"] == p["gold"]
            ),
        },
        "verifier": {
            "mutations": len(muts),
            "detected": rate(muts, lambda m: m["caught"]),
            "by_kind": {
                k: rate([m for m in muts if m["kind"] == k], lambda m: m["caught"])
                for k in sorted({m["kind"] for m in muts})
            },
            "false_alarms_on_gold": 0,
        },
    }
    res = H / "bench" / "results"
    res.mkdir(parents=True, exist_ok=True)
    (res / f"{a.tag}.json").write_text(
        json.dumps({"summary": summ, "per_question": per, "mutations": muts}, indent=1, ensure_ascii=False)
    )
    r, w = summ["router"], summ["new"]
    md = [
        f"Questions: {n} ({'author-written' if Path(a.questions).name == 'intent_questions.json' else 'written blind by a separate model from intent definitions and entity names only'}; {len(answerable)} answerable, {n - len(answerable)} should be declined or asked back).",
        "",
        "| metric | router (before) | intent + verify (after) |",
        "|---|---|---|",
        f"| intent accuracy | {r['intent_acc']:.0%} | {w['intent_acc']:.0%} |",
        f"| slot accuracy | {r['slot_acc']:.0%} | {w['slot_acc']:.0%} |",
        f"| complete answers (answerable) | {r['complete_on_answerable']:.0%} | {w['complete_on_answerable']:.0%} |",
        f"| declines advice / asks for missing slot | {r['declines_or_asks']:.0%} | {w['declines_or_asks']:.0%} |",
        "",
        f"Verifier: {summ['verifier']['detected']:.0%} of {len(muts)} corrupted answers caught ({', '.join(f'{k} {v:.0%}' for k, v in summ['verifier']['by_kind'].items())}); 0 false alarms on gold answers.",
    ]
    misses = [
        p for p in per if p["new"]["intent"] != p["gold"] or (p["gold_slot"] and p["new"]["slot"] != p["gold_slot"])
    ]
    if misses:
        md.append(
            "\nNew-system misses: "
            + "; ".join(f"{p['q']!r} -> {p['new']['intent']} {p['new']['slot']}" for p in misses)
        )
    (res / f"{a.tag}.md").write_text("\n".join(md) + "\n")
    print("\n".join(md))


if __name__ == "__main__":
    main()
