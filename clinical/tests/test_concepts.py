"""Concept networks: derived properties, their proofs, and the checks that each way a network goes wrong is caught."""

import subprocess
import sys
from pathlib import Path

import pytest
import yaml
from localguide import concepts as C

PACKS = Path(__file__).parents[1] / "localguide" / "packs"
FINANCE = PACKS / "concepts" / "finance.yaml"


def concerns() -> dict[str, set[str]]:
    doc = yaml.safe_load((PACKS / "finance.yaml").read_text())
    return {"finance": {c["id"] for c in doc["concerns"]}}


def make(tmp_path, concepts: dict, relations=None, disjoint=()) -> C.Network:
    f = tmp_path / "n.yaml"
    f.write_text(
        yaml.safe_dump(
            {
                "id": "t",
                "version": "0",
                "checked": "2026-12-23",
                "relations": relations or {"is": "down", "can": "down", "has": "down"},
                "disjoint": [list(d) for d in disjoint],
                "concepts": {k: {"label": k, "fibo_note": "n/a", **v} for k, v in concepts.items()},
            }
        )
    )
    return C.load(f)


def rumelhart(tmp_path):
    """The living-thing branch of the network in the figure the design comes from."""
    return make(
        tmp_path,
        {
            "living_thing": {"can": ["grow"], "is": ["living"]},
            "plant": {"isa": "living_thing", "has": ["roots"]},
            "tree": {"isa": "plant", "has": ["bark"]},
            "pine": {"isa": "tree", "is": ["green"]},
            "animal": {"isa": "living_thing", "can": ["move"]},
            "bird": {"isa": "animal", "can": ["fly"]},
        },
    )


def test_a_tree_can_grow_though_nobody_said_so(tmp_path):
    d = C.Derived(rumelhart(tmp_path))
    assert ("can", "grow") not in d.stated("tree") and ("can", "grow") in d.holds("tree")
    assert ("has", "roots") in d.holds("pine") and ("can", "fly") not in d.holds("pine")
    assert d.explain("tree", "can", "grow") == (
        "tree can grow: stated on living_thing, reached by ISA tree -> plant -> living_thing."
    )
    assert d.check() == len(d.facts)


def test_the_finance_network_is_sound_and_derives_most_of_what_it_holds():
    net = C.load(FINANCE)
    assert C.problems(net, concerns()) == []
    d = C.Derived(net)
    n = d.counts()
    assert n["derived beyond stated"] > 3 * n["stated"]
    assert d.check() == len(d.facts)


@pytest.mark.parametrize(
    "concept,rel,value,expected",
    [
        ("mortgage", "has", "borrower", True),  # stated on debt instruments
        ("mortgage", "is", "secured", True),
        ("credit_card_debt", "is", "unsecured", True),
        ("credit_card_debt", "is", "secured", False),
        ("zero_coupon_bond", "can", "pay_coupon", False),  # the exception that decides where `pay_coupon` lives
        ("fixed_coupon_bond", "can", "pay_coupon", True),
        ("treasury_bond", "has", "face_value", True),
        ("common_stock", "has", "principal", False),  # equity is not debt
        ("call_option", "has", "strike_price", True),
        ("put_option", "is", "right_to_buy", False),
    ],
)
def test_what_follows_and_what_does_not(concept, rel, value, expected):
    assert ((rel, value) in C.Derived(C.load(FINANCE)).holds(concept)) is expected


def test_an_upward_relation_is_the_true_path_rule(tmp_path):
    net = make(
        tmp_path,
        {
            "process": {},
            "metabolism": {"isa": "process"},
            "glycolysis": {"isa": "metabolism"},
            "gene_x": {"isa": "process"},
        },
        relations={"involved": "up"},
    )
    net.concepts["glycolysis"] = C.Concept(
        "glycolysis", "glycolysis", ("metabolism",), (("involved", "pkm"),), None, "n/a"
    )
    d = C.Derived(net)
    assert {c for c in net.concepts if ("involved", "pkm") in d.holds(c)} == {"glycolysis", "metabolism", "process"}
    assert d.check()


def test_every_concern_a_concept_points_at_exists():
    net = C.load(FINANCE)
    assert {c.pack for c in net.concepts.values() if c.pack} == {"finance.mortgage", "finance.card_debt"}
    net.concepts["mortgage"] = C.Concept("mortgage", "m", ("secured_loan",), (), None, "n/a", "finance.mortgage_typo")
    assert any("mortgage_typo" in p for p in C.problems(net, concerns()))


BROKEN = {
    "a cycle": ({"a": {"isa": "b"}, "b": {"isa": "a"}}, (), "loops back"),
    "an unknown parent": ({"a": {"isa": "ghost"}}, (), "not a concept"),
    "a restated property": ({"a": {"can": ["x"]}, "b": {"isa": "a", "can": ["x"]}}, (), "restates can x"),
    "two disjoint parents": ({"a": {}, "b": {}, "c": {"isa": ["a", "b"]}}, [["a", "b"]], "disjoint"),
    "a stray field": ({"a": {"colour": "red"}}, (), "unknown field colour"),
    "a missing FIBO reason": ({"a": {"fibo_note": ""}}, (), "no FIBO class and no note"),
    "a malformed FIBO path": ({"a": {"fibo": "Fibo/Bad"}}, (), "not a module path"),
}


@pytest.mark.parametrize("what", BROKEN)
def test_each_way_a_network_goes_wrong_is_reported(tmp_path, what):
    concepts, disjoint, expect = BROKEN[what]
    found = C.problems(make(tmp_path, concepts, disjoint=disjoint))
    assert any(expect in p for p in found), found


def test_fibo_check_names_a_class_the_module_does_not_have(tmp_path):
    rdf = (
        '<!DOCTYPE rdf:RDF [<!ENTITY m "https://spec.edmcouncil.org/fibo/ontology/SEC/Debt/Bonds/">]>'
        '<owl:Class rdf:about="&m;Bond"/>'
    )
    net = make(tmp_path, {"b": {"fibo": "SEC/Debt/Bonds/Bond"}, "z": {"fibo": "SEC/Debt/Bonds/Bnod"}})
    asked = []
    found = C.verify_fibo(net, lambda url: asked.append(url) or rdf)
    assert found == ["z: SEC/Debt/Bonds/Bnod is not a class in the module SEC/Debt/Bonds"]
    assert asked == [C.FIBO_FILES + "SEC/Debt/Bonds.rdf"]  # one fetch per module, not per concept


def test_the_derivation_is_the_same_under_different_hash_seeds():
    code = (
        "import hashlib, json, sys; from pathlib import Path; from localguide import concepts as C\n"
        f"d = C.Derived(C.load(Path({str(FINANCE)!r})))\n"
        "print(hashlib.sha256(json.dumps([[list(f), p.rule] for f, p in d.facts.items()]).encode()).hexdigest())\n"
    )
    root = Path(__file__).parents[1]
    out = {
        subprocess.run(
            [sys.executable, "-c", code],
            capture_output=True,
            text=True,
            cwd=root,
            env={"PYTHONHASHSEED": str(s), "PYTHONPATH": str(root), "PATH": "/usr/bin:/bin"},
        ).stdout
        for s in (1, 2, 3)
    }
    assert len(out) == 1 and out != {""}
