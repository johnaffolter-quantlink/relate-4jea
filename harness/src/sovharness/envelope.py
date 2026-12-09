"""Relate 1.6 agent contract, mirrored for sovctx tools (https://relatedb.ai/docs/guides/agents/drive-relate-from-an-agent/).

Success: {"columns", "columnTypes", "rows", "truncated", "rowCap"?, "notifications", "timings"}; an empty result keeps its columns.
Failure: {"error": {"code", "exit_code", "kind", "message", "retryable", "hint"}} with Relate's code <-> exit_code pairs.
Row cap: 100 rows by default (Relate's agent-mode default); a cut is reported in-band as truncated + rowCap {kept, total}.
"""

from __future__ import annotations

EXIT = {"success": 0, "fatal_error": 1, "usage_error": 2, "conflict": 5, "validation_error": 6, "timeout": 7}
ROW_CAP = 100


def _type(v):
    if v is None:
        return "ANY"
    if isinstance(v, bool):
        return "BOOLEAN"
    if isinstance(v, int):
        return "INTEGER"
    if isinstance(v, float):
        return "FLOAT"
    if isinstance(v, str):
        return "STRING"
    if isinstance(v, list):
        return "LIST"
    if isinstance(v, dict):
        return "MAP"
    return "ANY"


def ok(value, max_rows: int = ROW_CAP, notifications=None, elapsed_ms=None, columns=None):
    """Wrap a result. A list of dicts becomes rows; anything else becomes one row {"result": value}."""
    if isinstance(value, list) and all(isinstance(r, dict) for r in value):
        rows = value
    else:
        rows = [{"result": value}]
    cols = columns or (list(rows[0].keys()) if rows else [])
    total = len(rows)
    cut = max_rows and total > max_rows
    rows = rows[:max_rows] if cut else rows
    env = {
        "columns": cols,
        "columnTypes": [_type(rows[0].get(c)) if rows else "ANY" for c in cols],
        "rows": rows,
        "truncated": bool(cut),
        "notifications": list(notifications or []),
        "timings": {"elapsed_ms": elapsed_ms} if elapsed_ms is not None else {},
    }
    if cut:
        env["rowCap"] = {"kept": max_rows, "total": total}
        env["notifications"].append(
            f"result truncated to {max_rows} rows (returned {total}); pass max_rows 0 for all rows, or return a smaller summary"
        )
    return env


def err(code: str, kind: str, message: str, hint: str = "", retryable: bool = False, **extra):
    e = {"code": code, "exit_code": EXIT[code], "kind": kind, "message": message, "retryable": retryable}
    if hint:
        e["hint"] = hint
    e.update(extra)
    return {"error": e}


def classify_exception(e: Exception) -> dict:
    """Map an engine or query exception to the error object, by Relate's classes."""
    m = str(e)
    low = m.lower()
    if "locked" in low:
        return err("conflict", "locked", m, "another process holds the store; wait for it to exit", False)
    if "write-write" in low or "conflict" in low:
        return err("conflict", "conflict", m, "run again in a fresh transaction", True)
    if "timed out" in low or "timeout" in low:
        return err("timeout", "execution", m, "bound the work with LIMIT, a narrower pattern or an aggregate")
    if "syntax" in low:
        return err("validation_error", "syntax", m, "fix the statement")
    if (
        "semantic" in low
        or "parameter" in low
        or "readonly" in low.replace("-", "").replace(" ", "")
        or "read-only" in low
    ):
        return err(
            "validation_error",
            "semantic",
            m,
            "fix the statement or its parameters; writes are refused on a read-only open",
        )
    hint = getattr(e, "hint", "")
    if hint:
        return err("validation_error", "argument", m, hint)
    return err("fatal_error", "internal", m, "read message")
