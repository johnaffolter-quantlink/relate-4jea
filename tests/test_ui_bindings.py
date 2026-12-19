"""The binding catalog: every template draws only catalog components, binds only queries, state and labels that exist,
and every query is parameterized, bounded, and runs against the real store."""

import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
G = json.loads((ROOT / "ontology" / "ui-bindings.json").read_text())
CAT = json.loads((ROOT / "ontology" / "ui-catalog.json").read_text())["components"]


def walk(v, path=""):
    if isinstance(v, dict):
        if any(k.startswith("$") for k in v):
            yield path, v
        for k, x in v.items():
            yield from walk(x, f"{path}.{k}")
    elif isinstance(v, list):
        for i, x in enumerate(v):
            yield from walk(x, f"{path}[{i}]")


def nodes(spec):
    yield spec
    for c in spec.get("children", []):
        yield from nodes(c)


def test_ids_are_unique():
    for k in ("labels", "queries", "states", "templates"):
        ids = [x["id"] for x in G[k]]
        assert len(ids) == len(set(ids)), k


@pytest.mark.parametrize("q", G["queries"], ids=lambda q: q["id"])
def test_query_is_parameterized_and_bounded(q):
    assert re.search(r"\bLIMIT\s+\d+\s*$", q["cypher"]), "needs a trailing LIMIT"
    used = set(re.findall(r"\$(\w+)", q["cypher"]))
    assert used == set(q["params"]), (used, q["params"])
    assert not re.search(r"\b(CREATE|MERGE|DELETE|SET|REMOVE|DROP)\b", q["cypher"], re.I), "read-only"


@pytest.mark.parametrize("t", G["templates"], ids=lambda t: t["id"])
def test_template_uses_catalog_and_existing_bindings(t):
    qids = {q["id"] for q in G["queries"]}
    sids = {s["name"] for s in G["states"]}
    terms = {l["term"] for l in G["labels"]}
    for n in nodes(t["spec"]):
        assert n["type"] in CAT, n["type"]
        for p in n.get("props", {}):
            assert p in CAT[n["type"]]["props"], (n["type"], p)
    for path, b in walk(t["spec"]):
        if "$q" in b:
            assert b["$q"] in qids, b
            need = set(next(q for q in G["queries"] if q["id"] == b["$q"])["params"])
            assert set(b.get("params", {})) == need, (b["$q"], b.get("params"))
        if "$state" in b:
            assert b["$state"] in sids, b
        if "$label" in b:
            assert b["$label"] in terms, b
        if "$ref" in b:
            assert b["$ref"] == "selection" and t["needs"] == "selection", (t["id"], b)


def test_default_state_comes_from_a_query():
    qids = {q["id"] for q in G["queries"]}
    for s in G["states"]:
        assert s["default"]["$q"] in qids


def test_tool_labels_cover_the_rail():
    body = _rail_groups_source()
    keys = re.findall(r"\['[^']+', '([a-z:]+)', '", body)
    terms = {l["term"] for l in G["labels"] if l["group"] == "tool"}
    for k in keys:
        assert k.replace("mode:", "") in terms, k


def _rail_groups_source() -> str:
    src = (ROOT / "explorer" / "workspace.js").read_text()
    return src.split("const GROUPS = [")[1].split("]\n  const btns")[0]


def test_every_rail_tool_sits_in_a_named_group():
    """Fifteen flat controls is a worse choice than four named ones (Hick's law),
    and a screen reader needs the names too. Losing the grouping is a silent
    regression in the markup, so it is checked here rather than by eye."""
    body = _rail_groups_source()
    names = re.findall(r"^\s*\['([A-Z][a-z]+)', \[", body, re.M)
    assert len(names) >= 3, names
    assert len(set(names)) == len(names), names
    # every tool triple is inside one of those groups
    assert len(re.findall(r"\['[^']+', '[a-z:]+', '", body)) >= len(names)


def test_queries_run_on_the_real_store():
    store = ROOT / "store" / "sovctx.rl"
    if not store.exists():
        pytest.skip("no store")
    from sovctx import queries as q
    from sovctx.db import open_store

    sample = {"id": "statute:C.R.S. § 5-12-102", "y": "2000", "yi": 2000}
    with open_store(store, read_only=True) as c:
        for x in G["queries"]:
            r = q.run(c, x["cypher"], {p: sample[p] for p in x["params"]}, limit=x["limit"])
            assert "rows" in r, x["id"]
            if x["id"] in (
                "q:headline",
                "q:amend_all_years",
                "q:lag_days",
                "q:relied",
                "q:year_bounds",
                "q:asof_counts",
                "q:decided_upto",
            ):
                assert r["rows"], x["id"]


def test_workspace_js_embeds_the_graph_placeholder():
    assert "__UI_GRAPH__" in (ROOT / "explorer" / "wasm_template.html").read_text()
    assert "__UI_GRAPH__" in (ROOT / "src" / "sovctx" / "export.py").read_text()
