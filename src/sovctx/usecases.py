"""Every use case as data: question, canonical CLI command, check on the answer.

Each use case is a CLI command (the same envelope the MCP tools and the browser page return), a plain-language question,
and a check on the answer. `run()` executes them through the same CLI entry point the MCP tools and page use, on a scratch
copy of the store, so writes never touch the original. Meant to back `sovctx demo all` (no separate verb).
"""

from __future__ import annotations

import contextlib
import io
import json
import shutil
import tempfile
import time
from pathlib import Path

from . import cli

STATUTE = "statute:Tex. Tax Code § 151.051"
CLAIM = "claim:proofdemo:eq3_8"


def _rows(o):
    return o.get("rows") if isinstance(o, dict) and "rows" in o else o


def _n(o, *keys):
    for k in keys:
        if isinstance(o, dict) and k in o:
            return o[k]
    return o


# (id, domain, question, argv, check(out) -> str|None; None means pass, a string says what was wrong)
USE_CASES = [
    (
        "domains",
        "all",
        "What domains does this graph hold, and how big is each?",
        ["domains"],
        lambda o: None if len(_rows(o)) >= 3 else "fewer than 3 domains",
    ),
    (
        "at-risk-law",
        "law",
        "Which court decisions rest on a statute amended after they were decided?",
        ["--limit", "5", "at-risk", "--domain", "law"],
        lambda o: None if _rows(o) else "no rows",
    ),
    (
        "review-finance",
        "finance",
        "Which tax rules need review because their statute changed?",
        ["agenda", "--domain", "finance"],
        lambda o: None if o.get("open", 0) >= 1 else "nothing to review",
    ),
    (
        "at-risk-health",
        "health",
        "Which order sets rest on retracted or withdrawn evidence?",
        ["--limit", "5", "at-risk", "--domain", "health"],
        lambda o: None if _rows(o) else "no rows",
    ),
    (
        "why",
        "law",
        "Why is this decision flagged? Show the proof.",
        ["why", "opinion:cap:9488519"],
        lambda o: None if o else "empty",
    ),
    (
        "dependents",
        "any",
        "What rests on this statute, in any domain?",
        ["dependents", STATUTE],
        lambda o: None if _rows(o) else "no rows",
    ),
    (
        "qpp",
        "any",
        "Everything within four hops of this statute, one quantified path pattern.",
        ["qpp", STATUTE],
        lambda o: None if _rows(o) else "no rows",
    ),
    (
        "stale-chains",
        "any",
        "Stale support reached through fresh links.",
        ["--limit", "5", "stale-chains"],
        lambda o: None if _rows(o) is not None else "no answer",
    ),
    (
        "timeline",
        "law",
        "How did this provision change over time?",
        ["timeline", "Tex. Tax Code § 151.052"],
        lambda o: None if o else "empty",
    ),
    (
        "as-of",
        "law",
        "What did this provision look like on 2010-01-01?",
        ["as-of", "statute:C.R.S. § 14-10-115", "2010-01-01"],
        lambda o: None if o else "empty",
    ),
    (
        "events",
        "law",
        "Which amendments took effect in 2020?",
        ["--limit", "5", "events", "2020-01-01", "2021-01-01"],
        lambda o: None if _rows(o) else "no rows",
    ),
    (
        "nearby",
        "geo",
        "Which counties are within 60 km of Austin?",
        ["nearby", "30.27", "-97.74", "--km", "60"],
        lambda o: None if _rows(o) else "no rows",
    ),
    (
        "bbox",
        "geo",
        "Which counties lie in a box around Austin?",
        ["bbox", "29.9", "-98.2", "30.7", "-97.3"],
        lambda o: None if _rows(o) else "no rows",
    ),
    (
        "stale-near",
        "geo",
        "Which decisions near Austin rest on later-amended law?",
        ["stale-near", "30.27", "-97.74", "--km", "150"],
        lambda o: None if _rows(o) else "no rows",
    ),
    ("geoid", "geo", "What is county GEOID 48453?", ["geoid", "48453"], lambda o: None if o else "empty"),
    (
        "resolve",
        "align",
        "Which node is this messy citation?",
        ["resolve", "Tex. Tax Code 151.052"],
        lambda o: None if o else "empty",
    ),
    (
        "align-report",
        "align",
        "How much of the corpus is aligned to authority ids?",
        ["align-report"],
        lambda o: None if o else "empty",
    ),
    (
        "agenda",
        "review",
        "What should a person review first?",
        ["--limit", "5", "agenda", "--domain", "law"],
        lambda o: None if _rows(o) else "no rows",
    ),
    (
        "proof",
        "proofs",
        "Which theorems and axioms does this claim rest on?",
        ["proof", CLAIM],
        lambda o: None if o else "empty",
    ),
    (
        "impact",
        "proofs",
        "If this lemma changes, what breaks?",
        ["impact", "decl:ProofDemo.total_split"],
        lambda o: None if o else "empty",
    ),
    ("stale", "proofs", "Which claims are not proved, and why?", ["stale"], lambda o: None if o else "empty"),
    ("rights", "compliance", "May this dataset leave the machine?", ["rights"], lambda o: None if o else "empty"),
    (
        "search",
        "discovery",
        "Find claims about symmetry in arguments.",
        ["search", "symmetric", "arguments"],
        lambda o: None if o and o.get("rows") else "empty",
    ),
    (
        "remember",
        "memory",
        "An agent leaves a note; the next agent reads it.",
        ["remember", CLAIM, "tour: blocked on order theory", "--author", "tour"],
        lambda o: None if o else "empty",
    ),
    (
        "recall",
        "memory",
        "What did an earlier agent learn about this claim?",
        ["recall", CLAIM],
        lambda o: None if "tour: blocked" in json.dumps(o) else "note not recalled",
    ),
    (
        "plan",
        "agents",
        "Split the review queue across three agents without overlap.",
        ["plan", "--domain", "law"],
        lambda o: None if o else "empty",
    ),
    (
        "cypher",
        "any",
        "Anything else: read-only Cypher, same envelope.",
        ["cypher", "MATCH (s:Statute) RETURN count(s) AS statutes"],
        lambda o: None if _rows(o) and _rows(o)[0].get("statutes", 0) > 1000 else "unexpected count",
    ),
    (
        "export-neo4j",
        "interop",
        "Move the graph to Neo4j 5 as a Cypher script.",
        ["export-neo4j", "--out", "{tmp}/x.cypher"],
        lambda o: None if o.get("statements", 0) > 1000 else "short script",
    ),
    (
        "write-guard",
        "safety",
        "Writes through the read path are refused.",
        ["cypher", "MATCH (n) DETACH DELETE n"],
        None,
    ),
]


def run_one(db: str, argv: list[str]):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        rc = cli.main(["--db", db, "--mode", "envelope", *argv])
    text = out.getvalue().strip()
    try:
        return rc, (json.loads(text) if text else None), err.getvalue().strip()
    except ValueError:
        return rc, text, err.getvalue().strip()


def summarize(o, width=110):
    r = _rows(o)
    if isinstance(r, list) and r:
        first = json.dumps(r[0], default=str, ensure_ascii=False)
        s = f"{len(r)} rows; first: {first}"
    else:
        s = json.dumps(o, default=str, ensure_ascii=False)
    return s if len(s) <= width else s[: width - 1] + "…"


def run(db: str, only: list[str] | None = None, quiet: bool = False):
    scratch = Path(tempfile.mkdtemp(prefix="sovctx-tour-")) / "tour.rl"
    shutil.copyfile(db, scratch)
    results = []
    try:
        for uid, domain, question, argv, check in USE_CASES:
            if only and uid not in only:
                continue
            t0 = time.perf_counter()
            argv = [a.replace("{tmp}", str(scratch.parent)) for a in argv]
            rc, out, err = run_one(str(scratch), argv)
            ms = (time.perf_counter() - t0) * 1000
            if check is None:  # must be refused
                ok, why = rc != 0, ("accepted a write" if rc == 0 else None)
                shown = err[:100]
            else:
                why = check(out) if rc == 0 else f"exit {rc}: {err[:120]}"
                ok, shown = why is None, summarize(out) if rc == 0 else ""
            results.append(
                {
                    "id": uid,
                    "domain": domain,
                    "question": question,
                    "command": "sovctx " + " ".join(argv),
                    "ok": ok,
                    "why": why,
                    "ms": round(ms),
                    "answer": shown,
                }
            )
            if not quiet:
                print(
                    f"{'PASS' if ok else 'FAIL'} [{domain}] {uid}: {question}\n     $ sovctx {' '.join(argv)}\n     {shown if ok else why}  ({ms:.0f} ms)"
                )
    finally:
        shutil.rmtree(scratch.parent, ignore_errors=True)
    return results
