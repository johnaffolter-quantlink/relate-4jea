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
    from .events_geo import TYPED_STATEMENTS

    tpl = (ROOT / "explorer" / "wasm_template.html").read_text()
    html = (
        tpl.replace("__GEO__", (ROOT / "explorer" / "geo" / "us-states.json").read_text())
        .replace("__ALIGN__", json.dumps(alignment_terms()))
        .replace("__TYPED__", json.dumps(TYPED_STATEMENTS))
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
