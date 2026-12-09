"""The registry behind CLI, MCP and chat: same verbs and arguments everywhere, and a from-scratch demo that checks itself."""

import pytest

from sovctx import cookbookapi as api


def test_demo_agents_runs_from_scratch_and_every_check_passes():
    out = api.demo()
    failed = [k for k, v in out["checks"].items() if not v]
    assert out["ok"] and not failed, failed
    assert len(out["checks"]) >= 10


def test_every_verb_has_one_matching_mcp_tool():
    assert set(api.MCP_TOOLS) == {f"sovctx_{v}" for v in api.VERBS}
    for verb, (fn, req, opt) in api.VERBS.items():
        _doc, props, required = api.MCP_TOOLS[f"sovctx_{verb}"]
        assert required == req and set(props) == set(req + opt), verb
        assert callable(fn)


def test_lookup_names_the_missing_argument_and_ignores_foreign_tools():
    assert api.lookup(None, "sovctx_summary", {}) is None
    with pytest.raises(KeyError, match="verdict"):
        api.lookup(None, "sovctx_review", {"id": "x", "reason": "r"})


def test_lookup_ignores_unknown_arguments():
    f = api.lookup(None, "sovctx_lineage", {"id": "x", "bogus": 1})
    assert callable(f)
