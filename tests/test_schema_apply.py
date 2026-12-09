import shutil
from pathlib import Path

import pytest

from sovctx import schema
from sovctx.db import open_store

STORE = Path(__file__).resolve().parent.parent / "store" / "sovctx.rl"


def test_apply_is_idempotent_and_checks_ok(tmp_path):
    from sovctx.cli import init_store

    p = tmp_path / "n.rl"
    init_store(p, seed="none")
    with open_store(p) as conn:
        assert schema.check(conn)["graph_type"]
        schema.apply(conn)
        assert schema.check(conn)["ok"]
        schema.apply(conn)  # idempotent
        assert schema.check(conn)["ok"]


def test_committed_store_upgrades_in_place(tmp_path):
    if not STORE.exists():
        pytest.skip("committed store not present")
    p = tmp_path / "s.rl"
    shutil.copyfile(STORE, p)
    with open_store(p) as conn:
        before = conn.execute("MATCH (n) RETURN count(n) AS n").fetchall()
        schema.apply(conn)
        assert schema.check(conn)["ok"]
        assert conn.execute("MATCH (n) RETURN count(n) AS n").fetchall() == before
