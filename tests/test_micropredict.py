"""Micropredictions: skill maths, tamper evidence, one commit per period, resolution, level series, the in-store registry."""

import json

import relate

from sovctx import micropredict as mp
from sovctx import reason as R

DS = {"id": "ds:t", "kind": "count", "title": "t"}


def test_the_baseline_has_zero_skill_against_itself_and_a_bad_method_is_negative():
    y = [10 + (i % 3) for i in range(40)]
    bt = mp.backtest(y)
    assert bt["naive"]["skill"] == 0.0
    bad = lambda h: h[-1] + 1000  # noqa: E731
    mp.METHODS["bad"] = bad
    try:
        assert mp.backtest(y)["bad"]["skill"] < 0
    finally:
        del mp.METHODS["bad"]


def test_band_covers_a_steady_series_near_its_level():
    y = [100 + (7 * i) % 11 for i in range(60)]
    cov = mp.backtest(y)["mean"]["coverage"]
    assert 0.6 <= cov <= 1.0


def test_a_level_series_forecasts_the_change_and_returns_to_a_value():
    values = [100 * 1.02**i for i in range(40)]
    ds = {"id": "ds:l", "kind": "level", "title": "l"}
    rec = mp.make_forecast(ds, list(range(2000, 2040)), values)
    assert rec["period"] == 2040 and rec["low"] <= rec["point"] <= rec["high"]
    assert values[-1] < rec["point"] < values[-1] * 1.1  # about +2%, not a wild level


def test_counts_are_never_negative():
    y = [0, 1, 0, 0, 2, 0, 1, 0, 0, 1] * 4
    rec = mp.make_forecast(DS, list(range(2000, 2040)), y)
    assert rec["low"] >= 0


def test_too_little_history_gives_no_forecast():
    assert mp.make_forecast(DS, [1, 2, 3], [1, 2, 3]) is None


def test_a_committed_forecast_is_hashed_and_an_edit_is_detected():
    rec = mp.make_forecast(DS, list(range(2000, 2040)), [5 + i % 4 for i in range(40)])
    assert mp.verify(rec)
    assert not mp.verify({**rec, "high": rec["high"] + 1})


def test_one_forecast_per_dataset_and_period_and_resolution_happens_once(tmp_path):
    log = tmp_path / "f.jsonl"
    periods, vals = list(range(2000, 2040)), [5 + i % 4 for i in range(40)]
    rec = mp.make_forecast(DS, periods, vals)
    assert mp.commit(rec, log) and not mp.commit({**rec, "point": 999}, log)
    assert mp.resolve(DS, periods, vals, log) == []  # its period has not arrived
    vals2 = [*vals, 7.0]
    first = mp.resolve(DS, [*periods, 2040], vals2, log)
    assert len(first) == 1 and first[0]["actual"] == 7.0 and first[0]["inBand"] in (True, False)
    assert mp.resolve(DS, [*periods, 2040], vals2, log) == []
    assert mp.scorecard(log)["resolved"] == 1


def test_an_edited_forecast_is_never_scored(tmp_path):
    log = tmp_path / "f.jsonl"
    periods, vals = list(range(2000, 2040)), [5 + i % 4 for i in range(40)]
    rec = mp.make_forecast(DS, periods, vals)
    log.write_text(json.dumps({**rec, "low": -1e9, "high": 1e9}) + "\n")  # widened after the fact
    assert mp.resolve(DS, [*periods, 2040], [*vals, 50.0], log) == []


def test_registry_entries_carry_licence_citation_and_a_known_kind():
    for d in mp.datasets():
        assert d["licence"] and d["citation"] and d["kind"] in ("count", "level") and d["cadence"] == "year"


def test_the_in_store_series_run_traced_as_the_forecast_agent(tmp_path, monkeypatch):
    from sovctx import calls

    log = tmp_path / "calls.jsonl"
    monkeypatch.setattr(calls, "LOG", log)
    conn = relate.connect(str(R.ROOT / "store" / "sovctx.rl"), read_only=True)
    out = mp.run(conn, log=tmp_path / "f.jsonl", commit_it=True)
    assert len(out) == 3 and all(o["forecast"] for o in out)
    rows = [json.loads(x) for x in log.read_text().splitlines()]
    assert len(rows) == 3 and {r["agent"] for r in rows} == {"forecast"} and all(r["cost_usd"] == 0 for r in rows)
    assert all(mp.verify(o["forecast"]) for o in out)
