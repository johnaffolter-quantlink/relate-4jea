import pytest
import relate
from localguide.db import GraphStore


@pytest.fixture
def store():
    s = GraphStore(":memory:")
    s.load_packs()
    return s


def test_packs_load_all_domains(store):
    assert {r["id"] for r in store.q("MATCH (d:Domain) RETURN d.id AS id")} == {
        "health",
        "finance",
        "legal",
        "career",
        "myeloma",
    }
    assert store.one("MATCH (c:ConcernType {domain:'health'}) RETURN count(c) AS n")["n"] == 5


def test_packs_reload_idempotent(store):
    store.load_packs()
    assert store.one("MATCH (:ConcernType {id:'ckd'})-[r:TRACKS]->() RETURN count(r) AS n")["n"] == 9


def test_measure_shared_across_illnesses(store):
    shared = {r["id"] for r in store.q("MATCH (c:ConcernType)-[:TRACKS]->(:Measure {id:'egfr'}) RETURN c.id AS id")}
    assert {"t2d", "ckd"} <= shared


def test_observation_requires_known_subject_and_measure(store):
    with pytest.raises(KeyError):
        store.add_observation("nobody", "hba1c", 7, "%", "2026-01-01")
    store.subject("x")
    with pytest.raises(KeyError):
        store.add_observation("x", "not-a-measure", 7, "%", "2026-01-01")


def test_unique_document_hash_enforced_by_graph(store):
    store.subject("x")
    store.add_document("x", "health", "a", "same-sha")
    with pytest.raises(relate.IntegrityError):
        store.add_document("x", "health", "b", "same-sha")


def test_transaction_rolls_back(store):
    store.subject("x")
    with pytest.raises(RuntimeError):
        with store.tx():
            store.add_document("x", "health", "a", "sha-1")
            raise RuntimeError("boom")
    assert not store.document_exists("sha-1")


def test_file_store_persists_and_checks_dim(tmp_path):
    p = str(tmp_path / "me.rl")
    s = GraphStore(p)
    s.load_packs()
    s.subject("x")
    s.add_concern("x", "ckd")
    s.close()
    s = GraphStore(p)
    assert [r["id"] for r in s.active_concerns("x", "health")] == ["ckd"]
    s.close()
    with pytest.raises(ValueError):
        GraphStore(p, dim=128)
