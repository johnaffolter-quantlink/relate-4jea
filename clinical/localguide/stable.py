"""Ordering that does not depend on how a dictionary happened to fill.

`Counter.most_common` sorts by count and leaves ties in insertion order. Insertion order is stable within one
process, so this looks deterministic in testing and is not: anything built by iterating a set is ordered by
the hash seed, which changes between runs. Two cold runs of this pipeline produced the same 699
near-duplicate pairs and the same six institutions in different orders, and so different files, which defeats
the point of committing the output.

`top` breaks ties by the key itself, so the same counts always give the same list.
"""

from __future__ import annotations

from collections.abc import Hashable


def _key(item: tuple[Hashable, int]):
    k, n = item
    return (-n, str(k))


def top(counter, n: int | None = None) -> list[tuple[Hashable, int]]:
    """The n most common items, ties broken by key. A drop-in for Counter.most_common."""
    ordered = sorted(counter.items(), key=_key)
    return ordered if n is None else ordered[:n]
