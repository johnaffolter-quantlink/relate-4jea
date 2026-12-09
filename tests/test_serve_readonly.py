"""The page server mirrors `relate serve` defaults: loopback only, and --read-only refuses writes."""

import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

from sovctx import serve


def _start(read_only):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), None)
    port = srv.server_address[1]
    srv.RequestHandlerClass = serve.make_handler("unused.rl", port, read_only)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, port


def _post(port, name):
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}/api/{name}",
        data=b"{}",
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        return e.code, json.load(e)


def test_read_only_refuses_writes_in_plain_words():
    srv, port = _start(True)
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/ping") as r:
            assert json.load(r)["writable"] is False
        for name in [n for n in serve.POST if n != "chat"]:
            code, body = _post(port, name)
            assert code == 403, name
            assert "read-only" in body["error"] and body["hint"]
    finally:
        srv.shutdown()


def test_default_is_writable_and_loopback():
    srv, port = _start(False)
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/ping") as r:
            assert json.load(r)["writable"] is True
    finally:
        srv.shutdown()
    src = serve.__file__
    assert '("127.0.0.1", port)' in open(src).read()
