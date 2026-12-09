"""Link kinds: spec checker with planted failures, SHACL, and a run over the real packs."""

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
P8 = ROOT / "spec"
sys.path.insert(0, str(ROOT / "tools"))
import links_check as lc  # noqa: E402

PROV = {"source_id": "s", "license": "cc0-1.0", "available_at": "2026-01-01"}


def pack(tmp_path, edges):
    d = tmp_path / "p"
    d.mkdir(exist_ok=True)
    (d / "nodes.jsonl").write_text("\n".join(json.dumps({"id": i, "label": "X"}) for i in "abcd"))
    (d / "edges.jsonl").write_text("\n".join(json.dumps({**PROV, **e}) for e in edges))
    return d


def reasons(tmp_path, edges):
    return {why.split(" but ")[0] for _, _, why, _ in lc.check([pack(tmp_path, edges)])["violations"]}


def test_conforming_links(tmp_path):
    ok = [
        {"src": "a", "dst": "b", "type": "SAME_AS", "confidence": 0.9, "method": "lei", "review": "proposed"},
        {"src": "a", "dst": "c", "type": "ALIGNED_TO", "method": "key", "review": "confirmed", "score": 1},
        {"src": "a", "dst": "d", "type": "PART_OF"},
        {"src": "b", "dst": "c", "type": "OWNS_STAKE_IN", "confidence": 0.8, "method": "13d"},
    ]
    assert lc.check([pack(tmp_path, ok)])["violations"] == []


@pytest.mark.parametrize(
    "name,edge,expect",
    [
        (
            "no method",
            {"src": "a", "dst": "b", "type": "SAME_AS", "confidence": 0.9, "review": "proposed"},
            "missing method",
        ),
        (
            "no review (silent merge)",
            {"src": "a", "dst": "b", "type": "SAME_AS", "confidence": 0.9, "method": "m"},
            "missing review",
        ),
        (
            "review outside set",
            {"src": "a", "dst": "b", "type": "SAME_AS", "confidence": 0.9, "method": "m", "review": "maybe"},
            "review 'maybe' not allowed",
        ),
        (
            "confidence over 1",
            {"src": "a", "dst": "b", "type": "SAME_AS", "confidence": 7, "method": "m", "review": "proposed"},
            "confidence 7 outside 0..1",
        ),
        (
            "self link",
            {"src": "a", "dst": "a", "type": "SAME_AS", "confidence": 1, "method": "m", "review": "proposed"},
            "self-link",
        ),
        ("no provenance", {"src": "a", "dst": "b", "type": "PART_OF", "source_id": ""}, "missing source_id"),
    ],
)
def test_planted_failures(tmp_path, name, edge, expect):
    assert expect in reasons(tmp_path, [edge]), name


def test_cardinality_and_symmetry(tmp_path):
    two_parents = [{"src": "a", "dst": "b", "type": "PART_OF"}, {"src": "a", "dst": "c", "type": "PART_OF"}]
    assert any("many-to-one" in r for r in reasons(tmp_path, two_parents))
    both_ways = [
        {"src": "a", "dst": "b", "type": "SAME_AS", "confidence": 1, "method": "m", "review": "proposed"},
        {"src": "b", "dst": "a", "type": "SAME_AS", "confidence": 1, "method": "m", "review": "proposed"},
    ]
    assert "symmetric link stored twice" in reasons(tmp_path, both_ways)


def test_legacy_review_is_a_warning_not_a_failure(tmp_path):
    e = {"src": "a", "dst": "b", "type": "SAME_AS", "confidence": 1, "method": "m", "review": True}
    r = lc.check([pack(tmp_path, [e])])
    assert r["violations"] == [] and r["warnings"]


def test_shacl_link():
    pyshacl = pytest.importorskip("pyshacl")
    rdflib = pytest.importorskip("rdflib")
    shapes = rdflib.Graph().parse(data=lc.shacl(), format="turtle")
    pre = "@prefix sc: <https://example.org/sovctx#> . @prefix xsd: <http://www.w3.org/2001/XMLSchema#> .\n"
    base = (
        'sc:l a sc:Link ; sc:kind "same_as" ; sc:layer "aligned" ; sc:from sc:a ; sc:to sc:b ; sc:method "lei" ; '
        'sc:confidence 0.9 ; sc:review "proposed" ; sc:source_id "s" ; sc:license "cc0" ; sc:available_at "2026-01-01"^^xsd:date .'
    )
    bad = {
        "unknown kind": base.replace('"same_as"', '"twin"'),
        "confidence 2": base.replace("0.9", "2.0"),
        "review outside set": base.replace('"proposed"', '"maybe"'),
        "no review on same_as": base.replace(' sc:review "proposed" ;', ""),
        "no source_id": base.replace(' sc:source_id "s" ;', ""),
    }

    def ok(ttl):
        return pyshacl.validate(rdflib.Graph().parse(data=pre + ttl, format="turtle"), shacl_graph=shapes)[0]

    assert ok(base)
    for name, ttl in bad.items():
        assert not ok(ttl), name


def test_real_packs_report():
    r = lc.check()
    assert r["packs"] >= 20 and sum(r["links"].values()) > 1000
    assert (P8 / "shapes/links.ttl").read_text() == lc.shacl()
