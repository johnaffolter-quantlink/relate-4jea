"""Cost tracing: tags reach the log, the view groups by agent, budgets are per agent, runs read as a tree."""

import json

import pytest

from sovctx import calls, costs
from sovctx import reason as R

TABLE = {"default": {"in": 1000.0, "out": 1000.0}, "models": {}}
OK = {"usage": {"prompt_tokens": 1000, "completion_tokens": 0}}


class Resp:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return json.dumps(OK).encode()


def opener(req, timeout=0):
    return Resp()


@pytest.fixture(autouse=True)
def clean(monkeypatch, tmp_path):
    calls.reset()
    b = tmp_path / "budgets.json"
    b.write_text(json.dumps({"default": None, "agents": {}}))
    monkeypatch.setattr(calls, "BUDGETS", b)  # the shipped file caps every named agent at $0; tests choose their own
    monkeypatch.setenv("SOVCTX_ALLOW_REMOTE", "1")
    monkeypatch.setenv("SOVCTX_MONTHLY_CAP_USD", "100")


def remote(log, **kw):
    return calls.guarded_post(
        "https://api.example.com/x",
        {"max_tokens": 1},
        {},
        provider="p",
        model="m",
        opener=opener,
        log=log,
        prices=TABLE,
        min_interval=0,
        **kw,
    )


def test_calls_inside_a_context_carry_agent_run_and_parent(tmp_path):
    log = tmp_path / "l.jsonl"
    with calls.context(agent="agent-a", run="r1", purpose="turn 0"):
        remote(log)
        with calls.context(purpose="inner"):
            remote(log)
    a, b = (json.loads(x) for x in log.read_text().splitlines())
    assert a["agent"] == b["agent"] == "agent-a" and a["run"] == b["run"] == "r1"
    assert b["parent"] == a["span"] and a["parent"] is None and b["purpose"] == "inner"


def test_summary_groups_by_agent_and_sums_cost(tmp_path):
    log = tmp_path / "l.jsonl"
    for who, n in (("a", 2), ("b", 1)):
        with calls.context(agent=who, run="r"):
            for _ in range(n):
                remote(log)
    calls.record_local("forecast", 5, log=log)
    s = {x["agent"]: x for x in costs.summarise(costs.rows(log), "agent")}
    assert s["a"]["calls"] == 2 and s["b"]["calls"] == 1 and s["a"]["cost_usd"] == pytest.approx(2 * 1.0)
    assert s["a"]["estimated_usd"] == s["a"]["cost_usd"]  # priced from the default row
    assert costs.totals(costs.rows(log))["calls"] == 4


def test_local_work_is_traced_at_zero_cost(tmp_path):
    log = tmp_path / "l.jsonl"
    with calls.context(agent="forecast", run="f1"):
        calls.record_local("forecast", 12, model="mean", log=log)
    r = json.loads(log.read_text())
    assert r["agent"] == "forecast" and r["cost_usd"] == 0 and r["ms"] == 12 and r["host"] == "local"


def test_an_agent_over_its_own_budget_is_refused_while_others_run(tmp_path):
    log = tmp_path / "l.jsonl"
    calls.BUDGETS.write_text(json.dumps({"default": None, "agents": {"capped": 0.001}}))
    with calls.context(agent="free", run="r"):
        remote(log)
    with calls.context(agent="capped", run="r"), pytest.raises(calls.CallError) as e:
        remote(log)  # the pre-call estimate (about $0.006) passes its $0.001 budget
    assert e.value.kind == "cap"
    rows = costs.budgets(costs.rows(log), {"agents": {"free": 0.5}, "default": None})
    assert rows[0]["agent"] == "free" and rows[0]["over"] is True


def test_a_run_prints_as_a_tree(tmp_path):
    log = tmp_path / "l.jsonl"
    with calls.context(agent="decide", run="rr", purpose="flag 1"):
        remote(log, stage="openai")
        with calls.context(purpose="retry"):
            remote(log, stage="anthropic")
    lines = costs.trace(costs.rows(log), "rr")
    assert len(lines) == 2 and not lines[0].startswith(" ") and lines[1].startswith("  ")


def test_old_rows_without_tags_show_as_unknown_and_nothing_breaks(tmp_path):
    log = tmp_path / "l.jsonl"
    log.write_text(
        json.dumps({"at": "2026-12-01T00:00:00Z", "stage": "openai", "chars_in": 10, "chars_out": 2, "ok": True})
        + "\nnot json\n"
    )
    s = costs.summarise(costs.rows(log), "agent")
    assert s[0]["agent"] == "unknown" and s[0]["tokens_in"] == 10


def test_shipped_budgets_default_to_zero_for_every_named_agent():
    t = json.loads((R.ROOT / "ontology" / "agent-budgets.json").read_text())
    assert all(v == 0 for v in t["agents"].values()) and {
        "decide",
        "schedule",
        "forecast",
        "agent-a",
        "agent-b",
    } <= set(t["agents"])
