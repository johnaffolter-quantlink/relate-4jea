"""The Gene Ontology layer: what is kept, what the true path rule derives, and the step the reduction must not break."""

import json
import random
from pathlib import Path

import pytest
from localguide import concepts as C
from localguide.research import geneont as G

SNAP = Path(__file__).parents[1] / "examples/site/data/geneont.json"


def row(gene="TP53", go="GO:0006915", evidence="IDA", reference="PMID:1", **kw):
    return {
        "geneProductId": "UniProtKB:P04637",
        "goId": go,
        "goEvidence": evidence,
        "goAspect": "biological_process",
        "evidenceCode": "ECO:0000314",
        "reference": reference,
        "assignedBy": "UniProt",
        "date": "20200101",
        "qualifier": "involved_in",
        "symbol": gene,
        **kw,
    }


def fake(annotations, terms):
    """A stand-in for QuickGO: one page of annotations, and ancestor closures for the terms asked about."""
    asked = []

    def get(url):
        asked.append(url)
        if "annotation/search" in url:
            return {"results": annotations, "pageInfo": {"total": 1}, "numberOfHits": len(annotations)}
        if "/about" in url:
            return {"go": {"timestamp": "2026-12-16"}}
        ids = url.split("/terms/")[1].split("/")[0].replace("%3A", ":").split(",")
        out = []
        for t in ids:
            seen, todo = set(), list(terms.get(t, []))
            while todo:  # the service answers with the whole closure, not one step
                x = todo.pop()
                if x not in seen:
                    seen.add(x)
                    todo += terms.get(x, [])
            out.append({"id": t, "name": f"name of {t}", "aspect": "biological_process", "ancestors": sorted(seen)})
        return {"results": out}

    return get, asked


def test_only_experimental_evidence_is_kept_and_the_rest_is_counted():
    rows = [
        row(),
        row(evidence="IEA", reference="GO_REF:1"),
        row(evidence="ISS", go="GO:0008283"),
        row(evidence="IMP", reference="PMID:2"),
    ]
    get, _ = fake(rows, {"GO:0006915": []})
    snap = G.fetch({"TP53": "P04637"}, get)
    assert [r["evidence"] for r in snap["annotations"]] == ["IDA", "IMP"]
    assert snap["dropped_by_evidence"] == {"IEA": 1, "ISS": 1}
    kept = snap["annotations"][0]
    assert kept["reference"] == "PMID:1" and kept["eco"] == "ECO:0000314" and kept["assigned_by"] == "UniProt"
    assert snap["ontology_version"] == "2026-12-16"


def test_the_same_finding_filed_twice_is_stored_once():
    get, _ = fake([row(), row()], {"GO:0006915": []})
    assert len(G.fetch({"TP53": "P04637"}, get)["annotations"]) == 1


def test_a_gene_counts_for_every_broader_term():
    get, _ = fake(
        [row(go="GO:0097252")], {"GO:0097252": ["GO:0034349"], "GO:0034349": ["GO:0006915"], "GO:0006915": []}
    )
    d = C.Derived(G.network(G.fetch({"TP53": "P04637"}, get)))
    assert G.genes_for(d, "GO:0006915") == ["TP53"]  # not stated anywhere; it follows
    assert G.genes_for(d, "GO:0097252") == ["TP53"]
    assert "reached by ISA" in d.explain("GO:0006915", "annotated", "TP53")
    assert d.check()


def test_a_narrower_term_does_not_inherit_from_a_broader_one():
    get, _ = fake([row(go="GO:0006915")], {"GO:0006915": [], "GO:0097252": ["GO:0006915"]})
    snap = G.fetch({"TP53": "P04637"}, get)
    snap["terms"]["GO:0097252"] = {"name": "narrow", "aspect": "biological_process", "parents": ["GO:0006915"]}
    d = C.Derived(G.network(snap))
    assert G.genes_for(d, "GO:0006915") == ["TP53"] and G.genes_for(d, "GO:0097252") == []


def test_the_reduction_keeps_every_ancestor_reachable():
    """Where the first version of this module was wrong: dropping a redundant edge must not drop an ancestor."""
    rng = random.Random(7)
    for _ in range(50):
        ids = [f"GO:{i}" for i in range(8)]
        closure = {t: set() for t in ids}
        for i, t in enumerate(ids):  # a random DAG: edges only to higher indices, so no cycles
            for p in ids[i + 1 :]:
                if rng.random() < 0.4:
                    closure[t].add(p)
        for t in reversed(ids):  # make each closure transitively complete, as the service returns it
            closure[t] |= {a for p in closure[t] for a in closure[p]}
        terms = {t: {"name": t, "aspect": "", "is_a": sorted(closure[t]), "closure": sorted(closure[t])} for t in ids}
        net = G.network(
            {"terms": {k: {**v, "parents": v["parents"]} for k, v in G._reduce(terms).items()}, "annotations": []}
        )
        for t in ids:
            assert set(net.ancestors(t)) == closure[t], t


def test_paging_stops_and_a_silent_empty_page_is_an_error():
    def get(url):
        if "/about" in url:
            return {}
        if "annotation/search" in url:
            page = int(url.split("page=")[1].split("&")[0])
            return {"results": [row(reference=f"PMID:{page}")], "pageInfo": {"total": 3}, "numberOfHits": 3}
        return {"results": [{"id": "GO:0006915", "name": "n", "aspect": "", "ancestors": []}]}

    assert len(G.fetch({"TP53": "P04637"}, get)["annotations"]) == 3

    def empty(url):
        if "annotation/search" in url:
            return {"results": [], "pageInfo": {"total": 1}, "numberOfHits": 12}
        return {"results": []} if "/terms/" in url else {}

    with pytest.raises(RuntimeError, match="12 annotations reported but none returned"):
        G.fetch({"TP53": "P04637"}, empty)


def test_an_obsolete_term_is_left_out():
    def get(url):
        if "annotation/search" in url:
            return {"results": [row(go="GO:0000001")], "pageInfo": {"total": 1}, "numberOfHits": 1}
        if "/about" in url:
            return {}
        return {"results": [{"id": "GO:0000001", "name": "gone", "isObsolete": True, "ancestors": []}]}

    assert G.fetch({"TP53": "P04637"}, get)["terms"] == {}


@pytest.mark.skipif(not SNAP.exists(), reason="snapshot not built")
class TestTheFetchedSnapshot:
    def snap(self):
        return json.loads(SNAP.read_text())

    def test_it_is_sound_and_every_derivation_checks(self):
        net = G.network(self.snap())
        assert C.problems(net) == []
        d = C.Derived(net)
        assert d.counts()["derived beyond stated"] > 1000
        assert d.check() == len(d.facts)

    def test_every_annotation_carries_its_evidence_and_paper(self):
        rows = self.snap()["annotations"]
        assert rows and all(r["evidence"] in G.EXPERIMENTAL for r in rows)
        # most cite a paper; a few cite a standing GO reference (GO_REF:0000052 is curator-reviewed
        # Human Protein Atlas imaging), which is a source anyone can look up, not a missing one
        assert all(r["reference"].startswith(("PMID:", "GO_REF:")) for r in rows)
        assert sum(r["reference"].startswith("PMID:") for r in rows) > 0.9 * len(rows)
        assert all(r["assigned_by"] and r["date"] for r in rows)

    def test_it_is_pinned_to_a_release_and_a_day(self):
        s = self.snap()
        assert s["ontology_version"] and s["fetched"] and s["taxon"] == 9606

    def test_no_term_claims_a_gene_that_is_not_in_the_gene_list(self):
        s = self.snap()
        d = C.Derived(G.network(s))
        found = {v for c in s["terms"] for r, v in d.holds(c) if r == "annotated"}
        assert found and found <= set(s["genes"])
