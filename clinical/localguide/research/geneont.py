"""Gene Ontology annotations as a concept network, pinned to the day they were fetched.

GO states what gene products do, with each statement carrying its evidence: the kind of experiment, the
paper, who asserted it and when (https://geneontology.org/docs/guide-go-evidence-codes/). That is the same
shape as the claims ledger, so the annotations can be held to the same standard rather than trusted wholesale.

Two things this module is careful about:

* **Experimental only.** The default keeps the six codes that mean somebody did an experiment and a curator
  read the paper (EXP, IDA, IPI, IMP, IGI, IEP). Everything else -- IEA assigned by a program, ISS inferred
  from similarity, and the rest -- is dropped, because a network built on them would state as fact what is a
  computational guess. The counts of what was dropped are kept, so the filtering is visible.
* **The true path rule.** A product annotated to a narrow term is annotated to every broader one, so the
  network's relation runs *up* the hierarchy. `concepts.Derived` does that step and proves each one. Only
  `is_a` is followed; `part_of` also carries annotations in GO, and leaving it out understates the closure
  rather than overstating it.

Every kept annotation cites a source: a PubMed id for nearly all of them, and for a few a standing GO
reference such as GO_REF:0000052 (curator-reviewed Human Protein Atlas imaging), which is a citable
protocol rather than a paper.

Nothing here is clinical. An annotation says a protein takes part in a process, never that a patient should
be treated a particular way, and no rule in localguide reads these facts.
"""

from __future__ import annotations

import json
import urllib.parse
import urllib.request
from collections.abc import Callable
from pathlib import Path

from localguide import concepts as C

QUICKGO = "https://www.ebi.ac.uk/QuickGO/services/"
# A curator read a paper reporting an experiment. See the evidence-code guide linked above.
EXPERIMENTAL = ("EXP", "IDA", "IPI", "IMP", "IGI", "IEP")
HUMAN = 9606

# Genes recurrent in myeloma, by UniProt accession. Chosen for this demonstration, not a curated panel.
MYELOMA_GENES = {
    "TP53": "P04637",
    "KRAS": "P01116",
    "NRAS": "P01111",
    "BRAF": "P15056",
    "NSD2": "O96028",
    "CKS1B": "P61024",
    "DIS3": "Q9Y2L1",
    "FGFR3": "P22607",
    "MYC": "P01106",
    "CCND1": "P24385",
    "MAF": "O75444",
    "TRAF3": "Q13114",
    "CDKN2C": "P42773",
    "IRF4": "Q15306",
    "XBP1": "P17861",
    "BCL2": "P10415",
}


def http_get(url: str) -> dict:
    req = urllib.request.Request(url, headers={"Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:  # noqa: S310 - QUICKGO only, built below
        return json.loads(r.read())


def _pages(get: Callable[[str], dict], path: str, params: dict, cap: int = 60):
    """Every result of a paged QuickGO search, oldest page first."""
    page, out = 1, []
    while page <= cap:
        q = urllib.parse.urlencode({**params, "limit": 200, "page": page})
        d = get(f"{QUICKGO}{path}?{q}")
        out += d.get("results", [])
        total = d.get("pageInfo", {}).get("total", 1)
        if page >= total:
            return out, d.get("numberOfHits", len(out))
        page += 1
    raise RuntimeError(f"{path}: more than {cap} pages; narrow the query")


def fetch(genes: dict[str, str], get: Callable[[str], dict] = http_get, evidence=EXPERIMENTAL) -> dict:
    """A snapshot of the experimental annotations for `genes`, with the terms they use and their ancestry.

    `get` is the only way out to the network, so a test passes a stand-in and nothing is fetched.
    """
    keep, dropped, seen = [], {}, set()
    for symbol, acc in sorted(genes.items()):
        rows, hits = _pages(get, "annotation/search", {"geneProductId": acc, "taxonId": HUMAN})
        for r in rows:
            code = r.get("goEvidence")
            if code not in evidence:
                dropped[code] = dropped.get(code, 0) + 1
                continue
            # one row per (gene, term, evidence, paper): the same finding is often filed several times
            key = (symbol, r["goId"], code, r.get("reference", ""))
            if key in seen:
                continue
            seen.add(key)
            keep.append(
                {
                    "gene": symbol,
                    "accession": acc,
                    "go": r["goId"],
                    "aspect": r.get("goAspect", ""),
                    "evidence": code,
                    "eco": r.get("evidenceCode", ""),
                    "reference": r.get("reference", ""),
                    "assigned_by": r.get("assignedBy", ""),
                    "date": str(r.get("date", "")),
                    "qualifier": r.get("qualifier", ""),
                }
            )
        if hits and not rows:
            raise RuntimeError(f"{symbol}: {hits} annotations reported but none returned")
    terms = _terms(get, sorted({r["go"] for r in keep}))
    return {
        "source": QUICKGO,
        "ontology_version": _version(get),
        "taxon": HUMAN,
        "evidence_kept": list(evidence),
        "genes": dict(sorted(genes.items())),
        "annotations": sorted(keep, key=lambda r: (r["gene"], r["go"], r["evidence"], r["reference"])),
        "dropped_by_evidence": dict(sorted(dropped.items())),
        "terms": terms,
    }


def _version(get) -> str:
    try:
        about = get(f"{QUICKGO}ontology/go/about")
        return str(about.get("go", {}).get("timestamp", "") or about.get("timestamp", ""))
    except Exception:
        return ""


def _terms(get: Callable[[str], dict], ids: list[str]) -> dict:
    """Name, aspect and is_a ancestry for `ids` and everything above them."""
    out: dict[str, dict] = {}
    todo = list(ids)
    while todo:
        batch, todo = todo[:40], todo[40:]
        quoted = ",".join(urllib.parse.quote(t) for t in batch)
        for t in get(f"{QUICKGO}ontology/go/terms/{quoted}/ancestors?relations=is_a").get("results", []):
            if t.get("isObsolete"):
                continue
            up = [a for a in t.get("ancestors", []) if a != t["id"]]
            out[t["id"]] = {
                "name": t.get("name", t["id"]),
                "aspect": t.get("aspect", ""),
                "is_a": sorted(up),
                "closure": sorted(up),
            }
            todo += [a for a in up if a not in out and a not in todo and a not in batch]
    return dict(sorted(_reduce(out).items()))


def _reduce(terms: dict) -> dict:
    """QuickGO returns the whole ancestor closure. Keep only the direct parents: `a` is one when no other
    ancestor sits between, that is when `a` is not itself an ancestor of another ancestor. Reachability is
    unchanged, so the true path rule still gives the same genes, but each step is a real is_a edge."""
    for tid, t in terms.items():
        above = set(t.pop("is_a"))
        skip = {a for b in above for a in terms.get(b, {}).get("closure", ()) if b != tid}
        t["parents"] = sorted(above - skip)
    return terms


def network(snap: dict) -> C.Network:
    """The snapshot as a concept network: GO terms joined by is_a, `annotated` running up the hierarchy."""
    concepts = {}
    for tid, t in snap["terms"].items():
        concepts[tid] = C.Concept(
            tid,
            t["name"],
            tuple(t["parents"]),
            (),
            None,
            f"GO term, {t['aspect'] or 'no aspect'}; FIBO is a finance ontology and does not apply",
        )
    for r in snap["annotations"]:
        if r["go"] in concepts:
            c = concepts[r["go"]]
            concepts[r["go"]] = C.Concept(
                c.id, c.label, c.isa, tuple(sorted({*c.props, ("annotated", r["gene"])})), c.fibo, c.fibo_note
            )
    return C.Network(
        "gene_ontology",
        str(snap.get("ontology_version", "")),
        str(snap.get("fetched", "")),
        {"annotated": "up"},
        concepts,
    )


def genes_for(derived: C.Derived, term: str) -> list[str]:
    """Every gene that counts as annotated to `term`, directly or by the true path rule."""
    return sorted(v for r, v in derived.holds(term) if r == "annotated")


def save(snap: dict, path: Path) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(snap, indent=1, sort_keys=True) + "\n"
    path.write_text(text)
    return len(text)


if __name__ == "__main__":
    import datetime
    import sys

    from localguide.cliargs import paths

    (out,) = paths("geneont.py <out.json>", 1, 1, sys.argv)
    snap = fetch(MYELOMA_GENES)
    snap["fetched"] = datetime.date.today().isoformat()
    n = save(snap, out)
    print(json.dumps({"annotations": len(snap["annotations"]), "terms": len(snap["terms"]), "bytes": n}))
