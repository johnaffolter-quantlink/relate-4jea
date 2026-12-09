"""Every MCP tool must dispatch to a callable and answer on the committed store (regression: schema tuples had replaced lambdas)."""

import inspect
import re

from sovctx import mcp_server as m
from sovctx.db import open_store

ARGS = {
    "sovctx_timeline": {"id": "Tex. Tax Code § 151.052"},
    "sovctx_as_of": {"id": "statute:C.R.S. § 14-10-115", "date": "2010-01-01"},
    "sovctx_resolve": {"text": "Tex. Tax Code 151.052"},
    "sovctx_qpp": {"id": "statute:Tex. Tax Code § 151.051"},
    "sovctx_nearby": {"lat": 30.27, "lon": -97.74, "km": 60},
    "sovctx_geoid": {"value": "48453"},
    "sovctx_events": {"start": "2020-01-01", "end": "2021-01-01"},
    "sovctx_forecast": {"id": "statute:Tex. Tax Code § 151.052", "months": 24},
    "sovctx_why": {"id": "opinion:cap:9488519"},
    "sovctx_dependents": {"id": "statute:Tex. Tax Code § 151.051"},
    "sovctx_agenda": {"domain": "law", "limit": 3},
    "sovctx_plan": {"agents": 2},
}
SKIP = m.WRITES | {"sovctx_decide", "sovctx_sim", "sovctx_cypher"}


def test_every_dispatch_entry_is_callable():
    src = inspect.getsource(m.call)
    assert not re.search(r'"sovctx_\w+":\s*\(\s*\n?\s*"', src), "schema tuple in dispatch table"


def test_core_read_tools_answer():
    with open_store(m.DEFAULT_DB) as conn:
        for name in sorted(set(m.CORE) - SKIP):
            out = m.call(conn, name, ARGS.get(name, {}))
            assert out is not None, name
