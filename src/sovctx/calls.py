"""One wrapper for every model call: privacy switch, spend cap, spacing, retries, stop-after-N, and the log.

`guarded_post` is the only place that opens a connection to a model. See openspec/changes/simple-schedule/call-wrapper.md.
"""

from __future__ import annotations

import contextlib
import contextvars
import json
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

from . import reason as R

LOG = R.ROOT / "improve" / "model-calls.jsonl"
PRICES = R.ROOT / "ontology" / "model-prices.json"
BUDGETS = R.ROOT / "ontology" / "agent-budgets.json"
LOOPBACK = {"localhost", "127.0.0.1", "::1"}
RETRIES = 3
MAX_WAIT = 30.0
STOP_AFTER = 3
COOLDOWN = 60.0

_lock = threading.Lock()
_last_call: dict[str, float] = {}
_fails: dict[str, list] = {}  # host -> [consecutive failures, refuse-until]


# Who is spending: set once around a unit of work, read by every call inside it (see costs.py).
_ctx: contextvars.ContextVar[dict | None] = contextvars.ContextVar("sovctx_call_ctx", default=None)


def _cur() -> dict:
    return _ctx.get() or {}


@contextlib.contextmanager
def context(agent=None, run=None, purpose=None):
    """Tag every call made inside the block with an agent, a run id and a purpose. Nested blocks keep the outer run and
    record it as the parent, so a run reads as a tree. Yields the active tags."""
    outer = _cur()
    tags = {
        "agent": agent or outer.get("agent") or "unknown",
        "run": run or outer.get("run") or uuid.uuid4().hex[:8],
        "purpose": purpose or outer.get("purpose") or "",
        "parent": outer.get("span"),
        "span": uuid.uuid4().hex[:8],
    }
    tok = _ctx.set(tags)
    try:
        yield tags
    finally:
        _ctx.reset(tok)


def agent_budget(agent: str, table: dict | None = None) -> float | None:
    """Monthly USD cap for one agent from ontology/agent-budgets.json; None means only the global cap applies."""
    try:
        t = table if table is not None else json.loads(BUDGETS.read_text())
    except FileNotFoundError:
        return None
    v = t.get("agents", {}).get(agent, t.get("default"))
    return None if v is None else float(v)


def agent_spend(agent: str, log=None, now=None) -> float:
    log = log or LOG
    month = time.strftime("%Y-%m", now or time.gmtime())
    total = 0.0
    try:
        for line in open(log):
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if r.get("agent") == agent and str(r.get("at", "")).startswith(month):
                total += float(r.get("cost_usd") or 0)
    except FileNotFoundError:
        pass
    return total


def record_local(stage: str, ms: int, *, provider="local", model="", tokens_in=0, tokens_out=0, log=None) -> None:
    """Trace work that costs nothing (a rule, a forecast, a graph read) so every agent shows up in the cost view."""
    t = _cur()
    row = _row(stage, provider, model, "local", tokens_in, tokens_out, ms, 1, 0.0, False, True, "")
    row.update(_tags(t))
    log_call(row, log)


class CallError(RuntimeError):
    """A call that was refused or failed. `kind` is one of KINDS; `str(e)` is plain language."""

    def __init__(self, kind: str, text: str):
        super().__init__(text)
        self.kind = kind


KINDS = ("remote_refused", "cap", "rate_limit", "plan_needed", "offline", "bad_answer")
TEXT = {
    "remote_refused": "This would send text off your computer, and that is switched off. Turn it on only if you want that.",
    "cap": "This month's spending limit is reached, so the call was not made. Raise the limit to continue.",
    "rate_limit": "The provider is asking for a pause (too many requests). Try again in a minute.",
    "plan_needed": "The provider refused the key or the plan. Check the key and that the plan includes this model.",
    "offline": "The provider could not be reached. Check the connection, then try again.",
    "bad_answer": "The model answered in a way that could not be read. A person should look at this one.",
}


def explain_error(e: BaseException) -> dict:
    """Map any failure to one of six kinds with text a person can act on."""
    if isinstance(e, CallError):
        return {"kind": e.kind, "text": TEXT.get(e.kind, str(e))}
    if isinstance(e, urllib.error.HTTPError):
        k = "rate_limit" if e.code == 429 else "plan_needed" if e.code in (401, 402, 403) else "offline"
        return {"kind": k, "text": TEXT[k]}
    if isinstance(e, (urllib.error.URLError, TimeoutError, ConnectionError, OSError)):
        return {"kind": "offline", "text": TEXT["offline"]}
    return {"kind": "bad_answer", "text": TEXT["bad_answer"]}


def host_of(url: str) -> str:
    return urllib.parse.urlparse(url).hostname or ""


def is_local(url: str) -> bool:
    return host_of(url) in LOOPBACK


def remote_allowed(flag: bool = False) -> bool:
    """The one privacy switch: the caller's flag or SOVCTX_ALLOW_REMOTE=1."""
    return bool(flag) or os.environ.get("SOVCTX_ALLOW_REMOTE") == "1"


def cap_usd() -> float:
    try:
        return max(0.0, float(os.environ.get("SOVCTX_MONTHLY_CAP_USD", "0")))
    except ValueError:
        return 0.0


def price(provider: str, model: str, table: dict | None = None) -> tuple[float, float, bool]:
    """(usd per million in, per million out, estimated?). Unlisted models use the table's default and are estimated."""
    t = table if table is not None else json.loads(PRICES.read_text())
    row = t.get("models", {}).get(f"{provider}/{model}")
    if row:
        return float(row["in"]), float(row["out"]), False
    d = t["default"]
    return float(d["in"]), float(d["out"]), True


def cost(provider, model, tokens_in, tokens_out, local, table=None) -> tuple[float, bool]:
    if local:
        return 0.0, False
    pin, pout, est = price(provider, model, table)
    return (tokens_in * pin + tokens_out * pout) / 1_000_000, est


def month_spend(log=None, now=None) -> float:
    """Sum of cost_usd in the log for the current UTC month."""
    log = log or LOG
    month = time.strftime("%Y-%m", now or time.gmtime())
    total = 0.0
    try:
        for line in open(log):
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if str(r.get("at", "")).startswith(month):
                total += float(r.get("cost_usd") or 0)
    except FileNotFoundError:
        pass
    return total


def _usage(r: dict, fallback_in: int, fallback_out: int) -> tuple[int, int]:
    u = r.get("usage") or {}
    tin = u.get("input_tokens", u.get("prompt_tokens"))
    tout = u.get("output_tokens", u.get("completion_tokens"))
    return int(tin if tin is not None else fallback_in), int(tout if tout is not None else fallback_out)


def _retry_wait(e: urllib.error.HTTPError, attempt: int) -> float:
    ra = e.headers.get("Retry-After") if e.headers else None
    try:
        w = float(ra) if ra is not None else 2.0**attempt
    except ValueError:
        w = 2.0**attempt
    return min(max(w, 0.0), MAX_WAIT)


def log_call(row: dict, log=None) -> None:
    log = log or LOG
    log.parent.mkdir(exist_ok=True)
    with open(log, "a") as f:
        f.write(json.dumps(row) + "\n")


def guarded_post(
    url,
    body,
    headers,
    *,
    provider,
    model,
    stage="",
    timeout=30,
    allow_remote=False,
    min_interval=None,
    sleep=time.sleep,
    opener=urllib.request.urlopen,
    log=None,
    prices=None,
    now=time.monotonic,
):
    """POST one model call. Returns (parsed JSON, meta). Raises CallError for a refusal, urllib errors after retries."""
    host, local = host_of(url), is_local(url)
    raw = json.dumps(body).encode()
    if not local and not remote_allowed(allow_remote):
        raise CallError("remote_refused", TEXT["remote_refused"])
    est_in = len(raw) // 4 + 1
    est_out = int(body.get("max_tokens") or 512)
    if not local:
        est_cost, _ = cost(provider, model, est_in, est_out, False, prices)
        if month_spend(log) + est_cost > cap_usd():
            raise CallError("cap", TEXT["cap"])
        who = _cur().get("agent")
        ab = agent_budget(who) if who else None
        if ab is not None and agent_spend(who, log) + est_cost > ab:
            raise CallError("cap", TEXT["cap"])
    with _lock:
        fails, until = _fails.get(host, [0, 0.0])
        if until > now():
            raise CallError("offline", TEXT["offline"])
    gap = (0.0 if local else 0.5) if min_interval is None else min_interval
    attempts, t0, err, r = 0, now(), None, None
    while True:
        with _lock:
            wait = _last_call.get(host, -1e9) + gap - now()
            _last_call[host] = now() + max(wait, 0.0)
        if wait > 0:
            sleep(wait)
        attempts += 1
        try:
            req = urllib.request.Request(url, raw, {"Content-Type": "application/json", **headers})
            with opener(req, timeout=timeout) as resp:
                r = json.loads(resp.read())
            err = None
            break
        except urllib.error.HTTPError as e:
            err = e
            if e.code not in (429, 500, 502, 503, 504) or attempts > RETRIES:
                break
            sleep(_retry_wait(e, attempts))
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            err = e
            if attempts > RETRIES:
                break
            sleep(min(2.0**attempts, MAX_WAIT))
    ms = int((now() - t0) * 1000)
    if r is None:
        with _lock:
            n = _fails.get(host, [0, 0.0])[0] + 1
            _fails[host] = [n, now() + COOLDOWN if n >= STOP_AFTER else 0.0]
        e = explain_error(err)
        row = _row(stage, provider, model, host, est_in, 0, ms, attempts, 0.0, False, False, e["kind"])
        row.update(_tags(_cur()))
        log_call(row, log)
        raise err
    with _lock:
        _fails[host] = [0, 0.0]
    tin, tout = _usage(r, est_in, 0)
    c, est = cost(provider, model, tin, tout, local, prices)
    meta = {"tokens_in": tin, "tokens_out": tout, "ms": ms, "attempts": attempts, "cost_usd": c, "estimated": est}
    row = _row(stage, provider, model, host, tin, tout, ms, attempts, c, est, True, "")
    row.update(_tags(_cur()))
    log_call(row, log)
    return r, meta


def _tags(t: dict) -> dict:
    return {k: t.get(k) for k in ("agent", "run", "purpose", "span", "parent")} if t else {}


def _row(stage, provider, model, host, tin, tout, ms, attempts, c, est, ok, error):
    return {
        "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "stage": stage,
        "provider": provider,
        "model": model,
        "host": host,
        "tokens_in": tin,
        "tokens_out": tout,
        "ms": ms,
        "attempts": attempts,
        "cost_usd": round(c, 6),
        "estimated": est,
        "ok": ok,
        "error": error,
    }


def reset() -> None:
    """Forget pacing and failure state (tests)."""
    with _lock:
        _last_call.clear()
        _fails.clear()
