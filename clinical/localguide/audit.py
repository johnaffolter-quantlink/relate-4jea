"""The properties this system claims about itself, declared as data and checked on demand.

Each audit so far was written as its own script: one to compare bytes across runs, one to corrupt the
partitions, one to run each entry point with no arguments. That works once. It does not survive, it cannot be
extended without writing more code, and nothing lists what has and has not been checked.

Here a property is a row: a name, the claim in a sentence, the kind of check that settles it, and the knobs
that check needs. Adding a property means adding a row to properties.yaml. Adding a *kind* of property means
registering one function. The point of the separation is that the claims stay readable by someone who does
not read Python, and the checks stay testable without a rule set in front of them.

A check returns a Result: held or not, with the evidence that decided it. Evidence is required even when the
property holds, because "passed" with nothing behind it is the failure mode these audits exist to prevent --
the reproducibility checks passed for months while three stages were broken, because they re-ran a stage
inside one process and compared it with itself.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).parents[1]


@dataclass(frozen=True)
class Property:
    """One claim and how to settle it. `knobs` goes to the checker untouched."""

    name: str
    claim: str
    kind: str
    knobs: dict = field(default_factory=dict)
    needs: list[str] = field(default_factory=list)  # importable modules or paths this check requires
    note: str = ""


@dataclass
class Result:
    name: str
    kind: str
    claim: str
    held: bool | None  # None: could not be checked here
    evidence: dict
    seconds: float = 0.0
    why_skipped: str = ""

    @property
    def verdict(self) -> str:
        if self.held is None:
            return f"not checked: {self.why_skipped}"
        return "holds" if self.held else "does not hold"


CHECKS: dict[str, Callable[[dict], tuple[bool, dict]]] = {}


def check(kind: str):
    """Register a checker. It takes the knobs and returns (held, evidence)."""

    def register(fn):
        if kind in CHECKS:
            raise ValueError(f"two checkers claim the kind {kind!r}")
        CHECKS[kind] = fn
        return fn

    return register


def _available(needs: list[str]) -> str:
    """Empty when everything this property needs is here, otherwise what is missing."""
    import importlib.util

    for item in needs:
        if item == "lean":
            from .reasoning import _lean_bin

            if not _lean_bin():
                return "lean is not installed"
        elif item.startswith("/") or "/" in item:
            if not (Path(item) if item.startswith("/") else ROOT / item).exists():
                return f"{item} is not present"
        elif importlib.util.find_spec(item) is None:
            return f"{item} is not installed"
    return ""


def run(properties: list[Property], only: set[str] | None = None) -> list[Result]:
    out = []
    for p in properties:
        if only and p.kind not in only and p.name not in only:
            continue
        if p.kind not in CHECKS:
            out.append(
                Result(
                    p.name,
                    p.kind,
                    p.claim,
                    None,
                    {},
                    0.0,
                    f"no checker for kind {p.kind!r}",
                )
            )
            continue
        missing = _available(p.needs)
        if missing:
            out.append(Result(p.name, p.kind, p.claim, None, {}, 0.0, missing))
            continue
        t = time.time()
        try:
            held, evidence = CHECKS[p.kind](p.knobs)
        except Exception as e:  # a checker that breaks is a failed audit, not a crash
            held, evidence = (
                False,
                {"the check itself failed": f"{type(e).__name__}: {e}"},
            )
        out.append(Result(p.name, p.kind, p.claim, held, evidence, time.time() - t))
    return out


def load(path: Path | str | None = None) -> list[Property]:
    import yaml

    path = Path(path) if path else ROOT / "localguide/properties.yaml"
    raw = yaml.safe_load(Path(path).read_text())
    props = [
        Property(
            name=p["name"],
            claim=p["claim"],
            kind=p["kind"],
            knobs=p.get("knobs", {}),
            needs=p.get("needs", []),
            note=p.get("note", ""),
        )
        for p in raw["properties"]
    ]
    seen = set()
    for p in props:
        if p.name in seen:
            raise ValueError(f"two properties are called {p.name!r}")
        seen.add(p.name)
    return props


def table(results: list[Result], verbose: bool = False) -> str:
    w = max([len(r.name) for r in results] + [8])
    held = sum(1 for r in results if r.held)
    broke = [r for r in results if r.held is False]
    skipped = [r for r in results if r.held is None]
    lines = [f"{'property'.ljust(w)}  {'kind':<16} {'time':>7}  verdict"]
    for r in results:
        mark = {True: "ok  ", False: "FAIL", None: "--  "}[r.held]
        lines.append(f"{mark} {r.name.ljust(w)}  {r.kind:<16} {r.seconds:6.1f}s  {r.verdict}")
        if verbose or r.held is False:
            for k, v in r.evidence.items():
                lines.append(f"       {k}: {str(v)[:150]}")
    lines.append(
        f"\n{held} of {len(results) - len(skipped)} checked properties hold"
        + (f"; {len(skipped)} not checkable here" if skipped else "")
        + (f"; {len(broke)} DO NOT HOLD" if broke else "")
    )
    return "\n".join(lines)
