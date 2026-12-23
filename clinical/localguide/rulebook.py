"""Lean 4 theorems about the rule base itself, for every patient record rather than one.

`reasoning.to_lean` writes down why one record led to its conclusions. This module states what is
true of the rules whatever the record says. Each guard is defined once (`G_<rule>`) and both the
derivation rule and the theorems use that definition, so a theorem cannot drift from its rule.

For every declared partition:

* `exhaustive_*`  some rule's guard holds for every input in the declared domain;
* `exclusive_*`   no two rules' guards hold together;
* `answers_*`     given the facts the rules read, `Derives` yields one of the group's conclusions;
* `live_*`        each rule can actually fire (a witness), so none of the above holds vacuously.

Not proved here: that two derivations of a functional predicate agree for an arbitrary record. That
also needs the inputs to be single-valued, which the engine checks at run time.
"""

from __future__ import annotations

import itertools
import random

from localguide import reasoning as R


def _groups(rb: R.RuleBase) -> list[dict]:
    """Both partition kinds in one shape: name, variables, rules, guards as triples, domain."""
    out = []
    by_id = {r.id: r for r in rb.rules}
    for g in R.partitions(rb):
        rules = [by_id[x] for x in g["rules"]]
        if g.get("kind") == "multi":
            name, domain = g["key"][1], g["domain"]
        else:
            name, domain = "_".join(map(str, g["key"])), []
        conj = [[R._guard_triple(x) for x in r.guards] for r in rules]
        names = sorted({v for c in [*conj, domain] for v, _, _ in c})
        out.append(
            {
                "name": R._safe(name),
                "vars": names,
                "rules": rules,
                "conj": conj,
                "domain": domain,
            }
        )
    return out


def _holds(conj, env) -> bool:
    return R._sat3(conj, env)


def points(g: dict):
    """Critical points of every variable and their neighbours, inside the domain. Behaviour is constant
    between critical points, so these decide every question about the guards. Never truncated: a capped
    search reports a live rule as dead."""
    axes = []
    for v in g["vars"]:
        cs = {c for conj in [*g["conj"], g["domain"]] for w, _, c in conj if w == v}
        axes.append(sorted({c + d for c in cs for d in (-1, 0, 1)}) or [0])
    inside, _ = R._compile_guards(tuple(g["vars"]), (tuple(g["domain"]),))
    for combo in itertools.product(*axes):
        if inside(*combo):
            yield dict(zip(g["vars"], combo))


def witnesses(g: dict) -> list[dict | None]:
    """For each rule an input on which it fires, or None if no critical point reaches it."""
    found: list[dict | None] = [None] * len(g["conj"])
    left = set(range(len(found)))
    for p in points(g):
        for i in [i for i in left if _holds(g["conj"][i], p)]:
            found[i] = p
            left.remove(i)
        if not left:
            break
    return found


def _sample(g: dict, k: int, rng: random.Random) -> list[dict]:
    """A uniform sample of the critical points without holding all of them."""
    keep: list[dict] = []
    for n, p in enumerate(points(g)):
        if n < k:
            keep.append(p)
        elif (j := rng.randrange(n + 1)) < k:
            keep[j] = p
    return keep


def _args(r: R.Rule) -> list[str]:
    ints = r.int_vars()
    return [R.lv(v) for v in r.vars() if v in ints]


def _g(r: R.Rule) -> str:
    """The guard of a rule applied to the variables of the same names."""
    return " ".join([f"G_{R._safe(r.id)}", *_args(r)]) if r.guards else "True"


def _nest(i: int, n: int, term: str) -> str:
    """`term` as the i-th of n alternatives of a right-nested disjunction."""
    if i < n - 1:
        term = f"Or.inl ({term})"
    for _ in range(i):
        term = f"Or.inr ({term})"
    return term


def _definitions(rb: R.RuleBase) -> list[str]:
    L = [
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
    ]
    for r in rb.rules:
        if not r.guards:
            continue
        rid, args = R._safe(r.id), _args(r)
        binder = f"({' '.join(args)} : Int) " if args else ""
        L.append(f"def G_{rid} {binder}: Prop := {' ∧ '.join(R._lean_guard(g) for g in r.guards)}")
    L += [
        "",
        "-- `F` is the patient record: any set of base facts.",
        "inductive Derives (F : Atom → Prop) : Atom → Prop where",
        "  | base (a : Atom) (h : F a) : Derives F a",
    ]
    for r in rb.rules:
        iv = r.int_vars()
        parts = [f"  | r_{R._safe(r.id)}"]
        parts += [f"({R.lv(v)} : {'Int' if v in iv else 'Val'})" for v in r.vars()]
        parts += [f"(p{j} : {_atom(a, iv)})" for j, a in enumerate(r.body)]
        if r.guards:
            parts.append(f"(g : {_g(r)})")
        parts += [":", _atom(r.head, iv)]
        L.append(" ".join(parts))
    return L


def _atom(atom, int_vars) -> str:
    return (
        "Derives F (Atom.mk "
        + R._lstr(atom[0])
        + " ["
        + ", ".join(R._lean_val_term(t, int_vars) for t in atom[1:])
        + "])"
    )


def _unfold(rules) -> str:
    names = [f"G_{R._safe(r.id)}" for r in rules if r.guards]
    return f"unfold {' '.join(names)}" if names else "skip"


def _theorems(g: dict) -> list[str]:
    name, rules, n = g["name"], g["rules"], len(g["rules"])
    vs = [R.lv(v) for v in g["vars"]]
    binder = f"({' '.join(vs)} : Int)"
    dom = [f"(h{j} : {R.lv(v)} {R._CMP[op]} {R._lint(c)})" for j, (v, op, c) in enumerate(g["domain"])]
    hs = [f"h{j}" for j in range(len(dom))]
    disj = " ∨ ".join(_g(r) for r in rules)
    L = [f"-- {name}: {n} rules"]
    L.append(" ".join([f"theorem exhaustive_{name}", binder, *dom, f": {disj} := by"]))
    L.append(f"  {_unfold(rules)}")
    L.append("  " + R._split_tactic({"conj": g["conj"]}))
    for i, j in itertools.combinations(range(n), 2):
        a, b = rules[i], rules[j]
        L.append(
            " ".join(
                [
                    f"theorem exclusive_{name}_{i}_{j}",
                    binder,
                    *dom,
                    f": ¬ ({_g(a)} ∧ {_g(b)}) := by",
                ]
            )
        )
        L.append(f"  {_unfold([a, b])}; omega")

    # every input gets an answer from Derives itself, not only from the guard formulas
    ints = set(g["vars"])
    premises: list[tuple] = []
    for r in rules:
        premises += [a for a in r.body if a not in premises]
    others = []
    for r in rules:
        others += [v for v in r.vars() if v not in ints and v not in others]
    ob = [f"({R.lv(v)} : Val)" for v in others]
    ps = [f"(q{k} : {_atom(a, ints)})" for k, a in enumerate(premises)]
    heads = " ∨ ".join(_atom(r.head, ints) for r in rules)
    L.append(
        " ".join(
            [
                f"theorem answers_{name} (F : Atom → Prop)",
                binder,
                *ob,
                *dom,
                *ps,
                f": {heads} := by",
            ]
        )
    )
    call = " ".join([f"exhaustive_{name}", *vs, *hs])
    L.append(f"  rcases {call} with {' | '.join(f'c{i}' for i in range(n))}" if n > 1 else f"  have c0 := {call}")
    for i, r in enumerate(rules):
        iv = r.int_vars()
        actual = [R.lv(v) if v in iv else (f"(Val.i {R.lv(v)})" if v in ints else R.lv(v)) for v in r.vars()]
        actual += [f"q{premises.index(a)}" for a in r.body]
        if r.guards:
            actual.append(f"c{i}")
        term = " ".join([f"Derives.r_{R._safe(r.id)}", *actual])
        L.append(f"  · exact {_nest(i, n, term)}")

    for r, w in zip(rules, witnesses(g)):
        if w is None:
            continue  # reported by dead_rules(); a theorem that cannot be proved would hide the name
        inside = [f"{R._lint(w[v])}" for v in g["vars"]]
        body = [f"{R.lv(v)} {R._CMP[op]} {R._lint(c)}" for v, op, c in g["domain"]] + [_g(r)]
        L.append(f"theorem live_{R._safe(r.id)} : ∃ {binder}, {' ∧ '.join(body)} := by")
        L.append(f"  refine ⟨{', '.join(inside)}, ?_⟩")
        L.append(f"  {_unfold([r])}; decide")
    L.append("")
    return L


def dead_rules(rb: R.RuleBase) -> list[str]:
    return [r.id for g in _groups(rb) for r, w in zip(g["rules"], witnesses(g)) if w is None]


def export(rb: R.RuleBase) -> str:
    L = [
        "-- Generated by localguide.rulebook. Theorems about the rules, for every record.",
        "set_option linter.unusedVariables false",
        "namespace LocalguideRulebook",
        "",
    ]
    L += _definitions(rb) + [""]
    for g in _groups(rb):
        L += _theorems(g)
    L += ["end LocalguideRulebook", ""]
    return "\n".join(L)


# ---- differential test: the Lean definitions against the Python engine ---------------------------
def sample(rb: R.RuleBase, per_group: int = 60, seed: int = 0) -> list[tuple[dict, dict, list[str]]]:
    """(group, input, rules the engine fired) at boundary inputs, chosen reproducibly."""
    out = []
    for g in _groups(rb):
        pick = _sample(g, per_group, random.Random(f"{seed}:{g['name']}"))
        ids = {r.id for r in g["rules"]}
        only = R.RuleBase(g["rules"])
        for env in pick:
            fired = set()
            # one rule at a time on its own premises, so rules reading different constants do not mix
            for r in only.rules:
                base = [tuple(env.get(t, "x") if R.is_var(t) else t for t in a) for a in r.body]
                facts = R.evaluate(R.RuleBase([r]), base)
                fired |= {p.rule for p in facts.values() if p.rule in ids}
            out.append((g, env, sorted(fired)))
    return out


def differential(rb: R.RuleBase, per_group: int = 60, seed: int = 0) -> tuple[str, list[str]]:
    """Lean source that fails to compile if any guard disagrees with what the engine did."""
    L = [export(rb).replace("end LocalguideRulebook\n", "")]
    cases = []
    for k, (g, env, fired) in enumerate(sample(rb, per_group, seed)):
        claims = []
        for r in g["rules"]:
            ints = r.int_vars()
            actual = [R._lint(env[v]) for v in r.vars() if v in ints]
            claim = " ".join([f"G_{R._safe(r.id)}", *actual]) if r.guards else "True"
            claims.append(f"({claim})" if r.id in fired else f"¬ ({claim})")
        unfold = _unfold(g["rules"])
        L.append(f"example : {' ∧ '.join(claims)} := by\n  {unfold}; omega")
        cases.append(f"{g['name']} {env} -> {fired}")
    L += ["end LocalguideRulebook", ""]
    return "\n".join(L), cases
