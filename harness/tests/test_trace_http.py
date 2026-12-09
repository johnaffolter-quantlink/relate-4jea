"""The page uses the existing native trace without enabling its save path."""

import hashlib
import json
import threading
import urllib.error
import urllib.parse
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from sovctx import serve


@pytest.fixture()
def api(db):
    server = ThreadingHTTPServer(("127.0.0.1", 0), None)
    port = server.server_address[1]
    server.RequestHandlerClass = serve.make_handler(str(db), port, read_only=True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{port}", db
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def request(base, params, headers=None):
    req = urllib.request.Request(base + "/api/trace?" + urllib.parse.urlencode(params), headers=headers or {})
    try:
        with urllib.request.urlopen(req) as response:
            return response.status, json.load(response)
    except urllib.error.HTTPError as error:
        return error.code, json.load(error)


def test_real_trace_is_read_only_and_has_actual_gates(api):
    base, db = api
    before = hashlib.sha256(db.read_bytes()).hexdigest()
    code, result = request(base, {"question": "Is Williams v. Lara still good law?"})
    assert code == 200 and result["source"] == "local-backend"
    trace = result["trace"]
    assert trace["schema"] == "sovctx-answer-trace/0.1"
    assert trace["verdict"] == "answer" and len(trace["gates"]) == 7
    assert all(gate["passed"] for gate in trace["gates"].values())
    assert len(trace["steps"]) == 9 and trace["touched"]
    assert "not a clean test" in trace["calibration"]["checked_on"]
    assert hashlib.sha256(db.read_bytes()).hexdigest() == before


@pytest.mark.parametrize(
    "params", [{}, {"question": " "}, {"question": "a" * 2001}, {"question": "hello", "save": "true"}]
)
def test_trace_refuses_invalid_or_extra_inputs(api, params):
    code, result = request(api[0], params)
    assert code == 400 and result["hint"]


def test_trace_keeps_advice_and_missing_identity_honest(api):
    assert request(api[0], {"question": "Should I sue my landlord?"})[1]["trace"]["verdict"] == "out_of_scope"
    assert request(api[0], {"question": "What about it?"})[1]["trace"]["verdict"] == "ask_back"
    assert request(api[0], {"question": "What changed in Cal. Penal Code 339?"})[1]["trace"]["verdict"] == "ask_back"
    assert request(api[0], {"question": "hello"}, {"Origin": "https://bad.example.org"})[0] == 403


def test_get_connection_enforces_read_only(api, monkeypatch):
    base, db = api
    before = db.read_bytes()
    monkeypatch.setitem(serve.GET, "trace", lambda c, a: c.execute("CREATE (:Note {id: 'note:forbidden'})").fetchall())
    code, result = request(base, {"question": "write probe"})
    assert code == 500 and result["error"] == "internal error"
    assert db.read_bytes() == before
