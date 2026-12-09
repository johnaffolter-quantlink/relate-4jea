from pathlib import Path

import pytest
from localguide.agent import Guide
from localguide.db import GraphStore
from localguide.ingest import ingest_csv, ingest_text
from localguide.models import ExtractiveGenerator, HashEmbedder

FX = Path(__file__).parent / "fixtures"


def build(generator=None, embedder=None, path=":memory:"):
    store = GraphStore(path, dim=256)
    packs = store.load_packs()
    emb = embedder or HashEmbedder(256)
    sid = store.subject("pat")
    for c in ("t2d", "ckd", "htn"):
        store.add_concern(sid, c)
    reports = {}
    for name, dom in [
        ("labs_2025-09", "health"),
        ("labs_2026-03", "health"),
        ("visit_note", "health"),
        ("lease", "legal"),
    ]:
        date = "2026-03-02" if name == "visit_note" else None
        reports[name] = ingest_text(store, emb, sid, dom, name, (FX / f"{name}.txt").read_text(), date)
    ingest_csv(store, sid, FX / "bp.csv")
    guide = Guide(store, packs, emb, generator or ExtractiveGenerator())
    return store, guide, sid, reports


@pytest.fixture
def env():
    return build()
