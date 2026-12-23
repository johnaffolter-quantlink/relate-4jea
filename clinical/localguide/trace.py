"""End-to-end tracing: every step the engine takes becomes a span with timing, its parent, the code
that ran, what it used and what it produced (as entity ids such as obs:12, rule:egfr_g3a,
fact:ckd_stage(G3a, A2), faq:staging). Spans nest through contextvars, so instrumented code needs
no tracer argument; with no active tracer every call is a no-op.

Entity id conventions: obs:<id> doc:<id> chunk:<id> faq:<id> topic:<id> cpm:<id> cpmnode:<cpm>/<node>
ref:<id> rule:<id> fact:<pred(args)> measure:<id> factor:<id> event:<id> decision:<id> alert:<rule>@obs:<id>
"""

from __future__ import annotations

import contextvars
import inspect
import itertools
import json
import time
from contextlib import contextmanager
from pathlib import Path

_tracer: contextvars.ContextVar = contextvars.ContextVar("lg_tracer", default=None)
_parent: contextvars.ContextVar = contextvars.ContextVar("lg_parent", default=None)
_ROOT = Path(__file__).resolve().parents[1]


def _safe(v, depth=0):
    if isinstance(v, (str, int, float, bool)) or v is None:
        return v if not isinstance(v, str) else v[:2000]
    if depth > 3:
        return str(v)[:200]
    if isinstance(v, dict):
        return {str(k): _safe(x, depth + 1) for k, x in list(v.items())[:60]}
    if isinstance(v, (list, tuple, set)):
        return [_safe(x, depth + 1) for x in list(v)[:100]]
    return str(v)[:500]


def _caller(skip: int = 3) -> str:
    for fr in inspect.stack()[skip : skip + 6]:
        p = Path(fr.filename).resolve()
        # generated code (a compiled rule) has a "<...>" name and no file to point at
        if not fr.filename.startswith("<") and p.name not in ("trace.py", "contextlib.py") and _ROOT in p.parents:
            return f"{p.relative_to(_ROOT)}:{fr.lineno} {fr.function}"
    return ""


class Tracer:
    def __init__(self, run: str = "run"):
        self.run, self.spans, self._ids = run, [], itertools.count(1)
        self._t0 = time.perf_counter_ns()
        self.started = time.strftime("%Y-%m-%dT%H:%M:%S%z")

    def _now(self) -> float:
        return round((time.perf_counter_ns() - self._t0) / 1000, 1)  # microseconds since start

    def open(self, kind, name, uses=(), produces=(), attrs=None, code=""):
        s = {
            "id": f"s{next(self._ids)}",
            "parent": _parent.get(),
            "kind": kind,
            "name": str(name)[:300],
            "t0": self._now(),
            "t1": None,
            "status": "ok",
            "error": None,
            "code": code,
            "uses": [str(u) for u in uses],
            "produces": [str(p) for p in produces],
            "attrs": _safe(attrs or {}),
        }
        self.spans.append(s)
        return s

    def close(self, s):
        s["t1"] = self._now()

    @contextmanager
    def active(self):
        tok = _tracer.set(self)
        try:
            yield self
        finally:
            _tracer.reset(tok)

    def to_list(self) -> list[dict]:
        return self.spans

    def persist(self, store) -> int:
        """Store spans in the Relate graph as :Span nodes (label maps to upper class Act)."""
        for s in self.spans:
            store.q(
                "CREATE (:Span {id:$id, run:$run, kind:$k, name:$n, t0:$t0, t1:$t1, status:$st, code:$c, "
                "uses:$u, produces:$p, attrs:$a})",
                id=f"{self.run}/{s['id']}",
                run=self.run,
                k=s["kind"],
                n=s["name"],
                t0=s["t0"],
                t1=s["t1"],
                st=s["status"],
                c=s["code"],
                u=s["uses"],
                p=s["produces"],
                a=json.dumps(s["attrs"]),
            )
        for s in self.spans:
            if s["parent"]:
                store.q(
                    "MATCH (c:Span {id:$c}) WITH c MATCH (p:Span {id:$p}) CREATE (c)-[:CHILD_OF]->(p)",
                    c=f"{self.run}/{s['id']}",
                    p=f"{self.run}/{s['parent']}",
                )
        obs = [(f"{self.run}/{s['id']}", int(u[4:])) for s in self.spans for u in s["uses"] if u.startswith("obs:")]
        for sid, oid in obs:
            store.q("MATCH (s:Span {id:$s}) WITH s MATCH (o:Observation {id:$o}) MERGE (s)-[:USED]->(o)", s=sid, o=oid)
        return len(self.spans)


class _Null:
    def __setitem__(self, k, v):
        pass

    def __getitem__(self, k):
        return None

    def get(self, k, d=None):
        return d


@contextmanager
def span(kind: str, name, uses=(), produces=(), **attrs):
    tr = _tracer.get()
    if tr is None:
        yield _Null()
        return
    s = tr.open(kind, name, uses, produces, attrs, _caller())
    tok = _parent.set(s["id"])
    try:
        yield s
    except Exception as e:
        s["status"], s["error"] = (
            ("refused" if type(e).__name__ in ("GovernanceError", "QueryRejected") else "error"),
            str(e)[:500],
        )
        raise
    finally:
        _parent.reset(tok)
        tr.close(s)


def event(kind: str, name, uses=(), produces=(), status: str = "ok", **attrs) -> None:
    tr = _tracer.get()
    if tr is None:
        return
    s = tr.open(kind, name, uses, produces, attrs, _caller())
    s["status"] = status
    tr.close(s)


def add(s, key: str, values) -> None:
    """Append ids to an open span's uses/produces (no-op without a tracer)."""
    if isinstance(s, dict):
        s[key].extend(str(v) for v in values)


def active() -> bool:
    return _tracer.get() is not None
