"""The forecast card chart model and sentences (explorer/forecasts.js), run under Node."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="node missing")

CARD = {
    "title": "t",
    "kind": "count",
    "points": [[2020, 5, None, None], [2021, 7, 3, 9], [2022, 6, 4, 10]],
    "forecast": {
        "period": 2023,
        "point": 6.6,
        "low": 4,
        "high": 9,
        "coverage": 0.8,
        "undercovers": True,
        "method": "mean",
        "hash": "sha256:abc",
        "backtest": {"coverage": 0.5, "scored": 4, "skill": 0.2},
    },
}


def run(expr):
    js = (
        f"const m=require('{ROOT}/explorer/forecasts.js');const c={json.dumps(CARD)};"
        f"const t=k=>k;console.log(JSON.stringify({expr}))"
    )
    return json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)


def test_chart_model_stays_inside_the_box():
    m = run("m.chartModel(c,300,110,8)")
    ys = [float(p.split(",")[1]) for p in m["line"].split()] + [m["bar"]["y1"], m["bar"]["y2"]]
    assert all(8 - 0.1 <= y <= 102.1 for y in ys)
    assert m["dot"]["x"] > float(m["line"].split()[-1].split(",")[0])
    assert m["band"] == ""  # a band is drawn only when every point has one


def test_words_flag_narrow_band_and_skill():
    w = run("m.cardWords(c,t)")
    assert w["narrow"] == "narrow" and w["skill"] == "skill.better" and w["method"] == "method.mean"
    assert run("m.fcNum(0.0512,'level')") == "5.1%"


def test_no_forecast_no_chart():
    assert run("m.chartModel({points:[],forecast:null},300,110,8)") is None
