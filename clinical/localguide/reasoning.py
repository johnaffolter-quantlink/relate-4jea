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
            r"\s*(\?[A-Za-z_]\w*|-?\d+(?:\.\d+)?)\s*(>=|<=|==|!=|>|<)\s*(\?[A-Za-z_]\w*|-?\d+(?:\.\d+)?)\s*", s
        )
        if not m:
            raise RuleBaseError(f"bad guard {s!r}")

        def side(t):
            return t if is_var(t) else to_int(t)

        return Guard(side(m.group(1)), m.group(2), side(m.group(3)))

    def holds(self, env: dict) -> bool:
        a = env[self.left] if isinstance(self.left, str) else self.left
        b = env[self.right] if isinstance(self.right, str) else self.right
        return {">=": a >= b, "<=": a <= b, ">": a > b, "<": a < b, "==": a == b, "!=": a != b}[self.op]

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
                meta[r["id"]] = {k: r[k] for k in ("explain",) if k in r}
        return cls(rules + list(extra), d.get("functional", []), meta, d.get("flags", {}), str(d.get("version", "")))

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

    def layers(self) -> list[int]:
        return sorted({r.layer for r in self.rules})


def _norm(atom) -> tuple:
    return tuple(a if is_var(a) or isinstance(a, str) else to_int(a) for a in atom)


# ---- engine: naive bottom-up fixpoint per layer, deterministic order ---------------------------------
def evaluate(rb: RuleBase, base: list[tuple]) -> dict[tuple, Proof]:
    facts: dict[tuple, Proof] = {}
    for i, f in enumerate(sorted(set(base), key=repr)):
        facts[f] = Proof(f, f"base:{i}")
    for layer in rb.layers():
        rules = [r for r in rb.rules if r.layer == layer]
        with span("reason.layer", f"layer {layer}", uses=[f"rule:{r.id}" for r in rules]) as sp:
            n0, rounds, changed = len(facts), 0, True
            while changed:
                changed, rounds = False, rounds + 1
                for r in rules:
                    for env, prem in _matches(r.body, facts, {}, []):
                        if all(g.holds(env) for g in r.guards):
                            head = tuple(env.get(t, t) if is_var(t) else t for t in r.head)
                            if head not in facts:
                                facts[head] = Proof(head, r.id, {k: env[k] for k in r.vars()}, prem)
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


def _matches(body, facts, env, prem):
    if not body:
        yield dict(env), list(prem)
        return
    atom, rest = body[0], body[1:]
    for f in sorted((f for f in facts if f[0] == atom[0] and len(f) == len(atom)), key=repr):
        e = dict(env)
        ok = True
        for t, v in zip(atom[1:], f[1:]):
            if is_var(t):
                if t in e and e[t] != v:
                    ok = False
                    break
                e[t] = v
            elif t != v:
                ok = False
                break
        if ok:
            yield from _matches(rest, facts, e, prem + [facts[f]])


# ---- independent proof checker ----------------------------------------------------------------------
def check_proof(p: Proof, rb: RuleBase, base: set[tuple]) -> None:
    """Raise AssertionError unless `p` is a valid derivation. Independent of `evaluate`."""
    if p.rule.startswith("base:"):
        assert p.fact in base, f"not a base fact: {p.fact}"
        assert not p.premises
        return
    rule = next((r for r in rb.rules if r.id == p.rule), None)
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
    for r in rb.rules:
        key = None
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
                    [(g.op, g.left if isinstance(g.left, int) else g.right, isinstance(g.left, str)) for g in r.guards]
                    for r in rules
                ],
            }
        )
    return out


def _sat(guards, x):
    for op, c, var_left in guards:
        a, b = (x, c) if var_left else (c, x)
        if not {">=": a >= b, "<=": a <= b, ">": a > b, "<": a < b, "==": a == b, "!=": a != b}[op]:
            return False
    return True


def check_partition(group: dict) -> dict:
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
    rules = [Rule(f"{cpm_id}__start", layer, ("reach", cpm_id, g["start"]), (("cpm_active", cpm_id),))]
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
            Rule(f"{cpm_id}__{e['src']}__{e['dst']}", layer, ("reach", cpm_id, e["dst"]), tuple(body), tuple(guards))
        )
    return rules


def _parse_when(expr: str) -> list[tuple]:
    tree = ast.parse(expr, mode="eval").body
    parts = tree.values if isinstance(tree, ast.BoolOp) and isinstance(tree.op, ast.And) else [tree]
    out = []
    ops = {ast.Lt: "<", ast.LtE: "<=", ast.Gt: ">", ast.GtE: ">=", ast.Eq: "==", ast.NotEq: "!="}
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
        {"id": r["id"], "measure": r["m"], "value": r["v"], "date": r["t"], "lo": r["lo"], "hi": r["hi"]}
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
            sp["attrs"] = {"conclusions": r["proofs_checked"], "deterministic": r["deterministic"]}
        return r


def _decide(store, subject, kb, cpms, domain, lean_dir, persist) -> dict:
    with span("reason.compile", f"compile {len(cpms)} care model(s) to rules", uses=[f"cpm:{c}" for c in cpms]) as sp:
        extra = [r for c in cpms for r in compile_cpm(kb, c)] if cpms else []
        rb = RuleBase.load(extra=extra)
        if isinstance(sp, dict):
            sp["produces"] += [f"rule:{r.id}" for r in extra]
            sp["attrs"] = {"rules": len(rb.rules), "stratified": True}
    with span("reason.facts", "read base facts from the graph") as sp:
        base, obs_ids = base_facts(store, subject, domain, cpms)
        for f in sorted(base, key=repr):
            event(
                "fact.base", _show(f), uses=[f"obs:{obs_ids[f]}"] if f in obs_ids else [], produces=[f"fact:{_show(f)}"]
            )
    facts = evaluate(rb, base)
    derived = {f: p for f, p in facts.items() if not p.rule.startswith("base:")}
    baseset = set(base)
    with span("proof.check", f"re-verify {len(derived)} proofs independently"):
        for p in derived.values():
            check_proof(p, rb, baseset)
            event("proof.ok", _show(p.fact), uses=[f"fact:{_show(p.fact)}", f"rule:{p.rule}"], depth=p.depth())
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
                sp["attrs"] = {"theorems": path.read_text().count("\ntheorem "), **result["lean"]}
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


def lean_check(path: Path) -> dict:
    """Type-check with the Lean 4 compiler if it is installed; otherwise say so plainly."""
    import shutil
    import subprocess

    lean = shutil.which("lean") or (
        str(Path.home() / ".elan/bin/lean") if (Path.home() / ".elan/bin/lean").exists() else None
    )
    if not lean:
        return {"checked": False, "reason": "lean not installed here; run `lean " + str(path) + "` where it is"}
    r = subprocess.run([lean, str(path)], capture_output=True, text=True, timeout=300)
    return {"checked": True, "ok": r.returncode == 0, "output": (r.stdout + r.stderr)[-4000:]}
