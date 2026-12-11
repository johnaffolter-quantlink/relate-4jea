"""Write the MCP tool contracts (name, description, inputSchema) to docs/contracts/mcp-tools.json.

tests/test_contracts.py fails when this file and `sovctx.mcp_server.TOOLS` disagree, so a tool change shows up in review.
    python tools/export_contracts.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "src"))
OUT = REPO / "docs" / "contracts" / "mcp-tools.json"


def render() -> str:
    from sovctx import mcp_server as m

    tools = {
        n: {
            "description": d,
            "inputSchema": {"type": "object", "properties": p, "required": r},
            "core": n in m.CORE,
            "writes": n in m.WRITES,
        }
        for n, (d, p, r) in sorted(m.TOOLS.items())
    }
    return json.dumps(tools, indent=1, sort_keys=True) + "\n"


if __name__ == "__main__":
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(render(), encoding="utf-8", newline="\n")
    print(f"wrote {OUT}")
