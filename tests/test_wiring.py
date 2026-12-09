"""End to end through the MCP server: traced review in an agent fork, new read tools, and the audit trail surviving delta and merge.
Needs wiring.diff applied (mcp_cookbook import, Session/ToolCall in fork.WRITE_LABELS); skips with a reason otherwise."""

import json

import pytest
import relate

from sovctx import fork as fk

pytestmark = pytest.mark.skipif("ToolCall" not in fk.WRITE_LABELS, reason="apply audit/patch6/wiring.diff first")


@pytest.fixture()
def shared(tmp_path, monkeypatch):
    monkeypatch.setenv("SOVCTX_WORK", str(tmp_path / "work"))
    monkeypatch.setenv("SOVCTX_AGENT", "agent-a")
    p = tmp_path / "shared.rl"
    c = relate.connect(str(p))
    c.execute("CREATE (:Statute {id: 'statute:X 1', text: 'X 1'})")
    c.close()
    return p


def rpc(db, name, **args):
    import os

    from sovctx import mcp_server as m

    prev = os.environ.get("SOVCTX_TOOLS")
    os.environ["SOVCTX_TOOLS"] = "all"  # hidden write tools run only when the operator lists them

    try:
        out = m.handle(
            {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": args}}, db
        )
    finally:
        os.environ.pop("SOVCTX_TOOLS", None) if prev is None else os.environ.__setitem__("SOVCTX_TOOLS", prev)
    body = json.loads(out["content"][0]["text"])
    return body, out.get("isError", False)


def test_review_is_traced_and_readable_through_mcp(shared):
    body, err = rpc(shared, "sovctx_review", id="statute:X 1", verdict="confirmed", reason="amended 2024", ask="stale?")
    assert not err and body["verdict"] == "confirmed"
    calls, err = rpc(shared, "sovctx_calls")
    assert not err and calls[0]["status"] == "committed" and calls[0]["touched"] == ["Disposition", "Statute"]
    line, _ = rpc(shared, "sovctx_lineage", id=body["created"])
    assert line["ask"] == "stale?" and line["wrote"] == 1
    bel, _ = rpc(shared, "sovctx_believed", id="statute:X 1", date="2100-01-01")
    assert bel["state"] == "confirmed"
    bad, err = rpc(shared, "sovctx_review", id="statute:X 1", verdict="maybe", reason="x")
    assert err and "verdict must be" in bad["error"]


def test_audit_trail_survives_delta_and_merge_without_dangling_edges(shared, tmp_path):
    rpc(shared, "sovctx_review", id="statute:X 1", verdict="needs-info", reason="check")
    fork_path = tmp_path / "work" / "agent-a.rl"
    other = tmp_path / "other.rl"
    c = relate.connect(str(other))
    c.execute("CREATE (:Statute {id: 'statute:X 1', text: 'X 1'})")
    c.close()
    src = relate.connect(str(fork_path))
    records = fk.delta(src)
    src.close()
    labels = {r["label"] for r in records if r["kind"] == "node"}
    assert {"Disposition", "ToolCall", "Session"} <= labels
    dst = relate.connect(str(other))
    first = fk.merge(dst, records)
    second = fk.merge(dst, records)
    assert first["dangling_edges"] == [] and second["added"] == 0
    n = dst.execute("MATCH (:ToolCall)-[:TOUCHED]->(:Statute {id: 'statute:X 1'}) RETURN count(*) AS n").fetchall()[0][
        "n"
    ]
    dst.close()
    assert n == 1


def test_resolve_falls_back_to_scored_candidates_and_remember_is_traced(shared):
    c = relate.connect(str(shared))
    c.execute(
        "CREATE (:Statute {id: 'statute:Tex. Tax Code § 151.052', text: 'Tex. Tax Code § 151.052', canon: 'stat:US-TX/tax/151.052', "
        "aliases: ['Tex. Tax Code § 151.052', 'Texas Tax Code § 151.052']})"
    )
    c.close()
    ok, _ = rpc(shared, "sovctx_resolve", text="Tex. Tax Code § 151.052")
    assert ok["matched"] and "fuzzy" not in ok
    out, err = rpc(shared, "sovctx_resolve", text="Texs Tax Cod 151.052")
    assert not err and not out["matched"] and out["fuzzy"][0]["id"] == "statute:Tex. Tax Code § 151.052"
    note, err = rpc(shared, "sovctx_remember", id="statute:X 1", text="needs a second look", ask="why?")
    assert not err and note["on"] == "statute:X 1"
    calls, _ = rpc(shared, "sovctx_calls")
    assert calls[0]["tool"] == "sovctx_remember" and "Note" in calls[0]["touched"]
    miss, err = rpc(shared, "sovctx_decisions", text="eviction")
    assert err and "CREATE FULLTEXT INDEX opinion_holding_t" in miss["hint"]


def test_tool_annotations_tell_clients_which_tools_write(shared, monkeypatch):
    from sovctx import mcp_server as m

    monkeypatch.setenv("SOVCTX_TOOLS", "all")
    tools = {
        t["name"]: t["annotations"]
        for t in m.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, shared)["tools"]
    }
    for w in ("sovctx_review", "sovctx_remember"):
        a = tools[w]
        assert a["readOnlyHint"] is False and a["idempotentHint"] is False and a["destructiveHint"] is False
    for r in (
        "sovctx_calls",
        "sovctx_lineage",
        "sovctx_believed",
        "sovctx_decisions",
        "sovctx_resolve",
        "sovctx_schema",
    ):
        assert tools[r]["readOnlyHint"] is True and tools[r]["idempotentHint"] is True, r


def test_hidden_write_tool_is_refused_by_name(shared, monkeypatch):
    from sovctx import mcp_server as m

    monkeypatch.delenv("SOVCTX_TOOLS", raising=False)
    out = m.handle(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "sovctx_remember", "arguments": {"id": "x", "text": "y"}},
        },
        shared,
    )
    assert out["isError"] and "unknown tool" in out["content"][0]["text"]
