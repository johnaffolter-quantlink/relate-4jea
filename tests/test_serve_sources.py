"""The generated sources are served from the spec that describes them: same routes, same parameter types, same row shapes."""

import json
import threading
import urllib.error
import urllib.parse
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from sovctx import queries as q
from sovctx import serve
from sovctx.db import open_store

jsonschema = pytest.importorskip("jsonschema")
ROOT = Path(__file__).resolve().parents[1]
API = json.loads((ROOT / "ontology" / "openapi.json").read_text())
SAMPLE = {"id": "statute:C.R.S. § 5-12-102", "y": "2000", "yi": "2000"}


@pytest.fixture(scope="module")
def port():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), None)
    p = srv.server_address[1]
    srv.RequestHandlerClass = serve.make_handler(str(ROOT / "store" / "sovctx.rl"), p, True)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield p
    srv.shutdown()


def get(port, op, **params):
    url = f"http://127.0.0.1:{port}/api/{op}" + ("?" + urllib.parse.urlencode(params) if params else "")
    try:
        with urllib.request.urlopen(url) as r:
            return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        return e.code, json.load(e)


def ops():
    return [(i["get"]["operationId"], [p["name"] for p in i["get"]["parameters"]]) for i in API["paths"].values()]


def validator(schema):
    return jsonschema.Draft202012Validator({**schema, "components": API["components"]})


def test_the_server_serves_exactly_the_operations_the_spec_declares(port):
    assert set(serve.sources()) == {o for o, _ in ops()}
    with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/ping") as r:
        assert json.load(r)["sources"] == sorted(o for o, _ in ops())
    assert API["servers"][0]["url"].endswith(":8765/api")


@pytest.mark.parametrize("op,names", ops())
def test_each_response_matches_its_declared_schema_and_the_query_run_directly(port, op, names):
    code, rows = get(port, op, **{n: SAMPLE[n] for n in names})
    assert code == 200
    schema = next(
        i["get"]["responses"]["200"]["content"]["application/json"]["schema"]
        for i in API["paths"].values()
        if i["get"]["operationId"] == op
    )
    validator(schema).validate(rows)
    assert len(rows) <= schema["maxItems"]
    cypher, types, limit = serve.sources()[op]
    with open_store(ROOT / "store" / "sovctx.rl", read_only=True) as c:
        direct = q.run(c, cypher, {n: (int(SAMPLE[n]) if types[n] == "integer" else SAMPLE[n]) for n in names}, limit)[
            "rows"
        ]
    assert rows == json.loads(json.dumps(direct, default=str))


def test_a_refused_call_has_the_declared_error_shape(port):
    err = API["components"]["schemas"]["Error"]
    param_ops = [(o, n) for o, n in ops() if n]
    assert param_ops
    op, names = param_ops[0]
    for code, body in (get(port, op), get(port, op, **{**{n: SAMPLE[n] for n in names}, "nope": "1"})):
        assert code == 400
        jsonschema.validate(body, err)
    typed = next(((o, n) for o, n in ops() if any(serve.sources()[o][1][x] == "integer" for x in n)), None)
    assert typed, "no integer parameter is declared"
    o, n = typed
    code, body = get(port, o, **{x: "abc" if serve.sources()[o][1][x] == "integer" else SAMPLE[x] for x in n})
    assert code == 400 and "whole number" in body["error"]
    assert get(port, "get_not_declared")[0] == 404
