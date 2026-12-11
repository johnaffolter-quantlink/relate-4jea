"""The plugin registry: one core, everything else an example of using it.

A plugin is one JSON manifest in plugins/manifests/<id>.json (schema sovctx-plugin/0.1). The fields that place it are:

- ``kind``: view, lens or tool.
- ``tier``: ``core`` for the guided check and the graph it reads; ``example`` for every other view, lens or tool.
- ``code``: the repo paths that implement it, so a reader can find (or remove) a plugin in one place.

To add one: write the manifest, keep its code under the paths it lists, list its id in ``plugins/packs/all.json``
(the guide and the browser extension show what a pack lists), and run ``python3 plugins/validate.py``.
"""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MANIFESTS = ROOT / "plugins" / "manifests"


def load(root=MANIFESTS):
    """Every manifest, core first, then examples, each group by id."""
    ms = [json.loads(f.read_text()) for f in sorted(Path(root).glob("*.json"))]
    return sorted(ms, key=lambda m: (m.get("tier") != "core", m["id"]))


def rows(root=MANIFESTS):
    """One short row per plugin, for the CLI table."""
    return [
        {
            "tier": m.get("tier", "?"),
            "id": m["id"],
            "kind": m["kind"],
            "title": m["title"],
            "what": m["summary"],
            "code": ", ".join(m.get("code", [])),
        }
        for m in load(root)
    ]
