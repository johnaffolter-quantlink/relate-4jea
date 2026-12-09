import copy
from pathlib import Path

import pytest
from conftest import build
from localguide.kb import KnowledgeBase
from localguide.ontology import Upper
from localguide.reasoning import (
    Guard,
    Proof,
    Rule,
    RuleBase,
    RuleBaseError,
    check_partition,
    check_proof,
    compile_cpm,
    decide,
    evaluate,
    partitions,
)

DEMO = Path(__file__).parents[1] / "content" / "demo_kb.yaml"


@pytest.fixture
def world():
    store, guide, *_ = build()
    kb = KnowledgeBase(store, guide.embedder)
    kb.load(DEMO, author="dr_a")
    for kind, cid in [("topic", "ckd_diabetes"), ("cpm", "ckd_stage")]:
        kb.transition(kind, cid, "in_review", by="dr_a")
        kb.transition(kind, cid, "approved", by="dr_b")
    return store, kb


def test_layers_and_conclusions(world, tmp_path):
    store, kb = world
    r = decide(store, "pat", kb, cpms=["ckd_stage"], lean_dir=tmp_path)
    facts = {x["fact"] for v in r["layers"].values() for x in v}
    assert "egfr_cat(G3a)" in facts and "uacr_cat(A2)" in facts  # layer 1 (eGFR 52, UACR 45)
    assert "ckd_stage(G3a, A2)" in facts  # layer 2
    assert "reach(ckd_stage, mid_a)" in facts  # layer 4: compiled care model
    assert "out_of_range(potassium, high)" in facts  # 5.1 > 5.0
    assert "discuss_with_clinician(potassium)" in facts  # layer 3: shared by CKD and HTN
    assert r["proofs_checked"] == sum(len(v) for v in r["layers"].values())
    assert r["deterministic"]


def test_every_partition_is_exhaustive_and_exclusive(world):
    store, kb = world
    rb = RuleBase.load(extra=compile_cpm(kb, "ckd_stage"))
    res = {
        tuple(x["key"][:2]) if x["key"][0] != "cpm" else tuple(x["key"]): x
        for x in map(check_partition, partitions(rb))
    }
    assert res[("egfr_cat", ("latest", "egfr"))]["exhaustive"]
    assert all(x["exhaustive"] and x["exclusive"] for x in res.values())
    assert ("cpm", "ckd_stage", "a_check") in res


def test_partition_checker_finds_gaps_and_overlaps():
    gap = RuleBase(
        [
            Rule("a", 1, ("c", "x"), (("latest", "m", "?V"),), (Guard.parse("?V < 30"),)),
            Rule("b", 1, ("c", "y"), (("latest", "m", "?V"),), (Guard.parse("?V > 30"),)),
        ],
        ["c"],
    )
    r = check_partition(partitions(gap)[0])
    assert not r["exhaustive"] and r["gap_example"] == 30
    over = RuleBase(
        [
            Rule("a", 1, ("c", "x"), (("latest", "m", "?V"),), (Guard.parse("?V <= 30"),)),
            Rule("b", 1, ("c", "y"), (("latest", "m", "?V"),), (Guard.parse("?V >= 30"),)),
        ],
        ["c"],
    )
    assert not check_partition(partitions(over)[0])["exclusive"]


def test_functional_violation_is_an_error():
    rb = RuleBase(
        [
            Rule("a", 1, ("c", "x"), (("n", "?V"),), (Guard.parse("?V >= 0"),)),
            Rule("b", 1, ("c", "y"), (("n", "?V"),), (Guard.parse("?V >= 0"),)),
        ],
        ["c"],
    )
    with pytest.raises(RuleBaseError, match="functional"):
        evaluate(rb, [("n", 5000)])


def test_stratification_and_safety_enforced():
    with pytest.raises(RuleBaseError, match="stratified"):
        RuleBase([Rule("a", 1, ("p", "?X"), (("q", "?X"),)), Rule("b", 2, ("q", "?X"), (("r", "?X"),))])
    with pytest.raises(RuleBaseError, match="unsafe"):
        RuleBase([Rule("a", 1, ("p", "?X", "?Y"), (("q", "?X"),))])


def test_checker_rejects_tampered_proofs(world):
    store, kb = world
    rb = RuleBase.load()
    base = [("latest", "egfr", 52000), ("latest", "uacr", 45000)]
    facts = evaluate(rb, base)
    p = facts[("ckd_stage", "G3a", "A2")]
    check_proof(p, rb, set(base))
    bad = copy.deepcopy(p)
    bad.fact = ("ckd_stage", "G1", "A2")
    with pytest.raises(AssertionError):
        check_proof(bad, rb, set(base))
    bad = copy.deepcopy(p)
    bad.premises[0].premises[0].fact = ("latest", "egfr", 95000)
    with pytest.raises(AssertionError):  # changed input no longer satisfies the guard
        check_proof(bad, rb, set(base))
    forged = Proof(("egfr_cat", "G1"), "egfr_g1", {"?V": 95000}, [Proof(("latest", "egfr", 95000), "base:0")])
    with pytest.raises(AssertionError, match="not a base fact"):
        check_proof(forged, rb, set(base))


def test_deterministic_and_order_independent():
    rb = RuleBase.load()
    base = [
        ("latest", "egfr", 52000),
        ("latest", "uacr", 45000),
        ("latest_ranged", "potassium", 5100, 3500, 5000),
        ("shared_measure", "potassium"),
    ]
    a = {f: p.to_dict() for f, p in evaluate(rb, base).items()}
    b = {f: p.to_dict() for f, p in evaluate(rb, list(reversed(base))).items()}
    assert a == b


def test_lean_export_shape(world, tmp_path):
    store, kb = world
    r = decide(store, "pat", kb, cpms=["ckd_stage"], lean_dir=tmp_path, persist=False)
    text = Path(r["lean_file"]).read_text()
    assert "inductive Derives : Atom → Prop where" in text
    assert "theorem exhaustive_egfr_cat" in text and ":= by omega" in text
    assert "Derives.r_ckd_stage" in text and "sorry" not in text and "axiom" not in text
    assert r["lean"]["checked"] in (True, False)
    if r["lean"]["checked"]:
        assert r["lean"]["ok"], r["lean"]["output"]


def test_conclusions_persisted_with_provenance(world):
    store, kb = world
    decide(store, "pat", kb, cpms=["ckd_stage"])
    row = store.one(
        "MATCH (c:Conclusion {fact:'ckd_stage(G3a, A2)'})-[:DERIVED_FROM]->(o:Observation) "
        "RETURN c.layer AS layer, c.checked AS ok, count(o) AS n"
    )
    assert row == {"layer": 2, "ok": True, "n": 2}


def test_upper_ontology_validates_whole_graph(world):
    store, kb = world
    up = Upper()
    up.install(
        store,
        {
            p: __import__("yaml").safe_load(open(f))
            for p, f in (
                (Path(f).stem, f) for f in sorted((Path(__file__).parents[1] / "localguide" / "packs").glob("*.yaml"))
            )
        },
    )
    decide(store, "pat", kb, cpms=["ckd_stage"])
    v = up.validate(store)
    assert v["ok"], v
    assert "lg:upper" in v["ontologies"] and "lg:health" in v["ontologies"]


def test_ontology_validation_catches_violations(world):
    store, _ = world
    up = Upper()
    store.q("CREATE (:Mystery)")
    store.q("MATCH (s:Subject {name:'pat'}), (m:Measure {id:'egfr'}) CREATE (m)-[:HAS_OBS]->(s)")  # wrong direction
    v = up.validate(store)
    assert "Mystery" in v["unmapped_labels"]
    assert any(d["relation"] == "HAS_OBS" for d in v["domain_range"])


def test_ontology_lean_export():
    text = Upper().to_lean()
    assert "inductive UClass where" in text and "theorem disjoint_0" in text and "by decide" in text
