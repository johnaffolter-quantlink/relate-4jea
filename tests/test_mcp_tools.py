"""Every MCP tool must dispatch to a callable and answer on the committed store (regression: schema tuples had replaced lambdas)."""

import inspect
import re

from sovctx import mcp_server as m
from sovctx.db import open_store

ARGS = {
    "sovctx_timeline": {"id": "Tex. Tax Code § 151.052"},
    "sovctx_as_of": {"id": "statute:C.R.S. § 14-10-115", "date": "2010-01-01"},
    "sovctx_resolve": {"text": "Tex. Tax Code 151.052"},
    "sovctx_qpp": {"id": "statute:Tex. Tax Code § 151.051"},
    "sovctx_nearby": {"lat": 30.27, "lon": -97.74, "km": 60},
    "sovctx_geoid": {"value": "48453"},
    "sovctx_events": {"start": "2020-01-01", "end": "2021-01-01"},
    "sovctx_forecast": {"id": "statute:Tex. Tax Code § 151.052", "months": 24},
    "sovctx_why": {"id": "opinion:cap:9488519"},
    "sovctx_dependents": {"id": "statute:Tex. Tax Code § 151.051"},
    "sovctx_agenda": {"domain": "law", "limit": 3},
    "sovctx_plan": {"agents": 2},
}
SKIP = m.WRITES | {"sovctx_decide", "sovctx_sim", "sovctx_cypher"}


def test_every_dispatch_entry_is_callable():
    src = inspect.getsource(m.call)
    assert not re.search(r'"sovctx_\w+":\s*\(\s*\n?\s*"', src), "schema tuple in dispatch table"


def test_core_read_tools_answer():
    with open_store(m.DEFAULT_DB) as conn:
        for name in sorted(set(m.CORE) - SKIP):
            out = m.call(conn, name, ARGS.get(name, {}))
            assert out is not None, name


def test_statute_timeline_is_not_shadowed_by_agent_steps():
    with open_store(m.DEFAULT_DB) as conn:
        out = m.call(conn, "sovctx_timeline", {"id": "statute:C.R.S. § 39-26-114"})
    assert [r["at"] for r in out["events"]["rows"]][-1] == "2004-07-01" and len(out["events"]["rows"]) == 7
    assert "Amendment events" in m.TOOLS["sovctx_timeline"][0]
    assert "sovctx_steps" in m.TOOLS and "sovctx_steps" not in m.CORE
    assert out["events"]["rows"][-1]["repeal"] == "section"


def test_audit_is_the_fact_check_not_the_call_audit():
    with open_store(m.DEFAULT_DB) as conn:
        out = m.call(conn, "sovctx_audit", {})
    assert "findings" in out and m.TOOLS["sovctx_audit"][0].startswith("Consistency checks")
    assert "sovctx_call_audit" in m.TOOLS


def test_check_tool_reads_a_brief_and_stays_out_of_core():
    assert len(m.CORE) == 12 and "sovctx_check" in m.TOOLS and "sovctx_check" not in m.CORE
    with open_store(m.DEFAULT_DB) as conn:
        out = m.call(conn, "sovctx_check", {"text": "See Williams v. Lara, 52 S.W.3d 171 (2001)."})
    assert [(r["node"], r["status"], r["reading"], r["verdict"]) for r in out["rows"]] == [
        ("opinion:cap:9488519", "re-check", "re-check", "re-check: cites the amended statute only")
    ]
    assert (out["flagged"], out["lost_footing"], out["re_check"]) == (1, 0, 1)


def test_why_tool_reading_matches_the_words():
    with open_store(m.DEFAULT_DB) as conn:
        w = m.call(conn, "sovctx_why", {"id": "Williams v. Lara"})
        c = m.call(conn, "sovctx_why", {"id": "18 P.3d 1277"})
    assert (w["verdict"], w["reading"], w["verdict_text"]) == (
        "lost-footing",
        "re-check",
        "re-check: cites the amended statute only",
    )
    assert (c["reading"], c["verdict_text"]) == ("lost-footing", "lost footing")


def test_unknown_tool_suggests_the_closest_names():
    from sovctx import mcp_server as m

    r = m.handle({"method": "tools/call", "id": 1, "params": {"name": "sovctx_timelin", "arguments": {}}}, m.DEFAULT_DB)
    body = __import__("json").loads(r["content"][0]["text"])
    assert r["isError"] and "sovctx_timeline" in body["did_you_mean"]


def test_locked_store_retries_reads_then_reports_a_fallback(monkeypatch):
    import json

    from sovctx import mcp_server as m

    calls = []

    def locked(path, name, args):
        calls.append(name)
        raise RuntimeError("store is locked")

    monkeypatch.setattr(m, "_cached_call", locked)
    monkeypatch.setattr(m, "LOCK_WAIT", 0)
    r = m.handle(
        {"method": "tools/call", "id": 1, "params": {"name": "sovctx_timeline", "arguments": {}}}, m.DEFAULT_DB
    )
    body = json.loads(r["content"][0]["text"])
    assert len(calls) == m.LOCK_RETRIES + 1 and "fallback" in body


def test_fallback_helpers():
    from sovctx import fallbacks

    assert fallbacks.closest("sovctx_timelin", ["sovctx_timeline", "sovctx_why"])[0] == "sovctx_timeline"
    n = []

    def flaky():
        n.append(1)
        if len(n) < 3:
            raise RuntimeError("store is locked")
        return "ok"

    assert fallbacks.retry_locked(flaky, retries=3, wait=0) == "ok"
