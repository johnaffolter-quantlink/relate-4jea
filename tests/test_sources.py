"""Generated source descriptions: current, honest about gaps, and aligned with the ontology and the binding catalog."""

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
S = json.loads((ROOT / "ontology" / "sources.json").read_text())["sources"]
API = json.loads((ROOT / "ontology" / "openapi.json").read_text())
Q = json.loads((ROOT / "ontology" / "ui-bindings.json").read_text())["queries"]
sys.path.insert(0, str(ROOT / "tools"))
import gen_sources as G  # noqa: E402


def test_every_query_has_one_source_and_one_operation():
    assert [s["id"] for s in S] == [q["id"] for q in Q]
    assert {p[1:] for p in API["paths"]} == {s["operationId"] for s in S}


def test_openapi_is_read_only_and_bounded():
    for path, ops in API["paths"].items():
        assert list(ops) == ["get"], path
        schema = ops["get"]["responses"]["200"]["content"]["application/json"]["schema"]
        assert schema["maxItems"] and ops["get"]["x-sovctx"]["readOnly"]


def test_every_row_has_a_named_schema_and_an_error_response():
    """A generated client needs a name for a returned row and a shape for a refusal; every field the source returns is required."""
    schemas = API["components"]["schemas"]
    assert API["servers"][0]["url"].startswith("http://127.0.0.1:")
    for s in S:
        op = API["paths"]["/" + s["operationId"]]["get"]
        ref = op["responses"]["200"]["content"]["application/json"]["schema"]["items"]["$ref"]
        row = schemas[ref.rsplit("/", 1)[1]]
        assert row["required"] == [f["name"] for f in s["fields"]] == list(row["properties"]), s["id"]
        assert op["responses"]["400"]["$ref"] == "#/components/responses/Error"
    assert set(schemas) == {G.row_name(s["operationId"]) for s in S} | {"Error"}


def test_openapi_validates_as_openapi_31():
    pytest.importorskip("openapi_spec_validator").validate(API)


def test_every_declared_kind_is_in_the_ontology():
    nodes, rels = G.read_ontology()
    for s in S:
        if s["hops"]["kinds"]["ok"]:
            assert set(s["kinds"]) <= set(nodes) and set(s["relations"]) <= rels, s["id"]


def test_a_gap_always_says_why_and_ready_means_no_gap():
    for s in S:
        for k, h in s["hops"].items():
            assert h["ok"] or h["why"], (s["id"], k)
        assert s["ready"] == all(h["ok"] for h in s["hops"].values())


def test_units_come_from_the_expression_not_the_name():
    out = {s["id"]: {f["name"]: f["unit"] for f in s["fields"]} for s in S}
    assert out["q:headline"]["total"] == "count"
    assert out["q:year_bounds"] == {"lo": None, "hi": None}
    assert not next(s for s in S if s["id"] == "q:year_bounds")["hops"]["unit"]["ok"]


def test_classifier_marks_planted_breaks():
    nodes = {"Event": {"at": "STRING", "id": "STRING"}}
    v = {"e": "Event"}
    assert G.classify("count(e)", v, nodes)["unit"] == "count"
    assert G.classify("substring(e.at, 0, 4)", v, nodes)["grain"] == "year"
    assert G.classify("e.nope", v, nodes)["declared"] is False
    assert G.classify("mystery(e)", v, nodes)["role"] == "unknown"
    q = {"id": "q:x", "title": "x", "cypher": "MATCH (z:Ghost) RETURN z.id AS i LIMIT 5", "params": [], "limit": 5}
    d = G.describe(q, nodes, set(), {"rows": [{"i": "a"}], "ms": 1})
    assert not d["hops"]["kinds"]["ok"] and "Ghost" in d["hops"]["kinds"]["why"] and not d["ready"]


def test_files_are_current():
    if not (ROOT / "store" / "sovctx.rl").exists():
        pytest.skip("no store")
    r = subprocess.run(
        [sys.executable, str(ROOT / "tools" / "gen_sources.py"), "--check"], capture_output=True, text=True
    )
    assert r.returncode == 0, r.stdout


def test_wired_into_the_page_and_builder():
    assert "__SOURCES__" in (ROOT / "explorer/wasm_template.html").read_text()
    assert "__SOURCES__" in (ROOT / "src/sovctx/export.py").read_text()
    assert re.search(r"sources-data", (ROOT / "explorer/builder.js").read_text())
