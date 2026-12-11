"""Rules first, model only when needed; compact tool results; the efficiency record recomputes from its own values."""

import json
import sys
from pathlib import Path

import pytest

from sovctx import agent
from sovctx import compact as cp
from sovctx import mcp_server as M
from sovctx.db import open_store
from sovctx.mcp_server import DEFAULT_DB

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def conn():
    with open_store(DEFAULT_DB) as c:
        yield c


@pytest.fixture
def model(monkeypatch):
    """A configured model that only counts what reaches it."""
    seen = {"probes": 0, "calls": []}

    def endpoint():
        seen["probes"] += 1
        return "http://mock.invalid/v1"

    def answer(c, text, url, history=None):
        seen["calls"].append(text)
        return {"mode": "model", "answer": "from the model", "steps": []}

    monkeypatch.setattr(agent, "endpoint", endpoint)
    monkeypatch.setattr(agent, "answer_model", answer)
    return seen


def test_confident_question_is_answered_by_rules_without_calling_or_probing_the_model(conn, model):
    out = agent.chat(conn, "Is Williams v. Lara still good law?")
    assert out["route"] == "rules" and model["calls"] == [] and model["probes"] == 0
    assert out["steps"][0]["tool"] == "sovctx_why" and out["steps"][0]["args"]["id"] == "opinion:cap:9488519"
    assert "opinion:cap:9488519" in out["route_why"]


def test_counting_question_goes_to_the_model(conn, model):
    out = agent.chat(conn, "How many decisions with jurisdiction US-TX are flagged?")
    assert out["route"] == "model" and len(model["calls"]) == 1
    assert "how many" in out["route_why"]


def test_unmatched_question_goes_to_the_model(conn, model):
    out = agent.chat(conn, "what is the capital of France")
    assert out["route"] == "model" and out["route_why"] == "no rule matched the question"


def test_model_error_falls_back_to_rules_and_says_so(conn, monkeypatch):
    monkeypatch.setattr(agent, "endpoint", lambda: "http://mock.invalid/v1")

    def boom(*a, **k):
        raise ConnectionError("refused")

    monkeypatch.setattr(agent, "answer_model", boom)
    out = agent.chat(conn, "How many decisions with jurisdiction US-TX are flagged?")
    assert out["route"] == "rules (model unavailable)" and "model unavailable" in out["note"]
    assert out["steps"][0]["tool"] == "sovctx_at_risk"


def test_no_model_configured_still_answers_by_rules(conn, monkeypatch):
    monkeypatch.setattr(agent, "endpoint", lambda: None)
    out = agent.chat(conn, "How many decisions with jurisdiction US-TX are flagged?")
    assert out["route"] == "rules" and "no model configured" in out["route_why"] and out["mode"] == "router"


def test_unknown_id_is_not_confident(conn):
    step = {"row_count": 3}
    ok, why = agent.confident(conn, "why is opinion:nope flagged", "sovctx_why", {"id": "opinion:nope"}, step)
    assert not ok and "no id" in why


def _rows(n):
    return [
        {
            "id": f"opinion:{i}",
            "label": "Opinion",
            "note": None,
            "tags": [],
            "text": f"{i}" + "x" * 400,
            "premises": [{"edge": f"opinion:{i} -RESTS_ON-> statute:s", "on": "2001-07-01"}] * 3,
        }
        for i in range(n)
    ]


def test_compact_keeps_ids_and_proof_and_reports_the_cut():
    res = {"columns": ["id", "label"], "rows": _rows(30), "total": 30}
    out = cp.compact(res, max_rows=12, budget=100_000)
    assert out["rows_cut"] == 18 and "full: true" in out["more"]
    assert [r["id"] for r in out["rows"]] == [f"opinion:{i}" for i in range(12)]
    assert all(len(r["premises"]) == 3 for r in out["rows"])  # proof whole
    assert out["rows_same"] == {"label": "Opinion"}  # repeated once, not per row
    assert all("note" not in r and "tags" not in r for r in out["rows"])  # nulls and empties dropped
    assert all(r["text"].endswith("…") and len(r["text"]) == 300 for r in out["rows"])
    assert "columns" not in out
    assert len(cp.dumps(out)) < len(json.dumps(res))


def test_compact_fits_the_budget_and_stays_valid_json():
    out = cp.dumps(cp.compact({"rows": _rows(200)}, max_rows=50, budget=3500))
    assert len(out) <= 3500 or json.loads(out)["rows_cut"] == 199
    assert json.loads(out)["rows_cut"] >= 150


def test_history_is_capped_newest_first():
    hist = [{"role": ("user", "assistant")[i % 2], "content": f"{i}" * 2000} for i in range(20)]
    kept = agent.trim_history(hist)
    assert sum(len(h["content"]) for h in kept) <= agent.HISTORY_CHARS
    assert kept[-1]["content"].startswith("19") and all(len(h["content"]) <= agent.TURN_CHARS for h in kept)


def test_mcp_compact_is_opt_in_and_cache_skips_writes(monkeypatch):
    monkeypatch.setenv("SOVCTX_CACHE", "1")
    assert M._cache_key(DEFAULT_DB, "sovctx_review", {}) is None
    assert M._cache_key(DEFAULT_DB, "sovctx_agenda", {"domain": "law"}) is not None
    msg = {"method": "tools/call", "id": 1, "params": {"name": "sovctx_agenda", "arguments": {"domain": "law"}}}
    monkeypatch.delenv("SOVCTX_COMPACT", raising=False)
    full = json.loads(M.handle(msg, DEFAULT_DB)["content"][0]["text"])
    monkeypatch.setenv("SOVCTX_COMPACT", "1")
    small = json.loads(M.handle(msg, DEFAULT_DB)["content"][0]["text"])
    assert "items_cut" not in full and small["items_cut"] == len(full["items"]) - len(small["items"])
    assert [i["id"] for i in small["items"]] == [i["id"] for i in full["items"][: len(small["items"])]]
    again = json.loads(
        M.handle({**msg, "params": {**msg["params"], "arguments": {"domain": "law", "full": True}}}, DEFAULT_DB)[
            "content"
        ][0]["text"]
    )
    assert again == full


def test_efficiency_record_shown_strings_recompute_from_its_values():
    sys.path.insert(0, str(ROOT / "tools"))
    import measure_record

    rec = json.loads((ROOT / "docs" / "measured" / "20261211-efficiency.json").read_text())
    assert measure_record.efficiency_shown(rec["values"]) == rec["shown"]
    r = rec["values"]["routing"]
    assert r["rules_wrong"] == 0 and r["model_calls_after"] == r["questions"] - r["answered_by_rules"]


def test_two_named_references_are_not_confident(conn, model):
    # one tool answers about one node; "X and Y" needs both resolved and joined
    out = agent.chat(conn, "What depends on C.R.S. 5-12-102 and Williams v. Lara?")
    assert out["route"] == "model" and "more than one" in out["route_why"]


def test_negation_and_rank_words_are_not_confident(conn, model):
    for text in ("What depends on C.R.S. 5-12-102 but not in law?", "What depends on C.R.S. 5-12-102, newest first?"):
        assert agent.chat(conn, text)["route"] == "model", text


def test_rule_tool_error_goes_to_the_model_or_raises_without_one(conn, model, monkeypatch):
    text = "As of 2010-01-01 what is the state of section 99-99-999?"  # the as_of rule cannot find the provision
    out = agent.chat(conn, text)
    assert out["route"] == "model" and "failed" in out["route_why"]
    monkeypatch.setattr(agent, "endpoint", lambda: None)
    with pytest.raises(agent.q.QueryError):
        agent.chat(conn, text)


def test_cache_key_changes_on_write_and_skips_fresh_files(tmp_path, monkeypatch):
    import shutil

    from sovctx import reason as rs

    db = tmp_path / "s.rl"
    shutil.copy(DEFAULT_DB, db)
    monkeypatch.setenv("SOVCTX_CACHE", "1")
    M._CACHE.clear()
    M._cached_call(db, "sovctx_agenda", {"domain": "law", "limit": 3})
    assert M._CACHE == {}  # just copied: written in the last 2 s, not cached
    monkeypatch.setattr(M, "RACY_NS", -(10**18))
    before, _ = M._cached_call(db, "sovctx_agenda", {"domain": "law", "limit": 3})
    key = M._cache_key(db, "sovctx_agenda", {"domain": "law", "limit": 3})
    assert key in M._CACHE and M._cache_key(db, "sovctx_agenda", {"domain": "law", "limit": 4}) != key
    target = before["items"][0]["subject"]
    with open_store(db) as c:
        rs.review(c, target, "dismissed", "test: reviewed")
    assert M._cache_key(db, "sovctx_agenda", {"domain": "law", "limit": 3}) != key
    after, _ = M._cached_call(db, "sovctx_agenda", {"domain": "law", "limit": 3})
    assert target not in [i["subject"] for i in after["items"]]
    M._CACHE.clear()


def test_cache_is_safe_across_threads(monkeypatch):
    import contextlib
    import threading

    monkeypatch.setenv("SOVCTX_CACHE", "1")
    monkeypatch.setattr(M, "RACY_NS", -(10**18))
    monkeypatch.setattr(M, "CACHE_MAX", 4)
    monkeypatch.setattr(M, "open_store", lambda p, read_only=False: contextlib.nullcontext(None))
    monkeypatch.setattr(M, "call", lambda conn, name, a: {"echo": a})
    M._CACHE.clear()
    errors = []

    def work(t):
        try:
            for i in range(300):
                out, _ = M._cached_call(DEFAULT_DB, "sovctx_why", {"id": f"{t}:{i % 7}"})
                assert out == {"echo": {"id": f"{t}:{i % 7}"}}
        except Exception as e:  # pragma: no cover - the assertion below reports it
            errors.append(e)

    threads = [threading.Thread(target=work, args=(t,)) for t in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert errors == [] and len(M._CACHE) <= 4
    M._CACHE.clear()


def test_full_flag_is_listed_only_when_compaction_is_on(monkeypatch):
    def props(name):
        tools = M.handle({"method": "tools/list", "id": 1}, DEFAULT_DB)["tools"]
        return next(t for t in tools if t["name"] == name)["inputSchema"]["properties"]

    monkeypatch.delenv("SOVCTX_COMPACT", raising=False)
    assert "full" not in props("sovctx_agenda")
    monkeypatch.setenv("SOVCTX_COMPACT", "1")
    assert props("sovctx_agenda")["full"]["type"] == "boolean"
    assert "full" not in props("sovctx_review")


def test_compact_never_cuts_an_id_or_proof_string():
    long = "statute:" + "x" * 900
    out = cp.compact({"rows": [{"id": long, "reading": "r" * 900, "text": "t" * 900}]}, budget=100_000)
    row = out[0] if isinstance(out, list) else out["rows"][0]
    assert row["id"] == long and len(row["reading"]) == 900 and len(row["text"]) == 300
