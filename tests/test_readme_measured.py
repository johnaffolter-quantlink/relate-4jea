"""Every number in the README's Measured table is in the record that row cites, and the date matches the record id."""

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NUM = re.compile(r"\d[\d,]*\.?\d*")


def measured_rows():
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    section = text.split("## Measured", 1)[1].split("\n## ", 1)[0]
    return [line for line in section.splitlines() if "docs/measured/" in line]


def test_readme_measured_table_matches_records():
    rows = measured_rows()
    assert len(rows) >= 4
    for row in rows:
        cells = [c.strip() for c in row.strip("|").split("|")]
        result, record = cells[1], cells[2]
        rid = re.search(r"docs/measured/(\S+)\.json", record).group(1)
        rec = json.loads((ROOT / "docs" / "measured" / f"{rid}.json").read_text())
        shown = " ".join(str(v) for v in rec["shown"].values())
        for num in NUM.findall(result):
            assert num.rstrip(".,") in shown, (rid, num)
        day = re.search(r"\((\d{4})-(\d{2})-(\d{2})\)", record).groups()
        assert rid.startswith("".join(day)), (rid, day)
