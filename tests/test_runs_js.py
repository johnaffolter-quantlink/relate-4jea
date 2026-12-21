"""The runs table: sort, search, page and keyboard steps (Node, pure core), and its data from the traced log."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from sovctx import costs

ROOT = Path(__file__).resolve().parent.parent
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")

ROWS = [
    {
        "id": "r1",
        "agent": "decide",
        "purpose": "b run",
        "calls": 1,
        "failed": 0,
        "ms": 9,
        "cost_usd": 0.0,
        "at": "2026-12-01T00:00:00Z",
        "list": [],
    },
    {
        "id": "r2",
        "agent": "schedule",
        "purpose": "a run",
        "calls": 3,
        "failed": 1,
        "ms": 5,
        "cost_usd": 0.5,
        "at": "2026-12-02T00:00:00Z",
        "list": [],
    },
    {
        "id": "r3",
        "agent": "decide",
        "purpose": "c run",
        "calls": 3,
        "failed": 0,
        "ms": 7,
        "cost_usd": 0.1,
        "at": "2026-12-03T00:00:00Z",
        "list": [],
    },
]


def node(expr):
    js = f"const m=require('{ROOT}/explorer/runs.js');const rows={json.dumps(ROWS)};console.log(JSON.stringify({expr}))"
    return json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)


def ids(opts):
    return node(f"m.selectRuns(rows,{json.dumps(opts)}).map(r=>r.id)")


def test_sort_directions_and_ties():
    assert ids({"key": "purpose", "dir": "asc"}) == ["r2", "r1", "r3"]
    assert ids({"key": "calls", "dir": "desc"}) == ["r3", "r2", "r1"]  # a tie keeps the newest first
    assert ids({"key": "at", "dir": "asc"}) == ["r1", "r2", "r3"]
    assert node("m.nextSort({key:'at',dir:'desc'},'at')") == {"key": "at", "dir": "asc"}
    assert node("m.nextSort({key:'at',dir:'desc'},'purpose')") == {"key": "purpose", "dir": "asc"}


def test_search_and_agent_filter():
    assert ids({"q": " RUN "}) == ["r3", "r2", "r1"]
    assert ids({"agent": "decide"}) == ["r3", "r1"]
    assert ids({"q": "r2", "agent": "decide"}) == []


def test_paging_and_keys_stay_in_bounds():
    p = node("(({slice,...rest})=>({n:slice.length,...rest}))(m.pageOf(rows,9,2))")
    assert p == {"n": 1, "at": 1, "pages": 2, "from": 3, "to": 3, "total": 3}
    assert node("m.pageOf([],0,50).from") == 0
    assert node(
        "[m.stepRow(0,'ArrowUp',3),m.stepRow(2,'ArrowDown',3),m.stepRow(1,'End',3),m.stepRow(1,'Home',3),m.stepRow(1,'x',3)]"
    ) == [0, 2, 2, 0, None]


def test_run_table_lists_each_run_with_its_calls(monkeypatch):
    rs = [
        {
            "at": "2026-12-09T10:00:00Z",
            "stage": "s",
            "ok": True,
            "agent": "a",
            "run": "r",
            "purpose": "p",
            "span": "1",
            "ms": 1,
            "cost_usd": 0.0,
        },
        {
            "at": "2026-12-09T10:00:01Z",
            "stage": "t",
            "ok": False,
            "agent": "a",
            "run": "r",
            "purpose": "t",
            "parent": "1",
            "span": "2",
            "ms": 2,
            "cost_usd": 0.0,
        },
    ]
    t = costs.board(rs, {"default": None, "agents": {"a": 0}})["run_table"]
    assert [r["id"] for r in t] == ["r"] and t[0]["calls"] == 2 and t[0]["failed"] == 1
    assert [c["depth"] for c in t[0]["list"]] == [0, 1] and t[0]["more"] == 0


def test_entry_points_and_the_built_page_are_connected():
    assert "SOV.openRuns" in (ROOT / "explorer" / "workspace.js").read_text()
    assert "'openRuns'" in (ROOT / "explorer" / "schedule.js").read_text()  # the shared switcher lists it
    page = (ROOT / "explorer" / "standalone.html").read_text()
    assert "installRuns(AGENT_BOARD)" in page and "function installRuns(board)" in page
