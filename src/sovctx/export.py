"""Export the store to a self-contained HTML page that runs Relate WASM (no server, no install): python3 -m sovctx.export wasm"""

from __future__ import annotations

import json
from pathlib import Path

from . import queries as q
from .db import open_store

ROOT = Path(__file__).resolve().parents[2]


WASM_PKG = ROOT / "explorer" / "vendor" / "relate-wasm"


def alignment_terms(ttl=ROOT / "ontology" / "alignment.ttl"):
    """Flatten ontology/alignment.ttl (one statement per subject) into [{term, kind, matches: [{rel, target}], note}] for the explorer."""
    import re

    out = []
    for stmt in re.split(r"\s\.\s*\n", ttl.read_text()):
        stmt = "\n".join(l for l in stmt.splitlines() if not l.lstrip().startswith("#")).strip()
        m = re.match(r"(sc:\w+)\s+a\s+(rdfs:Class|rdf:Property)", stmt)
        if not m:
            continue
        matches = [
            {"rel": r, "target": t}
            for r, t in re.findall(r"skos:(exactMatch|closeMatch|broadMatch|narrowMatch)\s+([\w:]+)", stmt)
        ]
        sub = re.findall(r"rdfs:subPropertyOf\s+([\w:]+)", stmt)
        note = re.search(r'skos:note\s+"([^"]*)"', stmt)
        out.append(
            {
                "term": m.group(1)[3:],
                "kind": "class" if m.group(2) == "rdfs:Class" else "property",
                "matches": matches + [{"rel": "subPropertyOf", "target": t} for t in sub],
                "note": note.group(1) if note else "",
            }
        )
    return [o for o in out if o["matches"]]


def schema_docs() -> dict:
    """Declared model (graph type, indexes, constraints, SHACL shapes) embedded for the Schema tab."""
    d = ROOT / "ontology"
    names = {
        "type": d / "declared" / "graph_type.cypher.txt",
        "indexes": d / "declared" / "indexes.cypher.txt",
        "constraints": d / "declared" / "provenance.cypher.txt",
        "shapes": d / "model" / "shapes.ttl",
    }
    return {k: (f.read_text() if f.exists() else "") for k, f in names.items()}


def agent_rows():
    """Rows of the saved two-agent memory run (measure, no memory, with memory), or [] if it was not run."""
    f = ROOT / "harness" / "bench" / "results" / "two_agent.md"
    if not f.exists():
        return []
    rows = []
    for line in f.read_text().splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if line.startswith("|") and len(cells) == 3 and not set(cells[0]) <= set("-: ") and cells[0] != "agent B":
            rows.append(cells)
    return rows


def measured_line(records=ROOT / "docs" / "measured"):
    """The one measured line on the Ask page: the newest headline and evidence records, in their own words. {} if absent.

    Numbers come only from each record's `shown` strings and its `what`, so tools/check_measured.py vouches for them.
    """
    recs = []
    for kind in ("headline", "evidence"):
        files = sorted(records.glob(f"*-{kind}.json"))
        if not files:
            return {}
        recs.append(json.loads(files[-1].read_text()))
    head, ev = recs
    day = max(r["id"][:8] for r in recs)
    line = (
        f"{day[:4]}-{day[4:6]}-{day[6:]}: {head['shown']['flagged_of_total']} {head['what']}; "
        f"{ev['shown']['direct_of_flags']} {ev['what']}."
    )
    return {"line": line, "records": [f"docs/measured/{r['id']}.json" for r in recs], "ids": [r["id"] for r in recs]}


def replay_data():
    """Steps of the two-agent run for the Replay view, built from the saved harness result (no invented numbers). {} if not run."""
    f = ROOT / "harness" / "bench" / "results" / "two_agent.json"
    if not f.exists():
        return {}
    d = json.load(open(f))
    cov = d["baseline"]["shared"]["dup_nodes"]
    hold = d["baseline"]["agent_a"]["lease_held_on"]
    new = d["memory"]["agent_b"]["found_new"]

    def short(x):
        return x.replace("statute:", "")

    base = [
        {"t": "Agent A runs a program over the graph and saves it as a query.", "who": "A", "ev": []},
        {
            "t": f"A records a finding on {len(cov)} statutes and publishes them.",
            "who": "A",
            "ev": [["A", n, "found"] for n in cov],
        },
        {"t": f"A takes a lease on {short(hold)} and keeps working on it.", "who": "A", "ev": [["A", hold, "lease"]]},
    ]
    out = {
        "nodes": {"baseline": [*cov, hold], "memory": [*cov, hold, *new]},
        "short": {n: short(n) for n in [*cov, hold, *new]},
    }
    out["baseline"] = [
        *base,
        {"t": "Agent B starts blank and writes its own program. It cannot see A's work.", "who": "B", "ev": []},
        {
            "t": f"B records the same {len(cov)} findings again: {d['baseline']['shared']['duplicate_findings']} duplicates.",
            "who": "B",
            "ev": [["B", n, "dup"] for n in cov],
        },
        {
            "t": f"B publishes and is refused on {short(hold)}: A holds the lease.",
            "who": "B",
            "ev": [["B", hold, "refused"]],
        },
    ]
    sk = d["memory"]["agent_b"]["skipped_before_work"]
    out["memory"] = [
        *base,
        {
            "t": "Agent B starts blank, finds A's saved query by intent and reuses it (cache hit). No program written.",
            "who": "B",
            "ev": [],
        },
        {
            "t": f"B reads context first: skips {sk['covered']} covered statutes and {sk['leased']} held by A.",
            "who": "B",
            "ev": [["B", n, "skip"] for n in [*cov, hold]],
        },
        {
            "t": f"B records {len(new)} new findings and publishes under leases: no duplicates, no collisions.",
            "who": "B",
            "ev": [["B", n, "new"] for n in new],
        },
    ]
    return out


def export_wasm(db=ROOT / "store" / "sovctx.rl", out=ROOT / "explorer" / "standalone.html"):
    """Build one self-contained HTML that runs Relate WASM on the graph (vectors omitted). Needs the @relate/relate-wasm files in explorer/vendor/relate-wasm."""
    import base64
    import re

    nodes, rels = {}, {}
    with open_store(db) as c:
        for lab in q.LABELS:
            if lab == "Meta":
                continue
            rows = q.run(c, f"MATCH (n:{lab}) RETURN properties(n) AS p", limit=10**7)["rows"]
            if rows:
                nodes[lab] = [
                    {k: v for k, v in r["p"].items() if k != "vec" and k != "loc" and not k.endswith("_d")}
                    for r in rows
                ]
        for r in q.run(
            c,
            "MATCH (a)-[e]->(b) RETURN a.id AS s, b.id AS d, type(e) AS t, labels(a)[0] AS sl, labels(b)[0] AS dl, properties(e) AS p",
            limit=10**7,
        )["rows"]:
            rels.setdefault(f"{r['t']}|{r['sl']}|{r['dl']}", []).append({"s": r["s"], "d": r["d"], "p": r["p"]})
    opfs = next((WASM_PKG / "snippets").rglob("opfs.js")).read_text()
    opfs = re.sub(r"^export ", "", opfs, flags=re.M)
    js = (WASM_PKG / "relate.js").read_text()
    js = re.sub(r"^import \{[^}]*\} from './snippets/[^']*';\n", "", js, count=1, flags=re.M)
    js = opfs + "\n" + js
    from .cost import collect as cost_collect
    from .events_geo import TYPED_STATEMENTS

    tpl = (ROOT / "explorer" / "wasm_template.html").read_text()
    html = (
        tpl.replace("__GEO__", (ROOT / "explorer" / "geo" / "us-states.json").read_text())
        .replace(
            "__GUIDES__",
            json.dumps([json.loads(f.read_text()) for f in sorted((ROOT / "guides").glob("*.json"))]).replace(
                "</", "<\\/"
            ),
        )
        .replace("__TEMPLATES__", (ROOT / "ontology" / "query-templates.json").read_text().replace("</", "<\\/"))
        .replace("__INTENTS__", (ROOT / "ontology" / "intents.json").read_text().replace("</", "<\\/"))
        .replace("__INTENT_ROUTER__", (ROOT / "explorer" / "intent_router.js").read_text().replace("</", "<\\/"))
        .replace("__LANDSCAPE_JS__", (ROOT / "explorer" / "landscape.js").read_text().replace("</", "<\\/"))
        .replace("__LANDSCAPE_VIEW__", (ROOT / "explorer" / "landscape_view.js").read_text().replace("</", "<\\/"))
        .replace("__BUILDER_JS__", (ROOT / "explorer" / "builder.js").read_text().replace("</", "<\\/"))
        .replace("__BUILDER_VIEW__", (ROOT / "explorer" / "builder_view.js").read_text().replace("</", "<\\/"))
        .replace("__LANES_JS__", (ROOT / "explorer" / "lanes.js").read_text().replace("</", "<\\/"))
        .replace("__LANES_VIEW__", (ROOT / "explorer" / "lanes_view.js").read_text().replace("</", "<\\/"))
        .replace(
            "__LANES_WASM__",
            base64.b64encode((ROOT / "explorer" / "vendor" / "lanes" / "lanes_core.wasm").read_bytes()).decode(),
        )
        .replace("__LANDSCAPE_UI__", (ROOT / "ontology" / "landscape-ui.json").read_text().replace("</", "<\\/"))
        .replace(
            "__THREE_JS__",
            (ROOT / "explorer" / "vendor" / "three" / "three.module.min.js").read_text().replace("</", "<\\/"),
        )
        .replace("__DOOR_JS__", (ROOT / "explorer" / "door.js").read_text().replace("</", "<\\/"))
        .replace("__MEASURED__", json.dumps(measured_line()).replace("</", "<\\/"))
        .replace("__UI_GRAPH__", (ROOT / "ontology" / "ui-bindings.json").read_text().replace("</", "<\\/"))
        .replace("__SOURCES__", (ROOT / "ontology" / "sources.json").read_text().replace("</", "<\\/"))
        .replace("__SUPERGRAPH_JS__", (ROOT / "explorer" / "supergraph.js").read_text().replace("</", "<\\/"))
        .replace("__COST__", json.dumps(cost_collect()).replace("</", "<\\/"))
        .replace("__DOCS__", (ROOT / "ontology" / "doc-elements.json").read_text().replace("</", "<\\/"))
        .replace("__SUPERGRAPH__", (ROOT / "ontology" / "supergraph.json").read_text().replace("</", "<\\/"))
        .replace("__STUDIO_JS__", (ROOT / "explorer" / "studio.js").read_text().replace("</", "<\\/"))
        .replace("__WORKSPACE_JS__", (ROOT / "explorer" / "workspace.js").read_text().replace("</", "<\\/"))
        .replace("__WORKSPACE_DOC_JS__", (ROOT / "explorer" / "workspace_doc.js").read_text().replace("</", "<\\/"))
        .replace("__QUESTION_JS__", (ROOT / "explorer" / "question.js").read_text().replace("</", "<\\/"))
        .replace("__TRACE_EXAMPLE__", (ROOT / "docs" / "trace-example.json").read_text().replace("</", "<\\/"))
        .replace("__GLOSSARY__", (ROOT / "ontology" / "glossary.json").read_text().replace("</", "<\\/"))
        .replace("__UISPEC__", (ROOT / "ontology" / "ui-catalog.json").read_text().replace("</", "<\\/"))
        .replace("__ALIGN__", json.dumps(alignment_terms()))
        .replace("__TYPED__", json.dumps(TYPED_STATEMENTS))
        .replace("__AGENTS__", json.dumps(agent_rows()))
        .replace("__REPLAY__", json.dumps(replay_data()))
        .replace("__ASOF__", __import__("datetime").date.today().isoformat())
        .replace("__SCHEMA__", json.dumps(schema_docs()).replace("</", "<\\/"))
        .replace("__RELATE_JS__", js.replace("</script", "<\\/script"))
        .replace("__WASM_B64__", base64.b64encode((WASM_PKG / "relate_bg.wasm").read_bytes()).decode())
        .replace("__GRAPH__", json.dumps({"nodes": nodes, "rels": rels}, separators=(",", ":")).replace("</", "<\\/"))
    )
    out.write_text(html)
    return {
        "file": str(out),
        "bytes": len(html),
        "nodes": sum(map(len, nodes.values())),
        "edges": sum(map(len, rels.values())),
    }


if __name__ == "__main__" and len(__import__("sys").argv) > 1 and __import__("sys").argv[1] == "wasm":
    print(export_wasm())
