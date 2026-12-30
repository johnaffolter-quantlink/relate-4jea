"""End-to-end demo run. Everything in demo_run.json comes from executing the real code paths.

The only stand-ins: HashEmbedder (no model weights in this environment) and a scripted model
for the agent loop (no local LLM here). Tool results in the agent session are real.
"""

import json
import subprocess
import sys
import tempfile
import time
from importlib.metadata import version
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from localguide.causal import CausalGraph  # noqa: E402
from localguide.db import GraphStore  # noqa: E402
from localguide.decision import analyze  # noqa: E402
from localguide.ingest import add_observation, ingest_csv, ingest_text  # noqa: E402
from localguide.kb import GovernanceError, KnowledgeBase  # noqa: E402
from localguide.models import HashEmbedder  # noqa: E402
from localguide.ontology import Upper  # noqa: E402
from localguide.reasoning import (  # noqa: E402
    RuleBase,
    check_partition,
    compile_cpm,
    decide,
    evaluate,
    partitions,
)
from localguide.tools import ToolAgent  # noqa: E402
from localguide.trace import Tracer, _tracer, span  # noqa: E402

FX = ROOT / "tests" / "fixtures"
T: dict[str, float] = {}


def timed(name, fn, *a, **k):
    t = time.perf_counter()
    r = fn(*a, **k)
    T[name] = round((time.perf_counter() - t) * 1000, 2)
    return r


def world(path=":memory:"):
    store = GraphStore(path)
    packs = store.load_packs()
    emb = HashEmbedder(256)
    store.subject("pat")
    for c in ("t2d", "ckd", "htn"):
        store.add_concern("pat", c)
    return store, packs, emb


def approve(kb, kind, cid):
    kb.transition(kind, cid, "in_review", by="dr_a")
    kb.transition(kind, cid, "approved", by="dr_b")


def tree(p):
    return {
        "fact": p.fact[0]
        + "("
        + ", ".join(str(a / 1000).rstrip("0").rstrip(".") if isinstance(a, int) else a for a in p.fact[1:])
        + ")",
        "rule": p.rule,
        "bindings": {k: (v / 1000 if isinstance(v, int) else v) for k, v in p.bindings.items()},
        "premises": [tree(q) for q in p.premises],
    }


out = {}
tmp = Path(tempfile.mkdtemp())
TR = Tracer("demo")
_ctx = TR.active()
_ctx.__enter__()
PH = {}


def phase(n, name):
    """Open a top-level phase span; closes the previous one."""
    if PH.get("cm"):
        PH["cm"].__exit__(None, None, None)
    PH["cm"] = span("phase", f"{n}. {name}")
    PH["cm"].__enter__()


phase(1, "Open the graph and load domain packs")
store, packs, emb = timed("open_store_and_load_packs", world, str(tmp / "demo.rl"))
out["store"] = {"file": "demo.rl", "relate": "relate-db " + version("relate-db")}

# ---- records ------------------------------------------------------------------------------------
phase(2, "Ingest the patient's records")
for name in ("labs_2025-09", "labs_2026-03", "visit_note"):
    r = timed(
        f"ingest_{name}",
        ingest_text,
        store,
        emb,
        "pat",
        "health",
        name,
        (FX / f"{name}.txt").read_text(),
        "2026-03-02" if name == "visit_note" else None,
    )
    out.setdefault("ingest", []).append({"doc": name, **{k: r[k] for k in ("chunks", "observations", "rejected")}})
ingest_csv(store, "pat", FX / "bp.csv")
out["records"] = []
for m in ("hba1c", "egfr", "creatinine", "uacr", "potassium", "sbp", "ldl"):
    for o in store.recent_observations("pat", m, 10):
        out["records"].append(
            {
                "measure": o["label"],
                "id": m,
                "value": o["value"],
                "unit": o["unit"],
                "date": o["observed_at"],
                "lo": o["ref_low"],
                "hi": o["ref_high"],
                "obs": o["id"],
            }
        )

# ---- knowledge base & governance ----------------------------------------------------------------------
phase(3, "Load and govern the knowledge base")
kb = KnowledgeBase(store, emb)
kb.load(ROOT / "content" / "demo_kb.yaml", author="dr_a")
gov = []
kb.transition("faq", "staging", "in_review", by="dr_a")
gov.append(["dr_a", "submit faq:staging for review", "ok"])
for who in ("dr_a", "visitor"):
    try:
        kb.transition("faq", "staging", "approved", by=who)
    except GovernanceError as e:
        gov.append([who, "approve faq:staging", f"refused: {e}"])
kb.transition("faq", "staging", "approved", by="dr_b")
gov.append(["dr_b", "approve faq:staging", "ok"])
for kind, cid in [("topic", "ckd_diabetes"), ("faq", "repeat_uacr"), ("cpm", "ckd_stage")]:
    approve(kb, kind, cid)
    gov.append(["dr_a then dr_b", f"review and approve {kind}:{cid}", "ok"])
out["governance"] = gov
out["revisions"] = store.q(
    "MATCH (:FAQ {id:'staging'})-[:HAS_REVISION]->(r:Revision) RETURN r.version AS v, r.by AS by, "
    "r.from_status AS frm, r.to_status AS to ORDER BY r.at LIMIT 10"
)
kb.register_clinician("np_1", "nurse practitioner")
phase(4, "Answer clinicians' questions from approved content")
out["kb_answers"] = []
for q in (
    "How is chronic kidney disease staged?",
    "Why repeat an abnormal urine albumin result?",
    "Dose of amoxicillin for otitis media?",
):
    r = timed("kb_ask", kb.ask, q, "np_1")
    out["kb_answers"].append({"q": q, **r})
out["topic"] = kb.topic("ckd_diabetes")

# ---- care model on real records ---------------------------------------------------------------------
phase(5, "Run the care model on the patient's records")
out["cpm_graph"] = kb.cpm_graph("ckd_stage")
out["cpm_run"] = timed("run_cpm", kb.run_cpm, "ckd_stage", "pat", "np_1")
out["cpm_mermaid"] = kb.export_cpm("ckd_stage", "mermaid")

# ---- alerts ---------------------------------------------------------------------------------------------
phase(6, "Check critical results, then add a new potassium result")
out["alerts_before"] = kb.check_critical("pat")
add_observation(store, "pat", "potassium", 6.3, "mmol/L", "2026-04-01")
out["alerts_after"] = kb.check_critical("pat")

# ---- layered reasoning with proofs ------------------------------------------------------------------------
phase(7, "Reason in layers and check every proof")
res = timed("reason_full", decide, store, "pat", kb, cpms=["ckd_stage"], lean_dir=tmp / "proofs")
out["reasoning"] = {
    k: res[k] for k in ("layers", "proofs_checked", "deterministic", "partitions", "base_facts", "lean")
}
out["lean_excerpt"] = (tmp / "proofs" / "decision_pat.lean").read_text()

# ---- scenario grid: the same pipeline on other lab values (not traced: 18 extra runs) -------------------------
_off = _tracer.set(None)
rb = RuleBase.load(extra=compile_cpm(kb, "ckd_stage"))
grid = []
for e in (95, 72, 52, 38, 22, 10):
    for u in (12, 45, 450):
        base = [("latest", "egfr", e * 1000), ("latest", "uacr", u * 1000), ("cpm_active", "ckd_stage")]
        t = time.perf_counter()
        facts = evaluate(rb, base)
        ms = round((time.perf_counter() - t) * 1000, 2)
        reach = sorted(f[2] for f in facts if f[0] == "reach")
        stage = next(f for f in facts if f[0] == "ckd_stage")
        grid.append(
            {
                "egfr": e,
                "uacr": u,
                "stage": f"{stage[1]} {stage[2]}",
                "path": reach,
                "ms": ms,
                "proof": tree(facts[stage]),
            }
        )
out["grid"] = grid
out["partitions_all"] = [check_partition(g) for g in partitions(rb)]
_tracer.reset(_off)

# ---- ontology ------------------------------------------------------------------------------------------------
phase(8, "Validate the graph against the upper ontology")
up = Upper()
up.install(store, packs)
out["ontology"] = timed("ontology_validate", up.validate, store)
out["ontology_classes"] = up.parent
out["ontology_counts"] = {}
for r in store.q("MATCH (n) RETURN labels(n) AS ls, count(*) AS n LIMIT 1000"):
    for c in up.classes_of(r["ls"])[:1]:
        top = [c] + up.ancestors(c)
        key = next(
            (
                x
                for x in (
                    "Agent",
                    "Quality",
                    "Disposition",
                    "Datum",
                    "KnowledgeArtifact",
                    "PlanSpecification",
                    "OntologyArtifact",
                    "Bookkeeping",
                    "InformationArtifact",
                    "Variable",
                    "Event",
                    "Act",
                )
                if x in top
            ),
            c,
        )
        out["ontology_counts"][key] = out["ontology_counts"].get(key, 0) + r["n"]

# ---- causal and decision ---------------------------------------------------------------------------------------
phase(9, "Causal identification and a decision analysis")
g = CausalGraph.from_store(store, "health")
out["causal"] = {
    "identify": g.identify("sbp", "egfr"),
    "what_moves": store.downstream("ace_arb"),
    "edges": store.causal_edges("health"),
}
spec = {
    "question": "Pay extra on the credit card or refinance the car loan first?",
    "scenarios": [
        {"name": "rates_rise", "p": 0.4, "source": "my guess"},
        {"name": "rates_flat", "p": 0.6, "source": "my guess"},
    ],
    "options": [
        {"name": "extra_on_card", "payoffs": {"rates_rise": 900, "rates_flat": 700}},
        {"name": "refinance_car", "payoffs": {"rates_rise": 300, "rates_flat": 850}},
    ],
}
out["decision"] = analyze(spec)
out["decision_spec"] = spec

# ---- agent session: scripted model turns, real tool execution ---------------------------------------------------
phase(10, "Agent sessions with recorded tool calls")


class Scripted:
    def __init__(self, turns):
        self.turns = list(turns)

    def chat(self, model, messages, tools):
        return self.turns.pop(0)


def call(n, **a):
    return {"function": {"name": n, "arguments": a}}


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
            call(
                "read_cypher",
                cypher="MATCH (:Subject {name:$me})-[:HAS_CONCERN]->(c:ConcernType) RETURN c.label AS condition ORDER BY condition LIMIT 10",
            ),
        ],
    },
    {"role": "assistant", "content": "", "tool_calls": [call("read_cypher", cypher="MATCH (n) DETACH DELETE n")]},
    {
        "role": "assistant",
        "content": "Your eGFR went from 58 to 52 between 2025-09-01 and 2026-03-02. With UACR 45 the care model "
        "ends at moderately increased albuminuria; the approved FAQ says staging uses both eGFR and UACR.",
    },
]
agent = ToolAgent(store, Scripted(turns), "medgemma2-e4b (scripted turns)", kb=kb)
ans = timed("agent_session", agent.ask, "Where do my kidney results put me?", "pat", "health")
out["agent"] = {
    "answer": ans.text,
    "outcome": ans.outcome,
    "calls": store.q(
        "MATCH (s:Session)-[h:HAS_CALL]->(c:ToolCall) OPTIONAL MATCH (c)-[:TOUCHED]->(x) "
        "RETURN c.seq AS seq, c.name AS name, c.status AS status, c.error AS error, count(x) AS touched ORDER BY seq LIMIT 20"
    ),
}
liar = ToolAgent(
    store,
    Scripted(
        [
            {"role": "assistant", "content": "", "tool_calls": [call("get_trend", measure="egfr")]},
            {"role": "assistant", "content": "Your eGFR is 61, which is normal."},
        ]
    ),
    "scripted",
    kb=kb,
)
bad = liar.ask("What's my eGFR?", "pat", "health")
out["agent_ungrounded"] = {
    "draft": "Your eGFR is 61, which is normal.",
    "outcome": bad.outcome,
    "unsupported": bad.unsupported_numbers,
}
PH["cm"].__exit__(None, None, None)
_ctx.__exit__(None, None, None)
out["graph_size"] = store.one("MATCH (n) RETURN count(n) AS nodes")["nodes"]
out["timings_ms"] = T
sys.path.insert(0, str(ROOT / "examples"))
from export_trace import build_trace  # noqa: E402

out["trace"] = build_trace(store, kb, TR, tmp, out)
TR.persist(store)
out["ontology_final"] = Upper().validate(store)
store.close()
out["file_bytes"] = (tmp / "demo.rl").stat().st_size

tests = subprocess.run(
    [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", str(ROOT / "tests")],
    capture_output=True,
    text=True,
    cwd=ROOT,
    env={"PYTHONPATH": str(ROOT), "PATH": "/usr/bin:/bin"},
)
out["tests"] = tests.stdout.strip().splitlines()[-1]
Path(sys.argv[1] if len(sys.argv) > 1 else ROOT / "examples" / "site" / "data.json").write_text(
    json.dumps(out, indent=1, default=str)
)
print("ok", out["tests"], T)
