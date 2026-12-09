"""Local web interface: serves the explorer page and a small JSON API over the same functions the CLI and MCP server use.

Run: python3 -m sovctx.serve [--port 8765] [--db store/sovctx.rl]. Binds 127.0.0.1 only. Writes (review, claim, decide) need a JSON body and
an allowed Host header (blocks DNS-rebinding) and, when present, a same-origin Origin header (blocks cross-site posts).
The page detects /api/ping and then shows Confirm / Dismiss buttons in the Why tab; opened from a file it stays read-only.
"""

from __future__ import annotations

import argparse
import json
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
    "agenda": lambda c, a: R.agenda(c, a.get("domain"), int(a.get("limit", 50))),
    "triage": lambda c, a: R.triage(c, a.get("domain"), int(a.get("limit", 30))),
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
POST = {
    "chat": lambda c, b: agent.chat(c, b.get("text"), b.get("tool"), b.get("args"), b.get("history")),
    "review": lambda c, b: R.review(
        c, b["id"], b["verdict"], b["reason"], b.get("author", "web-user"), b.get("derivation")
    ),
    "claim": lambda c, b: coord.claim(
        c, b["agent"], b["id"], b.get("kind", "review"), b.get("intent", ""), int(b.get("ttl_min", 60))
    ),
    "release": lambda c, b: coord.release(c, b["lease"], b.get("outcome", "done")),
    "decide": lambda c, b: dc.decide(
        c,
        b["id"],
        tuple(b.get("stages", "rules,openai").split(",")),
        bool(b.get("allow_remote", False)),
        not b.get("dry_run", False),
    ),
}


def make_handler(db, port):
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
                with open_store(working_db(db, "web", write)) as conn:
                    return self._send(200, fn(conn, arg))
            except q.QueryError as e:
                self._send(400, {"error": str(e), "hint": e.hint})
            except KeyError as e:
                self._send(400, {"error": f"missing {e}", "hint": "see /api/ping for routes"})
            except Exception as e:
                self._send(500, {"error": str(e)[:300], "hint": "check the store path and arguments"})

        def do_GET(self):
            if not self._guard():
                return
            u = urllib.parse.urlparse(self.path)
            a = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}
            if u.path in ("/", "/index.html"):
                return self._send(200, PAGE.read_bytes(), "text/html; charset=utf-8")
            if u.path == "/api/ping":
                return self._send(200, {"ok": True, "get": sorted(GET), "post": sorted(POST), "writable": True})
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
            self._send(404, {"error": "not found", "hint": "/api/ping lists routes"})

        def do_POST(self):
            if not self._guard():
                return
            name = urllib.parse.urlparse(self.path).path.removeprefix("/api/")
            if name not in POST:
                return self._send(404, {"error": "not found", "hint": "/api/ping lists routes"})
            if "json" not in (self.headers.get("Content-Type") or ""):
                return self._send(
                    415,
                    {
                        "error": "send application/json",
                        "hint": "browsers cannot make cross-site JSON posts without CORS",
                    },
                )
            n = int(self.headers.get("Content-Length") or 0)
            if n > 65536:
                return self._send(413, {"error": "body too large", "hint": "limit 64 KiB"})
            try:
                body = json.loads(self.rfile.read(n) or b"{}")
            except ValueError:
                return self._send(400, {"error": "invalid JSON", "hint": "send an object"})
            self._run(POST[name], body, name != "chat")

    return H


def serve(db, port=8765):
    srv = ThreadingHTTPServer(("127.0.0.1", port), make_handler(db, port))
    print(f"sovctx on http://127.0.0.1:{port}  (store {db})", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--db", default=str(ROOT / "store" / "sovctx.rl"))
    a = ap.parse_args()
    serve(a.db, a.port)
