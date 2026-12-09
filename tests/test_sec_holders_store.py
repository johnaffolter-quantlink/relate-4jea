"""The public 13F/insider builder parses the SEC data sets the way the pack needs (tiny fixtures, no network)."""

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import sec_holders_store as S  # noqa: E402

FIX = ROOT / "tests" / "fixtures" / "sec13f"


def test_13f_keeps_shares_only_sums_share_classes_and_marks_restatements():
    reps = {r["accession"]: r for r in S.read_form13f(FIX / "f13", S.load_universe())}
    assert set(reps) == {"A1", "A2"}  # the 13F-NT has no positions; a non-universe CUSIP is dropped
    a1 = reps["A1"]
    assert a1["kind"] == "original" and a1["manager_name"] == "Fund One" and a1["manager_cik"] == "42"
    assert a1["positions"] == [
        {"ticker": "GOOGL", "shares": 15.0, "value_usd": 150.0}
    ]  # GOOGL + GOOG summed, call row dropped
    assert reps["A2"]["kind"] == "restatement" and reps["A2"]["filed"] == "2025-03-01"


def test_insider_filings_keep_roles_and_titles_and_never_read_addresses():
    fs = S.read_form345(FIX / "f345", S.load_universe())
    assert len(fs) == 1 and fs[0]["ticker"] == "GOOGL"  # the non-universe issuer is dropped
    o = fs[0]["owners"][0]
    assert o == {"cik": "7", "name": "Doe Jane", "roles": ["Director", "Officer"], "title": "CFO"}
    assert "Secret" not in repr(fs)


def test_download_refuses_without_a_contact_user_agent(monkeypatch, tmp_path):
    monkeypatch.delenv("SEC_USER_AGENT", raising=False)
    with pytest.raises(SystemExit, match="SEC_USER_AGENT"):
        S.download(tmp_path)
