"""One slot definition (ui/slots.yaml) enforced three ways: JSON Schema, cross-field rules, SHACL on stored SlotFill, graph type."""

import copy
import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
P8 = ROOT / "spec"
sys.path.insert(0, str(ROOT / "tools"))
import gen_ui  # noqa: E402

jsonschema = pytest.importorskip("jsonschema")
REAL = ROOT / "page_slots/law.json"


def page(**over):
    p = {
        "id": "law:overview",
        "kind": "overview",
        "domain": "law",
        "hero": {
            "kicker": "Law",
            "title": "Court forms and the law they rest on",
            "status": "stale",
            "status_label": "Cited law changed",
            "metrics": [
                {"label": f"m{i}", "value": i, "unit": "", "source": "Form", "as_of": "2026-12-09"} for i in range(3)
            ],
        },
        "cta": {"label": "Open stale forms", "target": "#law/stale"},
        "sections": [
            {"key": "a", "label": "A", "fill": "deterministic", "items": {"stale": 1}, "empty": "None."},
            {
                "key": "disclaimer",
                "label": "Not advice",
                "fill": "deterministic",
                "items": {"kind": "legal", "text": "Shows which official text changed. Not legal advice."},
                "empty": "",
            },
        ],
        "footer": "Not legal advice.",
    }
    p.update(over)
    return p


def doc(*pages):
    return {
        "schema": "page-slots/0.1",
        "status_vocabulary": dict.fromkeys(gen_ui.S["statuses"], "x"),
        "fill_routes": gen_ui.S["fill_routes"],
        "pages": list(pages),
    }


def violations(d):
    errs = list(jsonschema.Draft202012Validator(gen_ui.json_schema()).iter_errors(d))
    return len(errs) + len(gen_ui.cross_rules(d))


def test_conforming_page():
    assert violations(doc(page())) == 0


def mutate(f):
    p = copy.deepcopy(page())
    f(p)
    return doc(p)


@pytest.mark.parametrize(
    "name,f",
    [
        ("two metrics", lambda p: p["hero"]["metrics"].pop()),
        ("unknown status", lambda p: p["hero"].update(status="old")),
        ("unknown fill route", lambda p: p["sections"][0].update(fill="magic")),
        ("cta not a verb", lambda p: p["cta"].update(label="Forms that changed")),
        ("cta target neither route nor https", lambda p: p["cta"].update(target="forms")),
        ("missing hero", lambda p: p.pop("hero")),
        ("ai section carries a number", lambda p: p["sections"][0].update(fill="ai", items=[1, 2])),
        ("duplicate section key", lambda p: p["sections"].append(copy.deepcopy(p["sections"][0]))),
        ("unknown kind", lambda p: p.update(kind="blog")),
        ("no domain", lambda p: p.pop("domain")),
        ("no disclaimer section", lambda p: p["sections"].pop()),
        ("finance page with a legal disclaimer", lambda p: p.update(domain="finance")),
        ("disclaimer text lacks the phrase", lambda p: p["sections"][1]["items"].update(text="See a lawyer.")),
        ("disclaimer drafted by a model", lambda p: p["sections"][1].update(fill="ai")),
        ("metric without as_of", lambda p: p["hero"]["metrics"][0].pop("as_of")),
        ("metric without source", lambda p: p["hero"]["metrics"][0].pop("source")),
    ],
)
def test_planted_failures(name, f):
    assert violations(mutate(f)) > 0, name


def test_each_domain_has_its_own_disclaimer():
    for dom, kind, text in (
        ("finance", "financial", "Not financial or tax advice."),
        ("health", "medical", "Not medical advice."),
    ):
        d = mutate(
            lambda p, dom=dom, kind=kind, text=text: (
                p.update(domain=dom),
                p["sections"][1]["items"].update(kind=kind, text=text),
            )
        )
        assert violations(d) == 0, dom


def test_ai_section_with_text_is_fine():
    d = mutate(lambda p: p["sections"][0].update(fill="ai", items=["plain text summary"]))
    assert violations(d) == 0


@pytest.mark.skipif(not REAL.exists(), reason="page_slots.json absent")
def test_emitted_file_conforms():
    d = json.loads(REAL.read_text())
    assert violations(d) == 0


@pytest.mark.skipif(
    not (REAL.parent.parent / "health/page_slots.json").exists(), reason="health page_slots.json absent"
)
def test_health_file_conforms():
    d = json.loads((REAL.parent.parent / "health/page_slots.json").read_text())
    assert violations(d) == 0 and {p["domain"] for p in d["pages"]} == {"health"}


def test_generated_files_match_definition():
    assert json.loads((P8 / "ui/page-slots.schema.json").read_text()) == gen_ui.json_schema()
    assert (P8 / "shapes/ui-slots.ttl").read_text() == gen_ui.shacl()
    assert (P8 / "slotfill.cypher").read_text() == gen_ui.slotfill_cypher()


def test_shacl_slotfill():
    pyshacl = pytest.importorskip("pyshacl")
    rdflib = pytest.importorskip("rdflib")
    shapes = rdflib.Graph().parse(P8 / "shapes/ui-slots.ttl")
    pre = "@prefix sc: <https://example.org/sovctx#> . @prefix xsd: <http://www.w3.org/2001/XMLSchema#> .\n"
    ok = 'sc:f1 a sc:SlotFill ; sc:page "law:overview" ; sc:slot "hero" ; sc:fill "deterministic" ; sc:query_or_rule "q1" ; sc:as_of "2026-12-09"^^xsd:date .'
    bad = {
        "route outside the three": ok.replace('"deterministic"', '"magic"'),
        "missing as_of": re.sub(r' ; sc:as_of "[^"]+"\^\^xsd:date', "", ok),
        "as_of not a date": ok.replace('"2026-12-09"^^xsd:date', '"2026-12-09"'),
        "model fills a number": ok.replace('"deterministic"', '"ai" ; sc:numeric true'),
        "empty query": ok.replace('"q1"', '""'),
    }

    def conforms(ttl):
        return pyshacl.validate(rdflib.Graph().parse(data=pre + ttl, format="turtle"), shacl_graph=shapes)[0]

    assert conforms(ok)
    for name, ttl in bad.items():
        assert not conforms(ttl), name


def test_slotfill_graph_type(tmp_path):
    relate = pytest.importorskip("relate")
    c = relate.connect(str(tmp_path / "t.rl"))
    body = "\n".join(l for l in gen_ui.slotfill_cypher().splitlines() if not l.startswith("//"))
    for s in (x.strip() for x in re.split(r";\s*\n", body + "\n")):
        if s:
            c.execute(s)
    c.execute("ALTER CURRENT GRAPH TYPE SET GRAPH TYPE sovctx_slots")
    good = "{id:'f1', page:'p', slot:'hero', fill:'ai', query_or_rule:'q', as_of: date('2026-12-09'), numeric:false}"
    c.execute(f"CREATE (:SlotFill {good})")
    for drop in ("as_of: date('2026-12-09'), ", "query_or_rule:'q', "):
        with pytest.raises(Exception, match="ConstraintValidationFailed"):
            c.execute(f"CREATE (:SlotFill {good.replace(drop, '').replace('f1', 'f2')})")
    wrong_type = good.replace("date('2026-12-09')", "'2026-12-09'").replace("f1", "f3")
    with pytest.raises(Exception, match="ConstraintValidationFailed"):
        c.execute("CREATE (:SlotFill " + wrong_type + ")")


def test_shacl_page_disclaimer_and_metric():
    pyshacl = pytest.importorskip("pyshacl")
    rdflib = pytest.importorskip("rdflib")
    shapes = rdflib.Graph().parse(P8 / "shapes/ui-slots.ttl")
    pre = "@prefix sc: <https://example.org/sovctx#> . @prefix xsd: <http://www.w3.org/2001/XMLSchema#> .\n"
    ok = 'sc:p a sc:Page ; sc:domain "health" ; sc:disclaimer_kind "medical" ; sc:disclaimer_text "Not medical advice." .'
    bad = {
        "kind does not match the domain": ok.replace('"medical"', '"legal"'),
        "text lacks the phrase": ok.replace("Not medical advice.", "Ask your doctor."),
        "unknown domain": ok.replace('"health"', '"sports"'),
        "no disclaimer": 'sc:p a sc:Page ; sc:domain "health" .',
        "metric without as_of": 'sc:m a sc:Metric ; sc:source "Form" .',
        "metric with a text date": 'sc:m a sc:Metric ; sc:source "Form" ; sc:as_of "2026-12-09" .',
    }

    def conforms(ttl):
        return pyshacl.validate(rdflib.Graph().parse(data=pre + ttl, format="turtle"), shacl_graph=shapes)[0]

    assert conforms(ok) and conforms('sc:m a sc:Metric ; sc:source "Form" ; sc:as_of "2026-12-09"^^xsd:date .')
    for name, ttl in bad.items():
        assert not conforms(ttl), name
