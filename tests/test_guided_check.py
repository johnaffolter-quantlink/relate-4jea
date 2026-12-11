"""The Ask page's guided check: its measured line comes from docs/measured records, and its example ids exist."""

import json
import re
from pathlib import Path

import pytest

from sovctx import queries as q
from sovctx.db import open_store
from sovctx.export import measured_line

ROOT = Path(__file__).resolve().parent.parent
DOOR = (ROOT / "explorer" / "door.js").read_text()
NUM = re.compile(r"\d[\d,]*\.?\d*")


def test_measured_line_uses_only_record_numbers():
    m = measured_line()
    assert m, "docs/measured has no headline or evidence record"
    recs = [json.loads((ROOT / f).read_text()) for f in m["records"]]
    assert [r["kind"] for r in recs] == ["headline", "evidence"]
    shown = " ".join(str(v) for r in recs for v in r["shown"].values())
    date, rest = m["line"].split(": ", 1)
    assert date.replace("-", "") in {r["id"][:8] for r in recs}
    for num in NUM.findall(rest):
        assert num.rstrip(".,") in shown, num
    for r in recs:
        assert r["what"] in m["line"]
        assert str(r["shown"][next(iter(r["shown"]))]) in m["line"]


def test_page_gets_the_measured_line_at_build_time():
    assert "const DOOR_MEASURED = __MEASURED__;" in DOOR
    assert '.replace("__MEASURED__"' in (ROOT / "src" / "sovctx" / "export.py").read_text()
    page = ROOT / "explorer" / "standalone.html"
    if not page.exists():
        pytest.skip("page not built")
    text = page.read_text()
    assert "__MEASURED__" not in text
    assert "const DOOR_MEASURED = " + json.dumps(measured_line()) + ";" in text


def test_example_chips_name_real_nodes():
    ids = re.findall(r"\['[^']+', '[^']+', '([^']+)'\]", DOOR.split("const DOOR_CHIPS", 1)[1].split("];", 1)[0])
    example = re.search(r"const DOOR_EXAMPLE = '([^']+)'", DOOR).group(1)
    assert len(ids) == 3 and example in ids
    with open_store(ROOT / "store" / "sovctx.rl") as c:
        for i in ids:
            assert q.run(c, "MATCH (n {id: $i}) RETURN n.id AS id", params={"i": i}, limit=1)["rows"], i
