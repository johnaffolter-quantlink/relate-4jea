import importlib.util
import json
import shutil
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent


def load(name):
    spec = importlib.util.spec_from_file_location(name, REPO / "tools" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_mcp_tool_contract_matches_export():
    exp = load("export_contracts")
    assert exp.OUT.read_text() == exp.render(), "tool contract changed: run python tools/export_contracts.py"


def test_store_hash_refuses_a_changed_file(tmp_path):
    from sovctx import integrity

    f = tmp_path / "s.rl"
    f.write_bytes(b"abc")
    f.with_name("s.rl.sha256").write_text(integrity.store_hash(f) + "\n")
    assert integrity.verify(f)
    f.write_bytes(b"abd")
    with pytest.raises(ValueError):
        integrity.verify(f)


def test_committed_store_matches_its_recorded_hash():
    from sovctx import integrity

    assert integrity.verify(REPO / "store" / "sovctx.rl")


def test_measured_page_numbers_are_in_their_records(tmp_path):
    chk = load("check_measured")
    store = tmp_path / "s.rl"
    store.write_bytes(b"x")
    from sovctx import integrity

    rec = tmp_path / "r"
    rec.mkdir()
    (rec / "h.json").write_text(json.dumps({"id": "h", "store_sha256_16": integrity.store_hash(store), "shown": {"a": "220 of 654"}}))
    page = tmp_path / "p.md"
    page.write_text("<!-- measured: h -->\n220 of 654 flagged\n")
    assert chk.check(page, rec, store) == []
    page.write_text("<!-- measured: h -->\n221 of 654 flagged\n")
    assert chk.check(page, rec, store)
