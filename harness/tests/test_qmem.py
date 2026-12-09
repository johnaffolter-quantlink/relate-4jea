"""Query memory, context and publish-under-lease on temp copies of the store (the committed store is never written)."""

import os
import shutil

import pytest
from sovharness import qmem
from sovharness import server as S

from sovctx import coord
from sovctx.db import open_store

PROG = "[{'statute': t['root_cause'], 'n': t['flags']} for t in g.triage(params['domain'], params['k'])]"


@pytest.fixture()
def world(db, tmp_path, monkeypatch):
    shared = tmp_path / "shared.rl"
    shutil.copy(db, shared)
    monkeypatch.setenv("SOVCTX_SHARED", str(shared))
    monkeypatch.setenv("SOVCTX_WORK", str(tmp_path / "work"))
    return shared


def call(db, name, args, agent):
    os.environ["SOVCTX_AGENT"] = agent
    r = S.handle({"method": "tools/call", "params": {"name": name, "arguments": args}}, db)
    return r["structuredContent"], r.get("isError", False)


def test_save_find_reuse_cache(world):
    out, err = call(
        world,
        "sovctx_run",
        {
            "code": PROG,
            "params": {"domain": "law", "k": 3},
            "save_as": {"intent": "top_root_causes", "description": "top law root causes with flag counts"},
        },
        "a",
    )
    assert not err and out["saved"]["touched"] == 3
    hits, _ = call(world, "sovctx_queries", {"text": "which law root causes have the most flags"}, "a")
    assert hits["queries"][0]["intent"] == "top_root_causes"
    qid = hits["queries"][0]["id"]
    hit, _ = call(world, "sovctx_run", {"query": qid, "params": {"domain": "law", "k": 3}}, "a")
    assert hit["cache"] == "hit"
    miss, _ = call(world, "sovctx_run", {"query": qid, "params": {"domain": "law", "k": 5}}, "a")
    assert miss["cache"] == "miss" and len(miss["rows"]) == 5


def test_missing_params_error(world):
    call(
        world,
        "sovctx_run",
        {"code": PROG, "params": {"domain": "law", "k": 2}, "save_as": {"intent": "x", "description": "x"}},
        "a",
    )
    qid = call(world, "sovctx_queries", {"intent": "x"}, "a")[0]["queries"][0]["id"]
    out, err = call(world, "sovctx_run", {"query": qid, "params": {"domain": "law"}}, "a")
    assert err and "k" in out["error"]["message"]


def grounded_text(world, agent, cite):
    """Ask first (that is the evidence), then state only what came back."""
    out, _ = call(world, "sovctx_ask", {"question": f"Is C.R.S. {cite} still good law?"}, agent)
    year = out["answer"]["supports"][0]["last_amended"][:4]
    return f"C.R.S. § {cite} was last amended in {year}."


def test_ungrounded_finding_is_refused(world):
    t = "statute:C.R.S. § 14-10-115"
    out, err = call(world, "sovctx_finding", {"id": t, "text": "amended 12 times, last in 1999"}, "z")
    assert err and out["error"]["kind"] == "ungrounded" and out["error"]["grounding"]["verdict"] == "abstain"


def test_publish_merges_and_second_agent_sees_context(world):
    t = "statute:C.R.S. § 14-10-115"
    f, err = call(world, "sovctx_finding", {"id": t, "text": grounded_text(world, "a", "14-10-115")}, "a")
    assert not err and f["grounding"]["grade"] == "grounded" and f["grounding"]["why_trust"]
    pub, err = call(world, "sovctx_publish", {}, "a")
    assert not err and pub["leased"] == 1 and pub["collisions"] == []
    ctx, _ = call(world, "sovctx_context", {"id": t}, "b")
    assert ctx["covered"] and ctx["findings"][0]["agent"] == "a" and ctx["leases"] == []
    with open_store(world) as c:
        assert coord.leases(c)["leases"] == []  # released after merge


def test_publish_skips_node_held_by_other_agent(world):
    t = "statute:C.R.S. § 5-12-102"
    with open_store(world) as c:
        assert coord.claim(c, "a", t, "review", "working", 60)["granted"]
    call(world, "sovctx_finding", {"id": t, "text": grounded_text(world, "b", "5-12-102")}, "b")
    pub, _ = call(world, "sovctx_publish", {}, "b")
    assert pub["merged"] == 0 and pub["collisions"][0]["id"] == t
    cov, _ = call(world, "sovctx_context", {"ids": [t]}, "c")
    assert cov["coverage"][0]["held_by"] == "a" and cov["coverage"][0]["covered_by"] == []


def test_publish_requires_shared(world, monkeypatch):
    monkeypatch.delenv("SOVCTX_SHARED")
    out, err = call(world, "sovctx_publish", {}, "a")
    assert err and out["error"]["code"] == "usage_error"


def test_facts_version_ignores_agent_writes(world):
    with open_store(world) as c:
        v = qmem.facts_version(c)
        qmem.add_finding(c, "a", "statute:C.R.S. § 14-10-115", "x")
        assert qmem.facts_version(c) == v


def test_finding_returns_receipt_and_stale_receipt_is_refused(world):
    t = "statute:C.R.S. § 14-10-115"
    f, err = call(world, "sovctx_finding", {"id": t, "text": grounded_text(world, "r", "14-10-115")}, "r")
    rec = f["receipt"]
    assert not err and rec["schema"] == "sovctx-receipt/0.1" and rec["supports"]
    ok, err = call(
        world, "sovctx_finding", {"id": t, "text": grounded_text(world, "r", "14-10-115"), "receipt": rec}, "r"
    )
    assert not err
    old = dict(rec, supports=[dict(rec["supports"][0], last_change="1990-01-01")])
    old["hash"] = reliance_hash(old)
    out, err = call(world, "sovctx_finding", {"id": t, "text": "x", "receipt": old}, "r")
    assert err and out["error"]["kind"] == "stale" and out["error"]["recheck"]["diff"]


def reliance_hash(rec):
    from sovctx import reliance

    return reliance._hash({k: v for k, v in rec.items() if k != "hash"})
