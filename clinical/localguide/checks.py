"""The checkers behind localguide/properties.yaml, one per kind of claim.

Each takes the knobs declared beside the property and returns (held, evidence). They are deliberately dull:
the interesting part of an audit is the claim and the knobs, not the plumbing. Anything that needs a
subprocess runs one, because several of these claims are only true across process boundaries -- a stage
compared with itself inside one interpreter proves nothing about the hash seed.
"""

from __future__ import annotations

import hashlib
import importlib.util
import random
import subprocess
import sys
from pathlib import Path

from .audit import ROOT, check


def _run(args: list[str], seed: int | None = None, timeout: int = 3000):
    env = {"PYTHONPATH": str(ROOT), "PATH": "/usr/bin:/bin", "HOME": "/root"}
    if seed is not None:
        env["PYTHONHASHSEED"] = str(seed)
    return subprocess.run(
        [sys.executable, *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        env=env,
        timeout=timeout,
    )


def _digest(path: Path | str) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()[:16]


def _fill(args: list[str], tmp: Path) -> list[str]:
    return [a.replace("{tmp}", str(tmp)) for a in args]


# --------------------------------------------------------------- reproducible


@check("reproducible")
def reproducible(k: dict):
    """The same input gives the same bytes, under hash seeds chosen to differ.

    The seed matters: set iteration order is salted per process, so a stage compared with itself inside one
    interpreter looks stable whatever it does.
    """
    import tempfile

    seeds = k.get("seeds", [0, 1, 2])
    digests = {}
    for seed in seeds:
        tmp = Path(tempfile.mkdtemp(prefix="audit-"))
        for step in k["steps"]:
            r = _run(_fill(step, tmp), seed=seed, timeout=k.get("timeout", 3000))
            if r.returncode != 0:
                return False, {
                    "stage failed": " ".join(step)[:120],
                    "stderr": r.stderr.strip()[-200:],
                }
        digests[seed] = _digest(_fill([k["artifact"]], tmp)[0])
    same = len(set(digests.values())) == 1
    return same, {
        "digest by hash seed": digests,
        "artifact": k["artifact"].replace("{tmp}", "<a fresh directory each run>"),
        **({} if same else {"differs": "the same input produced different bytes"}),
    }


# ------------------------------------------------------------ order invariant


@check("order_invariant")
def order_invariant(k: dict):
    """What the engine concludes must not depend on the order the facts arrive in.

    The facts are read off the record the way the pipeline reads them, then handed to the engine again in a
    shuffled order. A fixpoint that depends on input order is a fixpoint in name only, and nothing
    downstream would be reproducible either: not the proofs, not the ledger, not the explorer.
    """
    import yaml

    from .live import facts_from_records
    from .reasoning import RuleBase, evaluate

    o = ROOT / "localguide/ontology"
    rb = RuleBase.from_files(*[yaml.safe_load((o / f).read_text()) for f in k["rules"]])
    sys.path.insert(0, str(ROOT / "examples"))
    mod = __import__(k["cohort"], fromlist=["generate"])
    cohort = mod.generate()
    people = cohort["patients"] if isinstance(cohort, dict) else cohort

    rnd = random.Random(k.get("seed", 5))
    disagreed, checked = [], 0
    for person in people[: k.get("people", 4)]:
        for asof in person["dates"][: k.get("dates", 2)]:
            base, _ = facts_from_records(
                person["observations"],
                person.get("events", []),
                person.get("shared", []),
                asof,
                person.get("cpms", []),
            )
            base = list(base)
            if not base:
                continue
            checked += 1
            settled = {repr(f) for f in evaluate(rb, base)}
            for _ in range(k.get("shuffles", 8)):
                shuffled = base[:]
                rnd.shuffle(shuffled)
                again = {repr(f) for f in evaluate(rb, shuffled)}
                if again != settled:
                    disagreed.append(
                        {
                            "person": person.get("id", "?"),
                            "as of": asof,
                            "only before the shuffle": sorted(settled - again)[:3],
                            "only after": sorted(again - settled)[:3],
                        }
                    )
                    break
    if not checked:
        return False, {"nothing was checked": "no base facts were read off any record"}
    return not disagreed, {
        "records read": checked,
        "shuffles each": k.get("shuffles", 8),
        "conclusions per record": len(settled),
        "disagreements": disagreed[:2] or "none",
    }


# ----------------------------------------------------------- sound partitions


@check("sound_partitions")
def sound_partitions(k: dict):
    """Every partition is exhaustive and exclusive, and a corrupted one is reported.

    The second half is the point. Proving the rules as written is worth nothing if the checker would pass a
    partition with a hole in it.
    """
    import copy

    import yaml

    from .reasoning import RuleBase, _check_single, check_multi, partitions

    o = ROOT / "localguide/ontology"
    rb = RuleBase.from_files(*[yaml.safe_load((o / f).read_text()) for f in k["rules"]])
    groups = partitions(rb)

    def sound(r):
        return r["exhaustive"] and r["exclusive"]

    unsound = [g["key"] for g in groups if not sound(check_multi(g) if "conj" in g else _check_single(g))]
    if unsound:
        return False, {"partitions that are not sound as written": unsound[:5]}

    applied = missed = 0
    single = [g for g in groups if "guards" in g]
    for g in single[: k.get("single_groups", 99)]:
        for gi in range(len(g["guards"])):
            m = copy.deepcopy(g)
            del m["guards"][gi]
            applied += 1
            missed += _check_single(m)["exhaustive"]
            for ci, (op, c, isvar) in enumerate(g["guards"][gi]):
                for moved in (c + k.get("shift", 1000), c - k.get("shift", 1000)):
                    m = copy.deepcopy(g)
                    m["guards"][gi][ci] = (op, moved, isvar)
                    applied += 1
                    missed += sound(_check_single(m))
    for g in sorted(
        (x for x in groups if "conj" in x),
        key=lambda x: len(x["vars"]) * len(x["conj"]),
    )[: k.get("multi_groups", 3)]:
        for ci in range(len(g["conj"])):
            m = copy.deepcopy(g)
            del m["conj"][ci]
            m["rules"] = m["rules"][:ci] + m["rules"][ci + 1 :]
            applied += 1
            missed += check_multi(m)["exhaustive"]
    return missed == 0, {
        "partitions": len(groups),
        "mutations applied": applied,
        "reported": applied - missed,
        "went unseen": missed,
    }


@check("proved")
def proved(k: dict):
    """The rule-base theorems compile, rest only on Lean's standard axioms, and agree with the engine."""
    import tempfile

    import yaml

    from . import rulebook
    from .reasoning import RuleBase, lean_check

    o = ROOT / "localguide/ontology"
    rb = RuleBase.from_files(*[yaml.safe_load((o / f).read_text()) for f in k["rules"]])
    dead = rulebook.dead_rules(rb)
    with tempfile.TemporaryDirectory() as tmp:
        f = Path(tmp) / "rules.lean"
        # the differential file contains the whole rule book, so one compile checks both
        text, cases = rulebook.differential(rb, k.get("per_group", 60))
        f.write_text(text)
        r = lean_check(f)
    return r["ok"] and not dead, {
        "theorems": r["theorems"],
        "audited for axioms": r["audited"],
        "engine cases agreed with": len(cases) if r["ok"] else 0,
        "rules that cannot fire": dead,
        **({} if r["ok"] else {"untrusted": r["untrusted"], "lean said": r["output"][-500:]}),
    }


@check("concepts")
def concepts_sound(k: dict):
    """A concept network is well formed, every consequence of it has a proof, and the proofs check.

    Well formed means acyclic, no restated property, no concept under two classes declared disjoint, and every
    link to a pack or a FIBO class either resolves or says why not. The FIBO classes were read off the published
    modules when the network was written; `concepts.verify_fibo` repeats that on request, because doing it here
    would make a local audit depend on the network.
    """
    import yaml

    from . import concepts as C

    net = C.load(ROOT / k["network"])
    cons = {}
    for ref in sorted({c.pack.partition(".")[0] for c in net.concepts.values() if c.pack}):
        doc = yaml.safe_load((ROOT / "localguide/packs" / f"{ref}.yaml").read_text())
        cons[ref] = {x["id"] for x in doc.get("concerns", [])}
    found = C.problems(net, cons)
    d = C.Derived(net)
    n = d.counts()
    least = k.get("derived_at_least", 0)
    proved = d.check() if not found else 0
    mapped = sum(1 for c in net.concepts.values() if c.fibo)
    ok = not found and n["derived beyond stated"] >= least
    return ok, {
        **n,
        "proofs checked": proved,
        "mapped to FIBO": f"{mapped} of {n['concepts']}",
        **({"problems": found[:5]} if found else {}),
    }


@check("annotations")
def annotations(k: dict):
    """A Gene Ontology snapshot is pinned, carries evidence for every row, and its closure derives with proofs.

    What this checks is provenance and consequence, not biology: that each kept annotation names its evidence
    code, its source and who asserted it; that the snapshot says which GO release and which day it came from;
    and that the true path rule's consequences each have a proof that the independent checker accepts. Whether
    an annotation is correct is settled by the paper it cites, not here.
    """
    import json

    from . import concepts as C
    from .research import geneont as G

    snap = json.loads((ROOT / k["snapshot"]).read_text())
    rows = snap["annotations"]
    net = G.network(snap)
    found = C.problems(net)
    weak = [r for r in rows if r["evidence"] not in G.EXPERIMENTAL]
    unsourced = [r for r in rows if not (r["reference"] and r["assigned_by"] and r["date"])]
    d = C.Derived(net)
    n = d.counts()
    if not snap.get("ontology_version") or not snap.get("fetched"):
        found.append("the snapshot does not say which GO release or which day it came from")
    ok = not found and not weak and not unsourced and n["derived beyond stated"] >= k.get("derived_at_least", 0)
    return ok, {
        "GO release": snap.get("ontology_version", "?"),
        "fetched": snap.get("fetched", "?"),
        "genes": len(snap["genes"]),
        "annotations kept": len(rows),
        "dropped as not experimental": sum(snap["dropped_by_evidence"].values()),
        **n,
        "proofs checked": d.check() if ok else 0,
        **({"problems": found[:5]} if found else {}),
        **({"rows without evidence or source": len(weak) + len(unsourced)} if weak or unsourced else {}),
    }


# ------------------------------------------------------------- tamper evident


@check("tamper_evident")
def tamper_evident(k: dict):
    """Altering a sealed prediction anywhere has to break its seal, and the chain over all of them.

    Checked position by position rather than once. A seal that catches a change to the first record and not
    the last is not a seal, and a chain whose head does not move when a row in the middle changes is not a
    chain.
    """
    import yaml

    from .forecast import run_trials, seal

    sys.path.insert(0, str(ROOT / "examples"))
    mod = __import__(k["cohort"], fromlist=["generate"])
    pack = yaml.safe_load((ROOT / k["pack"]).read_text())
    trials = run_trials(mod.generate(), pack["causal"])
    rows = trials["rows"]
    if not rows or not all(r["verified"] for r in rows):
        return False, {"the predictions do not verify before any tampering": sum(1 for r in rows if not r["verified"])}

    step = max(1, len(rows) // k.get("positions", 25))
    caught = slipped = 0
    for r in rows[::step][: k.get("positions", 25)]:
        for field in k.get("fields", ["point", "lo", "hi"]):
            altered = {f: r[f] for f in ("point", "lo", "hi")}
            altered[field] = altered[field] + k.get("nudge", 1)
            if seal(altered, r["nonce"]) == r["commit"]:
                slipped += 1
            else:
                caught += 1
    # and the chain head has to depend on every row, not just the last
    head_moved = None
    if k.get("chain") and trials.get("chain_head"):
        import copy

        bad = copy.deepcopy(trials)
        middle = len(bad["rows"]) // 2
        # The chain folds the commits, not the predictions: altering a point without recomputing its
        # commit is what the per-row seal above catches, and leaves the chain untouched by design.
        bad["rows"][middle]["commit"] = seal(
            {f: bad["rows"][middle][f] + 1 for f in ("point", "lo", "hi")},
            bad["rows"][middle]["nonce"],
        )
        rebuilt = _chain(bad["rows"])
        head_moved = rebuilt != _chain(trials["rows"])
    held = slipped == 0 and caught > 0 and head_moved is not False
    return held, {
        "rows sealed": len(rows),
        "alterations tried": caught + slipped,
        "detected": caught,
        "slipped through": slipped,
        "chain head moves when a middle row changes": head_moved if head_moved is not None else "not checked",
    }


def _chain(rows) -> str:
    """The same fold the pipeline uses: each commit hashed onto the one before it."""
    h = ""
    for r in rows:
        h = hashlib.sha256((h + str(r["commit"])).encode()).hexdigest()[:16]
    return h


# ------------------------------------------------------------------- grounded


@check("grounded")
def grounded(k: dict):
    """Every figure an evidence record states has to match a claim with a source and a date it was checked.

    The pack holds prose a clinician would act on -- "5-year progression-free survival 63.1% vs 40.8%
    (HR 0.49)". The ledger holds each of those figures with the page it was read from and the day it was
    read. This walks the numbers out of the prose and requires each one to be in the ledger, which is the
    only version of "grounded" worth claiming: a record that cites a source but states a number the source
    never gave is exactly what the ledger exists to catch.
    """
    import re

    import yaml

    pack = yaml.safe_load((ROOT / k["pack"]).read_text())
    ledger = yaml.safe_load((ROOT / k["claims"]).read_text())
    claims = ledger.get("claims", [])

    by_evidence: dict[str, list[dict]] = {}
    for c in claims:
        by_evidence.setdefault(c.get("evidence", ""), []).append(c)

    number = re.compile(r"\d+(?:\.\d+)?")
    unsourced, undated, missing, no_claims = [], [], [], []
    checked_numbers = 0
    for ev in pack.get("evidence", []):
        eid = ev.get("id", "?")
        mine = by_evidence.get(eid, [])
        if not mine:
            no_claims.append(eid)
            continue
        known = {float(v) for c in mine for v in c.get("values", [])}
        for c in mine:
            if not c.get("source"):
                unsourced.append(f"{eid}: {c.get('text', '')[:40]}")
            if not c.get("checked"):
                undated.append(f"{eid}: {c.get('text', '')[:40]}")
        for field in k.get("fields", ["outcome"]):
            for raw in number.findall(str(ev.get(field, ""))):
                value = float(raw)
                if value in k.get("ignore", []):
                    continue
                checked_numbers += 1
                if value not in known:
                    missing.append(f"{eid}.{field} states {raw}, which is in no claim")

    held = not (unsourced or undated or missing or no_claims)
    return held, {
        "evidence records": len(pack.get("evidence", [])),
        "claims in the ledger": len(claims),
        "figures traced": checked_numbers,
        "records citing nothing": no_claims or "none",
        "claims with no source": unsourced[:4] or "none",
        "claims with no date": undated[:4] or "none",
        "figures not in the ledger": missing[:6] or "none",
    }


@check("coded")
def coded(k: dict):
    """Every published identifier a pack records is well formed, unique, and carries where it came from.

    The Mod 10 check digit catches a mistyped LOINC code without asking Regenstrief anything, which is worth
    having: reading 2000-8 for 17861-6 is the same analyte in different units and would put a threshold out
    by a factor of four. What it cannot tell you is whether the code is the right one for the measure, so
    each entry names the page it was read from and the day it was read, as the claims ledger does.

    Coverage is reported, not required. Several measures have no single published code -- a cytogenetic
    finding, an attribution judgement, a count of lesions on imaging -- and demanding one would invite
    somebody to invent it.
    """
    import yaml

    from .coding import problems

    pack = yaml.safe_load((ROOT / k["pack"]).read_text())
    doc = yaml.safe_load((ROOT / k["codes"]).read_text())
    ids = {m["id"] for m in pack.get("measures", [])}
    found = problems(doc.get("codes", {}), ids)
    broken = {key: v for key, v in found.items() if key != "codes" and v}
    least = k.get("at_least", 1)
    if found["codes"] < least:
        broken["too few coded"] = f"{found['codes']} of a declared {least}"
    return not broken, {
        "measures in the pack": len(ids),
        "measures coded": found["codes"],
        "system": doc.get("system", "?"),
        **(broken or {"problems": "none"}),
    }


# ------------------------------------------------------------------- composes


@check("composes")
def composes(k: dict):
    """The file one stage writes is a file the next stage can read."""
    import tempfile

    tmp = Path(tempfile.mkdtemp(prefix="audit-"))
    for step in k["steps"]:
        r = _run(_fill(step, tmp), timeout=k.get("timeout", 3000))
        if r.returncode != 0:
            return False, {
                "failed at": " ".join(_fill(step, tmp))[:140],
                "stderr": r.stderr.strip()[-250:],
            }
    out = Path(_fill([k["artifact"]], tmp)[0])
    return out.exists() and out.stat().st_size > k.get("least_bytes", 1), {
        "stages": len(k["steps"]),
        "final artefact bytes": out.stat().st_size if out.exists() else 0,
    }


# ------------------------------------------------------------ explains itself


@check("explains_itself")
def explains_itself(k: dict):
    """Run wrongly, it prints the command line it wants and exits 2; asked for help, it succeeds."""
    target = [k["target"]] if k["target"].endswith(".py") else ["-m", k["target"]]
    bare, helped = _run(target, timeout=300), _run([*target, "--help"], timeout=300)
    problems = []
    if bare.returncode != 2:
        problems.append(f"no arguments gave exit {bare.returncode}, expected 2")
    if "Traceback" in bare.stderr:
        problems.append("it raised instead of explaining")
    if not bare.stderr.strip().startswith("python"):
        problems.append("the first line of its complaint is not a command line")
    if helped.returncode != 0:
        problems.append(f"--help gave exit {helped.returncode}")
    return not problems, {
        "usage": bare.stderr.strip().splitlines()[0][:110] if bare.stderr.strip() else "",
        "problems": problems or "none",
    }


# -------------------------------------------------------------------- bounded


@check("bounded")
def bounded(k: dict):
    """It finishes, on this machine, inside a budget stated in advance."""
    import tempfile

    tmp = Path(tempfile.mkdtemp(prefix="audit-"))
    import time

    t = time.time()
    for step in k["steps"]:
        r = _run(_fill(step, tmp), timeout=k["seconds"] * 3)
        if r.returncode != 0:
            return False, {
                "failed": " ".join(step)[:120],
                "stderr": r.stderr.strip()[-150:],
            }
    took = time.time() - t
    return took <= k["seconds"], {"took": f"{took:.1f}s", "budget": f"{k['seconds']}s"}


# -------------------------------------------------------------------- private


@check("private")
def private(k: dict):
    """None of the words that identify a real person appear in anything committed.

    The terms are not written here. They are hashed, so this file can say what it checks without being the
    place the details leak from.
    """
    wanted = set(k["sha256_prefixes"])
    hits, scanned = [], 0
    for pattern in k["paths"]:
        for path in sorted(ROOT.glob(pattern)):
            if not path.is_file() or path.stat().st_size > k.get("max_bytes", 8_000_000):
                continue
            scanned += 1
            words = set(path.read_text(errors="replace").lower().split())
            for w in words:
                clean = w.strip(".,:;\"'()[]{}<>/\\")
                if hashlib.sha256(clean.encode()).hexdigest()[:12] in wanted:
                    hits.append(str(path.relative_to(ROOT)))
                    break
    return not hits, {
        "files scanned": scanned,
        "files containing a banned term": hits[:5] or "none",
    }


# ----------------------------------------------------------------- idempotent


@check("idempotent")
def idempotent(k: dict):
    """Running the generator again over its own output changes nothing."""
    target = ROOT / k["artifact"]
    before = _digest(target)
    for _ in range(k.get("times", 2)):
        r = _run(_fill(k["step"], ROOT), timeout=k.get("timeout", 600))
        if r.returncode != 0:
            return False, {"generator failed": r.stderr.strip()[-200:]}
    after = _digest(target)
    return before == after, {
        "before": before,
        "after": after,
        "runs": k.get("times", 2),
    }


def installed(module: str) -> bool:
    return importlib.util.find_spec(module) is not None
