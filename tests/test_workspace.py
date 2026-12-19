"""The .sovws workspace file: Python reads what the browser writes, and the browser reads what Python writes."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

pytest.importorskip("pycrdt")
from sovctx import workspace as wsp  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests" / "fixtures" / "canvas.sovws"


def test_reads_the_browser_file_and_its_receipt():
    ws = wsp.Workspace.load(FIXTURE)
    assert ws.counts() == {"cards": 2, "links": 1, "groups": 1, "reviews": 1}
    assert ws.cards()["statute:C.R.S. § 5-12-102"]["locked"] is True
    assert ws.verify() == {"opinion:cap:12565508": True}  # same bytes hashed in both runtimes


def test_refuses_other_files(tmp_path):
    bad = tmp_path / "x.sovws"
    bad.write_bytes(b"{}")
    with pytest.raises(ValueError):
        wsp.Workspace.load(bad)
    bad.write_bytes(b'SOVWS/1\n{"schema":"sovws/9","encoding":"yjs-update-v1"}\n')
    with pytest.raises(ValueError):
        wsp.Workspace.load(bad)


def test_two_copies_merge_without_loss(tmp_path):
    a, b = wsp.Workspace.load(FIXTURE), wsp.Workspace.load(FIXTURE)
    a.add_card("note:a", text="from agent A")
    b.add_card("note:b", text="from agent B")
    b.review("statute:C.R.S. § 5-12-102", "dismissed", reason="not yet checked")
    a.merge(b.save(tmp_path / "b.sovws"))
    assert {"note:a", "note:b"} <= set(a.cards())
    assert set(a.verify().values()) == {True} and len(a.reviews()) == 2


@pytest.mark.skipif(
    not shutil.which("node") or not (ROOT / "node_modules" / "yjs").exists(), reason="needs node and npm install"
)
def test_browser_reads_what_python_writes(tmp_path):
    ws = wsp.Workspace.load(FIXTURE)
    ws.add_card("note:py", text="Added by a Python agent", x=0, y=-200)
    out = ws.save(tmp_path / "py.sovws", title="from python")
    js = (
        "import {readFileSync} from 'node:fs';import {createWorkspace,Y} from './explorer/src/ws/workspace.js';"
        "const w=createWorkspace(new Y.Doc());const h=w.importFile(readFileSync(process.argv[1]));"
        "console.log(JSON.stringify({title:h.title,cards:Object.keys(w.read().cards),reviews:Object.keys(w.reviews())}))"
    )
    r = subprocess.run(
        ["node", "--input-type=module", "-e", js, str(out)], cwd=ROOT, capture_output=True, text=True, check=True
    )
    got = json.loads(r.stdout)
    assert got["title"] == "from python" and "note:py" in got["cards"] and got["reviews"] == ["opinion:cap:12565508"]
