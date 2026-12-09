"""Receipts: freeze, verify, recheck, steady. Uses the committed store copy (read-only data, scratch file)."""

import copy
import shutil
import sys
from pathlib import Path

import pytest
import relate

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from sovctx import queries as q  # noqa: E402
from sovctx import reliance as RL  # noqa: E402

FLAGGED = "rule:salestax-filing:US-CO"
CLEAN = "rule:salestax-rate:US-TX"


@pytest.fixture(scope="module")
def conn(tmp_path_factory):
    dst = tmp_path_factory.mktemp("db") / "s.rl"
    shutil.copy(ROOT / "store" / "sovctx.rl", dst)
    c = relate.connect(str(dst))
    yield c
    c.close()


def test_flagged_receipt_says_check_first(conn):
    r = RL.receipt(conn, FLAGGED, today="2026-12-09")
    assert r["status"] == "check-first" and r["supports"] and RL.verify(r)
    assert "not" in r["disclaimer"].lower() and "Re-read" in r["say"]


def test_clean_receipt_never_claims_current(conn):
    r = RL.receipt(conn, CLEAN, today="2026-12-09")
    assert r["status"] == "no-signal" and "not proof" in r["say"]


def test_receipt_is_deterministic(conn):
    assert RL.receipt(conn, FLAGGED, today="2026-12-09") == RL.receipt(conn, FLAGGED, today="2026-12-09")


def test_recheck_same_then_changed(conn):
    r = RL.receipt(conn, FLAGGED, today="2026-12-09")
    assert RL.recheck(conn, r)["verdict"] == "same"
    old = copy.deepcopy(r)
    old["supports"][0]["last_change"] = "2001-01-01"  # as if the support had not changed back then
    old["hash"] = RL._hash({k: v for k, v in old.items() if k != "hash"})
    res = RL.recheck(conn, old)
    assert res["verdict"] == "changed" and res["diff"][0]["what"] == "changed"


def test_tampered_receipt_is_rejected(conn):
    r = RL.receipt(conn, CLEAN, today="2026-12-09")
    r["status"] = "check-first"
    assert RL.recheck(conn, r)["verdict"] == "tampered"


def test_missing_item(conn):
    r = RL.receipt(conn, CLEAN, today="2026-12-09")
    r["item"]["id"] = "rule:nope"
    r["hash"] = RL._hash({k: v for k, v in r.items() if k != "hash"})
    assert RL.recheck(conn, r)["verdict"] == "missing"


def test_unknown_id_errors(conn):
    with pytest.raises(q.QueryError):
        RL.receipt(conn, "rule:nope")


def test_steady_excludes_flagged(conn):
    out = RL.steady(conn, "finance", 50)
    ids = {i["id"] for i in out["items"]}
    assert CLEAN in ids and FLAGGED not in ids and "not that the item is current" in out["say"]


def test_relied_matches_typo_and_counts_dependents(conn):
    r = RL.relied(conn, "C.R.S. 39-26-105", today="2026-12-09")
    assert r["verdict"] == "changed-recently" and r["rests_on_it"] >= 1 and r["flagged_among_them"] >= 1
    assert "Not legal" in r["disclaimer"]


def test_relied_old_change_is_no_change_not_proof(conn):
    r = RL.relied(conn, "C.R.S. 39-26-105", today="2040-01-01")
    assert r["verdict"] == "no-change-on-file" and "Not proof" in r["say"]


def test_relied_unknown_section(conn):
    assert RL.relied(conn, "Tex. Tax Code 999999")["verdict"] in ("not-found", "pick-one")


def test_receipt_renders_as_valid_json_render_card(conn):
    from sovctx import render

    s = render.render(conn, "receipt", FLAGGED)
    assert s["problems"] == [] and "Not investment" in repr(s["elements"])
    with pytest.raises(q.QueryError):
        render.render(conn, "receipt")
