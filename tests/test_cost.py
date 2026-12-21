"""Agent cost: the numbers must match the records they come from, and what is not recorded must not look like zero."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from sovctx import cost

ROOT = Path(__file__).resolve().parents[1]
node = pytest.mark.skipif(shutil.which("node") is None, reason="needs node")
A = {a["id"]: a for a in cost.collect()["agents"]}


def test_decide_ledger_matches_the_file_line_by_line():
    rows = [json.loads(l) for l in (ROOT / "improve/model-calls.jsonl").read_text().splitlines()]
    assert A["decide"]["calls"] == len(rows)
    assert A["decide"]["wasted_calls"] == sum(1 for r in rows if not r["ok"])
    # estimated tokens are characters / 4, and the agent says so
    assert A["decide"]["estimated"] is True
    assert (
        abs(A["decide"]["tokens"] - sum(r["chars_in"] + r["chars_out"] for r in rows) / 4)
        <= len({(r["stage"], r["model"]) for r in rows}) * 2
    )


def test_desk_agents_match_the_published_bench_numbers():
    d = json.loads((ROOT / "bench/runs/agents-live-nemotron.json").read_text())
    b, l = d["blind"], d["leases"]
    a = A["desk-agents"]
    assert a["calls"] == b["model_calls"] + l["model_calls"] == 55
    assert a["wasted_calls"] == b["wasted_calls"] + l["wasted_calls"] == 31
    assert a["wasted_tokens"] == b["wasted_tokens"] + l["wasted_tokens"] == 6417
    assert a["waste_share"] == round(31 / 55, 3)
    assert a["usd"] == 0.0  # a free-tier model, priced by the repo's own statement


def test_harness_cost_scales_the_per_run_mean_by_the_number_of_runs():
    d = json.loads((ROOT / "harness/live/runs/qwen3b-cpu/results.json").read_text())
    n = len(d["runs"])
    row = next(r for r in cost.collect()["rows"] if r["run"] == "qwen3b-cpu" and r["mode"] == "baseline")
    assert row["tokens_in"] == round(d["summary"]["baseline"]["tokens_in"]["mean"] * n)
    assert row["wasted_tokens"] is None  # the meter does not say what was wasted, so it is not guessed


def _root(tmp_path):
    (tmp_path / "ontology").mkdir()
    for n in ("agents.json", "pricing.json"):
        shutil.copy(ROOT / "ontology" / n, tmp_path / "ontology" / n)
    return tmp_path


def test_an_agent_with_no_recorded_calls_is_not_reported_as_free(tmp_path):
    c = cost.collect(_root(tmp_path))
    for k in ("chat", "mcp", "codemode"):
        a = {x["id"]: x for x in c["agents"]}[k]
        assert a["metered"] is False and a["usd"] is None  # a meter exists, but nothing has been counted yet
    assert "UNMETERED" in cost.render(c)


def test_metered_calls_are_counted_per_agent(tmp_path, monkeypatch):
    from sovctx import meter

    monkeypatch.setenv("SOVCTX_METER_PATH", str(tmp_path / "improve" / "agent-calls.jsonl"))
    meter.record("chat", "model-call", model="m", tokens_in=100, tokens_out=20, ms=5, ok=True)
    meter.record("chat", "model-call", model="m", chars_in=400, chars_out=80, ms=5, ok=False)
    with pytest.raises(ValueError):
        with meter.timed("mcp", "search"):
            raise ValueError("x")
    with meter.timed("mcp", "search"):
        pass
    meter.record("codemode", "run", chars_in=50, ms=12, ok=True)
    a = {x["id"]: x for x in cost.collect(_root(tmp_path))["agents"]}
    assert a["chat"]["calls"] == 2 and a["chat"]["wasted_calls"] == 1 and a["chat"]["metered"] is True
    assert a["chat"]["estimated"] is True  # one row had no reported tokens, so characters / 4 stand in
    assert a["chat"]["tokens"] == 120 + 120
    assert a["mcp"]["calls"] == 2 and a["mcp"]["wasted_calls"] == 1 and a["mcp"]["tokens"] == 0
    assert a["codemode"]["calls"] == 1 and a["codemode"]["tokens"] == 0 and a["codemode"]["usd"] == 0.0


def test_metering_never_raises_on_an_unwritable_path(monkeypatch):
    from sovctx import meter

    monkeypatch.setenv("SOVCTX_METER_PATH", "/proc/nope/agent-calls.jsonl")
    meter.record("mcp", "x")
    with meter.timed("mcp", "x"):
        pass
    monkeypatch.setenv("SOVCTX_METER", "off")
    meter.record("mcp", "x")


def test_a_model_with_no_listed_price_has_no_dollar_figure():
    assert A["decide"]["usd"] is None  # failed calls carry no model name, so they cannot be priced
    priced = {m["match"] for m in json.loads((ROOT / "ontology/pricing.json").read_text())["models"]}
    for r in cost.collect()["rows"]:
        if r["model"] is None:
            assert r["usd"] in (
                None,
                0.0,
            )  # a tool with no model (mcp, codemode) costs nothing; it is not priced, it has no price
        elif r["usd"] is not None:
            assert r["model"] in priced


def test_every_declared_agent_file_exists_and_meters_are_known():
    for a in json.loads((ROOT / "ontology/agents.json").read_text())["agents"]:
        assert (ROOT / a["file"]).exists() and all((ROOT / u).exists() for u in a["uses"]), a["id"]
        assert a["meter"] in {None, "decide-ledger", "bench-live", "harness-runs", "agent-calls"}


@node
def test_agents_join_the_supergraph_with_their_cost():
    r = subprocess.run(
        [
            "node",
            "-e",
            f"""const G=require('{ROOT}/explorer/supergraph.js'),S=require('{ROOT}/ontology/supergraph.json');
    const C={json.dumps(cost.collect())};const g=G.build(S,null);const a=G.agents(g,C);
    console.log(JSON.stringify({{n:a.length,desk:a.find(x=>x.id==='desk-agents').cost.calls,chat:a.find(x=>x.id==='chat').cost.metered,
    files:a.find(x=>x.id==='decide').files,dangling:g.dangling.length}}))""",
        ],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert r.returncode == 0, r.stderr
    o = json.loads(r.stdout)
    assert o["n"] == 6 and o["desk"] == 55 and o["chat"] is False and o["dangling"] == 0
    assert "src/sovctx/decide.py" in o["files"]
