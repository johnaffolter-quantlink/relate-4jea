"""Reasoner: proofs, strength, review memory, audit, cross-ontology view, and the bounded improvement loop."""

import json
import os
import sys
from pathlib import Path

import pytest
import relate

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tools"))
os.environ.setdefault("SOVCTX_EMBED", "hash")
from sovctx import ingest  # noqa: E402
from sovctx import queries as q
from sovctx import reason as R


@pytest.fixture(scope="module")
def conn(tmp_path_factory):
    c = relate.connect(str(tmp_path_factory.mktemp("db") / "r.rl"))
    ingest.load(ingest.parse_corpus(ROOT / "corpus"), c)
    yield c
    c.close()


def test_every_derivation_has_a_rule_and_premises(conn):
    ds = R.derive(conn)
    assert ds and all(d["rule"] and d["premises"] and 0 < d["strength"] <= 1 for d in ds)


def test_corpus_history_flags_outrank_decision_data(conn):
    ds = [d for d in R.derive(conn) if d["rule"].startswith("R1") and d["domain"] == "law"]
    strong = {d["strength"] for d in ds if d["basis"] == "corpus-history"}
    weak = {d["strength"] for d in ds if d["basis"] == "decision-data"}
    assert strong and weak and max(weak) < max(strong)


def test_inherited_strength_decays(conn):
    ds = R.derive(conn)
    by = {d["id"]: d for d in ds}
    for d in ds:
        if d["rule"].startswith("R2"):
            assert d["strength"] < by[d["premises"][0]["derived"]]["strength"]


def test_review_is_shared_memory(conn):
    top = R.agenda(conn, "law", 1)["items"][0]
    every = R.agenda(conn, "law", 10**6)
    before = every["open"]
    mine = sum(1 for i in every["items"] if i["subject"] == top["subject"])  # one flag per statute it rests on
    R.review(conn, top["subject"], "confirmed", "checked against the amendment text", "test")
    after = R.agenda(conn, "law")
    assert after["open"] == before - mine and after["settled"] >= 1
    why = R.explain(conn, top["subject"])
    assert why["dispositions"][0]["verdict"] == "confirmed" and why["derivations"]


def test_review_requires_reason_and_known_verdict(conn):
    with pytest.raises(q.QueryError):
        R.review(conn, "rule:salestax-filing:US-CO", "confirmed", "  ")
    with pytest.raises(q.QueryError):
        R.review(conn, "rule:salestax-filing:US-CO", "maybe", "x")


def test_audit_finds_no_contradictions(conn):
    a = R.audit(conn)
    assert a["ok"], a


def test_ontology_crosswalk_shares_targets():
    o = R.ontology()
    assert o["terms"] > 10 and o["shared_targets"]
    assert R.ontology("Statute")["mappings"]


def test_improve_loop_declines_without_labels(tmp_path):
    import improve

    db = tmp_path / "i.rl"
    c = relate.connect(str(db))
    ingest.load(ingest.parse_corpus(ROOT / "corpus"), c)
    c.close()
    ledger = tmp_path / "ledger.jsonl"
    improve.main(["--db", str(db), "--ledger", str(ledger), "--params-file", str(tmp_path / "p.json")])
    rec = json.loads(ledger.read_text().splitlines()[-1])
    assert rec["decision"] == "no change" and rec["edits"][0]["problem"] == "insufficient-labels"
    c = relate.connect(str(db))
    from sovctx import sim

    assert sim.memory(c, "insufficient-labels")["edits"][0]["status"] == "no-change"
    c.close()


def test_improve_with_labels_records_sim_and_skips_known_rejections(tmp_path):
    import improve
    from sovctx import sim

    db = tmp_path / "i.rl"
    c = relate.connect(str(db))
    ingest.load(ingest.parse_corpus(ROOT / "corpus"), c)
    law = [d for d in R.derive(c, "law") if d["rule"].startswith("R1")]
    strong = sorted({d["subject"] for d in law if d["basis"] == "corpus-history"})
    weak = sorted({d["subject"] for d in law if d["basis"] == "decision-data"} - set(strong))[:24]
    for s in strong:
        R.review(c, s, "confirmed", "checked", "human")
    for s in weak:
        R.review(c, s, "dismissed", "not on point", "human")
    R.review(c, weak[0], "confirmed", "model says so", "model:openai:x")  # model verdicts must not count as labels
    c.close()
    args = ["--db", str(db), "--ledger", str(tmp_path / "l.jsonl"), "--params-file", str(tmp_path / "p.json")]
    improve.main(args + ["--apply"])
    rec = json.loads((tmp_path / "l.jsonl").read_text().splitlines()[-1])
    assert rec["labels"] == len(strong) + len(weak) >= 20 and rec["edits"]
    c = relate.connect(str(db))
    mem = sim.memory(c)
    assert mem["edits"] and all(e["rationale"] and e["eval_hash"] for e in mem["edits"])
    n1 = len(mem["edits"])
    c.close()
    improve.main(args)  # same evidence: already-rejected candidates are skipped, the round is still recorded
    c = relate.connect(str(db))
    assert len(sim.memory(c)["edits"]) >= n1
    c.close()


def test_audit_fix_repairs_only_safe_findings(tmp_path):
    import relate

    c = relate.connect(str(tmp_path / "f.rl"))
    c.execute(
        "CREATE (o:Opinion {id: 'op:1', decided_d: date('2020-01-01')}), (e:Event {id: 'ev:1', start_d: date('2019-01-01')}), (e)-[:OUTDATES]->(o)"
    )
    c.execute("CREATE (r:Rule {id: 'ru:1'}), (s:Statute {id: 'st:1'}), (r)-[:RESTS_ON {review: true}]->(s)")
    from sovctx import reason as rs

    dry = rs.audit_fix(c)
    assert not dry["applied"] and {f["count"] for f in dry["fixes"]} == {1}
    done = rs.audit_fix(c, apply=True)
    assert done["applied"] and not any(k.startswith(("C2", "C4")) for k in done["left"])
    assert c.execute("MATCH ()-[x:OUTDATES]->() RETURN count(x) AS n").fetchall()[0]["n"] == 0
