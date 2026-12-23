"""LOINC identifiers: what can be checked about them without a network.

The check digit is the whole point. Reading 2000-8 where 17861-6 was meant is the same analyte in millimoles
rather than milligrams, and a threshold written for mg/dL would be out by a factor of four without anything
looking wrong. A mistyped code is caught here; whether a code is the *right* one for a measure is settled by
the page each entry cites, which no algorithm can check.
"""

from pathlib import Path

import pytest
import yaml

cd = pytest.importorskip("localguide.coding")

ROOT = Path(__file__).parents[1]
PACKS = [("myeloma", 5), ("health", 4)]


def test_the_worked_example_from_the_users_guide():
    assert cd.check_digit("12345") == 5


@pytest.mark.parametrize(
    "code",
    [
        "17861-6",  # Calcium [Mass/volume] in Serum or Plasma
        "2160-0",  # Creatinine [Mass/volume] in Serum or Plasma
        "718-7",  # Hemoglobin [Mass/volume] in Blood
        "1952-1",  # Beta-2-Microglobulin [Mass/volume] in Serum or Plasma
        "2532-0",  # Lactate dehydrogenase [Enzymatic activity/volume] in Serum or Plasma
        "48378-4",  # Kappa free/Lambda free [Mass Ratio] in Serum
        "51435-6",  # Protein.monoclonal band 1 by Electrophoresis
        "33944-0",  # Lambda light chains.free in Serum or Plasma
        "36916-5",  # Kappa light chains.free in Serum
        "1751-7",  # Albumin [Mass/volume] in Serum or Plasma
        "2885-2",  # Protein [Mass/volume] in Serum or Plasma
        "33914-3",  # Glomerular filtration rate/1.73 sq M.predicted
        "90992-9",  # Monoclonal gammopathy panel
    ],
)
def test_codes_read_from_published_pages_are_well_formed(code):
    assert cd.well_formed(code)


@pytest.mark.parametrize("code", ["17861-7", "2160-1", "718-8", "1952-2", "2532-1"])
def test_a_wrong_check_digit_is_refused(code):
    assert not cd.well_formed(code)


def test_a_transposition_is_usually_caught():
    """Swapping two adjacent digits is the commonest typing error, and mod 10 catches it except when the
    pair differs by five. Worth stating, so nobody takes the check for more than it is."""
    caught = [not cd.well_formed(f"{b}{a}{rest}") for a, b, rest in [("1", "7", "861-6"), ("2", "1", "60-0")]]
    assert any(caught)
    assert cd.well_formed("17861-6") and cd.well_formed("2160-0")


@pytest.mark.parametrize("bad", ["", "abc-1", "2160", "2160-", "-0", "1234567-8", "2160-10", "21 60-0"])
def test_things_that_are_not_codes_are_refused(bad):
    assert not cd.well_formed(bad)


def test_problems_reports_each_fault_separately():
    got = cd.problems(
        {
            "a": {"code": "17861-7", "source": "s", "checked": "2026-12-22"},  # bad check digit
            "b": {"code": "2160-0"},  # no source, no date
            "c": {"code": "718-7", "source": "s", "checked": "2026-12-22"},
            "d": {"code": "718-7", "source": "s", "checked": "2026-12-22"},  # same code as c
            "e": "1952-1",  # bare, so unsourced
        },
        measure_ids={"a", "b", "c", "d"},
    )
    assert got["codes"] == 5
    assert got["malformed"] == ["a: 17861-7 is not a well-formed code"]
    assert "b: 2160-0" in got["without a source"] and "e: 1952-1" in got["without a source"]
    assert got["one code on two measures"] == {"718-7": ["c", "d"]}
    assert got["naming no measure in the pack"] == ["e"]


def test_a_clean_block_reports_nothing_wrong():
    got = cd.problems({"a": {"code": "2160-0", "source": "s", "checked": "2026-12-22"}}, {"a"})
    assert got["codes"] == 1
    assert not any(v for key, v in got.items() if key != "codes")


@pytest.mark.parametrize("pack,least", PACKS)
def test_the_shipped_codes_belong_to_their_pack_and_are_well_formed(pack, least):
    p = yaml.safe_load((ROOT / f"localguide/packs/{pack}.yaml").read_text())
    c = yaml.safe_load((ROOT / f"localguide/packs/codes/{pack}.yaml").read_text())
    got = cd.problems(c["codes"], {m["id"] for m in p["measures"]})
    assert got["codes"] >= least
    assert not any(v for key, v in got.items() if key != "codes"), got
    assert c["system"] == "loinc" and c["checked_by"]


def test_every_code_carries_a_page_that_is_a_real_address():
    for pack, _ in PACKS:
        c = yaml.safe_load((ROOT / f"localguide/packs/codes/{pack}.yaml").read_text())
        for mid, entry in c["codes"].items():
            assert entry["source"].startswith("https://"), f"{pack}/{mid}"
            assert entry["display"].strip(), f"{pack}/{mid} has no display name"


def test_the_two_packs_do_not_code_the_same_measure_twice():
    """The myeloma pack shares three measures with the health pack. Coding them in both places would let the
    two drift apart, which is the whole reason the sharing exists."""
    seen = {}
    for pack, _ in PACKS:
        c = yaml.safe_load((ROOT / f"localguide/packs/codes/{pack}.yaml").read_text())
        for mid in c["codes"]:
            assert mid not in seen, f"{mid} is coded in both {seen.get(mid)} and {pack}"
            seen[mid] = pack
