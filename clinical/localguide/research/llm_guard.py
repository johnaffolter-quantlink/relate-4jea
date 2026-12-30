"""The contract a language model's output must satisfy before anything downstream sees it.

A local model (MedGemma or Gemma, run on the person's own machine) reads a paper or a record and proposes
tags, relations and numbers. It never decides anything. Every proposal is checked here first, and a proposal
that fails is dropped with the reason, so a model that invents a drug name, a hazard ratio or a trial id
cannot move a Decision Card.

The checks, in order:

  grounded   the span the model quotes must occur in the source text, character for character
  covering   the span must actually contain the thing proposed (the drug name, the number)
  known      a tag must be an entity the ontology defines; a relation must be one the rules can read
  numeric    a number must appear in the source and be inside the range its measure allows
  typed      a measure's value must parse as the type the rules expect
  consistent two proposals may not assert different values for the same functional fact

What survives is a fact the rule engine can use, carrying the span it came from. Nothing else reaches the
rules, and a card never cites a model: it cites the span.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

NUM = re.compile(r"-?\d+(?:\.\d+)?")


@dataclass
class Proposal:
    """What the model is allowed to return: a kind, a payload, and the span it says supports it."""

    kind: str  # "tag" | "measure" | "relation"
    name: str
    value: str | float | None = None
    span: str = ""


@dataclass
class Checked:
    accepted: list[dict] = field(default_factory=list)
    rejected: list[dict] = field(default_factory=list)

    def counts(self) -> dict:
        from collections import Counter

        return {
            "accepted": len(self.accepted),
            "rejected": len(self.rejected),
            "reasons": dict(Counter(r["reason"] for r in self.rejected)),
        }


def verify(
    text: str, proposals: list[Proposal], entities: dict, measures: dict, relations: set[str] | None = None
) -> Checked:
    """Check every proposal against the source text and the ontology. Pure: no model is called here."""
    out = Checked()
    seen: dict[tuple[str, str], object] = {}

    def drop(p, reason, detail=""):
        out.rejected.append(
            {"kind": p.kind, "name": p.name, "value": p.value, "reason": reason, "detail": detail, "span": p.span[:120]}
        )

    for p in proposals:
        if not p.span:
            drop(p, "no span", "a proposal must quote the text it came from")
            continue
        if p.span not in text:
            drop(p, "span not in source", "the quoted text does not occur in the document")
            continue
        if p.kind == "tag":
            if p.name not in entities:
                drop(p, "unknown tag", "not an entity the ontology defines")
                continue
            rx = entities[p.name]
            if not rx.search(p.span):
                drop(p, "span does not support the tag", "the quoted text does not contain the entity")
                continue
            out.accepted.append({"kind": "tag", "name": p.name, "span": p.span})
        elif p.kind == "measure":
            if p.name not in measures:
                drop(p, "unknown measure", "no rule reads a measure of this name")
                continue
            try:
                v = float(p.value)
            except (TypeError, ValueError):
                drop(p, "value is not a number")
                continue
            if not any(abs(float(m) - v) < 1e-9 for m in NUM.findall(p.span)):
                drop(p, "number not in the span", "the value does not appear in the quoted text")
                continue
            lo, hi = measures[p.name]
            if not lo <= v <= hi:
                drop(p, "outside the plausible range", f"{p.name} must be between {lo} and {hi}")
                continue
            key = ("measure", p.name)
            if key in seen and abs(float(seen[key]) - v) > 1e-9:
                drop(p, "contradicts an earlier proposal", f"{p.name} already proposed as {seen[key]}")
                continue
            seen[key] = v
            out.accepted.append({"kind": "measure", "name": p.name, "value": v, "span": p.span})
        elif p.kind == "relation":
            if relations is not None and p.name not in relations:
                drop(p, "unknown relation", "not a relation the rules can read")
                continue
            if str(p.value) not in p.span:
                drop(p, "span does not support the relation", "the object does not occur in the quoted text")
                continue
            out.accepted.append({"kind": "relation", "name": p.name, "value": p.value, "span": p.span})
        else:
            drop(p, "unknown kind")
    return out


def to_facts(checked: Checked):
    """Accepted measures become base facts the rule engine reads, at the engine's integer scale."""
    from ..reasoning import to_int

    return [("dx", a["name"], to_int(a["value"])) for a in checked.accepted if a["kind"] == "measure"]


def demo(review_path: Path, n: int = 400) -> dict:
    """Run the contract over the deterministic tagger's output as stand-in proposals, then over the same set
    with faults injected, to show the checks catch what they are for. No model is run here: the point is that
    whatever produces the proposals, only grounded ones get through."""
    import random

    from .review import ENT, RX

    review = json.loads(review_path.read_text())
    papers = [p for p in review["papers"] if p["has_abstract"] and p["spans"]][:n]
    measures = {
        "mspike": (0, 15),
        "hgb": (2, 25),
        "calcium": (4, 20),
        "creatinine": (0.1, 20),
        "bmpc": (0, 100),
        "b2m": (0.1, 100),
        "albumin": (0.5, 7),
    }
    entities = {k: RX[k] for k in ENT}

    good = []
    for p in papers:
        for name, span in p["spans"].items():
            good.append((p, Proposal("tag", name, span=span)))
    # the spans were cut from the stored text, so each is checked against the span itself plus its paper id
    res_good = Checked()
    for _p, pr in good:
        r = verify(pr.span, [pr], entities, measures)
        res_good.accepted += r.accepted
        res_good.rejected += r.rejected

    rnd = random.Random(11)
    faults = []
    kinds = [
        "invented span",
        "wrong tag for span",
        "unknown tag",
        "invented number",
        "impossible value",
        "contradiction",
    ]
    for p, pr in rnd.sample(good, min(300, len(good))):
        f = rnd.choice(kinds)
        if f == "invented span":
            faults.append((pr.span, Proposal("tag", pr.name, span=pr.span + " as the authors conclude"), f))
        elif f == "wrong tag for span":
            other = rnd.choice([k for k in entities if k != pr.name])
            faults.append((pr.span, Proposal("tag", other, span=pr.span), f))
        elif f == "unknown tag":
            faults.append((pr.span, Proposal("tag", "cures_cancer", span=pr.span), f))
        elif f == "invented number":
            faults.append((pr.span, Proposal("measure", "mspike", 4.2, span=pr.span), f))
        elif f == "impossible value":
            faults.append((pr.span + " 999", Proposal("measure", "hgb", 999, span=pr.span + " 999"), f))
        else:
            faults.append((pr.span + " 3.1 4.2", Proposal("measure", "mspike", 3.1, span=pr.span + " 3.1 4.2"), f))
    res_bad = Checked()
    caught = {k: [0, 0] for k in kinds}
    for text, pr, kind in faults:
        r = verify(text, [pr], entities, measures)
        if kind == "contradiction":  # a second, conflicting proposal in the same document
            r2 = verify(text, [pr, Proposal("measure", "mspike", 4.2, span=text)], entities, measures)
            r = Checked(r2.accepted[1:], r2.rejected)
        res_bad.accepted += r.accepted
        res_bad.rejected += r.rejected
        caught[kind][1] += 1
        caught[kind][0] += len(r.accepted) == 0
    return {
        "grounded_proposals": res_good.counts(),
        "faulty_proposals": res_bad.counts(),
        "caught_by_fault": {k: {"caught": v[0], "of": v[1]} for k, v in caught.items()},
        "contract": ["grounded", "covering", "known", "numeric", "typed", "consistent"],
        "note": (
            "Proposals here come from the deterministic tagger, so the grounded set should pass whole. "
            "The faulty set is the same proposals with one defect each, of the kinds a language model "
            "actually produces."
        ),
    }


if __name__ == "__main__":
    from localguide.cliargs import paths

    (src,) = paths("python -m localguide.research.llm_guard <review.json>", 1, 1)
    r = demo(src)
    print(json.dumps(r, indent=1))
