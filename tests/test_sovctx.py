import os
import sys
from pathlib import Path

import pytest
import relate

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from sovctx import ingest  # noqa: E402
from sovctx import queries as q
from sovctx.cli import main  # noqa: E402

os.environ.setdefault("SOVCTX_EMBED", "hash")  # fast, offline; the committed store uses bge-small
CORPUS = Path(__file__).resolve().parents[1] / "corpus"


@pytest.fixture(scope="module")
def conn(tmp_path_factory):
    db = tmp_path_factory.mktemp("db") / "t.rl"
    c = relate.connect(str(db))
    ingest.load(ingest.parse_corpus(CORPUS), c)
    yield c
    c.close()


def test_deterministic_parse():
    a, b = ingest.parse_corpus(CORPUS), ingest.parse_corpus(CORPUS)
    assert len(a.nodes) == len(b.nodes) and len(a.edges) == len(b.edges) > 0


def test_uses_edge_from_body():
    g = ingest.parse_corpus(CORPUS)
    assert ("decl:ProofDemo.dense_comm", "USES", "decl:ProofDemo.dense_swap") in {(s, r, d) for s, r, d, _ in g.edges}


def test_impact_reaches_claims(conn):
    out = q.impact(conn, "decl:ProofDemo.total_split")
    assert {r["id"] for r in out["claims_at_risk"]["rows"]} >= {"claim:proofdemo:eq3_8"}


def test_proof_trace_has_axioms(conn):
    out = q.proof(conn, "claim:costlemmas:H-C2")
    assert out["proved_by"]["rows"] and {a["axiom"] for a in out["axioms"]["rows"]} <= ingest.STD_AXIOMS


def test_stale_lists_unproved(conn):
    ids = {r["id"] for r in q.stale(conn)["claims_not_proved"]["rows"]}
    assert "claim:proofdemo:thm2" in ids


def test_rights_blocks_unknown_basis(conn):
    assert "BLOCKED" in q.rights(conn)["rows"][0]["verdict"]


def test_limit_truncates(conn):
    out = q.run(conn, "MATCH (n:Decl) RETURN n.id AS id", limit=3)
    assert out["truncated"] and len(out["rows"]) == 3


def test_readonly_guard(conn):
    with pytest.raises(q.QueryError) as e:
        q.cypher(conn, "MATCH (n) DETACH DELETE n")
    assert e.value.code == 6 and "--write" in e.value.hint


def test_remember_recall_and_bad_id(conn):
    q.remember(conn, "claim:proofdemo:eq1", "checked by agent", "tester")
    assert q.recall(conn, "claim:proofdemo:eq1")["rows"][0]["text"] == "checked by agent"
    with pytest.raises(q.QueryError) as e:
        q.remember(conn, "claim:proofdemo:nope", "x")
    assert "Close matches" in e.value.hint


def test_dangling_claim_detected(tmp_path):
    proj = tmp_path / "corpus" / "p"
    proj.mkdir(parents=True)
    (proj / "claims.yaml").write_text("claims:\n  - {id: c1, text: t, status: proved, lean: [Foo.missing]}\n")
    c = relate.connect(str(tmp_path / "d.rl"))
    ingest.load(ingest.parse_corpus(tmp_path / "corpus"), c)
    out = q.stale(c)
    assert out["dangling_claims"]["rows"][0]["id"] == "claim:p:c1"
    c.close()


def test_cli_exit_codes(capsys):
    assert main(["cypher", "MATCH (n) DELETE n"]) == 6


def test_vector_search_finds_breakeven(conn):
    ids = [r["id"] for r in q.search(conn, "break-even cached cost", "claim", 3)["rows"]]
    assert "claim:costlemmas:H-C2" in ids


def test_hybrid_returns_graph_counts(conn):
    r = q.hybrid(conn, "dense part symmetric in its arguments", 1)["rows"][0]
    assert r["project"] == "proj:proofdemo" and r["proving_decls"] >= 1


def test_search_bad_kind(conn):
    with pytest.raises(q.QueryError):
        q.search(conn, "x", "nope")


def test_mcp_roundtrip(tmp_path):
    import shutil

    from sovctx import mcp_server

    db = tmp_path / "m.rl"
    shutil.copy(Path(__file__).resolve().parents[1] / "store" / "sovctx.rl", db)
    assert len(mcp_server.handle({"method": "tools/list", "id": 1}, db)["tools"]) >= 10
    r = mcp_server.handle(
        {
            "method": "tools/call",
            "id": 2,
            "params": {"name": "sovctx_cypher", "arguments": {"statement": "MATCH (n) DELETE n"}},
        },
        db,
    )
    assert r["isError"] and "--write" in r["content"][0]["text"]
    r = mcp_server.handle({"method": "tools/call", "id": 3, "params": {"name": "sovctx_summary", "arguments": {}}}, db)
    assert "Decl" in r["content"][0]["text"]


def test_multi_agent_no_lost_writes():
    from sovctx import agents_demo

    assert agents_demo.main(["--agents", "4", "--notes", "3"]) == 0


def test_explain_and_blast(conn):
    assert q.explain(conn, "claim:proofdemo:eq3_8")["rows"]
    assert q.blast(conn)["rows"][0]["dependents"] >= q.blast(conn)["rows"][-1]["dependents"]


def test_propagate_stale_is_transactional(tmp_path):
    import shutil

    db = tmp_path / "s.rl"
    shutil.copy(Path(__file__).resolve().parents[1] / "store" / "sovctx.rl", db)
    c = relate.connect(str(db))
    out = q.propagate_stale(c, "decl:ProofDemo.total_split")
    assert "claim:proofdemo:thm1" in out["marked_stale"]
    assert q.recall(c, "claim:proofdemo:thm1")["rows"]
    with pytest.raises(q.QueryError):
        q.propagate_stale(c, "decl:nope")
    c.close()


def test_neo4j_export(conn, tmp_path):
    out = q.neo4j_cypher(conn, tmp_path / "x.cypher")
    assert out["statements"] > 1000 and "CREATE (:Claim" in (tmp_path / "x.cypher").read_text()


def test_domains_present(conn):
    got = {r["domain"] for r in q.domains(conn)["rows"]}
    assert got >= {"assurance", "law", "finance", "health"}


def test_law_stale_edge_has_reason(conn):
    rows = q.at_risk(conn, "law", 5)["directly_stale"]["rows"]
    assert rows and "amended" in rows[0]["why"]


def test_health_chain_two_hops(conn):
    rows = q.at_risk(conn, "health", 50)["resting_on_stale"]["rows"]
    assert any(r["label"] == "OrderSet" and r["hops"] == 2 for r in rows)


def test_cross_domain_dependents(conn):
    doms = {r["domain"] for r in q.dependents(conn, "statute:Tex. Tax Code § 151.051")["rows"]}
    assert {"finance", "law"} <= doms


def test_health_is_synthetic(conn):
    r = q.run(
        conn,
        "MATCH (n) WHERE n.domain = 'health' AND labels(n)[0] <> 'IcdCode' AND n.synthetic <> true RETURN count(n) AS n",
    )
    assert r["rows"][0]["n"] == 0
