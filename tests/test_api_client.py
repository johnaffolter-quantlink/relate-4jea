"""One merged OpenAPI document and two generated clients, checked against the real server on the committed store."""

import importlib.util
import json
import shutil
import subprocess
import sys
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from sovctx import geo, serve, sources

jsonschema = pytest.importorskip("jsonschema")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import gen_api  # noqa: E402
import gen_client  # noqa: E402

SPEC = json.loads((ROOT / "openapi" / "sovctx.openapi.json").read_text())
OPS = {i["get"]["operationId"]: i["get"] for i in SPEC["paths"].values()}
SAMPLE = {
    "id": "statute:C.R.S. § 5-12-102",
    "y": "2000",
    "yi": 2000,
    "lat": 30.27,
    "lon": -97.74,
    "south": 30.0,
    "west": -98.0,
    "north": 31.0,
    "east": -97.0,
}
node = pytest.mark.skipif(shutil.which("node") is None or shutil.which("tsc") is None, reason="needs node and tsc")


@pytest.fixture(scope="module")
def port():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), None)
    p = srv.server_address[1]
    srv.RequestHandlerClass = serve.make_handler(str(ROOT / "store" / "sovctx.rl"), p, True)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield p
    srv.shutdown()


def client(port):
    spec = importlib.util.spec_from_file_location(
        "sovctx_client_under_test", ROOT / "sdk" / "python" / "sovctx_client.py"
    )
    m = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = m
    spec.loader.exec_module(m)
    return m, m.Client(f"http://127.0.0.1:{port}/api")


def args_for(op):
    out = {}
    for p in OPS[op].get("parameters", []):
        if p.get("required"):
            out[p["name"]] = SAMPLE[p["name"]]
    return out


def test_merged_spec_is_current_valid_and_has_every_operation_once():
    assert gen_api.OUT.read_text() == gen_api.render(), "run python3 tools/gen_api.py"
    geo_ops, src_ops = set(geo.VERBS), set(sources.sources())
    assert set(OPS) == geo_ops | src_ops and not geo_ops & src_ops and len(OPS) == len(SPEC["paths"])
    assert {o: OPS[o]["tags"] for o in OPS} == {**{o: ["geo"] for o in geo_ops}, **{o: ["source"] for o in src_ops}}
    assert all("mcp" in OPS[o]["x-sovctx-surfaces"] and "http" in OPS[o]["x-sovctx-surfaces"] for o in OPS)
    assert all(f"sovctx_{o}" in __import__("sovctx.mcp_server", fromlist=["TOOLS"]).TOOLS for o in OPS)


def test_merged_spec_validates_as_openapi_3_1():
    validate = pytest.importorskip("openapi_spec_validator").validate  # not a declared dev dependency, so optional here

    validate(SPEC)


def test_the_merge_refuses_a_clash(monkeypatch, tmp_path):
    bad = json.loads(gen_api.SOURCES.read_text())
    bad["components"]["schemas"]["Error"]["required"] = ["nothing"]
    f = tmp_path / "o.json"
    f.write_text(json.dumps(bad))
    monkeypatch.setattr(gen_api, "SOURCES", f)
    with pytest.raises(SystemExit, match="Error differs"):
        gen_api.merge()


def test_generated_clients_are_current():
    for path, text in gen_client.render().items():
        assert path.read_text() == text, f"{path.name} is stale: run python3 tools/gen_client.py"


def test_every_python_client_method_matches_the_spec_and_the_server(port):
    m, c = client(port)
    assert {n for n in dir(c) if not n.startswith("_") and n not in ("base_url", "timeout")} == set(OPS)
    for op in OPS:
        out = getattr(c, op)(**args_for(op))
        ok = OPS[op]["responses"]["200"]
        sch = (
            ok["content"]["application/json"]["schema"]
            if "content" in ok
            else SPEC["components"]["responses"][ok["$ref"].rsplit("/", 1)[1]]["content"]["application/json"]["schema"]
        )
        jsonschema.Draft202012Validator({**sch, "components": SPEC["components"]}).validate(out)


def test_optional_arguments_are_sent_and_refusals_carry_the_servers_words(port):
    m, c = client(port)
    wide = c.nearby(30.27, -97.74, km=60, level="county", limit=3)
    assert wide["limit"] == 3 and len(wide["rows"]) <= 3 and wide["rows"][0]["geoid"] == "48453"
    with pytest.raises(m.SovctxError) as e:
        c.nearby(130.0, 1.0)
    assert e.value.status == 400 and "above 90" in e.value.error and e.value.hint
    with pytest.raises(m.SovctxError) as e:
        m.Client(f"http://127.0.0.1:{port}/nope")._get("/get_headline", {})  # a route the server does not have
    assert e.value.status == 404


@node
def test_typescript_client_compiles_strictly_and_calls_the_server(port, tmp_path):
    ts = ROOT / "sdk" / "typescript" / "sovctx-client.ts"
    r = subprocess.run(
        ["tsc", "--noEmit", "--strict", "--target", "es2022", "--lib", "es2022,dom", str(ts)],
        capture_output=True,
        text=True,
    )
    assert r.returncode == 0, r.stdout + r.stderr
    script = tmp_path / "run.mts"
    script.write_text(f"""import {{ SovctxClient, SovctxError }} from '{ts}'
const c = new SovctxClient('http://127.0.0.1:{port}/api')
const near = await c.nearby({{ lat: 30.27, lon: -97.74, km: 60, limit: 3 }})
const dates = await c.getAmendDates()
let refused = ''
try {{ await c.nearby({{ lat: 130, lon: 1 }}) }} catch (e) {{ refused = e instanceof SovctxError ? e.status + ':' + e.error : 'wrong error' }}
console.log(JSON.stringify({{ geoid: near.rows[0].geoid, limit: near.limit, dated: /^\\d{{4}}-\\d{{2}}-\\d{{2}}$/.test(dates[0].at), refused }}))
""")
    r = subprocess.run(
        ["node", "--experimental-strip-types", "--no-warnings", str(script)], capture_output=True, text=True, timeout=60
    )
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout) == {"geoid": "48453", "limit": 3, "dated": True, "refused": "400:lat 130.0 above 90"}
