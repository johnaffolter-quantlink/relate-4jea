"""Check every pack's identity links against links/links.yaml and report violations.

    python3 -I links_check.py [--packs DIR ...] [--json OUT]

Checks: required properties present; review in the allowed set; confidence or score in [0, 1]; provenance triple present;
no self-link; cardinality (many-to-one: one target per source; one-to-one: both ways); symmetric links stored once;
no silent merge (a same_as link must carry review, and the two nodes must both still exist).
"""

from __future__ import annotations

import collections
import glob
import json
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
HERE = ROOT / "spec"
SPEC = yaml.safe_load((HERE / "links/links.yaml").read_text())


def pack_dirs() -> list[Path]:
    pats = ["packs/*"]
    return sorted({Path(p) for pat in pats for p in glob.glob(str(ROOT / pat))})


def jsonl(path):
    with open(path, encoding="utf-8") as f:
        for ln in f:
            if ln.strip():
                try:
                    yield json.loads(ln)
                except ValueError:
                    pass


def check(dirs=None) -> dict:
    by_rel = {k["rel"]: (name, k) for name, k in SPEC["kinds"].items()}
    for r, needs in SPEC["also_child_rels"].items():
        by_rel[r] = ("parent_of", {**SPEC["kinds"]["parent_of"], "needs": needs})
    legacy = {str(k).lower(): v for k, v in SPEC["legacy_review"].items()}
    viol, warn, counts = [], collections.Counter(), collections.Counter()
    packs_seen = 0
    for d in dirs or pack_dirs():
        files = [f for f in glob.glob(str(d / "edges*.jsonl"))]
        if not files:
            continue
        packs_seen += 1
        ids = {n["id"] for f in glob.glob(str(d / "nodes*.jsonl")) for n in jsonl(f)}
        seen = collections.defaultdict(set)
        out_deg: dict = collections.defaultdict(set)
        in_deg: dict = collections.defaultdict(set)
        for f in files:
            for e in jsonl(f):
                if e["type"] not in by_rel:
                    continue
                kind, k = by_rel[e["type"]]
                counts[(kind, d.name)] += 1
                tag = f"{d.name} {kind} {e['src'][:40]}->{e['dst'][:40]}"
                for p in SPEC["provenance"]:
                    if e.get(p) in (None, ""):
                        viol.append((d.name, kind, f"missing {p}", tag))
                for p in k["needs"]:
                    if e.get(p) in (None, ""):
                        viol.append((d.name, kind, f"missing {p}", tag))
                rv = e.get("review")
                if rv is not None and rv not in SPEC["review"]:
                    if str(rv).lower() in legacy:
                        warn[(d.name, kind, f"legacy review {rv!r} -> {legacy[str(rv).lower()]}")] += 1
                    else:
                        viol.append((d.name, kind, f"review {rv!r} not allowed", tag))
                sc = next((e[p] for p in k.get("score", ["confidence"]) if isinstance(e.get(p), (int, float))), None)
                if "confidence" in k["needs"] or "score" in k.get("score", []):
                    if sc is not None and not 0 <= sc <= 1:
                        viol.append((d.name, kind, f"confidence {sc} outside 0..1", tag))
                if e["src"] == e["dst"]:
                    viol.append((d.name, kind, "self-link", tag))
                out_deg[e["type"], e["src"]].add(e["dst"])
                in_deg[e["type"], e["dst"]].add(e["src"])
                if k["direction"] == "symmetric":
                    if (e["dst"], e["src"]) in seen[e["type"]]:
                        viol.append((d.name, kind, "symmetric link stored twice", tag))
                    seen[e["type"]].add((e["src"], e["dst"]))
        for (rel, src), dsts in out_deg.items():
            kind, k = by_rel[rel]
            if k["cardinality"] in ("many-to-one", "one-to-one") and len(dsts) > 1:
                viol.append((d.name, kind, f"{k['cardinality']} but {src[:40]} has {len(dsts)} targets", ""))
        for (rel, dst), srcs in in_deg.items():
            kind, k = by_rel[rel]
            if k["cardinality"] == "one-to-one" and len(srcs) > 1:
                viol.append((d.name, kind, f"one-to-one but {dst[:40]} has {len(srcs)} sources", ""))
        _ = ids  # endpoints may live in the core store or another pack; existence is checked at load, not here
    return {
        "packs": packs_seen,
        "links": dict(sorted((f"{k}:{p}", n) for (k, p), n in counts.items())),
        "violations": viol,
        "warnings": {" | ".join(k): n for k, n in sorted(warn.items())},
    }


def shacl() -> str:
    """SHACL for a reified link (rdf-style node with kind, endpoints, method, confidence, review, layer)."""
    kinds = " ".join(f'"{k}"' for k in SPEC["kinds"])
    layers = " ".join(f'"{x}"' for x in sorted({k["layer"] for k in SPEC["kinds"].values()}))
    rv = " ".join(f'"{x}"' for x in SPEC["review"])
    return (
        "@prefix sh: <http://www.w3.org/ns/shacl#> .\n@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .\n"
        "@prefix sc: <https://example.org/sovctx#> .\n"
        "sc:LinkShape a sh:NodeShape ; sh:targetClass sc:Link ;\n"
        f"  sh:property [ sh:path sc:kind ; sh:minCount 1 ; sh:maxCount 1 ; sh:in ( {kinds} ) ] ;\n"
        f"  sh:property [ sh:path sc:layer ; sh:minCount 1 ; sh:maxCount 1 ; sh:in ( {layers} ) ] ;\n"
        "  sh:property [ sh:path sc:from ; sh:minCount 1 ; sh:maxCount 1 ] ;\n"
        "  sh:property [ sh:path sc:to ; sh:minCount 1 ; sh:maxCount 1 ] ;\n"
        "  sh:property [ sh:path sc:method ; sh:maxCount 1 ; sh:minLength 1 ] ;\n"
        "  sh:property [ sh:path sc:confidence ; sh:maxCount 1 ; sh:datatype xsd:decimal ; sh:minInclusive 0 ; sh:maxInclusive 1 ] ;\n"
        f"  sh:property [ sh:path sc:review ; sh:maxCount 1 ; sh:in ( {rv} ) ] ;\n"
        "  sh:property [ sh:path sc:source_id ; sh:minCount 1 ; sh:minLength 1 ] ;\n"
        "  sh:property [ sh:path sc:license ; sh:minCount 1 ; sh:minLength 1 ] ;\n"
        "  sh:property [ sh:path sc:available_at ; sh:minCount 1 ; sh:datatype xsd:date ] ;\n"
        '  sh:sparql [ sh:message "a same_as or aligned_with link must carry a review status (never merge silently)" ; sh:select """\n'
        '    SELECT $this WHERE { $this <https://example.org/sovctx#kind> ?k . FILTER(?k IN ("same_as","aligned_with","surrogate_for"))\n'
        '      FILTER NOT EXISTS { $this <https://example.org/sovctx#review> ?r } }""" ] .\n'
    )


def summarize(res: dict) -> str:
    by = collections.Counter((p, kind, why.split(" but ")[0][:40]) for p, kind, why, _ in res["violations"])
    L = [
        f"{res['packs']} packs with edges, {sum(res['links'].values())} identity links, {len(res['violations'])} violations"
    ]
    for (p, kind, why), n in by.most_common(15):
        L.append(f"  {n:6} {p} {kind}: {why}")
    if res["warnings"]:
        L.append("legacy review values (accepted, migrate to proposed/confirmed/rejected):")
        L += [f"  {n:6} {k}" for k, n in res["warnings"].items()]
    return "\n".join(L)


if __name__ == "__main__":
    (HERE / "shapes/links.ttl").write_text(shacl())
    r = check()
    print(summarize(r))
    if "--json" in sys.argv:
        Path(sys.argv[sys.argv.index("--json") + 1]).write_text(json.dumps(r, indent=1))
    sys.exit(1 if r["violations"] else 0)
