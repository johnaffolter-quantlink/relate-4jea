"""The use-case registry runs on a store built from scratch (hash embeddings, seconds) and every answer checks out."""

from sovctx import cli
from sovctx import usecases as tour


def _fresh(tmp_path, monkeypatch):
    monkeypatch.setenv("SOVCTX_EMBED", "hash")
    db = tmp_path / "fresh.rl"
    assert cli.build(db, cli.DEFAULT_CORPUS)["nodes"] > 3000
    return db


def test_every_use_case_passes_on_a_fresh_store(tmp_path, monkeypatch):
    db = _fresh(tmp_path, monkeypatch)
    results = tour.run(str(db), quiet=True)
    assert len(results) == len(tour.USE_CASES) >= 25
    assert [r["id"] for r in results if not r["ok"]] == []


def test_run_leaves_the_store_untouched(tmp_path, monkeypatch):
    db = _fresh(tmp_path, monkeypatch)
    before = db.read_bytes()
    tour.run(str(db), only=["remember", "recall"], quiet=True)
    assert db.read_bytes() == before


def test_every_use_case_has_a_unique_id_and_a_question():
    ids = [u[0] for u in tour.USE_CASES]
    assert len(ids) == len(set(ids)) and all(u[2].endswith(("?", ".")) for u in tour.USE_CASES)
