import pytest
from localguide.ingest import UnitMismatch, add_observation, ingest_text
from localguide.models import HashEmbedder


def test_lab_extraction_exact(env):
    store, _, sid, reports = env
    r = reports["labs_2026-03"]
    assert r["observations"] == 7  # 8 lines, one rejected for wrong unit
    assert len(r["rejected"]) == 1 and "mmol/L" in r["rejected"][0]
    row = store.recent_observations("pat", "hba1c", 1)[0]
    assert (row["value"], row["ref_low"], row["ref_high"], row["observed_at"]) == (7.2, 4.0, 5.6, "2026-03-02")
    src = store.one("MATCH (o:Observation {id:$id})-[:FROM]->(d:Document) RETURN d.title AS t", id=row["id"])
    assert src["t"] == "labs_2026-03"  # provenance edge


def test_date_taken_from_header_or_default(env):
    store, *_ = env
    dates = {r["observed_at"] for r in store.recent_observations("pat", "egfr")}
    assert dates == {"2025-09-01", "2026-03-02"}  # from each report's "Collected" header


def test_no_date_means_no_observation():
    from localguide.db import GraphStore

    s = GraphStore(":memory:")
    s.load_packs()
    sid = s.subject("x")
    r = ingest_text(s, HashEmbedder(), sid, "health", "t", "HbA1c 7.0 % (4.0-5.6)")
    assert r["observations"] == 0  # never guess a date


def test_duplicate_document_is_noop(env):
    store, guide, sid, _ = env
    from conftest import FX

    r = ingest_text(store, guide.embedder, sid, "health", "labs_2026-03", (FX / "labs_2026-03.txt").read_text())
    assert r["duplicate"]


def test_unit_mismatch_rejected(env):
    store, _, sid, _ = env
    with pytest.raises(UnitMismatch):
        add_observation(store, sid, "creatinine", 110, "umol/L", "2026-04-01")
