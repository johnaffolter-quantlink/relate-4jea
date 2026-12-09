"""Zero-config setup: every row has a status and a working fallback; keys never leak and never land in the repo."""

import json
import os
import stat
import time

import pytest
from sovharness import setup as K

KEYS = [s.key_env for s in K.SERVICES if s.key_env] + ["SOVCTX_ALLOW_REMOTE"]


@pytest.fixture(autouse=True)
def clean(monkeypatch, tmp_path, db):
    for k in KEYS:
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(K, "KEYS_FILE", tmp_path / "cfg" / "keys.env")
    monkeypatch.setenv("SOVCTX_DB", str(db))


def no_probe(_):
    return False


def test_no_keys_everything_still_has_a_path():
    st = K.status(probe=no_probe)
    assert st["model_in_use"] == "Recorded run" and "no keys" in st["headline"]
    for r in st["rows"]:
        assert r["status"] and r["using"]
    assert {r["id"]: r["status"] for r in st["rows"]}["anthropic"] == "Needs a key"


def test_offline_test_uses_real_cached_data():
    res = {r["id"]: r for r in K.test(live=False)}
    assert (
        res["courtlistener"]["source"] == "cached pack"
        and res["courtlistener"]["ok"]
        and "opinions" in res["courtlistener"]["sample"]
    )
    assert res["replay"]["source"] == "recorded run" and res["replay"]["ok"]
    assert all(r["ok"] for r in res.values())


def test_remote_key_without_opt_in_is_not_used(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-secret-1234")
    st = K.status(probe=no_probe)
    row = next(r for r in st["rows"] if r["id"] == "anthropic")
    assert row["status"] == "Key saved, remote off" and row["key"] == "set, ends ...1234"
    assert "sk-ant-secret" not in json.dumps(st)
    assert K.test("anthropic")[0]["source"] != "live"  # no network call to a remote model without opt-in


def test_save_key_is_private_and_outside_repo(tmp_path, monkeypatch):
    p = K.save_key("FRED_API_KEY", "abcd1234efgh5678", tmp_path / "cfg" / "keys.env")
    assert stat.S_IMODE(p.stat().st_mode) == 0o600 and os.environ["FRED_API_KEY"] == "abcd1234efgh5678"
    with pytest.raises(ValueError):
        K.save_key("FRED_API_KEY", "x" * 16, K.HERE.parents[2] / "keys.env")
    monkeypatch.delenv("FRED_API_KEY")
    assert K.load_keys(p) == {"FRED_API_KEY": True}


def test_polite_limiter_spaces_calls():
    lim = K.Polite()
    lim.set("example.invalid", 20)
    t0 = time.monotonic()
    for _ in range(5):
        lim.wait("example.invalid")
    assert time.monotonic() - t0 >= 0.19


def test_walkthrough_never_types():
    plan = K.walkthrough_plan("openrouter")
    assert plan["open"].startswith("https://openrouter.ai") and "type into fields" in plan["never"]


def test_mcp_setup_tool(db, monkeypatch):
    from sovharness import server as S

    monkeypatch.setenv("SOVCTX_SETUP_OFFLINE", "1")
    st = S.call_new("sovctx_setup", {}, db)
    assert st["rows"] and "keys_file" in st
    steps = S.call_new("sovctx_setup", {"cmd": "steps", "id": "fred"}, db)
    assert steps["signup"].startswith("https://fredaccount") and "never through MCP" in steps["store_key"]
