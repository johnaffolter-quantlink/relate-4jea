"""Validate plugin manifests and packs. Usage: python3 plugins/validate.py [dir]. Exit 1 on any problem."""

import json
import sys
from pathlib import Path

DOMAINS = {"law", "finance", "health"}
KINDS = {"view", "lens", "tool"}
TIERS = {"core", "example"}  # core: the guided check and its graph; example: every other way to use them


def validate(root: Path, catalog: Path | None = None) -> list[str]:
    errs: list[str] = []
    ui = set(json.loads(catalog.read_text())["components"]) if catalog and catalog.exists() else None
    ids = set()
    for f in sorted((root / "manifests").glob("*.json")):
        m = json.loads(f.read_text())

        def e(s, filename=f.name):
            errs.append(f"{filename}: {s}")

        if m.get("schema") != "sovctx-plugin/0.1":
            e("schema")
        for k in ("id", "title", "icon", "summary", "entry", "walkthrough", "disclaimer", "domains", "runs"):
            if k not in m:
                e(f"missing {k}")
        if m.get("id") != f.stem:
            e("id must equal file name")
        if m.get("kind") not in KINDS:
            e("kind")
        if m.get("tier") not in TIERS:
            e("tier must be core or example")
        for c in m.get("code", []):
            if not (root.parent / c).exists():
                e(f"code path missing: {c}")
        ids.add(m.get("id"))
        doms = set(m.get("domains", []))
        if not doms <= DOMAINS:
            e("unknown domain")
        if doms - set(m.get("disclaimer", [])):
            e("domain without required disclaimer")
        if not m.get("walkthrough"):
            e("empty walkthrough")
        for s in m.get("walkthrough", []):
            if not s.get("say"):
                e("step without text")
        if ui is not None:
            bad = set(m.get("needs", {}).get("ui", [])) - ui
            if bad:
                e(f"ui not in ui-catalog: {sorted(bad)}")
    for f in sorted((root / "packs").glob("*.json")):
        p = json.loads(f.read_text())
        for i in p.get("plugins", []):
            if i not in ids:
                errs.append(f"{f.name}: unknown plugin {i}")
    return errs


if __name__ == "__main__":
    root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parent
    errs = validate(root, root.parent / "ontology" / "ui-catalog.json")
    print("\n".join(errs) or "plugins ok")
    sys.exit(1 if errs else 0)
