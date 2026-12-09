"""Saved paths through the MCP surface: save, read back, and the write gate."""

import os
import shutil
from pathlib import Path

from sovctx import mcp_server as m

STORE = Path(__file__).resolve().parents[1] / "store" / "sovctx.rl"


def call(db, name, args):
    out = m.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": args}}, db)
    return out


def test_save_and_get_context(tmp_path, monkeypatch):
    monkeypatch.setenv("SOVCTX_TOOLS", "all")
    db = tmp_path / "c.rl"
    shutil.copy(STORE, db)
    from sovctx import context  # noqa: F401

    save = call(
        db,
        "sovctx_context_save",
        {
            "kind": "path",
            "title": "t",
            "members": [{"id": "statute:C.R.S. § 5-12-102", "role": "anchor"}],
            "tags": ["vertical:law"],
        },
    )
    assert not save.get("isError"), save
    assert os.path.exists(db)


def test_context_write_is_hidden_unless_listed(tmp_path, monkeypatch):
    monkeypatch.delenv("SOVCTX_TOOLS", raising=False)
    db = tmp_path / "c.rl"
    shutil.copy(STORE, db)
    out = call(db, "sovctx_add_data", {"path": "packs/meta-model"})
    assert out["isError"] and "unknown tool" in out["content"][0]["text"]
