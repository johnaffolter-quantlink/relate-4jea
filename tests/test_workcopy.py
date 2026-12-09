"""Writes go to a per-agent fork, never the shared store. Chat agent answers are traced and read-only."""

import json
import os
import shutil
from pathlib import Path

import pytest

from sovctx import agent, mcp_server
from sovctx.db import open_store
from sovctx.fork import working_db
from sovctx.queries import QueryError

STORE = Path(__file__).resolve().parents[1] / "store" / "sovctx.rl"


@pytest.fixture()
def shared(tmp_path, monkeypatch):
    p = tmp_path / "s.rl"
    shutil.copyfile(STORE, p)
    monkeypatch.setenv("SOVCTX_WORK", str(tmp_path / "work"))
    monkeypatch.setenv("SOVCTX_AGENT", "t1")
    return p


def test_read_does_not_fork_and_write_does(shared, tmp_path):
    assert working_db(shared, "t1", write=False) == str(shared)
    before = shared.read_bytes()
    w = working_db(shared, "t1", write=True)
    assert w != str(shared) and Path(w).exists()
    assert working_db(shared, "t1", write=False) == w
    assert shared.read_bytes() == before


def test_mcp_review_leaves_shared_store_untouched(shared):
    with open_store(shared) as c:
        row = mcp_server.call(c, "sovctx_agenda", {"limit": 1})
    nid = (row.get("rows") or row.get("agenda") or [{}])[0].get("subject") or ""
    before = shared.read_bytes()
    msg = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": "sovctx_remember", "arguments": {"id": nid or "x", "text": "t"}},
    }
    mcp_server.handle(msg, str(shared))
    assert shared.read_bytes() == before


def test_chat_router_traces_cypher_and_refuses_writes(shared):
    with open_store(shared) as c:
        out = agent.chat(c, "what is at risk in law")
        assert out["mode"] == "router" and out["steps"][0]["cypher"]
        with pytest.raises(QueryError):
            agent.chat(c, tool="sovctx_review", args={"id": "x", "verdict": "confirmed", "reason": "r"})
        r = agent.chat(c, "Tex. Tax Code § 151.051 as of 2015-01-01")
        assert r["steps"][0]["tool"] == "sovctx_as_of"
        json.dumps(r, default=str)


def test_router_without_model_env(monkeypatch):
    monkeypatch.setenv("SOVCTX_LLM_URL", "http://127.0.0.1:9/v1")
    assert agent.status()["mode"] == "router"
    assert os.environ["SOVCTX_LLM_URL"]


def test_cypher_tool_is_read_only_in_the_engine(shared):
    msg = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": "sovctx_cypher", "arguments": {"statement": "CALL db.ontology.drop()"}},
    }
    before = shared.read_bytes()
    mcp_server.handle(msg, str(shared))
    assert shared.read_bytes() == before
