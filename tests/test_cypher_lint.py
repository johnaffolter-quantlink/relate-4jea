"""tools/cypher_lint.py: the repo's own Cypher passes under relate-db EXPLAIN, and each check fires on a known-bad statement."""

import shutil
import sys
from pathlib import Path

import pytest
import relate

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import cypher_lint as L  # noqa: E402


@pytest.fixture()
def mem():
    c = relate.connect(":memory:")
    c.execute("CREATE (:Statute {id: 's', canon: 'x'})-[:AMENDS_X]->(:Event {id: 'e'})").fetchall()
    yield c
    c.close()


def codes(mem, text, kind="static"):
    return [(f.severity, f.code) for f in L.lint([L.Stmt("t.py", 1, text, kind)], mem, known=set())]


def test_clean_statement_has_no_findings(mem):
    assert not [
        c
        for c in codes(mem, "MATCH (s:Statute {id: $i}) RETURN s.canon AS canon")
        if c[0] in {"error", "deprecated", "perf"}
    ]


def test_parse_error(mem):
    assert ("error", "PARSE") in codes(mem, "MATCH (n RETURN n")


def test_apoc_and_gds(mem):
    out = codes(mem, "MATCH (n:Statute) RETURN apoc.text.join([n.id], ',') AS j")
    assert ("error", "APOC_GDS") in out and ("error", "PARSE") in out
    assert ("error", "APOC_GDS") in codes(mem, "CALL gds.pageRank.stream('g') YIELD nodeId RETURN nodeId")


def test_use_other_namespace(mem):
    assert ("error", "USE_NAMESPACE") in codes(mem, "USE foo MATCH (n:Statute) RETURN n")
    assert ("error", "USE_NAMESPACE") not in codes(mem, "USE neo4j MATCH (n:Statute) RETURN n")


def test_deprecations(mem):
    assert ("deprecated", "01N01") in codes(mem, "MATCH (n:Statute) RETURN id(n) AS i")
    out = codes(mem, "CALL db.index.vector.queryNodes('i', 3, [1.0]) YIELD node RETURN node")
    assert ("deprecated", "DB_INDEX_PROC") in out


def test_cartesian_and_missing_index(mem):
    assert ("perf", "03N90") in codes(mem, "MATCH (a:Statute), (b:Event) RETURN a, b")
    # label size 1 is below SMALL_LABEL: the notification is advisory
    assert ("info", "03C91") in codes(mem, "MATCH (s:Statute {canon: $c}) RETURN s")


def test_unknown_name_is_error_unless_created_somewhere(mem):
    assert ("error", "01N50") in codes(mem, "MATCH (n:Nope) RETURN n")
    got = L.lint([L.Stmt("t.py", 1, "MATCH (n:Nope) RETURN n")], mem, known={"Nope"})
    assert [f.severity for f in got] == ["info"]


def test_dynamic_placeholders_get_stand_ins(mem):
    s = L.Stmt("t.py", 1, "MATCH (a:Statute)-[:AMENDS_X]->(b:Event) \x00 RETURN a.id AS i", "dynamic")
    assert not [f for f in L.lint([s], mem) if f.severity in {"error", "dynamic"}]


def test_extraction_skips_prose_and_fragments(tmp_path):
    (tmp_path / "m.py").write_text(
        '"""MATCH (n) RETURN n in a docstring is not a statement."""\n'
        'HINT = "create one with `sovctx fork --out PATH`"\n'
        'assert "CREATE (:Claim" in text\n'
        'MSG = "return a smaller summary (counts, top-k, ids only)"\n'
        'Q = "MATCH (n:Statute) " + "RETURN n.id AS id"\n'
        'F = f"MATCH (n:{label}) RETURN n"\n'
    )
    (tmp_path / "d.md").write_text("```cypher\nMATCH (n:Statute) RETURN n LIMIT 1\n```\n")
    texts = [s.text for s in L.collect(tmp_path)]
    assert "MATCH (n:Statute) RETURN n.id AS id" in texts
    assert any(t.startswith("MATCH (n:\x00)") for t in texts)
    assert "MATCH (n:Statute) RETURN n LIMIT 1" in texts
    assert len(texts) == 3


def test_repo_cypher_is_clean(tmp_path):
    """Every statement in src, tests, tools, packs, the WASM page and the docs plans without errors, deprecations or unallowed perf notes."""
    store = ROOT / "store" / "sovctx.rl"
    if not store.exists():
        pytest.skip("committed store not present")
    scratch = tmp_path / "s.rl"
    shutil.copyfile(store, scratch)
    rc = L.main(["--root", str(ROOT), "--db", str(scratch), "--strict"])
    assert rc == 0


def test_style_findings(mem):
    out = codes(mem, "MATCH (s:Statute)-[:amends_x]->(e:Event) RETURN s")
    assert ("info", "STYLE_REL") in out
    dyn = L.Stmt("t.py", 1, "MATCH (s:Statute {id: '\x00'}) RETURN s", "dynamic")
    assert ("info", "STYLE_PARAM") in [(f.severity, f.code) for f in L.lint([dyn], mem, known=set())]


def test_report_formats(mem):
    findings = L.lint([L.Stmt("t.py", 3, "MATCH (n RETURN n")], mem, known=set())
    report = {"relate": "x", "statements": 1, "counts": {"error": 1}, "findings": [L.asdict(f) for f in findings]}
    assert "ERRORS (1)" in L.render_text(report, False)
    md = L.render_markdown(report, False)
    assert "| `t.py:3` | PARSE |" in md and md.startswith("# Cypher lint")


def test_template_placeholders_are_planned_with_stand_ins(tmp_path):
    (tmp_path / "t.py").write_text(
        'Q = "MATCH (a:Event) ((x)-[:NEXT]->(y)){2,{{steps}}} (z:Event) RETURN z.at AS at"\n'
    )
    stmts = L.collect(tmp_path)
    assert len(stmts) == 1 and stmts[0].kind == "dynamic"
    c = relate.connect(":memory:")
    c.execute("CREATE (:Event {id: 'e'})").fetchall()
    assert not [f for f in L.lint(stmts, c, known={"Event", "NEXT"}) if f.severity in {"error", "dynamic"}]
