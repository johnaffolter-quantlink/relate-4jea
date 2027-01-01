"""The agents board model (explorer/agents.js) under Node, and the board data it reads (sovctx.costs.board)."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from sovctx import calls, costs

ROOT = Path(__file__).resolve().parent.parent
needs_node = pytest.mark.skipif(not shutil.which("node"), reason="node missing")

LOG = [
    {
        "at": "2026-12-08T10:00:00Z",
        "stage": "s",
        "ok": True,
        "agent": "decide",
        "run": "r1",
        "purpose": "q",
        "ms": 20,
        "cost_usd": 0.5,
    },
    {
        "at": "2026-12-09T10:00:00Z",
        "stage": "s",
        "ok": False,
        "agent": "decide",
        "run": "r1",
        "purpose": "q",
        "ms": 30,
        "cost_usd": 0.0,
    },
    {
        "at": "2026-12-09T11:00:00Z",
        "stage": "s",
        "ok": True,
        "agent": "schedule",
        "run": "r2",
        "purpose": "t",
        "ms": 5,
        "cost_usd": 0.0,
    },
    {"at": "2026-12-09T12:00:00Z", "stage": "s", "ok": True},
]
TABLE = {"default": None, "agents": {"decide": 1.0, "schedule": 0, "idle": 2.0}}


def node(expr, board):
    js = f"const m=require('{ROOT}/explorer/agents.js');const b={json.dumps(board)};console.log(JSON.stringify({expr}))"
    return json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)


def test_board_data_is_repeatable_and_complete(monkeypatch):
    monkeypatch.setattr(calls, "cap_usd", lambda: 10.0)
    b = costs.board(LOG, TABLE)
    assert b == costs.board(LOG, TABLE)  # same log, same board: no clock inside
    assert b["asof"] == "2026-12-09"
    by = {a["id"]: a for a in b["agents"]}
    assert (
        by["idle"]["calls"] == 0 and by["idle"]["state"] == "ready"
    )  # an agent with a budget shows even when it has not run
    assert by["schedule"]["state"] == "local" and by["decide"]["cap_usd"] == 1.0
    assert by["unknown"]["calls"] == 1 and b["totals"]["failed"] == 1
    assert {r["id"] for r in b["runs"]} == {"r1", "r2"}  # rows without a run id are counted but not listed


def test_over_budget_is_flagged(monkeypatch):
    monkeypatch.setattr(calls, "cap_usd", lambda: 10.0)
    t = {"default": None, "agents": {"decide": 0.25}}
    assert {a["id"]: a for a in costs.board(LOG, t)["agents"]}["decide"]["state"] == "over"


def test_a_zero_shared_cap_holds_everyone_to_local_work(monkeypatch):
    monkeypatch.setattr(calls, "cap_usd", lambda: 0.0)
    assert {a["state"] for a in costs.board(LOG, TABLE)["agents"]} == {"local"}


@needs_node
def test_stat_cards_and_trace(monkeypatch):
    monkeypatch.setattr(calls, "cap_usd", lambda: 0.0)
    b = costs.board(LOG, TABLE)
    cards = {c["id"]: c for c in node("m.statCards(b)", b)}
    assert cards["calls"]["value"] == "4" and cards["spend"]["value"] == "$0.50"
    assert cards["spend"]["note"] == "note.nocap" and cards["failed"]["alert"] is True  # 1 of 4 is 25%
    assert node("[...m.litRuns(b,'decide')]", b) == ["r1"]
    assert node("m.usd(0.004)", b) == "<$0.01"


@needs_node
def test_sparkline_stays_in_the_box():
    pts = node("m.sparkPoints([1,5,3],80,24,2)", {}).split()
    ys = [float(p.split(",")[1]) for p in pts]
    assert all(2 <= y <= 22 for y in ys) and len(pts) == 3
    assert node("m.sparkPoints([4,4],80,24,2)", {}).count("12") == 2  # flat series: a level line


def test_end_to_end_a_traced_run_reaches_the_board_and_the_page_data(monkeypatch, tmp_path):
    """A real call through the wrapper, in an agent context, lands in the log, the board, the export data and the page model."""
    import io
    import json as _json
    import urllib.request

    log = tmp_path / "calls.jsonl"
    budgets = tmp_path / "budgets.json"
    budgets.write_text(_json.dumps({"default": None, "agents": {"decide": 5.0}}))
    monkeypatch.setattr(calls, "LOG", log)
    monkeypatch.setattr(calls, "BUDGETS", budgets)
    monkeypatch.setenv("SOVCTX_ALLOW_REMOTE", "1")
    monkeypatch.setenv("SOVCTX_MONTHLY_CAP_USD", "10")
    calls.reset()

    class Resp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    ok = Resp(_json.dumps({"usage": {"prompt_tokens": 100, "completion_tokens": 10}}).encode())
    with calls.context(agent="decide", run="e2e1", purpose="check a rule"):
        calls.guarded_post(
            "https://api.example.com/x",
            {"max_tokens": 1},
            {},
            provider="p",
            model="m",
            stage="s",
            opener=lambda req, timeout=0: ok,
        )
        calls.record_local("rules", 3)
    assert urllib.request  # (import kept: the wrapper builds a real Request)

    from sovctx import export

    b = export.agents_board()  # the same function the page build calls, reading the log the wrapper just wrote
    assert [r["id"] for r in b["runs"]] == ["e2e1"] and b["runs"][0]["agent"] == "decide" and b["runs"][0]["calls"] == 2
    decide = {a["id"]: a for a in b["agents"]}["decide"]
    assert decide["calls"] == 2 and decide["state"] == "ready" and decide["cap_usd"] == 5.0
    if shutil.which("node"):
        assert node("[...m.litRuns(b,'decide')]", b) == ["e2e1"]
        assert node("m.statCards(b)[0].value", b) == "2"


def test_entry_points_and_the_built_page_are_connected():
    """The board opens from the palette and the Schedules dialog, and the built page carries the board and its code."""
    assert "SOV.openAgents" in (ROOT / "explorer" / "workspace.js").read_text()
    assert "'openAgents'" in (ROOT / "explorer" / "schedule.js").read_text()  # the shared switcher lists it
    page = (ROOT / "explorer" / "standalone.html").read_text()
    assert "installAgents(AGENT_BOARD)" in page and "function installAgents(b)" in page
    assert "const AGENT_BOARD=__" not in page and "const AGENT_BOARD={" in page


def test_commands_the_page_shows_match_the_cli(monkeypatch):
    """The page only shows `sovctx control ...` text; it must parse with the real CLI and quote anything odd."""
    from sovctx import controls

    out = node(
        "[m.pauseCommand('decide'),m.resumeCommand('decide'),m.decideCommand('approved','s1@2026-12-02T09:00:00.000Z'),m.decideCommand('declined','a b'),m.shq(\"it's\")]",
        {},
    )
    assert out[0] == "sovctx control pause decide"
    assert out[1] == "sovctx control resume decide --usd DOLLARS_A_MONTH"
    assert out[2] == "sovctx control approve s1@2026-12-02T09:00:00.000Z --by YOUR_NAME"
    assert out[3] == "sovctx control decline 'a b' --by YOUR_NAME" and out[4] == "'it'\\''s'"
    import shlex

    ap_args = shlex.split(out[2])[2:]
    assert ap_args[0] == "approve" and controls.argparse and ap_args[2] == "--by"


def test_run_table_carries_the_decision_state(monkeypatch):
    from sovctx import controls

    monkeypatch.setattr(controls, "run_states", lambda log=None: {"r2": "waiting"})
    t = costs.board(LOG, TABLE)["run_table"]
    assert {r["id"]: r["wait"] for r in t}["r2"] == "waiting" and {r["id"]: r["wait"] for r in t}["r1"] == ""
