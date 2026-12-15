"""Compact a tool result before a model or an agent reads it: fewer bytes, same ids, same proof, and a note on what was cut.

    compact(result, max_rows=12, budget=3500) -> a JSON-safe value

Rules, all deterministic:
  - ids and the proof path (premises, path, rule, reading, verdict and the like) are kept whole, up to 200 premises;
  - every other list of row dicts keeps its first `max_rows` rows; `<key>_cut` says how many were left out and `more` says how
    to get them (call again with `full: true` on MCP, or ask the same tool from the CLI with `--mode json`);
  - null, empty-string and empty-list fields are dropped from rows; `columns` is dropped when the rows are dicts (the keys
    say the same);
  - a field with the same value in every kept row moves once into `<key>_same`, except ids and proof fields, which stay
    on every row;
  - other strings longer than 300 characters are cut, with a trailing "…" (an id or proof string is never cut);
  - the output is always valid JSON. If it is still over `budget` characters, rows are halved until it fits or one is left.
Nothing here changes what a tool computes; it only changes what goes over the wire.
"""

from __future__ import annotations

import json

KEEP = frozenset(
    {
        "id",
        "subject",
        "node",
        "event",
        "edge",
        "rule",
        "premises",
        "path",
        "proof",
        "fired_by",
        "reading",
        "verdict",
        "support",
        "statute",
        "decision",
        "ev",
    }
)
LONG = 300
PROOF_CAP = 200
MORE = "rows cut; for every row call again with full: true (MCP) or run the same tool with --mode json"


def _empty(v) -> bool:
    return v is None or v == "" or v == [] or v == {}


def _short(v):
    if isinstance(v, str) and len(v) > LONG:
        return v[: LONG - 1] + "…"
    return v


def _rowlist(v) -> bool:
    return isinstance(v, list) and len(v) > 0 and all(isinstance(x, dict) for x in v)


def _row(r: dict, max_rows: int) -> dict:
    """One row, cleaned. A list of rows inside a row keeps its shape (a list); it is capped unless it is proof."""
    out: dict = {}
    for k, v in r.items():
        if _empty(v):
            continue
        if _rowlist(v):
            cap = PROOF_CAP if k in KEEP else max_rows
            out[k] = [_row(x, max_rows) for x in v[:cap]]
            if len(v) > cap:
                out[f"{k}_cut"] = len(v) - cap
        else:
            out[k] = v if k in KEEP and isinstance(v, str) else _walk(v, max_rows)
    return out


def _rows(key: str, rows: list, max_rows: int, out: dict) -> list:
    kept = [_row(r, max_rows) for r in rows[:max_rows]]
    if len(rows) > max_rows:
        out[f"{key}_cut"] = len(rows) - max_rows
        out["more"] = MORE
    if len(kept) > 1:
        same = {
            k: v
            for k, v in kept[0].items()
            if k not in KEEP and not k.endswith("id") and all(k in r and r[k] == v for r in kept[1:])
        }
        if same:
            out[f"{key}_same"] = same
            kept = [{k: v for k, v in r.items() if k not in same} for r in kept]
    return kept


def _walk(v, max_rows: int):
    if isinstance(v, dict):
        out: dict = {}
        has_dict_rows = any(_rowlist(x) for x in v.values())
        for k, x in v.items():
            if _empty(x) or (k == "columns" and has_dict_rows):
                continue
            cap = PROOF_CAP if k in KEEP else max_rows  # the proof path is never cut
            if _rowlist(x):
                out[k] = _rows(k, x, cap, out)
            else:
                out[k] = x if k in KEEP and isinstance(x, str) else _walk(x, cap)
        return out
    if _rowlist(v):
        wrap: dict = {}
        rows = _rows("rows", v, max_rows, wrap)
        return {"rows": rows, **wrap} if wrap else rows
    if isinstance(v, list):
        return [_walk(x, max_rows) for x in v[:max_rows]] + (
            [f"… {len(v) - max_rows} more"] if len(v) > max_rows else []
        )
    return _short(v)


def compact(result, max_rows: int = 12, budget: int = 3500):
    """The compacted value. `budget` is in characters of compact JSON; rows halve until it fits or one row is left."""
    n = max(1, max_rows)
    while True:
        out = _walk(result, n)
        if n == 1 or len(dumps(out)) <= budget:
            return out
        n //= 2


def dumps(v) -> str:
    """Compact JSON: no spaces after separators, non-ASCII kept (a § is one character, not six)."""
    return json.dumps(v, default=str, separators=(",", ":"), ensure_ascii=False)
