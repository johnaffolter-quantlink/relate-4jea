"""The schedule calendar's pure core (explorer/calendar.js under Node): week bounds, runs by day, the now line, states, Up next."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")

TZ = "America/Chicago"
# Wednesday 2026-12-16 10:00 in Chicago (16:00 UTC); the week starts Monday 2026-12-14 00:00 (06:00 UTC).
NOW = "Date.parse('2026-12-16T16:00:00Z')"
DAILY = {
    "id": "s1",
    "target": {"kind": "node", "id": "n1"},
    "rule": {"every": "day", "at": "09:00"},
    "tz": TZ,
    "createdAt": "2026-12-01T00:00:00Z",
    "history": [],
}
WEEKLY = {
    "id": "s2",
    "target": {"kind": "node", "id": "n2"},
    "rule": {"every": "week", "days": [5], "at": "15:00"},
    "tz": TZ,
    "createdAt": "2026-12-01T00:00:00Z",
    "paused": True,
    "history": [],
}
INFO = "(id)=>({n1:{text:'Alpha',kind:'Opinion'},n2:{text:'Beta',kind:'Statute'}})[id]"


def run(expr):
    js = f"const m=require('{ROOT}/explorer/calendar.js');const now={NOW};const info={INFO};console.log(JSON.stringify({expr}))"
    return json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)


def week(schedules, extra=""):
    return f"m.weekModel({json.dumps(schedules)},m.weekStart(now,'{TZ}'),now,'{TZ}',info{extra})"


def test_week_starts_on_monday_midnight_and_shifts_cleanly():
    assert run(f"new Date(m.weekStart(now,'{TZ}')).toISOString()") == "2026-12-14T06:00:00.000Z"
    assert (
        run(f"new Date(m.weekStart(Date.parse('2026-12-20T05:59:00Z'),'{TZ}')).toISOString()")
        == "2026-12-14T06:00:00.000Z"
    )
    assert run(f"new Date(m.shiftWeek(m.weekStart(now,'{TZ}'),1,'{TZ}')).toISOString()") == "2026-12-21T06:00:00.000Z"
    # across the autumn clock change a week still starts at local midnight (Mon 2026-11-02, after Sun 11-01 fall back)
    assert (
        run(f"new Date(m.weekStart(Date.parse('2026-11-04T18:00:00Z'),'{TZ}')).toISOString()")
        == "2026-11-02T06:00:00.000Z"
    )


def test_days_hold_their_runs_in_order_with_states_and_the_now_line():
    w = run(
        f"{week([DAILY, WEEKLY])}.days.map(d=>({{n:d.events.length,today:d.today,nb:d.nowBefore,st:d.events.map(e=>e.state)}}))"
    )
    assert [d["n"] for d in w] == [1, 1, 1, 1, 2, 1, 1]
    assert [d["today"] for d in w] == [False, False, True, False, False, False, False]
    assert w[0]["st"] == ["missed"] and w[2]["st"] == ["missed"]  # 09:00 today has passed with no result
    assert w[2]["nb"] == 1  # the now line comes after today's only run
    assert (
        w[3]["st"] == ["upcoming"]
        and w[4]["st"] == ["upcoming", "upcoming"][:1] + ["paused"]
        or w[4]["st"] == ["upcoming", "paused"]
    )


def test_a_paused_schedule_is_paused_not_missed():
    assert run(f"m.runState({json.dumps(WEEKLY)},now-1000,now)") == "paused"


def test_a_recorded_result_gives_the_run_its_word():
    done = {
        **DAILY,
        "history": [{"runId": "s1@2026-12-16T15:00:00.000Z", "state": "changed", "at": "2026-12-16T15:00:05Z"}],
    }
    assert run(f"{week([done])}.days[2].events[0].state") == "changed"


def test_kind_filter_and_kinds():
    only = week([DAILY, WEEKLY], ",{kind:'Statute'}")
    assert run(f"{only}.days.reduce((a,d)=>a+d.events.length,0)") == 1
    assert run(f"m.kindsOf({json.dumps([DAILY, WEEKLY])},info)") == ["Opinion", "Statute"]


def test_up_next_skips_paused_and_is_sorted():
    u = run(f"m.upNext({json.dumps([DAILY, WEEKLY])},now,3,info).map(x=>[x.text,new Date(x.at).toISOString()])")
    assert [x[0] for x in u] == ["Alpha"] * 3 and u[0][1] == "2026-12-17T15:00:00.000Z"


def test_range_text_and_entry_points():
    assert run(f"m.rangeText(m.weekStart(now,'{TZ}'),'{TZ}')") == "Dec 14 – Dec 20"
    assert "SOV.openCalendar" in (ROOT / "explorer" / "workspace.js").read_text()
    assert "'openCalendar'" in (ROOT / "explorer" / "schedule.js").read_text()  # the shared switcher lists it
    page = (ROOT / "explorer" / "standalone.html").read_text()
    assert "installCalendar();" in page and "function installCalendar()" in page
