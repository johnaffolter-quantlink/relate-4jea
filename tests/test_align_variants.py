"""Citation spelling variants must resolve to one canonical key; ambiguous input must offer candidates, never guess."""

import pytest

from sovctx.align import canon_key

SAME = {
    "stat:US-TX/tax/151.052": [
        "Tex. Tax Code § 151.052",
        "TX Tax Code sec. 151.052",
        "Texas Tax Code Annotated § 151.052 (Vernon 2015)",
        "TEX. TAX CODE ANN. 151.052",
        "Tex Tax Code Ann. § 151.052 (West)",
    ],
    "usc:26/3402": ["26 USC 3402", "26 U.S.C. § 3402", "IRC 3402", "I.R.C. § 3402"],
    "stat:US-CO/crs/39-26-105": ["CRS 39-26-105(1)", "Colo. Rev. Stat. Ann. § 39-26-105", "CO Rev Stat 39-26-105"],
    "stat:US-CA/civproc/339": ["CCP 339", "Cal Code Civ Proc 339", "Cal. Civ. Proc. Code Ann. § 339 (West)"],
    "stat:US-CA/civil/1950.5": ["California Civil Code 1950.5", "Cal Civ Code 1950.5"],
}


@pytest.mark.parametrize("key,spellings", SAME.items())
def test_spellings_share_one_key(key, spellings):
    assert {canon_key(s) for s in spellings} == {key}


@pytest.mark.parametrize("text", ["section 151.052", "§ 154.001", "Tx Fam Code ch. 154", "hello"])
def test_ambiguous_or_partial_is_not_guessed(text):
    assert canon_key(text) is None
