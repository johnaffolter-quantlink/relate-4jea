"""Small helpers that turn a failure into a next step: the closest names, and a short retry for a locked store."""

from __future__ import annotations

import difflib
import time
from collections.abc import Callable, Iterable
from typing import TypeVar

T = TypeVar("T")


def closest(name: str, names: Iterable[str], n: int = 3) -> list[str]:
    """The names nearest to a mistyped one, best first. Empty when nothing is close."""
    return difflib.get_close_matches(str(name), sorted(names), n=n, cutoff=0.5)


def is_locked(err: BaseException) -> bool:
    return "locked" in str(err).lower()


def retry_locked(fn: Callable[[], T], retries: int = 3, wait: float = 0.2) -> T:
    """Run fn; if the store is locked by another process, wait a little longer each time, then raise the last error."""
    for attempt in range(retries + 1):
        try:
            return fn()
        except Exception as e:
            if not is_locked(e) or attempt == retries:
                raise
            time.sleep(wait * (attempt + 1))
    raise RuntimeError("unreachable")
