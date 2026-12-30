"""The compiled matcher against a plain interpreter of the same rules: same facts, same proofs, same order."""

import random
from pathlib import Path

import yaml
from localguide.reasoning import Guard, Proof, Rule, RuleBase, evaluate, is_var, lean_check

ONTOLOGY = Path(__file__).parents[1] / "localguide" / "ontology"


def interpret(rb, base):
    """The obvious evaluator, kept here as the reference: no index, no compilation, no skipping."""
    facts = {f: Proof(f, f"base:{i}") for i, f in enumerate(sorted(set(base), key=repr))}

    def matches(body, env, prem):
        if not body:
            yield env, prem
            return
        atom = body[0]
        for f in sorted((f for f in facts if f[0] == atom[0] and len(f) == len(atom)), key=repr):
            e, ok = dict(env), True
            for t, v in zip(atom[1:], f[1:]):
                ok = e.setdefault(t, v) == v if is_var(t) else t == v
                if not ok:
                    break
            if ok:
                yield from matches(body[1:], e, [*prem, facts[f]])

    for layer in rb.layers():
        changed = True
        while changed:
            changed = False
            for r in (r for r in rb.rules if r.layer == layer):
                for env, prem in matches(r.body, {}, []):
                    head = tuple(env.get(t, t) if is_var(t) else t for t in r.head)
                    if all(g.holds(env) for g in r.guards) and head not in facts:
                        facts[head] = Proof(head, r.id, {k: env[k] for k in r.vars()}, prem)
                        changed = True
    return facts


def same(rb, base):
    a, b = evaluate(rb, base), interpret(rb, base)
    assert list(a) == list(b)
    assert [p.to_dict() for p in a.values()] == [p.to_dict() for p in b.values()]


def test_recursion_joins_and_repeated_variables():
    rb = RuleBase(
        [
            Rule("edge", 1, ("path", "?A", "?B"), (("edge", "?A", "?B"),)),
            Rule("step", 1, ("path", "?A", "?C"), (("path", "?A", "?B"), ("edge", "?B", "?C"))),
            Rule("loop", 2, ("loop", "?A"), (("path", "?A", "?A"),)),
            Rule("high", 2, ("high", "?N"), (("n", "?N"),), (Guard.parse("?N > 2"),)),
        ]
    )
    rng = random.Random(0)
    for _ in range(40):
        base = [("edge", rng.choice("abcde"), rng.choice("abcde")) for _ in range(rng.randint(0, 9))]
        base += [("n", rng.randint(0, 5000)) for _ in range(3)]
        same(rb, base)


def test_the_real_rules_on_random_records():
    rb = RuleBase.from_files(
        *[yaml.safe_load((ONTOLOGY / f).read_text()) for f in ("rules.yaml", "rules_myeloma.yaml")]
    )
    rb.functional = []  # random records may be impossible ones; only the matching is under test here
    heads = {r.head[0] for r in rb.rules}
    atoms = sorted({a for r in rb.rules for a in r.body if a[0] not in heads}, key=repr)
    cuts = sorted({c for r in rb.rules for g in r.guards for c in (g.left, g.right) if isinstance(c, int)})
    rng = random.Random(1)
    for _ in range(25):
        base, taken = [], set()
        for atom in rng.sample(atoms, len(atoms)):
            fixed = tuple(t for t in atom if not is_var(t))
            if fixed not in taken and rng.random() < 0.8:  # one value per measure, as a record has
                taken.add(fixed)
                base.append(tuple(rng.choice(cuts) + rng.choice((-1, 0, 1)) if is_var(t) else t for t in atom))
        same(rb, base)


def test_a_lean_verdict_is_reused_only_for_the_same_source(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALGUIDE_LEAN_CACHE", str(tmp_path / "cache"))
    f = tmp_path / "t.lean"
    f.write_text("theorem t : 1 = 1 := rfl\n")
    first = lean_check(f)
    if not first["checked"]:
        return
    assert first["ok"] and not first["cached"] and lean_check(f)["cached"]
    f.write_text("theorem t : 1 = 2 := by sorry\n")
    changed = lean_check(f)
    assert not changed["cached"] and not changed["ok"]
