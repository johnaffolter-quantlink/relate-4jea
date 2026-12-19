"""Local web interface: serves the explorer page and a small JSON API over the same functions the CLI and MCP server use.

Run: python3 -m sovctx.serve [--port 8765] [--db store/sovctx.rl] [--read-only]. Binds 127.0.0.1 only.
--read-only (or SOVCTX_READ_ONLY=1) refuses Confirm / Dismiss and other writes, the same default `relate serve --read-only` gives judges. Writes (review, claim, decide) need a JSON body and
an allowed Host header (blocks DNS-rebinding) and, when present, a same-origin Origin header (blocks cross-site posts).
The page detects /api/ping and then shows Confirm / Dismiss buttons in the Why tab; opened from a file it stays read-only.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import agent, coord
from . import decide as dc
from . import queries as q
from . import reason as R
from . import render as rd
from .db import open_store
from .fork import working_db

ROOT = Path(__file__).resolve().parents[2]
PAGE = ROOT / "explorer" / "standalone.html"

GET = {
    "trace": lambda c, a: _answer_trace(c, a),
    "agenda": lambda c, a: R.agenda(c, a.get("domain"), _limit(a, 50)),
    "triage": lambda c, a: R.triage(c, a.get("domain"), _limit(a, 30)),
    "why": lambda c, a: R.explain(c, a["id"]),
    "brief": lambda c, a: R.brief(c, a.get("domain")),
    "derive": lambda c, a: R.summarize(c, a.get("domain")),
    "audit": lambda c, a: R.audit(c),
    "leases": lambda c, a: coord.leases(c),
    "conflicts": lambda c, a: coord.conflicts(c),
    "plan": lambda c, a: coord.plan(c, a.get("agents", "agent-1,agent-2,agent-3").split(","), a.get("domain")),
    "render": lambda c, a: rd.render(
        c, a.get("kind", "brief"), a.get("id"), a.get("domain"), a.get("agents", "agent-1,agent-2").split(",")
    ),
}


def _answer_trace(conn, args):
    """The existing answer trace, read-only and without its optional save path."""
    text = args.get("question", "")
    if set(args) - {"question"} or not isinstance(text, str) or not 1 <= len(text.strip()) <= 2000:
        raise q.QueryError("pass one question of 1 to 2000 characters", "only the question field is accepted")
    harness = str(ROOT / "harness" / "src")
    if harness not in sys.path:
        sys.path.insert(0, harness)
    from sovharness import answer_trace

    return {"source": "local-backend", "trace": answer_trace.build(conn, text.strip())}


_SOURCES: dict | None = None


def sources() -> dict:
    """The generated data sources as {operationId: (cypher, params, limit)}. The route list and the parameter types come from
    ontology/openapi.json, the file a client is given, so the server cannot serve what the spec does not declare."""
    global _SOURCES
    if _SOURCES is None:
        spec = json.loads((ROOT / "ontology" / "openapi.json").read_text())
        cy = {b["id"]: b for b in json.loads((ROOT / "ontology" / "ui-bindings.json").read_text())["queries"]}
        by_op = {s["operationId"]: s["id"] for s in json.loads((ROOT / "ontology" / "sources.json").read_text())["sources"]}
        out = {}
        for path, item in spec["paths"].items():
            op = item["get"]
            b = cy[by_op[op["operationId"]]]
            out[op["operationId"]] = (b["cypher"], {p["name"]: p["schema"]["type"] for p in op["parameters"]}, b["limit"])
        _SOURCES = out
    return _SOURCES


def run_source(conn, op, a):
    """Run one declared source with its declared parameters. Missing, unknown or mistyped parameters are refused before anything runs."""
    cypher, types, limit = sources()[op]
    extra = sorted(set(a) - set(types))
    if extra:
        raise q.QueryError(f"unknown parameter {extra[0]}", "declared: " + (", ".join(types) or "none"))
    params = {}
    for name, kind in types.items():
        if name not in a:
            raise q.QueryError(f"missing parameter {name}", f"{op} needs {', '.join(types)}")
        try:
            params[name] = int(a[name]) if kind == "integer" else a[name]
        except ValueError:
            raise q.QueryError(f"{name} must be a whole number", "pass digits only") from None
    return q.run(conn, cypher, params, limit)["rows"]


def _limit(a, default):
    try:
        return max(1, min(int(a.get("limit", default)), 500))
    except (TypeError, ValueError):
        raise q.QueryError("limit must be a whole number", "pass 1 to 500") from None


WEB_AUTHOR = "web-user"
REMOTE_OK = os.environ.get("SOVCTX_ALLOW_REMOTE") == "1"
MAX_BODY = 65536
POST = {
    "chat": lambda c, b: agent.chat(c, b.get("text"), b.get("tool"), b.get("args"), b.get("history")),
    "review": lambda c, b: R.review(
        c,
        b["id"],
        b["verdict"],
        b["reason"],
        WEB_AUTHOR,
        b.get("derivation"),  # the client never names the author
    ),
    "claim": lambda c, b: coord.claim(
        c, b["agent"], b["id"], b.get("kind", "review"), b.get("intent", ""), int(b.get("ttl_min", 60))
    ),
    "release": lambda c, b: coord.release(c, b["lease"], b.get("outcome", "done")),
    "decide": lambda c, b: dc.decide(
        c,
        b["id"],
        ("rules", "openai") if REMOTE_OK else ("rules",),  # remote proofs are an operator choice, never a request field
        REMOTE_OK,
        not b.get("dry_run", False),
    ),
}


def make_handler(db, port, read_only=False):
    hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, body, ctype="application/json"):
            data = body if isinstance(body, bytes) else json.dumps(body, default=str).encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def _guard(self):
            if self.headers.get("Host") not in hosts:
                self._send(403, {"error": "bad Host header", "hint": f"use http://127.0.0.1:{port}"})
                return False
            o = self.headers.get("Origin")
            if o and urllib.parse.urlparse(o).netloc not in hosts:
                self._send(403, {"error": "cross-origin request refused", "hint": "call the API from the served page"})
                return False
            return True

        def _run(self, fn, arg, write=False):
            try:
                with open_store(working_db(db, "web", write), read_only=not write) as conn:
                    return self._send(200, fn(conn, arg))
            except q.QueryError as e:
                self._send(400, {"error": str(e), "hint": e.hint})
            except KeyError as e:
                self._send(400, {"error": f"missing {e}", "hint": "see /api/ping for routes"})
            except Exception as e:
                print(f"sovctx serve: {type(e).__name__}: {e}", file=sys.stderr, flush=True)
                self._send(
                    500,
                    {
                        "error": "internal error",
                        "hint": "check the store path and arguments; details are in the server log",
                    },
                )

        def do_GET(self):
            if not self._guard():
                return
            u = urllib.parse.urlparse(self.path)
            a = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}
            if u.path in ("/", "/index.html"):
                return self._send(200, PAGE.read_bytes(), "text/html; charset=utf-8")
            if u.path == "/api/ping":
                return self._send(
                    200, {"ok": True, "get": sorted(GET), "post": sorted(POST), "sources": sorted(sources()), "writable": not read_only}
                )
            if u.path == "/api/demo":
                from . import cli, cookbookapi, usecases

                lens = a.get("lens", "law")
                if lens not in cli.LENS_DOMAINS and lens != "all":
                    return self._send(
                        400, {"error": f"unknown lens {lens!r}", "hint": "law, finance, health, geo, agents, all"}
                    )
                out = []
                if lens != "agents":
                    only = (
                        None if lens == "all" else [x[0] for x in usecases.USE_CASES if x[1] in cli.LENS_DOMAINS[lens]]
                    )
                    out = usecases.run(db, only=only, quiet=True) if lens == "all" or only else []
                if lens in ("all", "agents"):
                    d = cookbookapi.demo()
                    out.append(
                        {
                            "id": "agents",
                            "domain": "agents",
                            "question": d["story"],
                            "command": "sovctx demo agents",
                            "ok": d["ok"],
                            "answer": "; ".join(f"{k}: {'ok' if v else 'FAIL'}" for k, v in d["checks"].items()),
                        }
                    )
                return self._send(200, {"lens": lens, "cases": out})
            if u.path == "/api/demo/agents":
                f = ROOT / "harness" / "bench" / "results" / "two_agent.md"
                if not f.exists():
                    return self._send(404, {"error": "no saved run", "hint": "run `make demo-agents`"})
                return self._send(200, {"markdown": f.read_text(), "source": "harness/bench/results/two_agent.md"})
            if u.path == "/api/chat/status":
                return self._run(lambda c, a: agent.status(c), {})
            name = u.path.removeprefix("/api/")
            if name in GET:
                return self._run(GET[name], a)
            if name in sources():
                return self._run(lambda c, args: run_source(c, name, args), a)
            self._send(404, {"error": "not found", "hint": "/api/ping lists routes"})

        def do_POST(self):
            if not self._guard():
                return
            name = urllib.parse.urlparse(self.path).path.removeprefix("/api/")
            if name not in POST:
                return self._send(404, {"error": "not found", "hint": "/api/ping lists routes"})
            if (self.headers.get("Content-Type") or "").split(";")[0].strip().lower() != "application/json":
                return self._send(
                    415,
                    {
                        "error": "send application/json",
                        "hint": "browsers cannot make cross-site JSON posts without CORS",
                    },
                )
            try:
                n = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                n = -1
            if not 0 <= n <= MAX_BODY:
                return self._send(413, {"error": "bad or too large body", "hint": "limit 64 KiB"})
            try:
                body = json.loads(self.rfile.read(n) or b"{}")
            except ValueError:
                return self._send(400, {"error": "invalid JSON", "hint": "send an object"})
            write = name != "chat"
            if write and read_only:
                return self._send(
                    403,
                    {
                        "error": "this server is read-only, so nothing was saved",
                        "hint": "restart without --read-only to confirm or dismiss flags",
                    },
                )
            self._run(POST[name], body, write)

    return H


def serve(db, port=8765, read_only=False):
    srv = ThreadingHTTPServer(("127.0.0.1", port), make_handler(db, port, read_only))
    mode = "read-only" if read_only else "writes go to store/work/"
    print(f"sovctx on http://127.0.0.1:{port}  (store {db}, {mode})", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--db", default=str(ROOT / "store" / "sovctx.rl"))
    ap.add_argument("--read-only", action="store_true", default=os.environ.get("SOVCTX_READ_ONLY") == "1")
    a = ap.parse_args()
    serve(a.db, a.port, a.read_only)
