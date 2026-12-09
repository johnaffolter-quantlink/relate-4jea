"""Open the store with bounded retry: a .rl file allows one open at a time, so concurrent agents queue here."""

from __future__ import annotations

import time
from contextlib import contextmanager

import relate


@contextmanager
def open_store(path, attempts=40, delay=0.05, read_only=False):
    conn = None
    for i in range(attempts):
        try:
            conn = relate.connect(str(path), read_only=True) if read_only else relate.connect(str(path))
            break
        except relate.Error as e:
            if "locked" not in str(e).lower() or i == attempts - 1:
                raise
            time.sleep(delay * (1 + i % 5))
    try:
        yield conn
    finally:
        conn.close()
