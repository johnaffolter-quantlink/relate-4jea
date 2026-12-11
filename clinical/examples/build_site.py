"""Build the explorer's data from real runs.

1. Generate the synthetic cohort.
2. Run the full platform on patient p1 under the tracer: Relate graph, ingestion of every report,
   knowledge-base governance and answers, the care model, alerts, layered reasoning, ontology
   validation, causal identification, a decision analysis and a tool-calling agent session.
3. Reason over every patient at every report date with the browser engine (live.py).
4. Write and kernel-check each patient's Lean 4 proof file with the installed Lean.
5. Write examples/site/data/*.json and copy the engine's Python for Pyodide.
"""

import json
import os
import subprocess
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "examples")]

from cohort import generate  # noqa: E402
from export_trace import build_trace  # noqa: E402
from localguide.causal import CausalGraph  # noqa: E402
from localguide.db import GraphStore  # noqa: E402
from localguide.decision import analyze  # noqa: E402
from localguide.ingest import add_observation, ingest_text  # noqa: E402
from localguide.kb import GovernanceError, KnowledgeBase  # noqa: E402
from localguide.live import rule_to_json, snapshot  # noqa: E402
from localguide.models import HashEmbedder  # noqa: E402
from localguide.ontology import Upper  # noqa: E402
from localguide.reasoning import RuleBase, compile_cpm, decide  # noqa: E402
from localguide.tools import ToolAgent  # noqa: E402
from localguide.trace import Tracer, span  # noqa: E402

SITE = ROOT / "examples" / "site"
DATA = SITE / "data"
LEAN = Path.home() / ".elan" / "bin" / "lean"


def main():
    t_start = time.time()
    DATA.mkdir(parents=True, exist_ok=True)
    cohort = generate()
    health = yaml.safe_load((ROOT / "localguide/packs/health.yaml").read_text())
    cmap = {c["id"]: c for c in health["concerns"]}
    for p in cohort["patients"]:
        cnt = Counter(m for c in p["concerns"] for m in cmap[c]["measures"])
        p["shared"] = sorted(m for m, k in cnt.items() if k > 1)
        p["cpms"] = ["ckd_stage"]
        p["concern_labels"] = [cmap[c]["label"] for c in p["concerns"]]
    p1 = cohort["patients"][0]

    # ---- 2. full platform run on p1, traced -------------------------------------------------------
    tmp = Path(tempfile.mkdtemp())
    tr, out, phases = Tracer("p1-full"), {}, {}

    def phase(n, name):
        if phases.get("cm"):
            phases["cm"].__exit__(None, None, None)
        phases["cm"] = span("phase", f"{n}. {name}")
        phases["cm"].__enter__()

    with tr.active():
        phase(1, "Open the graph and load domain packs")
        store = GraphStore(str(tmp / "p1.rl"))
        packs = store.load_packs()
        emb = HashEmbedder(256)
        store.subject(p1["id"])
        for c in p1["concerns"]:
            store.add_concern(p1["id"], c)
        phase(2, "Ingest every report and home reading")
        for d in p1["documents"]:
            if d["kind"] == "lab report":
                ingest_text(store, emb, p1["id"], "health", d["title"], d["text"])
        for o in p1["observations"]:
            if o["measure"] in ("sbp", "dbp"):
                add_observation(store, p1["id"], o["measure"], o["value"], "mmHg", o["date"], source_line=o["line"])
        for e in p1["events"]:
            store.add_event(p1["id"], "health", "start", e["title"], e["date"], factor=e["factor"])
        phase(3, "Load and govern the knowledge base")
        kb = KnowledgeBase(store, emb)
        kb.load(ROOT / "content" / "demo_kb.yaml", author="dr_a")
        kb.transition("faq", "staging", "in_review", by="dr_a")
        for who in ("dr_a", "visitor"):
            try:
                kb.transition("faq", "staging", "approved", by=who)
            except GovernanceError:
                pass
        kb.transition("faq", "staging", "approved", by="dr_b")
        for kind, cid in [
            ("topic", "ckd_diabetes"),
            ("faq", "repeat_uacr"),
            ("faq", "risk_heatmap"),
            ("faq", "potassium_ace"),
            ("faq", "home_bp"),
            ("cpm", "ckd_stage"),
        ]:
            kb.transition(kind, cid, "in_review", by="dr_a")
            kb.transition(kind, cid, "approved", by="dr_b")
        kb.register_clinician("np_1", "nurse practitioner")
        phase(4, "Answer clinicians' questions from approved content")
        questions = [
            "How is chronic kidney disease staged?",
            "Why is potassium watched after starting an ACE inhibitor or ARB?",
            "What does the kidney risk heat map combine?",
            "How are home blood pressure readings used?",
            "What dose of amoxicillin for otitis media?",
        ]
        out["answers"] = [{"q": q, **kb.ask(q, "np_1")} for q in questions]
        phase(5, "Run the care model on the record")
        out["cpm_run"] = kb.run_cpm("ckd_stage", p1["id"], "np_1")
        phase(6, "Check critical results")
        out["alerts"] = kb.check_critical(p1["id"])
        phase(7, "Reason in layers and check every proof")
        res = decide(store, p1["id"], kb, cpms=["ckd_stage"], lean_dir=tmp / "proofs")
        out["lean_status"] = "compiled by Lean" if res.get("lean", {}).get("ok") else "not compiled"
        phase(8, "Validate the graph against the upper ontology")
        up = Upper()
        up.install(store, packs)
        out["ontology"] = up.validate(store)
        phase(9, "Causal identification and a decision analysis")
        CausalGraph.from_store(store, "health").identify("sbp", "egfr")
        analyze(
            {
                "question": "Which question to bring to the next visit first?",
                "scenarios": [
                    {"name": "kidney_priority", "p": 0.6, "source": "my estimate"},
                    {"name": "sugar_priority", "p": 0.4, "source": "my estimate"},
                ],
                "options": [
                    {
                        "name": "ask_about_potassium",
                        "factor": "ace_arb",
                        "payoffs": {"kidney_priority": 8, "sugar_priority": 5},
                    },
                    {
                        "name": "ask_about_a1c",
                        "factor": "metformin",
                        "payoffs": {"kidney_priority": 4, "sugar_priority": 8},
                    },
                ],
            }
        )
        phase(10, "Agent session with recorded tool calls")
        eg = store.recent_observations(p1["id"], "egfr", 2)
        ua = store.recent_observations(p1["id"], "uacr", 1)
        final = (
            f"Your eGFR went from {eg[1]['value']:g} to {eg[0]['value']:g} between {eg[1]['observed_at']} and {eg[0]['observed_at']}. "
            f"With UACR {ua[0]['value']:g} the care model ends at moderately increased albuminuria, and the approved FAQ "
            "says staging uses both eGFR and UACR."
        )

        def call(n, **a):
            return {"function": {"name": n, "arguments": a}}

        class Scripted:
            def __init__(self, turns):
                self.turns = list(turns)

            def chat(self, model, messages, tools):
                return self.turns.pop(0)

        turns = [
            {
                "role": "assistant",
                "content": "",
                "tool_calls": [
                    call("get_trend", measure="egfr"),
                    call("get_trend", measure="uacr"),
                    call("kb_ask", question="How is chronic kidney disease staged?"),
                ],
            },
            {
                "role": "assistant",
                "content": "",
                "tool_calls": [
                    call("run_care_model", cpm="ckd_stage"),
                    call("read_cypher", cypher="MATCH (n) DETACH DELETE n"),
                ],
            },
            {"role": "assistant", "content": final},
        ]
        ans = ToolAgent(store, Scripted(turns), "medgemma2-e4b (scripted turns)", kb=kb).ask(
            "Where do my kidney results put me?", p1["id"], "health"
        )
        out["agent"] = {"answer": ans.text, "outcome": ans.outcome}
        phases["cm"].__exit__(None, None, None)
    docs = {d["title"]: (d["text"], f"synthetic/{p1['id']}/{d['id']}.txt") for d in p1["documents"]}
    sys_trace = build_trace(store, kb, tr, tmp, out, docs, lean_name=f"decision_{p1['id']}.lean", subject=p1["id"])
    cpm_rules = [rule_to_json(r) for r in compile_cpm(kb, "ckd_stage")]
    cpm_graph = kb.cpm_graph("ckd_stage")
    kb_items = {
        "faqs": store.q(
            "MATCH (f:FAQ)-[:ABOUT]->(t:Topic) OPTIONAL MATCH (f)-[:CITES]->(r:Reference) RETURN f.id AS id, "
            "f.question AS q, f.answer AS a, f.version AS v, f.status AS st, collect(r.id) AS refs ORDER BY id LIMIT 100"
        ),
        "refs": store.q("MATCH (r:Reference) RETURN r.id AS id, r.citation AS c, r.url AS url LIMIT 50"),
        "topics": store.q(
            "MATCH (t:Topic) RETURN t.id AS id, t.title AS title, t.synopsis AS s, t.version AS v, t.status AS st LIMIT 50"
        ),
        "answers": out["answers"],
    }
    store.close()

    # ---- 3. browser engine over every patient and date -----------------------------------------------
    rules = yaml.safe_load((ROOT / "localguide/ontology/rules.yaml").read_text())
    rb = RuleBase.from_dict(rules, compile_cpm_rules(cpm_rules))
    labels = {m["id"]: m["label"] for m in health["measures"]}
    snaps, latest, lean = {}, {}, {}
    for p in cohort["patients"]:
        dates = sorted({o["date"] for o in p["observations"] if o["measure"] not in ("sbp", "dbp")} | {"2026-10-31"})
        snaps[p["id"]] = []
        for d in dates:
            s = snapshot(p, d, rb, labels, trace=False)
            snaps[p["id"]].append(
                {
                    "asof": d,
                    "head": s["head"],
                    "n": s["proofs_checked"],
                    "facts": [[c["fact"], c["layer"]] for c in s["conclusions"]],
                    "cards": [{k: c[k] for k in ("id", "title", "verdict")} for c in s["cards"]],
                }
            )
        full = snapshot(p, "2026-10-31", rb, labels, lean=True, trace=True)
        # ---- 4. Lean kernel check of the latest snapshot -------------------------------------------
        lf = tmp / f"decision_{p['id']}.lean"
        lf.write_text(full["lean"])
        t = time.time()
        r = subprocess.run([str(LEAN), str(lf)], capture_output=True, text=True, timeout=600) if LEAN.exists() else None
        lean[p["id"]] = {
            "checked": bool(r),
            "ok": bool(r) and r.returncode == 0,
            "seconds": round(time.time() - t, 2),
            "theorems": full["lean"].count("\ntheorem "),
            "output": (r.stdout + r.stderr)[-2000:] if r else "",
            "text": full["lean"],
            "version": _lean_version(),
        }
        full.pop("lean")
        latest[p["id"]] = full
    # a tampered proof must be rejected by the kernel
    bad = lean["p1"]["text"].replace("Derives.r_egfr_g3a (", "Derives.r_egfr_g2 (", 1)
    bf = tmp / "tampered.lean"
    bf.write_text(bad)
    rr = subprocess.run([str(LEAN), str(bf)], capture_output=True, text=True, timeout=600) if LEAN.exists() else None
    tamper = {
        "changed": "the eGFR category proof names rule egfr_g2 instead of egfr_g3a",
        "rejected": bool(rr) and rr.returncode != 0,
        "output": (rr.stdout + rr.stderr).replace(str(bf), "tampered.lean")[:600] if rr else "",
    }

    # ---- 5. write --------------------------------------------------------------------------------
    tests = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", str(ROOT / "tests")],
        capture_output=True,
        text=True,
        cwd=ROOT,
        env={"PYTHONPATH": str(ROOT), "PATH": "/usr/bin:/bin"},
    )
    meta = {
        "built": time.strftime("%Y-%m-%d %H:%M %Z"),
        "tests": tests.stdout.strip().splitlines()[-1],
        "lean_version": _lean_version(),
        "build_seconds": round(time.time() - t_start, 1),
        "tamper": tamper,
        "rulebase": rules["version"],
        "measures": {
            m["id"]: {
                "label": m["label"],
                "unit": m["unit"],
                "code": f"{m.get('code_system', '')} {m.get('code', '')}".strip(),
                "system": m.get("system", ""),
                "kind": m.get("kind", ""),
            }
            for m in health["measures"]
        },
        "factors": {f["id"]: f["label"] for f in health.get("factors", [])},
        "factor_kinds": {f["id"]: f["kind"] for f in health.get("factors", [])},
        "systems": health.get("systems", {}),
        "causal": health.get("causal", []),
        "interactions": health.get("interactions", []),
        "panels": cohort.get("panels", []),
    }

    def w(name, obj):
        return (DATA / name).write_text(json.dumps(obj, separators=(",", ":"), default=str))

    w("cohort.json", cohort)
    w("snapshots.json", snaps)
    w("latest.json", latest)
    w("lean.json", lean)
    w("engine.json", {"rules": rules, "extra_rules": cpm_rules, "labels": labels, "cpm_graph": cpm_graph})
    w(
        "system.json",
        {
            "trace": sys_trace,
            "agent": out["agent"],
            "cpm_run": out["cpm_run"],
            "alerts": out["alerts"],
            "ontology": out["ontology"],
        },
    )
    w("kb.json", kb_items)
    # point-in-time prediction trials (open, blind, double-blind)
    from localguide.forecast import run_trials

    trials = run_trials(cohort, health.get("causal", []), keep_rows=False)
    w("trials.json", trials)
    # real, de-identified reference data (NHANES 2017-2018), when the raw files are present
    raw = Path(os.environ.get("NHANES_RAW", ROOT.parent / "nhanes_raw"))
    if (raw / "DEMO_J.xpt").exists():
        sys.path.insert(0, str(ROOT / "examples"))
        import nhanes

        real = nhanes.build(raw)
        rb_real = RuleBase.from_dict(rules)
        for person in real["people"]:
            s = snapshot(person, "2018-12-31", rb_real, labels)
            person["summary"] = {
                "cards": [[c["id"], c["title"], c["verdict"]] for c in s["cards"]],
                "head": s["head"],
                "n": s["proofs_checked"],
            }
        w("nhanes.json", real)
    w("meta.json", meta)
    w(
        "py.json",
        {
            f: (ROOT / "localguide" / f).read_text()
            for f in ("__init__.py", "reasoning.py", "trace.py", "live.py", "forecast.py")
        },
    )
    print(
        "built",
        meta["tests"],
        {k: (v["ok"], v["theorems"], v["seconds"]) for k, v in lean.items()},
        "tamper rejected:",
        tamper["rejected"],
    )


def compile_cpm_rules(js):
    from localguide.live import _rule_from_json

    return [_rule_from_json(r) for r in js]


def _lean_version():
    try:
        return subprocess.run([str(LEAN), "--version"], capture_output=True, text=True).stdout.strip()
    except Exception:
        return "not installed"


if __name__ == "__main__":
    main()
