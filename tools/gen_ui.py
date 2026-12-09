"""Generate JSON Schema, SHACL and a graph-type fragment from ui/slots.yaml (one definition, three enforcement points).

python3 -I gen_ui.py                 # write the three files
python3 -I gen_ui.py --check FILE    # validate a page_slots.json against the schema plus the cross-field rules
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parents[1] / "spec"
S = yaml.safe_load((HERE / "ui/slots.yaml").read_text())
SC = "https://example.org/sovctx#"


def json_schema() -> dict:
    s = {"type": "string", "minLength": 1}
    metric = {
        "type": "object",
        "required": S["metric_fields"],
        "properties": {
            "label": s,
            "value": {"type": ["integer", "number", "string"]},
            "unit": {"type": "string"},
            "source": s,
            "as_of": {"type": "string", "pattern": r"^\d{4}-\d{2}-\d{2}$"},
        },
    }
    section = {
        "type": "object",
        "required": ["key", "label", "fill", "items", "empty"],
        "properties": {
            "key": s,
            "label": s,
            "fill": {"enum": S["fill_routes"]},
            "items": {"type": ["array", "object"]},
            "empty": {"type": "string"},
            "query": s,
        },
    }
    cta = {
        "type": "object",
        "required": ["label", "target"],
        "properties": {
            "label": {"type": "string", "pattern": "^(" + "|".join(S["cta_verbs"]) + ")\\b"},
            "target": {"type": "string", "pattern": S["target_pattern"]},
        },
    }
    hero = {
        "type": "object",
        "required": ["kicker", "title", "status", "status_label", "metrics"],
        "properties": {
            "kicker": s,
            "title": s,
            "status": {"enum": S["statuses"]},
            "status_label": s,
            "metrics": {"type": "array", "minItems": S["hero_metrics"], "maxItems": S["hero_metrics"], "items": metric},
        },
    }
    page = {
        "type": "object",
        "required": ["id", "kind", "domain", "hero", "cta", "sections", "footer"],
        "properties": {
            "id": s,
            "kind": {"enum": S["page_kinds"]},
            "domain": {"enum": list(S["domains"])},
            "hero": hero,
            "cta": cta,
            "cta_secondary": {"anyOf": [cta, {"type": "null"}]},
            "sections": {"type": "array", "minItems": 1, "items": section},
            "footer": s,
        },
    }
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": "https://example.org/sovctx/ui/page-slots.schema.json",
        "title": "page-slots/0.1",
        "type": "object",
        "required": ["schema", "status_vocabulary", "fill_routes", "pages"],
        "properties": {
            "schema": {"const": S["schema"]},
            "status_vocabulary": {"type": "object", "required": S["statuses"]},
            "fill_routes": {"const": S["fill_routes"]},
            "pages": {"type": "array", "items": page},
        },
    }


def cross_rules(doc: dict) -> list[str]:
    """Rules JSON Schema cannot express: unique ids and keys, ai sections without numbers."""
    bad, seen = [], set()
    for p in doc["pages"]:
        if p["id"] in seen:
            bad.append(f"{p['id']}: duplicate page id")
        seen.add(p["id"])
        dom = S["domains"].get(p.get("domain"))
        disc = [x for x in p["sections"] if x["key"] == S["disclaimer_key"]]
        if dom and not disc:
            bad.append(f"{p['id']}: no {S['disclaimer_key']} section ({p['domain']} pages need one)")
        elif dom:
            d = disc[0]
            items = d["items"] if isinstance(d["items"], dict) else {}
            if d["fill"] != "deterministic":
                bad.append(f"{p['id']}: disclaimer must be deterministic, not {d['fill']}")
            if items.get("kind") != dom["kind"]:
                bad.append(
                    f"{p['id']}: disclaimer kind {items.get('kind')!r}, {p['domain']} pages need {dom['kind']!r}"
                )
            if dom["phrase"] not in str(items.get("text", "")).lower():
                bad.append(f"{p['id']}: disclaimer text lacks '{dom['phrase']}'")
        keys = [x["key"] for x in p["sections"]]
        if len(keys) != len(set(keys)):
            bad.append(f"{p['id']}: duplicate section key")
        for sec in p["sections"]:
            if sec["fill"] != "ai":
                continue
            items = sec["items"]
            vals = list(items.values()) if isinstance(items, dict) else items
            if any(isinstance(v, (int, float)) and not isinstance(v, bool) for v in vals):
                bad.append(f"{p['id']}/{sec['key']}: ai section carries a number")
    return bad


def shacl() -> str:
    routes = " ".join(f'"{r}"' for r in S["fill_routes"])
    domains = " ".join(f'"{d}"' for d in S["domains"])
    bad = " || ".join(
        f'(?d = "{d}" && (?k != "{v["kind"]}" || !CONTAINS(LCASE(?t), "{v["phrase"]}")))'
        for d, v in S["domains"].items()
    )
    return (
        "@prefix sh: <http://www.w3.org/ns/shacl#> .\n"
        "@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .\n"
        f"@prefix sc: <{SC}> .\n"
        "# Generated from ui/slots.yaml. A stored SlotFill is what a page shows as its provenance label.\n"
        "sc:MetricShape a sh:NodeShape ; sh:targetClass sc:Metric ;\n"
        "  sh:property [ sh:path sc:source ; sh:minCount 1 ; sh:maxCount 1 ; sh:minLength 1 ] ;\n"
        "  sh:property [ sh:path sc:as_of ; sh:minCount 1 ; sh:maxCount 1 ; sh:datatype xsd:date ] .\n"
        "sc:PageDisclaimerShape a sh:NodeShape ; sh:targetClass sc:Page ;\n"
        f"  sh:property [ sh:path sc:domain ; sh:minCount 1 ; sh:maxCount 1 ; sh:in ( {domains} ) ] ;\n"
        "  sh:property [ sh:path sc:disclaimer_kind ; sh:minCount 1 ; sh:maxCount 1 ] ;\n"
        "  sh:property [ sh:path sc:disclaimer_text ; sh:minCount 1 ; sh:maxCount 1 ; sh:minLength 1 ] ;\n"
        '  sh:sparql [ sh:message "disclaimer kind or text does not match the page domain" ; sh:select """\n'
        f"    SELECT $this WHERE {{ $this <{SC}domain> ?d ; <{SC}disclaimer_kind> ?k ; <{SC}disclaimer_text> ?t .\n"
        f'      FILTER({bad}) }}""" ] .\n'
        "sc:SlotFillShape a sh:NodeShape ; sh:targetClass sc:SlotFill ;\n"
        "  sh:property [ sh:path sc:page ; sh:minCount 1 ; sh:maxCount 1 ; sh:minLength 1 ] ;\n"
        "  sh:property [ sh:path sc:slot ; sh:minCount 1 ; sh:maxCount 1 ; sh:minLength 1 ] ;\n"
        f"  sh:property [ sh:path sc:fill ; sh:minCount 1 ; sh:maxCount 1 ; sh:in ( {routes} ) ] ;\n"
        "  sh:property [ sh:path sc:query_or_rule ; sh:minCount 1 ; sh:maxCount 1 ; sh:datatype xsd:string ; sh:minLength 1 ] ;\n"
        "  sh:property [ sh:path sc:as_of ; sh:minCount 1 ; sh:maxCount 1 ; sh:datatype xsd:date ] ;\n"
        '  sh:sparql [ sh:message "a model never fills a number" ; sh:select """\n'
        f'    SELECT $this WHERE {{ $this <{SC}fill> "ai" ; <{SC}numeric> true }}""" ] .\n'
    )


def slotfill_cypher() -> str:
    routes = ", ".join(f"'{x}'" for x in S["fill_routes"])
    return (
        "// Stored slot fills. Generated from ui/slots.yaml. relate has no enum constraint: route membership is\n"
        "// checked by the audit query and by SHACL.\n"
        "CREATE GRAPH TYPE sovctx_slots {\n"
        "  (:`SlotFill` => {\n"
        "    `id` :: STRING IS KEY,\n"
        "    `page` :: STRING NOT NULL,\n"
        "    `slot` :: STRING NOT NULL,\n"
        "    `fill` :: STRING NOT NULL,\n"
        "    `query_or_rule` :: STRING NOT NULL,\n"
        "    `as_of` :: DATE NOT NULL,\n"
        "    `numeric` :: BOOLEAN NOT NULL\n"
        "  })\n"
        "};\n"
        "// Audit (expect no rows):\n"
        f"// MATCH (f:SlotFill) WHERE NOT f.fill IN [{routes}] OR (f.fill = 'ai' AND f.numeric) RETURN f.id, f.fill;\n"
    )


def main():
    (HERE / "ui/page-slots.schema.json").write_text(json.dumps(json_schema(), indent=2) + "\n")
    (HERE / "shapes/ui-slots.ttl").write_text(shacl())
    (HERE / "slotfill.cypher").write_text(slotfill_cypher())
    print("wrote spec/ui/page-slots.schema.json spec/shapes/ui-slots.ttl spec/slotfill.cypher")


def check(path: str) -> int:
    import jsonschema

    doc = json.load(open(path))
    errs = [
        f"{'/'.join(map(str, e.absolute_path))}: {e.message[:90]}"
        for e in jsonschema.Draft202012Validator(json_schema()).iter_errors(doc)
    ]
    errs += cross_rules(doc)
    spaced = sum(1 for p in doc["pages"] if p["cta"]["target"].startswith("#") and " " in p["cta"]["target"])
    print(f"{len(doc['pages'])} pages, {len(errs)} violations, {spaced} internal targets contain spaces (encode them)")
    for e in errs[:15]:
        print(" ", e)
    return 1 if errs else 0


if __name__ == "__main__":
    sys.exit(check(sys.argv[2]) if len(sys.argv) > 2 and sys.argv[1] == "--check" else main())
