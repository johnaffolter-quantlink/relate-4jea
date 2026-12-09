"""Retrieval eval: recall@k on hand-written questions. Swap HashEmbedder for EmbeddingGemma2 to score the real model."""

import os

import pytest

EVAL = [
    ("Which painkillers should I avoid?", "health", "visit_note"),
    ("When should I repeat the potassium test?", "health", "visit_note"),
    ("How many days does the landlord have to return the security deposit?", "legal", "lease"),
    ("How much notice before moving out?", "legal", "lease"),
]


def recall_at_k(guide, store, sid, k):
    hit = 0
    for q, dom, title in EVAL:
        titles = {h["title"] for h in store.knn(guide.embedder.embed_query(q), k, sid, dom)}
        hit += title in titles
    return hit / len(EVAL)


def test_recall_at_3(env):
    store, guide, sid, _ = env
    assert recall_at_k(guide, store, sid, 3) == 1.0


@pytest.mark.skipif(not os.environ.get("LOCALGUIDE_EMBEDDER_PATH"), reason="EmbeddingGemma 2 weights not on disk")
def test_recall_real_embedder():
    from conftest import build
    from localguide.models import EmbeddingGemma2

    store, guide, sid, _ = build(embedder=EmbeddingGemma2(os.environ["LOCALGUIDE_EMBEDDER_PATH"], 256))
    assert recall_at_k(guide, store, sid, 3) == 1.0
