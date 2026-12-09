"""Search degrades to keyword match, with a note, when the store's embedding model is not installed."""

from pathlib import Path

from sovctx import embed, queries
from sovctx.db import open_store

STORE = Path(__file__).resolve().parents[1] / "store" / "sovctx.rl"


def test_search_falls_back_without_fastembed(monkeypatch):
    monkeypatch.setattr(embed, "have_fastembed", lambda: False)
    with open_store(str(STORE), read_only=True) as conn:
        meta = queries.run(conn, "MATCH (m:Meta {id: 'meta:embed'}) RETURN m.backend AS b", limit=1)["rows"]
        out = queries.search(conn, "symmetric arguments", kind="claim", k=3)
    assert out["rows"], "keyword fallback returned nothing"
    if meta and meta[0]["b"] == embed.MODEL:
        assert "fastembed" in out["note"]
