"""Deterministic, layered reasoning with proof objects, an independent proof checker, and Lean 4 export.

Layer 0  base facts read from the Relate graph (latest results, ranges, shared measures).
Layer k  rules from rules.yaml (and care process models, compiled to rules), evaluated to a
         fixpoint in layer order. Stratified, so the result is unique and order-independent.

Every derived fact carries a Proof: the rule, the variable bindings, the premise proofs and the
arithmetic side-conditions. `check_proof` re-verifies a proof from scratch with exact integer
arithmetic and shares no code with the engine's search. `to_lean` writes the same proofs as Lean 4
terms of an inductive `Derives` relation, plus partition theorems showing that every functional
predicate and every care-model decision point has exactly one applicable branch for any input.
"""

from __future__ import annotations

import ast
import bisect
import functools
import hashlib
import itertools
import json
import re
from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path
from typing import TYPE_CHECKING

from .trace import active, event, span

if TYPE_CHECKING:  # keeps this module importable without Relate (e.g. in Pyodide)
    from .db import GraphStore

SCALE = 1000  # numbers become integers in thousandths, exactly
RULES_PATH = Path(__file__).parent / "ontology" / "rules.yaml"
_CMP = {">=": "≥", "<=": "≤", ">": ">", "<": "<", "==": "=", "!=": "≠"}


class RuleBaseError(ValueError):
    pass


def to_int(x) -> int:
    f = Fraction(str(x)) * SCALE
    if f.denominator != 1:
        raise RuleBaseError(f"{x} has more than 3 decimal places")
    return int(f)


def is_var(t) -> bool:
    """Variables are written ?Name; everything else is a constant."""
    return isinstance(t, str) and t[:1] == "?" and t[1:].isidentifier()


def lv(t: str) -> str:
    """Lean binder name for a variable."""
    return "x_" + t[1:]


@dataclass(frozen=True)
class Guard:
    left: str | int  # var name or scaled int
    op: str
    right: str | int

    @staticmethod
    def parse(s: str) -> Guard:
        m = re.fullmatch(
            r"\s*(\?[A-Za-z_]\w*|-?\d+(?:\.\d+)?)\s*(>=|<=|==|!=|>|<)\s*(\?[A-Za-z_]\w*|-?\d+(?:\.\d+)?)\s*",
            s,
        )
        if not m:
            raise RuleBaseError(f"bad guard {s!r}")

        def side(t):
            return t if is_var(t) else to_int(t)

        return Guard(side(m.group(1)), m.group(2), side(m.group(3)))

    def holds(self, env: dict) -> bool:
        a = env[self.left] if isinstance(self.left, str) else self.left
        b = env[self.right] if isinstance(self.right, str) else self.right
        return {
            ">=": a >= b,
            "<=": a <= b,
            ">": a > b,
            "<": a < b,
            "==": a == b,
            "!=": a != b,
        }[self.op]

    def vars(self) -> set[str]:
        return {t for t in (self.left, self.right) if isinstance(t, str)}


@dataclass(frozen=True)
class Rule:
    id: str
    layer: int
    head: tuple
    body: tuple  # tuple of atoms (tuples)
    guards: tuple = ()

    def vars(self) -> list[str]:
        seen: list[str] = []
        for t in itertools.chain(*self.body, self.head, *(g.vars() for g in self.guards)):
            if is_var(t) and t not in seen:
                seen.append(t)
        return seen

    def int_vars(self) -> set[str]:
        return set().union(*(g.vars() for g in self.guards)) if self.guards else set()


@dataclass
class Proof:
    fact: tuple
    rule: str  # rule id, or "base:<n>"
    bindings: dict = field(default_factory=dict)
    premises: list = field(default_factory=list)

    def to_dict(self):
        return {
            "fact": list(self.fact),
            "rule": self.rule,
            "bindings": self.bindings,
            "premises": [p.to_dict() for p in self.premises],
        }

    def depth(self) -> int:
        return 1 + max((p.depth() for p in self.premises), default=0)


# ---- rule base ---------------------------------------------------------------------------------
class RuleBase:
    def __init__(
        self,
        rules: list[Rule],
        functional: list[str] = (),
        meta: dict | None = None,
        flags: dict | None = None,
        version: str = "",
    ):
        self.rules, self.functional = rules, list(functional)
        self.multi: list[dict] = []
        self.meta, self.flags, self.version = meta or {}, flags or {}, version
        self._check()

    @classmethod
    def load(cls, path: Path = RULES_PATH, extra: list[Rule] = ()) -> RuleBase:
        import yaml

        return cls.from_dict(yaml.safe_load(path.read_text()), extra)

    @classmethod
    def from_dict(cls, d: dict, extra: list[Rule] = ()) -> RuleBase:
        rules, meta = [], {}
        for layer, spec in sorted(d["layers"].items(), key=lambda kv: int(kv[0])):
            for r in spec["rules"]:
                rules.append(
                    Rule(
                        r["id"],
                        int(layer),
                        _norm(r["head"]),
                        tuple(_norm(b) for b in r["body"]),
                        tuple(Guard.parse(g) for g in r.get("guard", [])),
                    )
                )
                meta[r["id"]] = {k: r[k] for k in ("explain", "src") if k in r}
        rb = cls(
            rules + list(extra),
            d.get("functional", []),
            meta,
            d.get("flags", {}),
            str(d.get("version", "")),
        )
        rb.multi = list(d.get("multi_partitions", []))
        return rb

    @classmethod
    def from_files(cls, *docs: dict, extra: list[Rule] = ()) -> RuleBase:
        """Merge several rule documents (layers, functional, flags, multi_partitions) into one rule base."""
        merged: dict = {
            "layers": {},
            "functional": [],
            "flags": {},
            "multi_partitions": [],
            "version": [],
        }
        for d in docs:
            for k, spec in d["layers"].items():
                lay = merged["layers"].setdefault(int(k), {"name": spec.get("name", ""), "rules": []})
                lay["rules"] += spec["rules"]
            merged["functional"] += [f for f in d.get("functional", []) if f not in merged["functional"]]
            merged["flags"].update(d.get("flags", {}))
            merged["multi_partitions"] += d.get("multi_partitions", [])
            merged["version"].append(str(d.get("version", "")))
        merged["version"] = "+".join(merged["version"])
        return cls.from_dict(merged, extra)

    def _check(self):
        ids = [r.id for r in self.rules]
        if len(ids) != len(set(ids)):
            raise RuleBaseError("duplicate rule ids")
        defined: dict[str, int] = {}
        for r in self.rules:
            defined[r.head[0]] = min(defined.get(r.head[0], r.layer), r.layer)
        for r in self.rules:
            body_vars = {t for a in r.body for t in a[1:] if is_var(t)}
            if not set(v for v in r.head[1:] if is_var(v)) <= body_vars:
                raise RuleBaseError(f"{r.id}: head variable not bound in body (unsafe rule)")
            if not r.int_vars() <= body_vars:
                raise RuleBaseError(f"{r.id}: guard variable not bound in body")
            for a in r.body:
                if a[0] in defined and defined[a[0]] > r.layer:
                    raise RuleBaseError(f"{r.id} (layer {r.layer}) uses {a[0]} from a higher layer: not stratified")

    def by_id(self) -> dict[str, Rule]:
        if len(getattr(self, "_ids", ())) != len(self.rules):
            self._ids = {r.id: r for r in self.rules}
        return self._ids

    def layers(self) -> list[int]:
        return sorted({r.layer for r in self.rules})


def _norm(atom) -> tuple:
    return tuple(a if is_var(a) or isinstance(a, str) else to_int(a) for a in atom)


# ---- engine: bottom-up fixpoint per layer, each rule compiled on first use, deterministic order ----------
@functools.lru_cache(maxsize=4096)
def _compile(head: tuple, body: tuple, guards: tuple):
    """Turn one rule into a Python function of nested loops over the facts its body can match.

    `bucket(pred, arity)` returns those facts in `repr` order as an immutable tuple, read again each time a
    loop is entered. Every constant is written with `repr` and every variable is a checked identifier, so no
    text from a rule file is executed.
    """
    lines, bound, waiting, pad = ["def match(bucket, emit):"], set(), list(guards), "    "

    def term(t):
        return "x_" + t[1:] if is_var(t) else repr(t)

    for i, atom in enumerate(body):
        lines.append(f"{pad}for f{i} in bucket({atom[0]!r}, {len(atom)}):")
        pad += "    "
        for k, t in enumerate(atom[1:], 1):
            if is_var(t) and t not in bound:
                lines.append(f"{pad}x_{t[1:]} = f{i}[{k}]")
                bound.add(t)
            else:
                lines.append(f"{pad}if f{i}[{k}] != {term(t)}: continue")
        # a guard only filters, so it can run as soon as its variables are bound
        for g in [g for g in waiting if g.vars() <= bound]:
            lines.append(f"{pad}if not {term(g.left)} {_OPS[g.op]} {term(g.right)}: continue")
            waiting.remove(g)
    names = Rule("", 0, head, body, guards).vars()
    lines.append(
        f"{pad}emit(({', '.join(term(t) for t in head)},), "
        f"{{{', '.join(f'{v!r}: x_{v[1:]}' for v in names)}}}, "
        f"({''.join(f'f{i}, ' for i in range(len(body)))}))"
    )
    scope: dict = {}
    exec(compile("\n".join(lines), "<rule>", "exec"), {"__builtins__": {}}, scope)
    return scope["match"]


def evaluate(rb: RuleBase, base: list[tuple]) -> dict[tuple, Proof]:
    facts: dict[tuple, Proof] = {}
    index: dict[tuple, tuple] = {}

    def add(fact, proof):
        facts[fact] = proof
        key = (fact[0], len(fact))
        old = index.get(key, ())
        at = bisect.bisect_right(old, repr(fact), key=repr)
        index[key] = (*old[:at], fact, *old[at:])

    def bucket(pred, arity):
        return index.get((pred, arity), ())

    for i, f in enumerate(sorted(set(base), key=repr)):
        add(f, Proof(f, f"base:{i}"))
    for layer in rb.layers():
        rules = [r for r in rb.rules if r.layer == layer]
        with span("reason.layer", f"layer {layer}", uses=[f"rule:{r.id}" for r in rules]) as sp:
            compiled = [(r, _compile(r.head, r.body, r.guards), {(a[0], len(a)) for a in r.body}) for r in rules]
            seen: dict[str, int] = {}
            n0, rounds, changed = len(facts), 0, True
            while changed:
                changed, rounds = False, rounds + 1
                for r, match, reads in compiled:
                    # buckets only grow, so an unchanged total means this rule has nothing new to match
                    size = sum(len(index.get(k, ())) for k in reads)
                    if seen.get(r.id) == size:
                        continue
                    seen[r.id] = size

                    def emit(head, env, matched, r=r, layer=layer):
                        nonlocal changed
                        if head in facts:
                            return
                        prem = [facts[f] for f in matched]
                        add(head, Proof(head, r.id, env, prem))
                        changed = True
                        if active():
                            event(
                                "rule.fire",
                                _show(head),
                                uses=[f"rule:{r.id}"] + [f"fact:{_show(q.fact)}" for q in prem],
                                produces=[f"fact:{_show(head)}"],
                                layer=layer,
                                guards=[_guard_text(g, env) for g in r.guards],
                            )

                    match(bucket, emit)
            if isinstance(sp, dict):
                sp["attrs"] = {"new_facts": len(facts) - n0, "fixpoint_rounds": rounds}
    for p in rb.functional:  # runtime functional check
        vals = [f for f in facts if f[0] == p]
        if len(vals) > 1:
            raise RuleBaseError(f"functional predicate {p} derived {len(vals)} values: {vals}")
    return facts


def _guard_text(g: Guard, env: dict) -> str:
    def val(t):
        return f"{t[1:]}={format(env[t] / SCALE, 'g')}" if isinstance(t, str) else format(t / SCALE, "g")

    return f"{val(g.left)} {g.op} {val(g.right)} ✓"


# ---- independent proof checker ----------------------------------------------------------------------
def check_proof(p: Proof, rb: RuleBase, base: set[tuple]) -> None:
    """Raise AssertionError unless `p` is a valid derivation. Independent of `evaluate`."""
    if p.rule.startswith("base:"):
        assert p.fact in base, f"not a base fact: {p.fact}"
        assert not p.premises
        return
    rule = rb.by_id().get(p.rule)
    assert rule is not None, f"unknown rule {p.rule}"
    env = p.bindings
    assert set(env) == set(rule.vars()), f"{p.rule}: bindings {sorted(env)} != {rule.vars()}"

    def sub(atom):
        return tuple(env[t] if is_var(t) else t for t in atom)

    assert len(p.premises) == len(rule.body), f"{p.rule}: premise count"
    for atom, q in zip(rule.body, p.premises):
        assert sub(atom) == q.fact, f"{p.rule}: premise {q.fact} does not match {sub(atom)}"
        check_proof(q, rb, base)
    for g in rule.guards:
        a = env[g.left] if isinstance(g.left, str) else g.left
        b = env[g.right] if isinstance(g.right, str) else g.right
        assert isinstance(a, int) and isinstance(b, int), f"{p.rule}: guard on non-integer"
        assert g.holds(env), f"{p.rule}: guard {g} fails"
    assert sub(rule.head) == p.fact, f"{p.rule}: head mismatch"


# ---- determinism of branch points (Python check; Lean proves the same statements) --------------------
def partitions(rb: RuleBase) -> list[dict]:
    """Groups of rules that must partition one numeric input: all rules for a functional predicate
    (or one CPM decision node) reading the same single number. Returns guards for each group."""
    groups: dict[tuple, list[Rule]] = {}
    declared = {x for m in getattr(rb, "multi", []) for x in m["rules"]}
    for r in rb.rules:
        key = None
        if r.id in declared:
            continue
        if r.head[0] in rb.functional and len(r.body) == 1 and len(r.int_vars()) == 1:
            key = (r.head[0], r.body[0][:2])
        if r.head[0] == "reach" and r.id.count("__") == 2:  # compiled CPM edge
            cpm, src, _ = r.id.split("__")
            key = ("cpm", cpm, src)
        if key:
            groups.setdefault(key, []).append(r)
    out = []
    for key, rules in groups.items():
        if any(len(r.int_vars()) != 1 for r in rules):
            continue
        out.append(
            {
                "key": key,
                "rules": [r.id for r in rules],
                "guards": [
                    [
                        (
                            g.op,
                            g.left if isinstance(g.left, int) else g.right,
                            isinstance(g.left, str),
                        )
                        for g in r.guards
                    ]
                    for r in rules
                ],
            }
        )
    return out + multi_partitions(rb)


_OPS = {">=": ">=", "<=": "<=", ">": ">", "<": "<", "==": "==", "!=": "!="}


def _guard_triple(g: Guard) -> tuple[str, str, int]:
    """(var, op, const) with the variable on the left; multi-variable partitions allow only var-vs-const guards."""
    flip = {">=": "<=", "<=": ">=", ">": "<", "<": ">", "==": "==", "!=": "!="}
    if isinstance(g.left, str) and isinstance(g.right, int):
        return g.left, g.op, g.right
    if isinstance(g.right, str) and isinstance(g.left, int):
        return g.right, flip[g.op], g.left
    raise RuleBaseError(f"multi-variable partition guards must compare a variable with a constant: {g}")


def multi_partitions(rb: RuleBase) -> list[dict]:
    """Declared groups (rules file key `multi_partitions`): rules for one functional predicate whose guards,
    over several variables read from the same functional facts, must cover every input exactly once."""
    out = []
    by_id = {r.id: r for r in rb.rules}
    for m in getattr(rb, "multi", []):
        missing = [x for x in m["rules"] if x not in by_id]
        if missing:
            raise RuleBaseError(f"partition {m['name']} names unknown rules {missing}")
        conj = [[_guard_triple(g) for g in by_id[x].guards] for x in m["rules"]]
        dom = [_guard_triple(Guard.parse(s)) for s in m.get("domain", [])]
        names = sorted({v for c in conj for v, _, _ in c} | {v for v, _, _ in dom})
        out.append(
            {
                "key": ("multi", m["name"]),
                "kind": "multi",
                "vars": names,
                "rules": list(m["rules"]),
                "conj": conj,
                "domain": dom,
                "note": m.get("note", ""),
            }
        )
    return out


def _sat3(conj, env):
    for v, op, c in conj:
        a = env[v]
        if not {
            ">=": a >= c,
            "<=": a <= c,
            ">": a > c,
            "<": a < c,
            "==": a == c,
            "!=": a != c,
        }[op]:
            return False
    return True


@functools.lru_cache(maxsize=1024)
def _compile_guards(names: tuple, groups: tuple):
    """`(inside, hits)`: whether a point is in the domain (groups[0]) and how many other groups hold there."""
    at = {v: f"a{i}" for i, v in enumerate(names)}

    def conj(g):
        return "(" + (" and ".join(f"{at[v]} {_OPS[op]} {int(c)!r}" for v, op, c in g) or "True") + ")"

    head = f"lambda {', '.join(at.values())}: "
    env = {"__builtins__": {}}
    return eval(head + conj(groups[0]), env), eval(head + (" + ".join(map(conj, groups[1:])) or "0"), env)


def check_multi(group: dict) -> dict:
    """Exact for conjunctions of variable-vs-constant guards: each variable's behaviour is constant between its
    critical points, so the product of every variable's critical points decides gaps and overlaps."""
    pts = {}
    for v in group["vars"]:
        cs = {c for conj in [*group["conj"], group["domain"]] for w, _, c in conj if w == v}
        s = sorted({c + d for c in cs for d in (-1, 0, 1)}) or [0]
        pts[v] = [s[0] - 10**9, *s, s[-1] + 10**9]
    names = group["vars"]
    inside, hits_at = _compile_guards(tuple(names), tuple(map(tuple, [group["domain"], *group["conj"]])))
    gaps, overlaps, n_pts = [], [], 0
    for combo in itertools.product(*(pts[v] for v in names)):
        if not inside(*combo):
            continue
        n_pts += 1
        hits = hits_at(*combo)
        if hits != 1:
            env = {k: v / SCALE for k, v in zip(names, combo)}
            if not hits and not gaps:
                gaps.append(env)
            if hits > 1 and not overlaps:
                who = [group["rules"][i] for i, c in enumerate(group["conj"]) if _sat3(c, dict(zip(names, combo)))]
                overlaps.append({"point": env, "rules": who})
    return {
        "key": list(group["key"]),
        "kind": "multi",
        "exhaustive": not gaps,
        "exclusive": not overlaps,
        "gap_example": gaps[:1] and gaps[0],
        "overlap_example": overlaps[:1] and overlaps[0],
        "rules": len(group["rules"]),
        "points_checked": n_pts,
        "note": group.get("note", ""),
    }


def _sat(guards, x):
    for op, c, var_left in guards:
        a, b = (x, c) if var_left else (c, x)
        if not {
            ">=": a >= b,
            "<=": a <= b,
            ">": a > b,
            "<": a < b,
            "==": a == b,
            "!=": a != b,
        }[op]:
            return False
    return True


_CHECKED: dict[str, dict] = {}


def check_partition(group: dict) -> dict:
    # a pure function of the group's guards, so each snapshot need not repeat it
    k = repr(group)
    if k not in _CHECKED:
        _CHECKED[k] = check_multi(group) if group.get("kind") == "multi" else _check_single(group)
    return dict(_CHECKED[k])


def _check_single(group: dict) -> dict:
    """Exact over the integers: behaviour is constant between consecutive critical points, so testing
    each critical point, its neighbours and both far sides decides exhaustiveness and exclusivity."""
    pts = sorted({c + d for g in group["guards"] for _, c, _ in g for d in (-1, 0, 1)})
    pts = [pts[0] - 10**9] + pts + [pts[-1] + 10**9] if pts else [0]
    gaps, overlaps = [], []
    for x in pts:
        n = sum(_sat(g, x) for g in group["guards"])
        if n == 0:
            gaps.append(x)
        if n > 1:
            overlaps.append(x)
    return {
        "key": list(group["key"]),
        "exhaustive": not gaps,
        "exclusive": not overlaps,
        "gap_example": gaps[:1] and gaps[0] / SCALE,
        "overlap_example": overlaps[:1] and overlaps[0] / SCALE,
    }


# ---- compile care process models into layer-4 rules ---------------------------------------------------
def compile_cpm(kb, cpm_id: str, layer: int = 4) -> list[Rule]:
    """reach(cpm, start) holds; each edge becomes reach(cpm, dst) :- reach(cpm, src), latest(m, V), guards."""
    g = kb.cpm_graph(cpm_id)
    rules = [
        Rule(
            f"{cpm_id}__start",
            layer,
            ("reach", cpm_id, g["start"]),
            (("cpm_active", cpm_id),),
        )
    ]
    for e in g["edges"]:
        body, guards = [("reach", cpm_id, e["src"])], []
        if e["when"]:
            for i, (m, op, c) in enumerate(_parse_when(e["when"])):
                var = "?V"  # one measure per branch point
                if ("latest", m, var) not in body:
                    body.append(("latest", m, var))
                guards.append(Guard(var, op, to_int(c)))
            if len({a[1] for a in body if a[0] == "latest"}) > 1:
                raise RuleBaseError(f"{cpm_id}: edge {e['src']}->{e['dst']} reads more than one measure")
        rules.append(
            Rule(
                f"{cpm_id}__{e['src']}__{e['dst']}",
                layer,
                ("reach", cpm_id, e["dst"]),
                tuple(body),
                tuple(guards),
            )
        )
    return rules


def _parse_when(expr: str) -> list[tuple]:
    tree = ast.parse(expr, mode="eval").body
    parts = tree.values if isinstance(tree, ast.BoolOp) and isinstance(tree.op, ast.And) else [tree]
    out = []
    ops = {
        ast.Lt: "<",
        ast.LtE: "<=",
        ast.Gt: ">",
        ast.GtE: ">=",
        ast.Eq: "==",
        ast.NotEq: "!=",
    }
    for p in parts:
        if not (
            isinstance(p, ast.Compare)
            and len(p.ops) == 1
            and isinstance(p.left, ast.Call)
            and getattr(p.left.func, "id", "") == "latest"
            and isinstance(p.comparators[0], ast.Constant)
        ):
            raise RuleBaseError(f"care-model condition not compilable to a proof rule: {expr!r}")
        out.append((p.left.args[0].value, ops[type(p.ops[0])], p.comparators[0].value))
    return out


# ---- base facts from the graph -----------------------------------------------------------------------
def base_facts(
    store: GraphStore, subject: str, domain: str = "health", cpms: list[str] = ()
) -> tuple[list[tuple], dict]:
    """Base facts for a subject from the graph, built by the same function the browser uses."""
    from .live import facts_from_records

    obs = [
        {
            "id": r["id"],
            "measure": r["m"],
            "value": r["v"],
            "date": r["t"],
            "lo": r["lo"],
            "hi": r["hi"],
        }
        for r in store.q(
            "MATCH (:Subject {name:$s})-[:HAS_OBS]->(o:Observation)-[:OF]->(m:Measure {domain:$d}) "
            "RETURN o.id AS id, m.id AS m, o.value AS v, o.observed_at AS t, o.ref_low AS lo, o.ref_high AS hi "
            "LIMIT 100000",
            s=subject,
            d=domain,
        )
    ]
    events = [
        {"id": r["id"], "date": r["at"], "factor": r["f"], "kind": r["k"]}
        for r in store.q(
            "MATCH (:Subject {name:$s})-[:HAS_EVENT]->(e:Event)-[:CHANGES]->(f:Factor) "
            "RETURN e.id AS id, e.at AS at, f.id AS f, e.kind AS k LIMIT 10000",
            s=subject,
        )
    ]
    shared = [r["id"] for r in store.shared_measures(subject, domain)]
    facts, src = facts_from_records(obs, events, shared, "9999-12-31", list(cpms))
    obs_ids = {f: int(ids[-1]) for f, ids in src.items() if ids and not str(ids[-1]).startswith("event:")}
    return facts, obs_ids


# ---- the decision procedure -------------------------------------------------------------------------
def decide(
    store: GraphStore,
    subject: str,
    kb=None,
    cpms: list[str] = (),
    domain: str = "health",
    lean_dir: Path | None = None,
    persist: bool = True,
) -> dict:
    with span("reason", f"layered reasoning for {subject}", uses=[f"cpm:{c}" for c in cpms]) as sp:
        r = _decide(store, subject, kb, cpms, domain, lean_dir, persist)
        if isinstance(sp, dict):
            sp["attrs"] = {
                "conclusions": r["proofs_checked"],
                "deterministic": r["deterministic"],
            }
        return r


def _decide(store, subject, kb, cpms, domain, lean_dir, persist) -> dict:
    with span(
        "reason.compile",
        f"compile {len(cpms)} care model(s) to rules",
        uses=[f"cpm:{c}" for c in cpms],
    ) as sp:
        extra = [r for c in cpms for r in compile_cpm(kb, c)] if cpms else []
        rb = RuleBase.load(extra=extra)
        if isinstance(sp, dict):
            sp["produces"] += [f"rule:{r.id}" for r in extra]
            sp["attrs"] = {"rules": len(rb.rules), "stratified": True}
    with span("reason.facts", "read base facts from the graph") as sp:
        base, obs_ids = base_facts(store, subject, domain, cpms)
        for f in sorted(base, key=repr):
            event(
                "fact.base",
                _show(f),
                uses=[f"obs:{obs_ids[f]}"] if f in obs_ids else [],
                produces=[f"fact:{_show(f)}"],
            )
    facts = evaluate(rb, base)
    derived = {f: p for f, p in facts.items() if not p.rule.startswith("base:")}
    baseset = set(base)
    with span("proof.check", f"re-verify {len(derived)} proofs independently"):
        for p in derived.values():
            check_proof(p, rb, baseset)
            event(
                "proof.ok",
                _show(p.fact),
                uses=[f"fact:{_show(p.fact)}", f"rule:{p.rule}"],
                depth=p.depth(),
            )
    with span("determinism", "decision points: exhaustive and exclusive"):
        parts = [check_partition(g) for g in partitions(rb)]
        for pt in parts:
            event(
                "determinism.point",
                " / ".join(map(str, pt["key"][:3])),
                status="ok" if pt["exhaustive"] and pt["exclusive"] else "failed",
                uses=[f"rule:{x}" for g in partitions(rb) if g["key"] == tuple(pt["key"]) for x in g["rules"]],
                exhaustive=pt["exhaustive"],
                exclusive=pt["exclusive"],
            )
    layers: dict[int, list] = {}
    layer_of = {r.id: r.layer for r in rb.rules}
    for f, p in sorted(derived.items(), key=lambda kv: (layer_of[kv[1].rule], repr(kv[0]))):
        layers.setdefault(layer_of[p.rule], []).append({"fact": _show(f), "rule": p.rule, "depth": p.depth()})
    result = {
        "subject": subject,
        "rulebase_version": rb.version,
        "base_facts": [_show(f) for f in sorted(base, key=repr)],
        "layers": {str(k): v for k, v in sorted(layers.items())},
        "proofs_checked": len(derived),
        "partitions": parts,
        "deterministic": all(p["exhaustive"] and p["exclusive"] for p in parts),
    }
    if lean_dir is not None:
        path = Path(lean_dir) / f"decision_{_safe(subject)}.lean"
        path.parent.mkdir(parents=True, exist_ok=True)
        with span("lean.export", path.name, produces=[f"lean:{path.name}"]) as sp:
            path.write_text(to_lean(rb, base, list(derived.values()), partitions(rb)))
            result["lean_file"] = str(path)
            result["lean"] = lean_check(path)
            if isinstance(sp, dict):
                sp["status"] = "ok" if result["lean"].get("ok") else "not compiled"
                sp["attrs"] = {
                    "theorems": path.read_text().count("\ntheorem "),
                    **result["lean"],
                }
    if persist:
        _persist(store, subject, derived, obs_ids, rb)
    return result


def _show(f: tuple) -> str:
    args = [format(a / SCALE, "g") if isinstance(a, int) else a for a in f[1:]]
    return f"{f[0]}({', '.join(args)})"


def _persist(store, subject, derived, obs_ids, rb):
    layer_of = {r.id: r.layer for r in rb.rules}
    for f, p in derived.items():
        blob = json.dumps(p.to_dict(), sort_keys=True)
        h = hashlib.sha256(blob.encode()).hexdigest()[:16]
        leaves = _leaves(p)
        store.q(
            "MATCH (s:Subject {name:$s}) MERGE (c:Conclusion {subject:$s, fact:$f}) "
            "SET c.layer=$l, c.rule=$r, c.proof=$proof, c.proof_hash=$h, c.checked=true "
            "WITH c OPTIONAL MATCH (o:Observation) WHERE o.id IN $obs "
            "FOREACH (x IN CASE WHEN o IS NULL THEN [] ELSE [o] END | MERGE (c)-[:DERIVED_FROM]->(x))",
            s=subject,
            f=_show(f),
            l=layer_of[p.rule],
            r=p.rule,
            proof=blob,
            h=h,
            obs=[obs_ids[x] for x in leaves if x in obs_ids],
        )


def _leaves(p: Proof) -> list[tuple]:
    return [p.fact] if p.rule.startswith("base:") else [x for q in p.premises for x in _leaves(q)]


# ---- Lean 4 export -------------------------------------------------------------------------------------
def _lstr(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _lint(n: int) -> str:
    return f"({n} : Int)" if n >= 0 else f"(({n}) : Int)"


def _safe(s: str) -> str:
    return re.sub(r"\W", "_", s)


def _lean_val_term(t, int_vars, binding=None):
    if binding is not None:
        return f"(Val.i {_lint(binding)})" if isinstance(binding, int) else f"(Val.s {_lstr(binding)})"
    if is_var(t):
        return f"(Val.i {lv(t)})" if t in int_vars else lv(t)
    return f"(Val.i {_lint(t)})" if isinstance(t, int) else f"(Val.s {_lstr(t)})"


def _lean_atom(atom, int_vars):
    return f"Derives (Atom.mk {_lstr(atom[0])} [{', '.join(_lean_val_term(t, int_vars) for t in atom[1:])}])"


def _lean_guard(g: Guard) -> str:
    def side(t):
        return lv(t) if isinstance(t, str) else _lint(t)

    return f"{side(g.left)} {_CMP[g.op]} {side(g.right)}"


MAX_LEAN_PAIRS_RULES = 14


def _split_tactic(g: dict) -> str:
    """Exhaustiveness by cases: split every variable at each threshold its guards use, then in each cell pick
    the disjunct that holds (omega closes cells the domain hypotheses rule out). A single omega call on the
    whole disjunction blows up on decision lists with many variables."""
    cuts = []
    for c3 in g["conj"]:
        for v, op, c in c3:
            ts = {
                ">=": [c],
                ">": [c + 1],
                "<": [c],
                "<=": [c + 1],
                "==": [c, c + 1],
                "!=": [c, c + 1],
            }[op]
            cuts += [(v, t) for t in ts]
    splits = [f"by_cases s{i} : {lv(v)} < {_lint(t)}" for i, (v, t) in enumerate(sorted(set(cuts)))]
    leaf = "(repeat (first | (left; omega) | right)) <;> omega"
    return " <;> ".join([*splits, leaf]) if splits else "omega"


def to_lean(rb: RuleBase, base: list[tuple], proofs: list[Proof], groups: list[dict]) -> str:
    base_sorted = sorted(set(base), key=repr)
    L = [
        "-- Generated by localguide.reasoning. Each theorem below is a kernel-checkable derivation.",
        "namespace LocalguideProof",
        "",
        "inductive Val where",
        "  | s : String → Val",
        "  | i : Int → Val",
        "  deriving DecidableEq, Repr",
        "",
        "structure Atom where",
        "  pred : String",
        "  args : List Val",
        "  deriving DecidableEq, Repr",
        "",
        "inductive Derives : Atom → Prop where",
    ]
    for i, f in enumerate(base_sorted):
        L.append(f"  | base_{i} : {_lean_atom(f, set())}")
    for r in rb.rules:
        iv = r.int_vars()
        binders = " ".join(f"({lv(v)} : {'Int' if v in iv else 'Val'})" for v in r.vars())
        prem = " ".join(f"(p{j} : {_lean_atom(a, iv)})" for j, a in enumerate(r.body))
        guards = " ".join(f"(g{j} : {_lean_guard(g)})" for j, g in enumerate(r.guards))
        parts = [f"r_{_safe(r.id)}", binders, prem, guards, ":", _lean_atom(r.head, iv)]
        L.append("  | " + " ".join(x for x in parts if x))
    L.append("")

    def term(p: Proof) -> str:
        if p.rule.startswith("base:"):
            return f"Derives.base_{base_sorted.index(p.fact)}"
        r = next(x for x in rb.rules if x.id == p.rule)
        iv = r.int_vars()
        args = [(_lint(p.bindings[v]) if v in iv else _lean_val_term(None, set(), p.bindings[v])) for v in r.vars()]
        args += [f"({term(q)})" for q in p.premises]
        args += ["(by omega)" for _ in r.guards]
        return f"Derives.r_{_safe(r.id)} " + " ".join(args)

    for k, p in enumerate(sorted(proofs, key=lambda p: repr(p.fact))):
        L.append(f"-- {_show(p.fact)}")
        L.append(f"theorem concl_{k} : {_lean_atom(p.fact, set())} :=")
        L.append(f"  {term(p)}")
        L.append("")
    for k, g in enumerate(groups):
        if g.get("kind") == "multi":
            if len(g["rules"]) > MAX_LEAN_PAIRS_RULES:
                L.append(f"-- {g['key'][1]}: {len(g['rules'])} rules; checked exactly in Python, not exported pairwise")
                L.append("")
                continue
            vs = " ".join(lv(v) for v in g["vars"])
            hyp = " ".join(f"(h{j} : {lv(v)} {_CMP[op]} {_lint(c)})" for j, (v, op, c) in enumerate(g["domain"]))
            cj = [
                "(" + (" ∧ ".join(f"{lv(v)} {_CMP[op]} {_lint(c)}" for v, op, c in c3) or "True") + ")"
                for c3 in g["conj"]
            ]
            name = _safe(g["key"][1])
            L.append(f"-- {g['key'][1]}: exactly one of {len(cj)} rules applies to every input in the domain")
            L.append(f"theorem exhaustive_{name} ({vs} : Int) {hyp} : {' ∨ '.join(cj)} := by")
            L.append("  " + _split_tactic(g))
            for a, b in itertools.combinations(range(len(cj)), 2):
                L.append(f"theorem exclusive_{name}_{a}_{b} ({vs} : Int) {hyp} : ¬ ({cj[a]} ∧ {cj[b]}) := by omega")
            L.append("")
            continue
        conj = []
        for gs in g["guards"]:
            parts = [(f"v {_CMP[op]} {_lint(c)}" if vl else f"{_lint(c)} {_CMP[op]} v") for op, c, vl in gs] or ["True"]
            conj.append("(" + " ∧ ".join(parts) + ")")
        name = _safe("_".join(map(str, g["key"])))
        L.append(f"-- {' / '.join(map(str, g['key']))}: exactly one branch applies for every input")
        L.append(f"theorem exhaustive_{name} (v : Int) : {' ∨ '.join(conj)} := by omega")
        for a, b in itertools.combinations(range(len(conj)), 2):
            L.append(f"theorem exclusive_{name}_{a}_{b} (v : Int) : ¬ ({conj[a]} ∧ {conj[b]}) := by omega")
        L.append("")
    L += ["end LocalguideProof", ""]
    return "\n".join(L)


# The three axioms of Lean's standard logic. Anything else widens what has to be trusted: `sorryAx` is a
# hole, a `_native` axiom trusts the compiler, and any other name was assumed rather than proved.
LEAN_AXIOMS = {"propext", "Classical.choice", "Quot.sound"}


def _lean_bin() -> str | None:
    import shutil

    home = Path.home() / ".elan/bin/lean"
    return shutil.which("lean") or (str(home) if home.exists() else None)


def _lean_cache(lean: str, text: str) -> Path | None:
    """Where the verdict on exactly this source, toolchain and gate is kept. LOCALGUIDE_LEAN_CACHE="" turns it off."""
    import hashlib
    import inspect
    import os
    import subprocess

    root = os.environ.get("LOCALGUIDE_LEAN_CACHE", str(Path.home() / ".cache/localguide/lean"))
    if not root:
        return None
    version = subprocess.run([lean, "--version"], capture_output=True, text=True, timeout=60).stdout
    key = "\0".join([version, inspect.getsource(lean_check), repr(sorted(LEAN_AXIOMS)), text])
    return Path(root) / f"{hashlib.sha256(key.encode()).hexdigest()}.json"


def lean_check(path: Path, timeout: int = 600) -> dict:
    """Compile with Lean 4, then audit what each theorem rests on.

    A zero exit code is not enough: Lean exits 0 on `sorry` and on `native_decide`. So every theorem is
    followed by `#print axioms`, and one that depends on anything outside `LEAN_AXIOMS` fails the check.
    """
    import subprocess
    import tempfile

    lean = _lean_bin()
    if not lean:
        return {
            "checked": False,
            "reason": "lean not installed here; run `lean " + str(path) + "` where it is",
        }
    text = Path(path).read_text()
    cache = _lean_cache(lean, text)
    if cache and cache.exists():
        return {**json.loads(cache.read_text()), "cached": True}
    names = re.findall(r"^theorem\s+([^\s(:{]+)", text, re.M)
    opened = re.findall(r"^namespace\s+(\S+)", text, re.M)
    prefix = f"{opened[0]}." if opened else ""
    # `debug.skipKernelTC` adds declarations the kernel never saw, and `#print axioms` cannot tell
    banned = sorted(set(re.findall(r"debug\.skipKernelTC|\bimplemented_by\b|^\s*unsafe\b", text, re.M)))
    with tempfile.TemporaryDirectory() as tmp:
        audit = Path(tmp) / "Audit.lean"
        audit.write_text(text + "\n" + "".join(f"#print axioms {prefix}{n}\n" for n in names))
        r = subprocess.run([lean, str(audit)], capture_output=True, text=True, timeout=timeout)
    out = r.stdout + r.stderr
    used: dict[str, list[str]] = {}
    for name, axioms in re.findall(r"'([^']+)' depends on axioms: \[([^\]]*)\]", out):
        used[name] = [a.strip() for a in axioms.split(",") if a.strip()]
    clean = re.findall(r"'([^']+)' does not depend on any axioms", out)
    untrusted = {n: bad for n, ax in used.items() if (bad := sorted(set(ax) - LEAN_AXIOMS))}
    audited = len(used) + len(clean)
    ok = r.returncode == 0 and not untrusted and not banned and audited == len(names)
    noise = [x for x in out.splitlines() if "axioms" not in x]
    result = {
        "checked": True,
        "ok": ok,
        "theorems": len(names),
        "audited": audited,
        "untrusted": untrusted,
        "banned": banned,
        "output": "\n".join(noise)[-4000:],
    }
    if cache and r.returncode >= 0:  # a killed compiler says nothing about the source
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps(result))
    return {**result, "cached": False}
