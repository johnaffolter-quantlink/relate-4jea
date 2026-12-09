import json

from sovharness import server as S


def rpc(db, method, params=None):
    return S.handle({"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}, db)


def test_initialize_negotiates(db):
    assert rpc(db, "initialize", {"protocolVersion": "2025-06-18"})["protocolVersion"] == "2025-06-18"
    assert rpc(db, "initialize", {"protocolVersion": "1999-01-01"})["protocolVersion"] == "2024-11-05"


def test_profile_and_schemas(db):
    tools = {t["name"]: t for t in rpc(db, "tools/list")["tools"]}
    assert {"sovctx_ask", "sovctx_api", "sovctx_run"} <= set(tools)
    assert len(tools) == 22 and "outputSchema" in tools["sovctx_run"]
    assert all(
        t["annotations"]["readOnlyHint"]
        for n, t in tools.items()
        if n in ("sovctx_ask", "sovctx_api", "sovctx_queries", "sovctx_context")
    )


def test_run_structured_matches_text(db):
    r = rpc(db, "tools/call", {"name": "sovctx_run", "arguments": {"code": "len(g.flagged('law'))"}})
    assert "isError" not in r
    assert json.loads(r["content"][0]["text"]) == r["structuredContent"]
    assert set(S.ENVELOPE_SCHEMA["required"]) <= set(r["structuredContent"])


def test_error_object_on_bad_args(db):
    r = rpc(db, "tools/call", {"name": "sovctx_why", "arguments": {}})
    assert r["isError"] and r["structuredContent"]["error"]["exit_code"] == 6
    r = rpc(db, "tools/call", {"name": "sovctx_blast", "arguments": {}})
    assert r["isError"] and r["structuredContent"]["error"]["code"] == "usage_error"


def test_ask_with_draft(db):
    r = rpc(
        db,
        "tools/call",
        {
            "name": "sovctx_ask",
            "arguments": {"question": "What changed in Tex. Tax Code 151.052?", "draft": "It changed."},
        },
    )
    sc = r["structuredContent"]
    assert sc["intent"] == "what_changed" and sc["aligned"] and sc["draft_aligned"] is False and sc["draft_missing"]


def test_resources_and_prompt(db):
    uris = {x["uri"] for x in rpc(db, "resources/list")["resources"]}
    assert uris == {"sovctx://api", "sovctx://intents", "sovctx://contract", "sovctx://setup"}
    txt = rpc(db, "resources/read", {"uri": "sovctx://contract"})["contents"][0]["text"]
    assert "relate agent-context" in txt
    msg = rpc(db, "prompts/get", {"name": "reliance-question", "arguments": {"question": "q"}})["messages"][0]
    assert "sovctx_ask" in msg["content"]["text"]


def test_stateless_2026_discover_and_meta(db):
    d = rpc(db, "server/discover")
    assert d["supportedVersions"][0] == "2026-07-28" and d["serverInfo"]["name"] == "sovctx"
    meta = {"_meta": {"io.modelcontextprotocol/protocolVersion": "2026-07-28"}}
    t = rpc(db, "tools/list", meta)  # no initialize first
    names = [x["name"] for x in t["tools"]]
    assert names == sorted(names) and t["resultType"] == "complete" and t["ttlMs"] > 0 and t["cacheScope"] == "public"
    r = rpc(db, "tools/call", {**meta, "name": "sovctx_api", "arguments": {"query": "stale"}})
    assert (
        r["resultType"] == "complete"
        and "ttlMs" not in r
        and r["_meta"]["io.modelcontextprotocol/serverInfo"]["name"] == "sovctx"
    )


def test_old_clients_unchanged_and_bad_version_rejected(db):
    assert "resultType" not in rpc(db, "tools/list")
    assert rpc(db, "initialize", {"protocolVersion": "2025-11-25"})["protocolVersion"] == "2025-11-25"
    import io

    out = io.StringIO()
    S.serve(
        db,
        io.StringIO(
            json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 7,
                    "method": "tools/list",
                    "params": {"_meta": {"io.modelcontextprotocol/protocolVersion": "1999-01-01"}},
                }
            )
            + "\n"
        ),
        out,
    )
    err = json.loads(out.getvalue())["error"]
    assert err["code"] == -32022 and "2026-07-28" in err["data"]["supported"]
