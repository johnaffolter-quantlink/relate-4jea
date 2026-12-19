"""The one call wrapper: refusal, spend cap, retries, stop-after-N, cost maths, log shape, error map."""

import io
import json
import urllib.error

import pytest

from sovctx import calls


class Resp:
    def __init__(self, body):
        self.b = json.dumps(body).encode()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return self.b


def http(code, retry_after=None):
    h = {"Retry-After": retry_after} if retry_after else {}
    return urllib.error.HTTPError("u", code, "x", h, io.BytesIO(b""))


def opener(*steps):
    seq = list(steps)
    seen = []

    def f(req, timeout=0):
        seen.append(req)
        s = seq.pop(0)
        if isinstance(s, BaseException):
            raise s
        return Resp(s)

    f.seen = seen
    return f


OK = {"usage": {"prompt_tokens": 1000, "completion_tokens": 200}}
REMOTE = "https://api.example.com/v1/chat/completions"
LOCAL = "http://127.0.0.1:11434/v1/chat/completions"
TABLE = {"default": {"in": 3.0, "out": 15.0}, "models": {"p/m": {"in": 1.0, "out": 5.0}}}


@pytest.fixture(autouse=True)
def clean(monkeypatch, tmp_path):
    calls.reset()
    for k in ("SOVCTX_ALLOW_REMOTE", "SOVCTX_MONTHLY_CAP_USD"):
        monkeypatch.delenv(k, raising=False)
    return tmp_path / "calls.jsonl"


def post(url, op, log, **kw):
    kw.setdefault("sleep", lambda s: kw.setdefault("slept", []).append(s))
    return calls.guarded_post(
        url, {"max_tokens": 100}, {}, provider="p", model="m", opener=op, log=log, prices=TABLE, min_interval=0, **kw
    )


def test_remote_is_refused_without_the_switch_and_nothing_is_sent(clean):
    op = opener(OK)
    with pytest.raises(calls.CallError) as e:
        post(REMOTE, op, clean)
    assert e.value.kind == "remote_refused" and not op.seen


def test_default_cap_is_zero_so_remote_stops_even_when_allowed(clean):
    op = opener(OK)
    with pytest.raises(calls.CallError) as e:
        post(REMOTE, op, clean, allow_remote=True)
    assert e.value.kind == "cap" and not op.seen


def test_local_is_free_and_never_capped(clean):
    r, meta = post(LOCAL, opener(OK), clean)
    assert meta["cost_usd"] == 0 and meta["tokens_in"] == 1000


def test_cost_uses_listed_price_and_marks_default_as_estimated():
    assert calls.cost("p", "m", 1000, 200, False, TABLE) == pytest.approx((0.001 + 0.001, False))
    assert calls.cost("p", "other", 1_000_000, 0, False, TABLE) == (3.0, True)
    assert calls.cost("p", "m", 10**9, 10**9, True, TABLE) == (0.0, False)


def test_remote_call_inside_the_cap_is_logged_with_cost(clean, monkeypatch):
    monkeypatch.setenv("SOVCTX_MONTHLY_CAP_USD", "1")
    r, meta = post(REMOTE, opener(OK), clean, allow_remote=True)
    row = json.loads(clean.read_text())
    assert row["cost_usd"] == pytest.approx(0.002) and row["ok"] is True and row["host"] == "api.example.com"
    assert {"tokens_in", "tokens_out", "ms", "attempts", "provider", "model", "estimated"} <= set(row)
    assert calls.month_spend(clean) == pytest.approx(0.002)


def test_spend_so_far_counts_against_the_cap(clean, monkeypatch):
    monkeypatch.setenv("SOVCTX_MONTHLY_CAP_USD", "0.01")
    calls.log_call(
        {"at": __import__("time").strftime("%Y-%m-%dT00:00:00Z", __import__("time").gmtime()), "cost_usd": 0.0099},
        clean,
    )
    with pytest.raises(calls.CallError) as e:
        post(REMOTE, opener(OK), clean, allow_remote=True)
    assert e.value.kind == "cap"


def test_last_months_spend_does_not_count(clean):
    calls.log_call({"at": "2020-01-01T00:00:00Z", "cost_usd": 99}, clean)
    assert calls.month_spend(clean) == 0


def test_429_waits_for_retry_after_then_succeeds(clean):
    slept = []
    r, meta = calls.guarded_post(
        LOCAL,
        {},
        {},
        provider="p",
        model="m",
        opener=opener(http(429, "7"), OK),
        log=clean,
        prices=TABLE,
        min_interval=0,
        sleep=slept.append,
    )
    assert meta["attempts"] == 2 and 7.0 in slept


def test_wait_is_capped_and_gives_up_after_the_retries(clean):
    slept = []
    op = opener(*[http(503, "9999")] * 4)
    with pytest.raises(urllib.error.HTTPError):
        calls.guarded_post(
            LOCAL,
            {},
            {},
            provider="p",
            model="m",
            opener=op,
            log=clean,
            prices=TABLE,
            min_interval=0,
            sleep=slept.append,
        )
    assert len(op.seen) == calls.RETRIES + 1 and max(slept) == calls.MAX_WAIT


def test_a_refused_key_fails_at_once_without_retry(clean):
    op = opener(http(401), OK)
    with pytest.raises(urllib.error.HTTPError):
        post(LOCAL, op, clean)
    assert len(op.seen) == 1
    assert json.loads(clean.read_text())["error"] == "plan_needed"


def test_three_failures_in_a_row_stop_that_host(clean):
    for _ in range(calls.STOP_AFTER):
        with pytest.raises(urllib.error.HTTPError):
            post(LOCAL, opener(http(400)), clean)
    op = opener(OK)
    with pytest.raises(calls.CallError) as e:
        post(LOCAL, op, clean)
    assert e.value.kind == "offline" and not op.seen


def test_one_success_resets_the_count(clean):
    for _ in range(calls.STOP_AFTER - 1):
        with pytest.raises(urllib.error.HTTPError):
            post(LOCAL, opener(http(400)), clean)
    post(LOCAL, opener(OK), clean)
    with pytest.raises(urllib.error.HTTPError):
        post(LOCAL, opener(http(400)), clean)
    post(LOCAL, opener(OK), clean)


def test_errors_map_to_six_plain_kinds():
    assert calls.explain_error(http(429))["kind"] == "rate_limit"
    assert calls.explain_error(http(402))["kind"] == "plan_needed"
    assert calls.explain_error(urllib.error.URLError("x"))["kind"] == "offline"
    assert calls.explain_error(ValueError("no JSON"))["kind"] == "bad_answer"
    assert calls.explain_error(calls.CallError("cap", ""))["kind"] == "cap"
    assert set(calls.KINDS) == set(calls.TEXT)
    assert all("HTTP" not in t and "429" not in t for t in calls.TEXT.values())
