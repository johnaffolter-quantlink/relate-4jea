"""One append-only meter for the agents that had none: improve/agent-calls.jsonl, one row per call.

Row: {at, agent, kind, model, tokens_in, tokens_out, chars_in, chars_out, ms, ok}. Tokens are what the provider reported; when it
reported none, only characters are written and sovctx.cost estimates tokens from them and says so. A tool or code run that involves no
model has no tokens at all, only calls and milliseconds. Recording never raises and never blocks the call it measures: a read-only
disk or SOVCTX_METER=off just means that call is not counted (and the cost report then shows fewer calls, not wrong ones).

SOVCTX_METER_PATH points the file elsewhere (the tests use it so they never write to the repo's record).
"""

from __future__ import annotations

import contextlib
import json
import os
import time
from pathlib import Path

DEFAULT = Path(__file__).resolve().parents[2] / "improve" / "agent-calls.jsonl"


def path() -> Path:
    return Path(os.environ.get("SOVCTX_METER_PATH") or DEFAULT)


def record(
    agent: str,
    kind: str,
    *,
    model=None,
    tokens_in=None,
    tokens_out=None,
    chars_in=None,
    chars_out=None,
    ms=None,
    ok=True,
) -> None:
    if os.environ.get("SOVCTX_METER", "").lower() == "off":
        return
    row = {
        "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "agent": agent,
        "kind": kind,
        "model": model,
        "tokens_in": tokens_in,
        "tokens_out": tokens_out,
        "chars_in": chars_in,
        "chars_out": chars_out,
        "ms": None if ms is None else round(ms, 1),
        "ok": bool(ok),
    }
    try:
        p = path()
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "a") as f:
            f.write(json.dumps(row) + "\n")
    except OSError:
        pass


@contextlib.contextmanager
def timed(agent: str, kind: str, **fixed):
    """Time a call. The body may set fields on the yielded dict (tokens, chars, model); an exception marks the call failed and is re-raised."""
    d: dict = {}
    t = time.perf_counter()
    ok = True
    try:
        yield d
    except BaseException:
        ok = False
        raise
    finally:
        record(agent, kind, ms=(time.perf_counter() - t) * 1000, ok=ok and d.pop("ok", True), **{**fixed, **d})
