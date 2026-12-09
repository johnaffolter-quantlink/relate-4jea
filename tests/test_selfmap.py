import subprocess
import textwrap
from pathlib import Path

import pytest

relate = pytest.importorskip("relate")
from sovctx import selfmap  # noqa: E402


def w(root: Path, rel: str, text: str) -> None:
    (root / rel).parent.mkdir(parents=True, exist_ok=True)
    (root / rel).write_text(textwrap.dedent(text))


@pytest.fixture()
def repo(tmp_path):
    r = tmp_path / "r"
    w(r, "src/sovctx/__init__.py", "")
    w(r, "src/sovctx/core.py", '"""Core rules engine."""\nfrom sovctx import util\n')
    w(r, "src/sovctx/util.py", '"""Helpers."""\n')
    w(r, "src/sovctx/lonely.py", '"""Nobody tests me."""\n' + "x = 1\n" * 50)
    w(r, "tests/test_core.py", "from sovctx import core\n")
    w(r, "tools/orphan.py", '"""Runs nowhere."""\n')
    w(r, "tools/used.py", '"""Runs from make."""\n')
    w(r, "Makefile", "bench:\n\tpython3 tools/used.py\n")
    w(r, "docs/MAP.md", "intro\n- tests: 12\n- packs: 1\n")
    w(
        r,
        "README.md",
        "We have 99 tests and 5 packs. See `src/sovctx/core.py` and `src/sovctx/gone.py` and `make nope`.\n",
    )
    w(r, "packs/p1/pack.json", '{"id": "p1", "claim": "demo"}')
    w(
        r,
        "page_slots/law.json",
        '{"pages": [{"id": "law-home", "route": "#law", "kind": "hub", "hero": {"title": "Check a RESTS_ON link, a QPP flag and an 8-K"}, "sections": []}]}',
    )
    w(r, "ontology/glossary.json", '{"RESTS_ON": "x"}')
    w(r, "openspec/changes/c1/specs/s/spec.md", "Requirement for util.py behavior\n")
    w(r, "openspec/changes/c2/specs/t/spec.md", "Requirement nobody builds\n")
    return r


def test_scan_labels_and_edges(repo):
    nodes, edges, st = selfmap.scan(repo)
    ids = {n["id"] for n in nodes}
    assert (
        "module:src/sovctx/core.py" in ids
        and "test:tests/test_core.py" in ids
        and "pack:p1" in ids
        and "page:law-home" in ids
        and "make:bench" in ids
    )
    et = {(e["src"], e["type"], e["dst"]) for e in edges}
    assert ("module:src/sovctx/core.py", "IMPORTS", "module:src/sovctx/util.py") in et
    assert ("test:tests/test_core.py", "TESTS", "module:src/sovctx/core.py") in et
    assert ("doc:README.md", "DOCUMENTS", "module:src/sovctx/core.py") in et
    assert ("make:bench", "RUNS", "tool:tools/used.py") in et
    assert any(t == "IMPLEMENTS_SPEC" and d.startswith("spec:openspec/changes/c1") for _, t, d in et)


def test_scan_is_deterministic(repo):
    a = selfmap.scan(repo)
    b = selfmap.scan(repo)
    assert a[0] == b[0] and a[1] == b[1]


def test_queries_find_the_planted_gaps(repo, tmp_path):
    res = selfmap.run(repo, git=False, db=str(tmp_path / "s.rl"), n=20)
    assert res["checks"]["untested_modules"] >= 2  # lonely, util is imported by core but not tested directly
    nodes, edges, _ = selfmap.scan(repo)
    conn = relate.connect(str(tmp_path / "t.rl"))
    selfmap.load(conn, nodes, edges)
    q = selfmap.run_queries(conn, 20)
    assert "module:src/sovctx/lonely.py" in [r["id"] for r in q["untested_modules"]["rows"]]
    assert "module:src/sovctx/core.py" not in [r["id"] for r in q["untested_modules"]["rows"]]
    assert [r["id"] for r in q["orphan_tools"]["rows"]] == ["tool:tools/orphan.py"]
    assert [r["id"] for r in q["specs_without_implementation"]["rows"]] == ["spec:openspec/changes/c2/specs/t/spec.md"]
    dead = {r["id"]: r["dead"] for r in q["docs_with_dead_references"]["rows"]}
    assert "src/sovctx/gone.py" in dead["doc:README.md"] and "make nope" in dead["doc:README.md"]
    assert q["pages_missing_glossary_terms"]["rows"][0]["missing"] == ["QPP"]
    conn.close()


def test_drift_uses_facts_block(repo):
    nodes, _, _ = selfmap.scan(repo)
    d = selfmap.drift(repo, nodes)
    got = {x["says"]: x["facts"] for x in d}
    assert got == {"99 tests": 12, "5 packs": 1}  # tests from the Facts block, packs from directories with a pack.json


def test_glossary_gap(repo):
    nodes, _, _ = selfmap.scan(repo)
    pg = next(n for n in nodes if n["id"] == "page:law-home")
    assert pg["glossary_missing"] == ["QPP"]  # RESTS_ON is defined; 8-K is a form id, not jargon


def test_ask_names_module_and_reports_its_tests(repo, tmp_path):
    res = selfmap.run(repo, ask_q="who imports util and is it tested", git=False, db=str(tmp_path / "a.rl"))
    ev = {e["id"]: e for e in res["ask"]["evidence"]}
    u = ev["module:src/sovctx/util.py"]
    assert u["imported_by"] == ["module:src/sovctx/core.py"]


def test_next_fixes_ranked_and_deduped(repo, tmp_path):
    res = selfmap.run(repo, git=False, db=str(tmp_path / "n.rl"))
    t = [(f["kind"], f["target"]) for f in res["next"]]
    assert len(t) == len(set(t))
    assert res["next"] == sorted(res["next"], key=lambda f: (-f["score"], f["target"]))
    assert any(k == "fix_number" for k, _ in t)


def test_git_signal_hotspot_owner_and_no_identities(repo, tmp_path):
    def g(*a):
        subprocess.run(
            ["git", "-c", "user.name=Zed Q", "-c", "user.email=zed@example.com", *a],
            cwd=repo,
            check=True,
            capture_output=True,
        )

    g("init", "-q")
    for i in range(3):
        w(repo, "src/sovctx/lonely.py", f'"""Nobody tests me."""\nx = {i}\n')
        w(repo, "src/sovctx/util.py", f'"""Helpers."""\ny = {i}\n')
        g("add", "-A")
        g("commit", "-qm", f"c{i}")
    nodes, _, _ = selfmap.scan(repo)
    sig = selfmap.git_signal(repo, nodes)
    p = sig["props"]["module:src/sovctx/lonely.py"]
    assert p["commits"] == 3 and p["owner"] == "author-1" and p["owner_share"] == 1.0
    assert sig["co"] and sig["co"][0]["count"] == 3
    assert "zed" not in str(sig).lower()
    res = selfmap.run(repo, db=str(tmp_path / "g.rl"))
    assert res["stats"]["git"]["source"] in ("git log", "git-to-graph")
    assert any(f["kind"] == "hotspot_test" and f["target"].endswith("lonely.py") for f in res["next"])


def test_pack_output(repo, tmp_path):
    out = tmp_path / "pk"
    selfmap.run(repo, out=str(out), git=False, db=str(tmp_path / "p.rl"))
    import json

    meta = json.loads((out / "pack.json").read_text())
    assert meta["id"] == "selfmap" and meta["status"] == "READY"
    row = json.loads((out / "nodes.jsonl").read_text().splitlines()[0])
    assert {"prov", "license", "available_at", "source_id"} <= set(row)


def test_search_terms_follow_the_fulltext_guide(repo, tmp_path):
    """No stemming and punctuation splits words in the index: 'util-ity' is two terms and 'helper' finds 'Helpers' only as a prefix."""
    res = selfmap.run(repo, ask_q="helper", git=False, db=str(tmp_path / "f.rl"))
    assert any(a["id"] == "module:src/sovctx/util.py" for a in res["ask"]["anchors"])
