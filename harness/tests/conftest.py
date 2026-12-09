import os
import shutil
import sys
from pathlib import Path

import pytest

H = Path(__file__).resolve().parents[1]
SOV = Path(
    os.environ.get("SOVCTX_SRC")
    or next(c for p in H.parents for c in (p / "src", p / "sovctx" / "src") if (c / "sovctx" / "__init__.py").exists())
)
sys.path[:0] = [str(H / "src"), str(SOV)]


@pytest.fixture(scope="session")
def db(tmp_path_factory):
    src = Path(os.environ.get("SOVCTX_DB", SOV.parent / "store" / "sovctx.rl"))
    dst = tmp_path_factory.mktemp("store") / "sovctx.rl"
    shutil.copy(src, dst)
    return dst


@pytest.fixture()
def conn(db):
    from sovctx.db import open_store

    with open_store(db) as c:
        yield c
