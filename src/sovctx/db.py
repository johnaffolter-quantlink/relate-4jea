"""Open the store with bounded retry: a .rl file allows one open at a time, so concurrent agents queue here."""

from __future__ import annotations

import os
import time
from contextlib import contextmanager

os.environ.setdefault("DO_NOT_TRACK", "1")  # before the native module loads: no telemetry from a local store

import relate  # noqa: E402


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
