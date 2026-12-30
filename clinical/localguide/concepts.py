"""Concept networks: a taxonomy whose properties are derived by the rule engine, so each has a proof.

The model is the semantic network in Rumelhart and Todd (1993): concepts joined by ISA, with properties
(`is`, `can`, `has`) stated once, as high as they are true. "A tree can grow" is never written down; it follows
because a tree is a plant, a plant is a living thing, and a living thing can grow. Here that step is a rule
with a proof, so a derived property can be explained, checked independently and traced to where it was stated.

A relation runs in one of two directions:

* `down`  a property stated on a concept holds for everything beneath it (the Rumelhart network);
* `up`    a statement about a concept also holds for everything above it. This is the Gene Ontology's
          "true path rule": a gene annotated to a narrow process is annotated to each broader one.

Both are the same two rules over ISA, so the finance and gene networks share all of this code.

Not here: exceptions. A child cannot cancel a parent's property, so a property that has an exception belongs
lower in the hierarchy (a zero coupon bond has no coupon, so `can pay_coupon` sits on the fixed coupon bond,
not on bonds). `problems` reports a network that restates what it already inherits.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from . import reasoning as R

ROOT = Path(__file__).parent
FIBO = "https://spec.edmcouncil.org/fibo/ontology/"
FIBO_FILES = FIBO + "master/latest/"
FIBO_PATH = re.compile(r"[A-Z]{2,5}/[A-Za-z0-9]+/[A-Za-z0-9]+/[A-Za-z0-9]+")
RESERVED = {"label", "isa", "fibo", "fibo_note", "pack"}


@dataclass(frozen=True)
class Concept:
    id: str
    label: str
    isa: tuple[str, ...]
    props: tuple[tuple[str, str], ...]  # (relation, value) stated on this concept
    fibo: str | None = None  # a FIBO class as <module path>/<Class>, read off the published module
    fibo_note: str = ""
    pack: str | None = None  # "<pack>.<concern>" in localguide/packs
    stray: tuple[str, ...] = ()  # keys the loader did not recognize


@dataclass
class Network:
    id: str
    version: str
    checked: str
    relations: dict[str, str]
    concepts: dict[str, Concept]
    disjoint: list[list[str]] = field(default_factory=list)

    def ancestors(self, c: str) -> list[str]:
        """Every proper ancestor of `c`, nearest first, each once."""
        out, queue = [], list(self.concepts[c].isa)
        while queue:
            x = queue.pop(0)
            if x in self.concepts and x not in out:
                out.append(x)
                queue.extend(self.concepts[x].isa)
        return out


def load(path: Path) -> Network:
    doc = yaml.safe_load(Path(path).read_text())
    rels = doc["relations"]
    bad = {r: d for r, d in rels.items() if d not in ("down", "up")}
    if bad:
        raise ValueError(f"relation direction must be down or up: {bad}")
    concepts = {}
    for cid, d in doc["concepts"].items():
        isa = d.get("isa") or ()
        props = tuple((r, str(v)) for r in rels for v in d.get(r) or ())
        stray = tuple(sorted(set(d) - RESERVED - set(rels)))
        concepts[cid] = Concept(
            cid,
            d["label"],
            (isa,) if isinstance(isa, str) else tuple(isa),
            props,
            d.get("fibo"),
            d.get("fibo_note", ""),
            d.get("pack"),
            stray,
        )
    return Network(
        doc["id"], str(doc["version"]), str(doc["checked"]), rels, concepts, [list(x) for x in doc.get("disjoint", [])]
    )


def problems(net: Network, concerns: dict[str, set[str]] | None = None) -> list[str]:
    """Everything wrong with the network's structure, in a stable order. Empty means sound."""
    out, cs = [], net.concepts
    for c in cs.values():
        out += [f"{c.id}: unknown field {k}" for k in c.stray]
        out += [f"{c.id}: parent {p} is not a concept" for p in c.isa if p not in cs]
        if c.fibo and not FIBO_PATH.fullmatch(c.fibo):
            out.append(f"{c.id}: {c.fibo} is not a module path and class")
        if not c.fibo and not c.fibo_note:
            out.append(f"{c.id}: no FIBO class and no note saying why")
        if c.pack and concerns is not None:
            pack, _, concern = c.pack.partition(".")
            if concern not in concerns.get(pack, set()):
                out.append(f"{c.id}: {c.pack} is not a concern in the {pack} pack")
    for x in net.disjoint:
        out += [f"disjoint set names {m}, which is not a concept" for m in x if m not in cs]
    # a cycle makes ancestors() meaningless, so report it and stop before anything that walks ISA
    for c in cs:
        if c in _reach(net, c):
            return sorted(out + [f"{c}: ISA loops back to itself"])
    for c in cs:
        above = {c, *net.ancestors(c)}
        out += [
            f"{c} is under {sorted(above & set(d))}, which are declared disjoint"
            for d in net.disjoint
            if len(above & set(d)) > 1
        ]
        for rel, value in cs[c].props:
            if net.relations[rel] == "down":
                for a in net.ancestors(c):
                    if (rel, value) in cs[a].props:
                        out.append(f"{c} restates {rel} {value}, already stated on {a}")
    seen: dict[str, str] = {}
    for c in cs.values():
        if c.fibo and seen.setdefault(c.fibo, c.id) != c.id:
            out.append(f"{c.id} and {seen[c.fibo]} map to the same FIBO class")
    return sorted(set(out))


def _reach(net: Network, c: str) -> set[str]:
    seen, queue = set(), [p for p in net.concepts[c].isa if p in net.concepts]
    while queue:
        x = queue.pop()
        if x not in seen:
            seen.add(x)
            queue.extend(p for p in net.concepts[x].isa if p in net.concepts)
    return seen


def rules(net: Network) -> R.RuleBase:
    """The whole mechanism: ISA is reflexive and transitive, and each relation follows it one way."""
    rs = [
        R.Rule("under_self", 1, ("under", "?C", "?C"), (("concept", "?C"),)),
        R.Rule("under_step", 1, ("under", "?C", "?A"), (("isa", "?C", "?P"), ("under", "?P", "?A"))),
    ]
    for rel, direction in net.relations.items():
        if direction == "down":
            head, body = ("holds", "?C", rel, "?V"), (("prop", "?A", rel, "?V"), ("under", "?C", "?A"))
        else:
            head, body = ("holds", "?A", rel, "?V"), (("prop", "?C", rel, "?V"), ("under", "?C", "?A"))
        rs.append(R.Rule(f"{direction}_{rel}", 2, head, body))
    return R.RuleBase(rs)


def base_facts(net: Network) -> list[tuple]:
    out = []
    for c in net.concepts.values():
        out.append(("concept", c.id))
        out += [("isa", c.id, p) for p in c.isa]
        out += [("prop", c.id, r, v) for r, v in c.props]
    return out


class Derived:
    """A network with its consequences. `facts` maps each fact to the proof that produced it."""

    def __init__(self, net: Network):
        self.net, self.rb, self.base = net, rules(net), base_facts(net)
        self.facts = R.evaluate(self.rb, self.base)
        self._held: dict[str, list[tuple[str, str]]] = {}
        for f in self.facts:
            if f[0] == "holds":
                self._held.setdefault(f[1], []).append((f[2], f[3]))
        for v in self._held.values():
            v.sort()

    def holds(self, c: str) -> list[tuple[str, str]]:
        return list(self._held.get(c, ()))

    def stated(self, c: str) -> list[tuple[str, str]]:
        return sorted(self.net.concepts[c].props)

    def why(self, c: str, rel: str, value: str) -> R.Proof | None:
        return self.facts.get(("holds", c, rel, value))

    def check(self) -> int:
        """Re-verify every derived fact with the independent checker; raises AssertionError on the first bad one."""
        base = set(self.base)
        for p in self.facts.values():
            R.check_proof(p, self.rb, base)
        return len(self.facts)

    def explain(self, c: str, rel: str, value: str) -> str:
        p = self.why(c, rel, value)
        if p is None:
            return f"{c} {rel} {value} does not follow from this network"
        under = p.premises[1]
        chain = [under.fact[1]]
        while under.rule == "under_step":
            chain.append(under.premises[0].fact[2])
            under = under.premises[1]
        at = p.premises[0].fact[1]
        label = self.net.concepts[c].label
        said = f"{rel} {value.replace('_', ' ')}"
        if chain == [at]:
            return f"{label} {said}: stated here."
        return f"{label} {said}: stated on {self.net.concepts[at].label}, reached by ISA " + " -> ".join(chain) + "."

    def counts(self) -> dict[str, int]:
        stated = sum(len(c.props) for c in self.net.concepts.values())
        held = sum(len(v) for v in self._held.values())
        return {
            "concepts": len(self.net.concepts),
            "stated": stated,
            "holds": held,
            "derived beyond stated": held - stated,
        }


# ---- alignment with FIBO, checked on request (it fetches about 700 KB of public RDF) -------------------
def fibo_classes(rdf: str) -> set[str]:
    """Class IRIs a FIBO module file names, resolving the &prefix; entities its header declares."""
    ent = dict(re.findall(r'<!ENTITY\s+(\S+)\s+"([^"]+)"', rdf))
    return {ent[e] + n for e, n in re.findall(r'<owl:Class rdf:about="&([^;]+);([A-Za-z0-9]+)"', rdf) if e in ent}


def verify_fibo(net: Network, fetch: Callable[[str], str]) -> list[str]:
    """Problems with the FIBO classes the network claims. `fetch(url)` returns a module's RDF text.

    This shows the class exists in the published module, not that it is the right class for the concept.
    """
    modules: dict[str, set[str]] = {}
    out = []
    for c in net.concepts.values():
        if not c.fibo:
            continue
        mod = c.fibo.rsplit("/", 1)[0]
        if mod not in modules:
            modules[mod] = fibo_classes(fetch(f"{FIBO_FILES}{mod}.rdf"))
        if FIBO + c.fibo not in modules[mod]:
            out.append(f"{c.id}: {c.fibo} is not a class in the module {mod}")
    return out
