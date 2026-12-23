"""The audit harness itself.

A harness that reports a property as holding when its check never ran would be the original failure in new
clothes: the reproducibility checks passed for months while three stages were broken, because they compared a
stage with itself inside one process. So the tests that matter here are the ones about what the harness says
when it cannot answer.
"""

import pytest

au = pytest.importorskip("localguide.audit")


@pytest.fixture
def isolated():
    """A registry of its own, so a test cannot register a checker into the real one."""
    saved = dict(au.CHECKS)
    au.CHECKS.clear()
    yield au.CHECKS
    au.CHECKS.clear()
    au.CHECKS.update(saved)


def prop(**kw):
    base = dict(name="p", claim="c", kind="k", knobs={}, needs=[])
    base.update(kw)
    return au.Property(**base)


def test_a_property_whose_requirements_are_missing_is_not_reported_as_holding(isolated):
    isolated["k"] = lambda knobs: (True, {})
    for needs in (["definitely_not_a_module_xyz"], ["no/such/path/anywhere.json"]):
        (r,) = au.run([prop(needs=needs)])
        assert r.held is None
        assert "holds" not in r.verdict and r.why_skipped


def test_a_property_with_no_checker_is_not_reported_as_holding(isolated):
    (r,) = au.run([prop(kind="nobody_checks_this")])
    assert r.held is None and "no checker" in r.why_skipped


def test_a_checker_that_raises_fails_the_audit_rather_than_stopping_it(isolated):
    def explode(knobs):
        raise RuntimeError("the check is broken")

    isolated["k"] = explode
    isolated["fine"] = lambda knobs: (True, {})
    results = au.run([prop(name="broken"), prop(name="other", kind="fine")])
    broken = next(r for r in results if r.name == "broken")
    assert broken.held is False
    assert "RuntimeError" in str(broken.evidence)
    assert next(r for r in results if r.name == "other").held is True, "one bad check must not stop the rest"


def test_evidence_comes_back_even_when_a_property_holds(isolated):
    isolated["k"] = lambda knobs: (True, {"mutations": 70, "went unseen": 0})
    (r,) = au.run([prop()])
    assert r.held and r.evidence["mutations"] == 70


def test_the_knobs_reach_the_checker_untouched(isolated):
    seen = {}
    isolated["k"] = lambda knobs: (seen.update(knobs) or True, {})
    au.run([prop(knobs={"seeds": [0, 1], "nested": {"a": 1}})])
    assert seen == {"seeds": [0, 1], "nested": {"a": 1}}


def test_a_run_can_be_narrowed_by_kind_or_by_name(isolated):
    isolated.update({"one": lambda k: (True, {}), "two": lambda k: (True, {})})
    ps = [prop(name="a", kind="one"), prop(name="b", kind="two"), prop(name="c", kind="two")]
    assert {r.name for r in au.run(ps, only={"two"})} == {"b", "c"}
    assert {r.name for r in au.run(ps, only={"a"})} == {"a"}
    assert {r.name for r in au.run(ps, only=None)} == {"a", "b", "c"}


def test_two_properties_cannot_share_a_name(tmp_path):
    f = tmp_path / "p.yaml"
    f.write_text("properties:\n  - {name: same, claim: c, kind: k}\n  - {name: same, claim: c, kind: k}\n")
    with pytest.raises(ValueError, match="two properties are called"):
        au.load(f)


def test_two_checkers_cannot_claim_one_kind(isolated):
    au.check("sole")(lambda k: (True, {}))
    with pytest.raises(ValueError, match="two checkers claim"):
        au.check("sole")(lambda k: (True, {}))


def test_the_summary_counts_what_was_checked_not_what_was_listed(isolated):
    isolated.update({"good": lambda k: (True, {}), "bad": lambda k: (False, {"why": "it does not"})})
    ps = [
        prop(name="a", kind="good"),
        prop(name="b", kind="bad"),
        prop(name="c", kind="good", needs=["definitely_not_a_module_xyz"]),
    ]
    out = au.table(au.run(ps))
    assert "1 of 2 checked properties hold" in out
    assert "1 not checkable here" in out and "1 DO NOT HOLD" in out
    assert "why: it does not" in out, "a failure must show its evidence without being asked"


def test_every_declared_property_names_a_checker_that_exists():
    """The shipped file and the shipped checkers have to agree, or a claim goes unchecked in silence."""
    from localguide import checks  # noqa: F401  importing it registers them

    for p in au.load():
        assert p.kind in au.CHECKS, f"{p.name} declares kind {p.kind!r}, which nothing checks"
        assert p.claim.endswith("."), f"{p.name}: the claim should read as a sentence"
