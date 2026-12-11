"""Ontology of ontologies: an upper ontology that every other ontology imports, stored in Relate,
with deterministic validation of the live graph and a Lean 4 export of its class hierarchy."""

from __future__ import annotations

from pathlib import Path

import yaml

from .db import GraphStore
from .trace import span

ONT_DIR = Path(__file__).parent / "ontology"


class Upper:
    def __init__(self, path: Path = ONT_DIR / "upper.yaml"):
        d = yaml.safe_load(path.read_text())
        self.iri, self.version = d["iri"], d["version"]
        self.parent: dict[str, str | None] = d["classes"]
        self.disjoint: list[list[str]] = d["disjoint"]
        self.labels: dict[str, str] = d["labels"]
        self.relations: dict[str, list[str]] = d["relations"]
        for c, p in self.parent.items():
            if p is not None and p not in self.parent:
                raise ValueError(f"class {c} has unknown parent {p}")
        for c in self.parent:  # single-inheritance tree, no cycles
            seen, x = set(), c
            while x is not None:
                if x in seen:
                    raise ValueError(f"cycle in class hierarchy at {c}")
                seen.add(x)
                x = self.parent[x]
        for lab, c in self.labels.items():
            if c not in self.parent:
                raise ValueError(f"label {lab} maps to unknown class {c}")
        for r, (a, b) in self.relations.items():
            if a not in self.parent or b not in self.parent:
                raise ValueError(f"relation {r} uses unknown class")

    def ancestors(self, c: str) -> list[str]:
        out, x = [], self.parent[c]
        while x is not None:
            out.append(x)
            x = self.parent[x]
        return out

    def isa(self, c: str, d: str) -> bool:
        return c == d or d in self.ancestors(c)

    def classes_of(self, labels: list[str]) -> list[str]:
        return [self.labels[l] for l in labels if l in self.labels]

    def satisfies(self, labels: list[str], cls: str) -> bool:
        return any(self.isa(c, cls) for c in self.classes_of(labels))

    # ---- store in Relate -----------------------------------------------------------------
    def install(self, store: GraphStore, packs: dict) -> None:
        store.q("CREATE CONSTRAINT ont_iri IF NOT EXISTS FOR (n:Ontology) REQUIRE n.iri IS UNIQUE")
        store.q("CREATE CONSTRAINT ontclass_iri IF NOT EXISTS FOR (n:OntClass) REQUIRE n.iri IS UNIQUE")
        store.q("MERGE (o:Ontology {iri:$iri}) SET o.version=$v, o.name='upper'", iri=self.iri, v=self.version)
        for c, p in self.parent.items():
            store.q(
                "MATCH (o:Ontology {iri:$o}) MERGE (k:OntClass {iri:$iri}) SET k.name=$n MERGE (o)-[:DEFINES]->(k)",
                o=self.iri,
                iri=f"{self.iri}#{c}",
                n=c,
            )
        for c, p in self.parent.items():
            if p:
                store.q(
                    "MATCH (a:OntClass {iri:$a}) WITH a MATCH (b:OntClass {iri:$b}) MERGE (a)-[:SUBCLASS_OF]->(b)",
                    a=f"{self.iri}#{c}",
                    b=f"{self.iri}#{p}",
                )
        # Each domain pack is its own ontology importing the upper one; its terms become classes.
        kinds = {"measure": "Quality", "intervention": "Variable", "context": "Variable", "genotype": "Quality"}
        for p in packs.values():
            oiri = f"lg:{p['id']}"
            store.q(
                "MERGE (o:Ontology {iri:$o}) SET o.version=$v, o.name=$n WITH o MATCH (u:Ontology {iri:$u}) "
                "MERGE (o)-[:IMPORTS]->(u)",
                o=oiri,
                v=p["version"],
                n=p["id"],
                u=self.iri,
            )
            terms = (
                [(m["id"], "Quality") for m in p["measures"]]
                + [(c["id"], "Disposition") for c in p["concerns"]]
                + [(f["id"], kinds[f["kind"]]) for f in p.get("factors", [])]
            )
            for tid, up in terms:
                store.q(
                    "MATCH (o:Ontology {iri:$o}) WITH o MATCH (u:OntClass {iri:$u}) MERGE (k:OntClass {iri:$iri}) SET k.name=$n "
                    "MERGE (o)-[:DEFINES]->(k) MERGE (k)-[:SUBCLASS_OF]->(u)",
                    o=oiri,
                    u=f"{self.iri}#{up}",
                    iri=f"{oiri}#{tid}",
                    n=tid,
                )
        # The ontology describes itself: the meta-level is classified by the same upper classes.
        store.q(
            "MATCH (u:Ontology {iri:$u}) WITH u MATCH (k:OntClass {iri:$k}) MERGE (k)-[:CLASSIFIES]->(u)",
            u=self.iri,
            k=f"{self.iri}#OntologyArtifact",
        )

    # ---- validation of the live graph ----------------------------------------------------------
    def validate(self, store: GraphStore) -> dict:
        with span("ontology.validate", "whole graph against lg:upper", uses=["ontology:lg:upper"]) as sp:
            v = self._validate(store)
            if isinstance(sp, dict):
                sp["status"] = "ok" if v["ok"] else "failed"
                sp["attrs"] = {k: (len(x) if isinstance(x, list) else x) for k, x in v.items()}
            return v

    def _validate(self, store: GraphStore) -> dict:
        """Deterministic checks. Returns violations; empty lists mean the graph conforms."""
        v: dict[str, list] = {
            "unmapped_labels": [],
            "disjoint_labels": [],
            "unmapped_relations": [],
            "domain_range": [],
        }
        for r in store.q("MATCH (n) RETURN DISTINCT labels(n) AS ls LIMIT 10000"):
            ls = sorted(r["ls"])
            for l in ls:
                if l not in self.labels:
                    v["unmapped_labels"].append(l)
            cls = self.classes_of(ls)
            for a, b in self.disjoint:
                if any(self.isa(c, a) for c in cls) and any(self.isa(c, b) for c in cls):
                    v["disjoint_labels"].append({"labels": ls, "disjoint": [a, b]})
        for r in store.q(
            "MATCH (a)-[r]->(b) RETURN labels(a) AS la, type(r) AS t, labels(b) AS lb, count(*) AS n LIMIT 10000"
        ):
            if r["t"] not in self.relations:
                v["unmapped_relations"].append(r["t"])
                continue
            dom, rng = self.relations[r["t"]]
            if not self.satisfies(r["la"], dom) or not self.satisfies(r["lb"], rng):
                v["domain_range"].append(
                    {
                        "relation": r["t"],
                        "from": sorted(r["la"]),
                        "to": sorted(r["lb"]),
                        "expected": [dom, rng],
                        "count": r["n"],
                    }
                )
        v = {k: sorted(set(x)) if x and isinstance(x[0], str) else x for k, x in v.items()}
        v["ok"] = not any(v[k] for k in v)
        v["ontologies"] = [r["iri"] for r in store.q("MATCH (o:Ontology) RETURN o.iri AS iri ORDER BY iri LIMIT 100")]
        return v

    # ---- Lean 4 export ---------------------------------------------------------------------------
    def to_lean(self) -> str:
        cs = list(self.parent)
        L = [
            "-- Generated by localguide.ontology from upper.yaml. Do not edit by hand.",
            "namespace LocalguideOntology",
            "",
            "inductive UClass where",
            *[f"  | {c}" for c in cs],
            "  deriving DecidableEq, Repr",
            "",
            "def parent : UClass → Option UClass",
        ]
        for c in cs:
            p = self.parent[c]
            L.append(f"  | .{c} => " + ("none" if p is None else f"some .{p}"))
        L += [
            "",
            "def ancestors : Nat → UClass → List UClass",
            "  | 0, _ => []",
            "  | n + 1, c => match parent c with",
            "    | none => []",
            "    | some p => p :: ancestors n p",
            "",
            f"def isa (c d : UClass) : Bool := c == d || (ancestors {len(cs)} c).contains d",
            "",
            "def allClasses : List UClass := [" + ", ".join(f".{c}" for c in cs) + "]",
            "",
            "-- Every class reaches the root.",
            "theorem rooted : allClasses.all (fun c => isa c .Entity) = true := by decide",
            "",
        ]
        for i, (a, b) in enumerate(self.disjoint):
            L.append(f"-- No class is both {a} and {b}.")
            L.append(
                f"theorem disjoint_{i} : allClasses.all (fun c => !(isa c .{a} && isa c .{b})) = true := by decide"
            )
        L += [
            "",
            "-- Every graph label maps to a class (the mapping is total by construction).",
            "def labelClass : String → Option UClass",
        ]
        for lab, c in self.labels.items():
            L.append(f'  | "{lab}" => some .{c}')
        L += ["  | _ => none", ""]
        for r, (a, b) in self.relations.items():
            L.append(f"def dom_{r} : UClass := .{a}")
            L.append(f"def rng_{r} : UClass := .{b}")
        L += ["", "end LocalguideOntology", ""]
        return "\n".join(L)
