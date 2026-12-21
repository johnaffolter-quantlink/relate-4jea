"""The Builder document schema: generated from the code, accepts what the Builder writes, refuses what it should, and agrees with parseDoc."""

import copy
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

jsonschema = pytest.importorskip("jsonschema")
ROOT = Path(__file__).resolve().parents[1]
SCHEMA = json.loads((ROOT / "spec" / "ui" / "builder-doc.schema.json").read_text())
sys.path.insert(0, str(ROOT / "tools"))
import gen_doc_schema as G  # noqa: E402

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="needs node")
V = jsonschema.Draft202012Validator(SCHEMA)


def node(js: str):
    r = subprocess.run(
        ["node", "-e", f"const B=require('{ROOT}/explorer/builder.js');{js}"],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def starters():
    """Every starter page, with its data blocks bound the way the Builder binds them on a new page."""
    return node("""const ids=['q:headline','q:asof_counts','q:amend_upto','q:amend_all_years','q:states_flagged'];
    const docs=Object.keys(B.STARTERS).map(k=>({v:1,goal:'',pages:[{...B.newPage('P '+k,k),blocks:B.autoBind(B.newPage('P '+k,k).blocks,ids)}]}));
    console.log(JSON.stringify(docs))""")


def test_the_file_is_current_and_valid_json_schema():
    assert G.OUT.read_text() == json.dumps(G.build(), indent=1, ensure_ascii=False) + "\n"
    jsonschema.Draft202012Validator.check_schema(SCHEMA)
    assert SCHEMA["$id"].startswith("urn:sovctx:")


def test_every_block_type_the_builder_has_is_in_the_schema():
    assert set(SCHEMA["$defs"]["block"]["properties"]["type"]["enum"]) == set(
        node("console.log(JSON.stringify(Object.keys(B.TYPES)))")
    )


def test_what_the_builder_writes_is_valid_and_survives_parseDoc_unchanged():
    docs = starters() + [node("console.log(JSON.stringify(B.newDoc()))")]
    assert len(docs) >= 4
    for d in docs:
        V.validate(d)
        # unbound blocks that need data are refused by the schema; the starters above are bound where a source exists
    back = node(
        "const d=JSON.parse(process.argv[1]);console.log(JSON.stringify(B.parseDoc(JSON.stringify(d))))".replace(
            "process.argv[1]", json.dumps(json.dumps(docs[0]))
        )
    )
    assert back == docs[0]


def dashboard():
    return next(d for d in starters() if d["pages"][0]["blocks"])


def bad(mut):
    d = copy.deepcopy(dashboard())
    mut(d)
    return d


@pytest.mark.parametrize(
    "name,mut",
    [
        ("wrong version", lambda d: d.update(v=2)),
        ("no pages", lambda d: d.update(pages=[])),
        ("page without blocks", lambda d: d["pages"][0].pop("blocks")),
        ("unknown block type", lambda d: d["pages"][0]["blocks"][0].update(type="carousel")),
        ("block off the grid", lambda d: d["pages"][0]["blocks"][0].update(x=12)),
        ("zero width", lambda d: d["pages"][0]["blocks"][0].update(w=0)),
        ("prop of the wrong type", lambda d: d["pages"][0]["blocks"][0]["props"].update(text=5)),
        ("prop that is not a plain value", lambda d: d["pages"][0]["blocks"][0]["props"].update(extra={"a": 1})),
        ("goal too long", lambda d: d.update(goal="x" * 201)),
    ],
)
def test_the_schema_refuses_a_malformed_document(name, mut):
    assert not V.is_valid(bad(mut)), name


def test_a_bound_block_must_match_its_shape_and_an_unbound_one_is_a_draft_that_validate_reports():
    d = dashboard()
    stat = next(b for b in d["pages"][0]["blocks"] if b["type"] == "stat" and "src" in b)
    wrong = copy.deepcopy(d)
    next(b for b in wrong["pages"][0]["blocks"] if b["id"] == stat["id"])["src"]["shape"] = {
        "as": "table",
        "cols": ["a"],
    }
    assert not V.is_valid(wrong)
    draft = copy.deepcopy(d)
    next(b for b in draft["pages"][0]["blocks"] if b["id"] == stat["id"]).pop("src")
    assert V.is_valid(draft)
    said = node(f"const d={json.dumps(draft)};console.log(JSON.stringify(B.validate(d,['q:headline']).map(x=>x.why)))")
    assert any("no data source yet" in s for s in said)


def test_parseDoc_refuses_what_is_not_a_document_at_all():
    for text in ('{"v":2,"pages":[]}', '{"v":1,"pages":[]}', '{"v":1,"pages":[{"id":"p"}]}'):
        r = subprocess.run(
            [
                "node",
                "-e",
                f"const B=require('{ROOT}/explorer/builder.js');try{{B.parseDoc({json.dumps(text)});console.log('ok')}}catch(e){{console.log('refused')}}",
            ],
            capture_output=True,
            text=True,
        )
        assert r.stdout.strip() == "refused", text
        assert not V.is_valid(json.loads(text))


def test_trend_and_calendar_blocks_are_in_the_schema_and_checked_against_their_shapes():
    d = dashboard()
    blocks = d["pages"][0]["blocks"]
    tr = {
        "id": "t1",
        "type": "trend",
        "x": 0,
        "y": 20,
        "w": 6,
        "h": 5,
        "props": {"title": "T", "periods": 3},
        "src": {"id": "q:amend_all_years", "shape": {"as": "chart", "x": "y", "y": "n"}},
    }
    ca = {
        "id": "c1",
        "type": "calendar",
        "x": 6,
        "y": 20,
        "w": 6,
        "h": 6,
        "props": {"title": "C"},
        "src": {"id": "q:amend_dates", "shape": {"as": "calendar", "title": "id", "start": "at"}},
    }
    ok = copy.deepcopy(d)
    ok["pages"][0]["blocks"] = blocks + [tr, ca]
    assert V.is_valid(ok)
    for blk, wrong in (
        (tr, {"as": "table", "cols": ["a"]}),
        (ca, {"as": "chart", "x": "y", "y": "n"}),
        (ca, {"as": "calendar", "title": "id"}),
    ):
        mutated = copy.deepcopy(ok)
        next(b for b in mutated["pages"][0]["blocks"] if b["id"] == blk["id"])["src"]["shape"] = wrong
        assert not V.is_valid(mutated), (blk["type"], wrong)
    assert node(
        f"const d={json.dumps(ok)};console.log(JSON.stringify(B.parseDoc(JSON.stringify(d)).pages[0].blocks.filter(b=>['trend','calendar'].includes(b.type)).map(b=>b.type)))"
    ) == ["trend", "calendar"]
