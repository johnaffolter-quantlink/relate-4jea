"""The generated data sources are MCP tools: the same set as the OpenAPI file, the same answers as the HTTP route, the same refusals."""

import json

import jsonschema
import pytest

from sovctx import mcp_server as m
from sovctx import queries as q
from sovctx import serve, sources
from sovctx.db import open_store

API = sources.spec()
SAMPLE = {"id": "statute:C.R.S. § 5-12-102", "y": "2000", "yi": 2000}
OPS = [(i["get"]["operationId"], [p["name"] for p in i["get"]["parameters"]]) for i in API["paths"].values()]


def rpc(method, params=None, env=None):
    import os

    old = os.environ.get("SOVCTX_TOOLS")
    try:
        if env:
            os.environ["SOVCTX_TOOLS"] = env
        else:
            os.environ.pop("SOVCTX_TOOLS", None)
        return m.handle({"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}, m.DEFAULT_DB)
    finally:
        if old is None:
            os.environ.pop("SOVCTX_TOOLS", None)
        else:
            os.environ["SOVCTX_TOOLS"] = old


def test_there_is_one_tool_per_operation_and_nothing_else():
    got = {n for n in m.TOOLS if n.removeprefix("sovctx_") in dict(OPS) and n in sources.MCP_TOOLS}
    assert got == {f"sovctx_{o}" for o, _ in OPS} and len(OPS) >= 12
    assert not got & set(m.WRITES) and not got & set(m.CORE)


def test_the_tool_schema_is_the_spec_parameters_and_names_the_columns():
    for o, names in OPS:
        d, props, req = m.TOOLS[f"sovctx_{o}"]
        assert list(props) == names and req == names, o
        assert "Read-only" in d and "Rows have:" in d, o
    assert m.TOOLS["sovctx_get_amend_by_statute"][1] == {"id": {"type": "string"}}
    assert m.TOOLS["sovctx_get_amend_dates"][0].endswith("Rows have: id, at.")


def test_listed_only_with_tools_all_and_marked_read_only():
    names = lambda r: {t["name"] for t in r["tools"]}  # noqa: E731
    assert not names(rpc("tools/list")) & set(sources.MCP_TOOLS)
    out = rpc("tools/list", env="all")
    assert set(sources.MCP_TOOLS) <= names(out)
    for t in out["tools"]:
        if t["name"] in sources.MCP_TOOLS:
            assert (
                t["annotations"]["readOnlyHint"]
                and t["annotations"]["idempotentHint"]
                and not t["annotations"]["destructiveHint"]
            )


@pytest.mark.parametrize("op,names", OPS)
def test_each_tool_returns_the_rows_the_http_route_and_the_schema_describe(op, names):
    args = {n: (SAMPLE["yi"] if API_TYPES[op][n] == "integer" else SAMPLE[n]) for n in names}
    res = rpc("tools/call", {"name": f"sovctx_{op}", "arguments": args}, env="all")
    assert not res.get("isError"), res
    out = json.loads(res["content"][0]["text"])
    cypher, _types, limit = sources.sources()[op]
    with open_store(m.DEFAULT_DB, read_only=True) as c:
        direct = q.run(c, cypher, {n: args[n] for n in names}, limit)["rows"]
    assert (
        out["source"] == op
        and out["rows"] == json.loads(json.dumps(direct, default=str))
        and out["count"] == len(direct)
    )
    item = next(i["get"] for i in API["paths"].values() if i["get"]["operationId"] == op)["responses"]["200"][
        "content"
    ]["application/json"]["schema"]
    jsonschema.Draft202012Validator({**item, "components": API["components"]}).validate(out["rows"])


API_TYPES = {
    i["get"]["operationId"]: {p["name"]: p["schema"]["type"] for p in i["get"]["parameters"]}
    for i in API["paths"].values()
}


def test_bad_calls_are_refused_with_a_reason_and_nothing_runs():
    typed = next((o, n) for o, n in OPS if n)
    o, n = typed
    for args, why in (({}, "missing parameter"), ({**{x: "a" for x in n}, "bogus": 1}, "unknown parameter")):
        res = rpc("tools/call", {"name": f"sovctx_{o}", "arguments": args}, env="all")
        assert res["isError"] and why in json.loads(res["content"][0]["text"])["error"], (args, res)
    ints = next(((o2, n2) for o2, n2 in OPS if any(API_TYPES[o2][x] == "integer" for x in n2)), None)
    assert ints
    bad = {x: ("abc" if API_TYPES[ints[0]][x] == "integer" else "a") for x in ints[1]}
    res = rpc("tools/call", {"name": f"sovctx_{ints[0]}", "arguments": bad}, env="all")
    assert res["isError"] and "whole number" in json.loads(res["content"][0]["text"])["error"]
    assert rpc("tools/call", {"name": "sovctx_get_nothing", "arguments": {}}, env="all")["isError"]


def test_http_and_mcp_share_one_runner():
    assert serve.run_source is sources.run_source and serve.sources is sources.sources
