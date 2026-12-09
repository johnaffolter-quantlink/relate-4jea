"""Causal tooling over the Relate graph.

- CausalGraph: DAG checks, d-separation, back-door adjustment sets, mediators, signed pathways.
- estimate_effect: an n-of-1 before/after estimate for one person's records around a dated event,
  with the confounding events the DAG says could explain the same change.

Everything here is assumption-driven: the DAG is a reviewable set of CAUSES edges, and an estimate
from one person's records is observational. Results say so in their output.
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass, field
from datetime import date

from .db import GraphStore


class NotADag(ValueError):
    pass


@dataclass
class CausalGraph:
    edges: list[tuple[str, str, int]]
    observed: dict[str, bool] = field(default_factory=dict)

    @classmethod
    def from_store(cls, store: GraphStore, domain: str | None = None) -> CausalGraph:
        g = cls(
            [(e["src"], e["dst"], e["sign"]) for e in store.causal_edges(domain)],
            {f["id"]: bool(f["observed"]) if f["observed"] is not None else True for f in store.factors(domain)},
        )
        g.check_acyclic()
        return g

    # ---- structure ------------------------------------------------------------------
    @property
    def nodes(self) -> set[str]:
        return {a for a, _, _ in self.edges} | {b for _, b, _ in self.edges} | set(self.observed)

    def parents(self, n: str) -> set[str]:
        return {a for a, b, _ in self.edges if b == n}

    def children(self, n: str) -> set[str]:
        return {b for a, b, _ in self.edges if a == n}

    def _closure(self, start: set[str], step) -> set[str]:
        seen, stack = set(), list(start)
        while stack:
            for m in step(stack.pop()):
                if m not in seen:
                    seen.add(m)
                    stack.append(m)
        return seen

    def ancestors(self, n: str) -> set[str]:
        return self._closure({n}, self.parents)

    def descendants(self, n: str) -> set[str]:
        return self._closure({n}, self.children)

    def check_acyclic(self) -> None:
        for n in self.nodes:
            if n in self.descendants(n):
                raise NotADag(f"cycle through {n!r}; causal assumptions must form a DAG")

    # ---- d-separation (moralized ancestral graph) -----------------------------------------
    def d_separated(self, xs: set[str], ys: set[str], zs: set[str], edges=None) -> bool:
        edges = self.edges if edges is None else edges

        def par(n):
            return {a for a, b, _ in edges if b == n}

        keep = set(xs | ys | zs)
        stack = list(keep)
        while stack:
            for p in par(stack.pop()):
                if p not in keep:
                    keep.add(p)
                    stack.append(p)
        und: dict[str, set[str]] = {n: set() for n in keep}
        for a, b, _ in edges:
            if a in keep and b in keep:
                und[a].add(b)
                und[b].add(a)
        for n in keep:  # marry parents
            for p, q in itertools.combinations(sorted(par(n) & keep), 2):
                und[p].add(q)
                und[q].add(p)
        seen, stack = set(xs), list(xs)
        while stack:
            for m in und[stack.pop()] - zs:
                if m in ys:
                    return False
                if m not in seen:
                    seen.add(m)
                    stack.append(m)
        return True

    def satisfies_backdoor(self, x: str, y: str, z: set[str]) -> bool:
        if z & self.descendants(x):
            return False
        cut = [(a, b, s) for a, b, s in self.edges if a != x]  # remove edges out of x
        return self.d_separated({x}, {y}, set(z), cut)

    def adjustment_sets(self, x: str, y: str, max_size: int = 4) -> list[set[str]]:
        """All minimal back-door adjustment sets made only of observed factors."""
        cands = sorted(
            n
            for n in self.nodes - {x, y} - self.descendants(x)
            if self.observed.get(n, True) and n in (self.ancestors(x) | self.ancestors(y))
        )
        found: list[set[str]] = []
        for k in range(0, min(max_size, len(cands)) + 1):
            for combo in itertools.combinations(cands, k):
                z = set(combo)
                if any(f <= z for f in found):
                    continue
                if self.satisfies_backdoor(x, y, z):
                    found.append(z)
        return found

    def confounders(self, x: str, y: str) -> set[str]:
        """Causes of x that also reach y by a directed path that avoids x."""

        def reach_without_x(a: str) -> set[str]:
            return self._closure({a}, lambda n: set() if n == x else self.children(n))

        return {a for a in self.ancestors(x) if y in reach_without_x(a) and a != x}

    def mediators(self, x: str, y: str) -> set[str]:
        return self.descendants(x) & self.ancestors(y)

    def identify(self, x: str, y: str) -> dict:
        from .trace import span

        with span("causal.identify", f"{x} → {y}", uses=[f"factor:{x}", f"factor:{y}"]) as sp:
            r = self._identify(x, y)
            if isinstance(sp, dict):
                sp["produces"] += [f"factor:{a}" for s in r["adjustment_sets"] for a in s]
                sp["attrs"] = r
            return r

    def _identify(self, x: str, y: str) -> dict:
        """One structured answer an agent (or a person) can read."""
        sets = self.adjustment_sets(x, y)
        unobs = sorted(c for c in self.confounders(x, y) if not self.observed.get(c, True))
        return {
            "treatment": x,
            "outcome": y,
            "has_directed_path": y in self.descendants(x),
            "confounders": sorted(self.confounders(x, y)),
            "unobserved_confounders": unobs,
            "mediators": sorted(self.mediators(x, y)),
            "adjustment_sets": [sorted(s) for s in sets],
            "identifiable_by_backdoor": bool(sets),
            "note": "Derived from assumed CAUSES edges; change the edges and the answer changes.",
        }


# ---- n-of-1 effect estimate ------------------------------------------------------------------
def _days(d: str) -> int:
    return date.fromisoformat(d).toordinal()


def _ols(xs: list[list[float]], ys: list[float]) -> list[float]:
    """Least squares via normal equations (tiny problems only; no numpy dependency)."""
    k = len(xs[0])
    a = [[sum(r[i] * r[j] for r in xs) for j in range(k)] for i in range(k)]
    b = [sum(r[i] * y for r, y in zip(xs, ys)) for i in range(k)]
    for i in range(k):  # Gauss-Jordan with partial pivoting
        piv = max(range(i, k), key=lambda r: abs(a[r][i]))
        if abs(a[piv][i]) < 1e-12:
            raise ValueError("singular design")
        a[i], a[piv], b[i], b[piv] = a[piv], a[i], b[piv], b[i]
        for r in range(k):
            if r != i:
                f = a[r][i] / a[i][i]
                a[r] = [u - f * v for u, v in zip(a[r], a[i])]
                b[r] -= f * b[i]
    return [b[i] / a[i][i] for i in range(k)]


def estimate_effect(
    store: GraphStore, subject: str, event_id: int, measure: str, graph: CausalGraph | None = None
) -> dict:
    """Before/after change in `measure` around event `event_id` for one person.

    >=3 points on each side: segmented regression (level change at the event, controlling for the
    pre-existing slope). Fewer: difference of means, labelled low evidence.
    """
    ev = store.event(event_id)
    if not ev:
        raise KeyError(f"event {event_id}")
    obs = sorted(store.recent_observations(subject, measure, 500), key=lambda o: o["observed_at"])
    pre = [o for o in obs if o["observed_at"] < ev["at"]]
    post = [o for o in obs if o["observed_at"] >= ev["at"]]
    out = {
        "event": ev,
        "measure": measure,
        "n_before": len(pre),
        "n_after": len(post),
        "observation_ids": [o["id"] for o in obs],
        "design": None,
        "estimate": None,
        "evidence": "insufficient",
        "threats": [],
        "caveat": "One person's records, observational. A change here is not proof the event caused it.",
    }
    if not pre or not post:
        out["threats"].append("needs at least one result before and after the event")
        return out

    t0 = _days(ev["at"])
    if len(pre) >= 3 and len(post) >= 3:
        rows = [
            [
                1.0,
                (_days(o["observed_at"]) - t0) / 30.0,
                1.0 if o in post else 0.0,
                ((_days(o["observed_at"]) - t0) / 30.0) if o in post else 0.0,
            ]
            for o in obs
        ]
        beta = _ols(rows, [o["value"] for o in obs])
        out.update(
            design="segmented regression (level and slope change at the event)",
            estimate=round(beta[2], 4),
            slope_change_per_30d=round(beta[3], 4),
            evidence="moderate" if min(len(pre), len(post)) >= 5 else "low",
        )
    else:
        mb, ma = sum(o["value"] for o in pre) / len(pre), sum(o["value"] for o in post) / len(post)
        out.update(
            design="difference of means (too few points for a trend model)",
            estimate=round(ma - mb, 4),
            mean_before=round(mb, 4),
            mean_after=round(ma, 4),
            evidence="low",
        )
        out["threats"].append("too few points to separate the event from an existing trend")

    # Other changes in the same window that the DAG says can also move this measure.
    if graph is not None:
        rivals = sorted(graph.ancestors(measure) - {ev["factor"]})
        window = store.factor_events(subject, rivals, obs[0]["observed_at"], obs[-1]["observed_at"])
        for w in window:
            out["threats"].append(f"{w['title']} on {w['at']} ([event:{w['id']}]) can also change {measure}")
        if ev["factor"] and measure not in graph.descendants(ev["factor"]):
            out["threats"].append(f"the causal graph has no path from {ev['factor']} to {measure}")
    return out
