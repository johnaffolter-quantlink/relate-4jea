"""What the Trend and Calendar blocks SHOW is what the store HOLDS.

The page is driven in a real browser (Playwright, skipped when absent); the expected figures are computed here from the same
sources through the MCP tools, with its own arithmetic, so a wrong binding, a wrong year rule or a wrong month shows up as a
disagreement between the two, not as two copies of one mistake.
"""

import datetime
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from sovctx import mcp_server as m  # noqa: E402

PAGE = ROOT / "explorer" / "standalone.html"
JS = r"""
const { chromium } = require('playwright');
(async () => {
  const doc = {v:1,pages:[{id:'p1',name:'Blocks',blocks:[
    {id:'tr',type:'trend',x:0,y:0,w:6,h:5,props:{title:'T',periods:3,partial:process.argv[3]},src:{id:'q:amend_all_years',shape:{as:'chart',x:'y',y:'n'}}},
    {id:'ca',type:'calendar',x:6,y:0,w:6,h:6,props:{title:'C'},src:{id:'q:amend_dates',shape:{as:'calendar',title:'id',start:'at'}}}]}]};
  const b = await chromium.launch(); const p = await b.newPage({viewport:{width:1440,height:1000}});
  const ready = () => p.waitForFunction(() => document.documentElement.dataset.ready === 'true', null, {timeout:120000});
  await p.goto('file://' + process.argv[2]); await ready();
  await p.evaluate((d) => { localStorage.clear(); localStorage.setItem('sovctx-builder-v1', JSON.stringify(d)) }, doc);
  await p.reload(); await ready(); await p.evaluate(() => { location.hash = '#builder' }); await p.waitForSelector('.bd-b');
  const g = p.getByRole('button',{name:'Got it'}); if (await g.isVisible().catch(()=>false)) await g.click();
  await p.waitForSelector('.cv-trend svg'); await p.waitForSelector('.cv-cal-t');
  console.log(JSON.stringify({k:(await p.locator('.cv-trend-k').innerText()).split('\n'), note:await p.locator('.cv-left').allInnerTexts(), month:await p.locator('.cv-cal-bar b').innerText()}));
  await b.close();
})();
"""


@pytest.fixture(autouse=True)
def _quiet(monkeypatch):
    monkeypatch.setenv("SOVCTX_TOOLS", "all")
    monkeypatch.setenv("SOVCTX_METER", "off")  # reading the store for a comparison is not agent cost


def tool(name):
    r = m.handle(
        {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": {}}}, m.DEFAULT_DB
    )
    out = json.loads(r["content"][0]["text"])
    return out["rows"] if isinstance(out, dict) else out


def drive(partial):
    node = shutil.which("node")
    if not node or not PAGE.exists():
        pytest.skip("node or the built page is missing")
    gp = subprocess.run(["npm", "root", "-g"], capture_output=True, text=True).stdout.strip()
    env = {**os.environ, "NODE_PATH": gp + os.pathsep + os.environ.get("NODE_PATH", "")}
    r = subprocess.run([node, "-e", JS, "x", str(PAGE), partial], capture_output=True, text=True, env=env, timeout=180)
    if "Cannot find module 'playwright'" in r.stderr:
        pytest.skip("Playwright is not installed")
    assert r.returncode == 0, r.stderr[-800:]
    return json.loads(r.stdout.strip().splitlines()[-1])


def expected_trend(skip):
    rows = sorted(tool("sovctx_get_amend_all_years"), key=lambda r: r["y"])
    this = datetime.date.today().year
    if skip and rows and int(rows[-1]["y"]) >= this:
        rows = rows[:-1]
    last = [r["n"] for r in rows[-3:]]
    return rows[-1], round(sum(last) / 3), f"{min(last)} to {max(last)}"


def test_trend_figures_are_the_stores_with_the_unfinished_year_left_out():
    latest, nxt, rng = expected_trend(True)
    got = drive("skip")
    assert got["k"][0] == str(latest["n"]) and f"({latest['y']})" in got["k"][1], got
    assert str(nxt) in got["k"][2:4] and rng in got["k"], got
    this = str(datetime.date.today().year)
    if any(r["y"] == this for r in tool("sovctx_get_amend_all_years")):
        assert got["note"] == [f"{this} left out: the year is not over."]


def test_keeping_the_unfinished_year_shows_it_and_no_note():
    latest, nxt, rng = expected_trend(False)
    got = drive("keep")
    assert got["k"][0] == str(latest["n"]) and f"({latest['y']})" in got["k"][1] and got["note"] == [], got


def test_calendar_month_and_count_are_the_latest_month_with_dated_rows():
    rows = tool("sovctx_get_amend_dates")
    ym = max(r["at"][:7] for r in rows)
    want = sum(1 for r in rows if r["at"][:7] == ym)
    label = datetime.date(int(ym[:4]), int(ym[5:]), 1).strftime("%B %Y")
    got = drive("skip")
    assert got["month"] == f"{label} ({want})", got
    assert re.fullmatch(r"[A-Z][a-z]+ \d{4} \(\d+\)", got["month"])
