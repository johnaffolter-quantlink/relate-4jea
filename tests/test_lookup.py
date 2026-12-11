"""Enter what a lawyer has: citation, case name or id; check a whole brief; interpreting flags first."""

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import relate

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tools"))
from sovctx import lookup as L  # noqa: E402
from sovctx import queries as q  # noqa: E402
from sovctx import reason as R  # noqa: E402

WILLIAMS = "opinion:cap:9488519"
CRAY = "opinion:cap:11128710"


@pytest.fixture(scope="module")
def conn(tmp_path_factory):
    src = ROOT / "store" / "sovctx.rl"
    if not src.exists():
        pytest.skip("committed store not present")
    dst = tmp_path_factory.mktemp("db") / "s.rl"
    shutil.copy(src, dst)
    c = relate.connect(str(dst))
    yield c
    c.close()


@pytest.mark.parametrize(
    "text,how",
    [
        (WILLIAMS, "id"),
        ("52 S.W.3d 171", "reporter"),
        ("52 SW3d 171", "reporter"),
        ("Williams v. Lara, 52 S.W.3d 171 (Tex. 2001)", "reporter"),
        ("Williams v. Lara", "case-name"),
        ("williams vs lara", None),  # lower case is not a case name: never guessed
    ],
)
def test_resolve_what_a_lawyer_types(conn, text, how):
    r = L.resolve(conn, text)
    if how is None:
        assert r["id"] is None
    else:
        assert (r["id"], r["how"]) == (WILLIAMS, how)


def test_resolve_statute_citation_and_ambiguous_name(conn):
    assert L.resolve(conn, "C.R.S. 39-26-114")["id"] == "statute:C.R.S. § 39-26-114"
    r = L.resolve(conn, "People v. Jones")
    assert r["id"] is None and len(r["candidates"]) == 2
    with pytest.raises(q.QueryError) as e:
        L.resolve_id(conn, "People v. Jones")
    assert len(e.value.candidates) == 2 and "338 P.3d 1128" in e.value.hint
    with pytest.raises(q.QueryError) as e:
        L.resolve_id(conn, "Nobody v. Nothing")
    assert "18 P.3d 1277" in e.value.hint and "proofdemo" not in e.value.hint
    for typo in ("Cray Computer", "Cray Computr"):  # suggested to pick, never resolved
        with pytest.raises(q.QueryError) as e:
            L.resolve_id(conn, typo)
        assert [c["id"] for c in e.value.candidates] == [CRAY]


def test_check_the_example_brief(conn):
    out = L.check(conn, (ROOT / "examples" / "brief.txt").read_text())
    by = {r["citation"]: r for r in out["rows"]}
    assert by["18 P.3d 1277"]["node"] == CRAY
    assert (by["18 P.3d 1277"]["status"], by["18 P.3d 1277"]["reads"]) == ("lost footing", "interprets")
    assert by["18 P.3d 1277"]["changed_on"] == "2001-07-01" and by["18 P.3d 1277"]["lag_days"] == 118
    assert (by["52 S.W.3d 171"]["status"], by["52 S.W.3d 171"]["reads"]) == ("re-check", "cites")
    assert [by[c]["reading"] for c in ("18 P.3d 1277", "52 S.W.3d 171", "357 S.W.3d 751")] == [
        "lost-footing",
        "re-check",
        None,
    ]
    assert by["357 S.W.3d 751"]["status"] == "still stands"
    assert by["Bedrosian v. Commissioner"]["status"] == "several matches"
    assert len(by["Bedrosian v. Commissioner"]["candidates"]) == 2
    assert by["Tex. Tax Code § 151.307"]["node"] == "statute:Tex. Tax Code § 151.307"
    assert all(r["node"] or r["status"] == "several matches" for r in out["rows"])  # every authority is in the store
    assert (out["citations"], out["decisions"], out["statutes"]) == (9, 6, 3)
    assert (out["flagged"], out["lost_footing"], out["re_check"], out["still_stands"]) == (3, 2, 1, 2)
    assert sum(1 for r in out["rows"] if r["node"] == WILLIAMS) == 1  # cited twice, one row
    t = L.check_text(out)
    assert t.splitlines()[2].startswith("18 P.3d 1277") and "interprets" in t.splitlines()[2]
    # the CLI's first line says the same counts as the JSON
    assert t.startswith("9 citation(s): 6 decision(s) and 3 statute(s). Decisions: 2 lost footing")
    assert "1 to re-check (it only cites one), 2 still standing" in t.splitlines()[0]
    # display verdict: interpreting keeps "lost footing", cites-only reads as a re-check; counts stay the same
    assert by["18 P.3d 1277"]["verdict"] == "lost footing"
    assert by["52 S.W.3d 171"]["verdict"] == R.CITES_ONLY == "re-check: cites the amended statute only"
    row = next(x for x in t.splitlines() if x.startswith("52 S.W.3d 171"))
    assert R.CITES_ONLY in row and "lost footing" not in row


def test_why_and_receipt_say_recheck_for_cites_only(conn):
    from sovctx.cli import why_text
    from sovctx.reliance import receipt

    w = R.explain(conn, WILLIAMS)
    assert w["verdict"] == "lost-footing" and w["strength"] == 1.0  # stored verdict and strength unchanged
    assert w["verdict_text"] == R.CITES_ONLY and w["reading"] == "re-check"
    t = why_text(w)
    assert f"Verdict: {R.CITES_ONLY} (evidence strength 1.0)" in t and "lost footing" not in t
    c = R.explain(conn, CRAY)
    assert c["verdict_text"] == "lost footing" and c["reading"] == "lost-footing"
    assert "Verdict: lost footing (evidence strength 1.0); it interprets the amended statute" in why_text(c)
    assert receipt(conn, WILLIAMS, "2026-12-11")["verdict"] == R.CITES_ONLY
    assert receipt(conn, WILLIAMS, "2026-12-11")["reading"] == "re-check"
    assert receipt(conn, CRAY, "2026-12-11")["verdict"] == "lost footing"


def test_why_shows_every_amendment_after_the_decision_and_the_repeal(conn):
    from sovctx.cli import why_text

    w = R.explain(conn, CRAY)
    d = next(x for x in w["derivations"] if x["support"] == "statute:C.R.S. § 39-26-114")
    evs = [p for p in d["premises"] if "event" in p]
    assert [p["on"] for p in evs] == ["2001-07-01", "2003-03-05", "2003-08-06", "2004-07-01"]
    assert len(evs) == d["events_total"] and d["events_before"] == 3
    assert evs[-1]["repeal"] == "section" and not any(p.get("repeal") for p in evs[:-1])
    t = why_text(w)
    assert "1214 days later, repealed the section" in t
    assert "more amendment(s)" not in t and "3 earlier amendment(s), before the decision" in t
    # the repeal is lifted to the top, right under the verdict, for a reader who stops there
    assert w["repealed"] == [
        {"statute": "statute:C.R.S. § 39-26-114", "on": "2004-07-01", "lag_days": 1214, "repeal": "section"}
    ]
    assert t.splitlines()[2].startswith("REPEALED: C.R.S. § 39-26-114, entire section, 2004-07-01, 1214 days after")


def test_check_and_timeline_mark_the_repeal(conn):
    out = L.check(conn, "18 P.3d 1277; C.R.S. § 39-26-114; C.R.S. § 39-30-106")
    by = {r["citation"]: r for r in out["rows"]}
    assert by["18 P.3d 1277"]["verdict"] == "lost footing" and by["18 P.3d 1277"]["repealed_on"] == "2004-07-01"
    assert (by["C.R.S. § 39-26-114"]["status"], by["C.R.S. § 39-26-114"]["verdict"]) == ("amended", "repealed")
    assert by["C.R.S. § 39-30-106"]["verdict"] == "amended" and by["C.R.S. § 39-30-106"]["repealed_on"] == ""
    assert "repealed in full" in L.check_text(out)
    rows = q.timeline(conn, "C.R.S. § 39-26-114")["events"]["rows"]
    assert [r["repeal"] for r in rows] == [None] * 6 + ["section"] and "full" not in rows[0]


def test_why_lists_the_event_that_fired(conn):
    w = R.explain(conn, CRAY)
    d = next(x for x in w["derivations"] if x["support"] == "statute:C.R.S. § 39-26-114")
    fired = [p for p in d["premises"] if p.get("fired")]
    assert fired and fired[0]["on"] == "2001-07-01" and fired[0]["lag_days"] == d["lag_days"] == 118
    assert w["reads"] == "interprets" and R.explain(conn, WILLIAMS)["reads"] == "cites"


def test_agenda_ranks_interpreting_first_without_changing_counts(conn):
    ag = R.agenda(conn, "law", 10**6)
    assert ag["open"] == 291
    ranks = [R.reads_rank(i) for i in ag["items"]]
    assert ranks == sorted(ranks) and ag["items"][0]["reads"] == "interprets"
    assert sum(1 for i in ag["items"] if i["reads"] == "interprets") == 64
    flagged = {i["subject"] for i in ag["items"] if i["label"] == "Opinion"}
    interp = {i["subject"] for i in ag["items"] if i["reads"] == "interprets"}
    assert (len(flagged), len(interp), len(flagged - interp)) == (220, 52, 168)


def test_interprets_record_matches_the_store(conn):
    from measure_record import interprets_values

    rec = json.loads((ROOT / "docs" / "measured" / "20261211-interprets.json").read_text())
    v = interprets_values(conn.cursor())
    assert {k: v[k] for k in rec["values"] if k != "cypher"} == {
        k: x for k, x in rec["values"].items() if k != "cypher"
    }


def test_cli_why_and_check_take_citations():
    if not (ROOT / "store" / "sovctx.rl").exists():
        pytest.skip("committed store not present")

    def run(*a, stdin=None):
        return subprocess.run(
            [sys.executable, "-m", "sovctx.cli", *a],
            capture_output=True,
            text=True,
            cwd=ROOT,
            input=stdin,
            env={"PYTHONPATH": str(ROOT / "src"), "PATH": "/usr/bin:/bin"},
        )

    r = run("why", "52 S.W.3d 171")
    assert r.returncode == 0 and r.stdout.startswith("Williams v. Lara") and "cites the amended statute" in r.stdout
    r = run("why", "People v. Jones", "--mode", "json")
    assert r.returncode == 1 and len(json.loads(r.stderr)["candidates"]) == 2
    r = run("why", "People v. Jones")  # a person gets plain lines, one candidate each
    assert r.returncode == 1 and "sovctx why 'opinion:cap:6906882'" in r.stderr and not r.stderr.startswith("{")
    r = run("receipt", "18 P.3d 1277")  # README step 3 takes the citation too
    assert r.returncode == 0 and json.loads(r.stdout)["item"]["id"] == CRAY
    r = run("check", "-", "--mode", "json", stdin="See Williams v. Lara, 52 S.W.3d 171 (2001).")
    assert json.loads(r.stdout)["rows"][0]["node"] == WILLIAMS
    h = run("--help").stdout
    assert "sovctx agenda" in h and "Other commands are for agents and development" in h
    assert "timeline " in h  # why points to `sovctx timeline`, so --help lists it


def test_locked_store_says_another_process_has_it(tmp_path):
    src = ROOT / "store" / "sovctx.rl"
    if not src.exists():
        pytest.skip("committed store not present")
    db = tmp_path / "s.rl"
    shutil.copy(src, db)
    held = relate.connect(str(db))  # this process holds the store
    try:
        r = subprocess.run(
            [sys.executable, "-m", "sovctx.cli", "--db", str(db), "summary"],
            capture_output=True,
            text=True,
            cwd=ROOT,
            env={"PYTHONPATH": str(ROOT / "src"), "PATH": "/usr/bin:/bin"},
        )
    finally:
        held.close()
    err = json.loads(r.stderr)
    assert r.returncode == 1 and err["error"].startswith("the store is open in another process")
    assert "Cypher" not in err["hint"]


def test_why_on_a_statute_gives_its_history_and_the_decisions_resting_on_it(conn):
    from sovctx.cli import why_text
    from sovctx.reliance import receipt

    w = R.explain(conn, "statute:C.R.S. § 39-26-114")
    assert (w["verdict"], w["reading"], w["verdict_text"]) == ("no-derivation", None, "repealed")
    st = w["statute"]
    assert (st["amendments"], st["first_change"], st["repealed_on"], st["flagged"]) == (
        7,
        "2000-07-01",
        "2004-07-01",
        1,
    )
    assert st["dependents"][0]["id"] == CRAY and st["dependents"][0]["reading"] == "lost-footing"
    t = why_text(w)
    assert "No rule fires" not in t and "no-derivation" not in t
    assert "Status: repealed. 7 amendment(s) on file, 2000-07-01 to 2004-07-01." in t
    assert "REPEALED: entire section, 2004-07-01." in t
    assert f"lost footing: Colorado Department of Revenue v. Cray Computer Corp., 18 P.3d 1277 (2001) ({CRAY})" in t
    r = receipt(conn, "statute:C.R.S. § 39-26-114", "2026-12-11")
    assert r["status"] == "check-first" and r["say"].startswith("Repealed in full on 2004-07-01")


def test_why_says_direct_for_a_one_edge_proof(conn):
    from sovctx.cli import why_text

    t = why_text(R.explain(conn, WILLIAMS))
    assert "Proof R1 stale-support, direct, basis corpus-history, cites it:" in t and "hop(s)" not in t


def test_timeline_prints_a_repeated_session_law_note_once(conn):
    rows = q.timeline(conn, "statute:C.R.S. § 39-26-114")["events"]["rows"]
    ev = {r["at"]: r["evidence"] for r in rows}
    assert ev["2000-07-01"].startswith("L. 2000:") and ev["2000-08-02"] == "(same source as 2000-07-01)"
    assert ev["2003-08-06"] == "(same source as 2003-03-05)" and ev["2004-07-01"].startswith("L. 2004:")
