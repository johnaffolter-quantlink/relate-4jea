---
title: Plugins and packs (optional)
description: "Optional plugins and packs"
type: reference
status: stable
verified: 2026-12-10 on d7d0389
prerequisites:
  - docs/EXTEND.md
related:
  - docs/MAP.md
---
# Plugins and packs (optional)

The core app needs none of this. Plugins package one view, setting or tool with its own manifest, parts (slots, props, refs) and a plain-words description.

- Manifests: `plugins/manifests/*.json`. Packs (loadable alone or together): `plugins/packs/*.json`. Every part of the page, with its plain label: `plugins/parts.json`.
- Check: `python3 plugins/validate.py` and `pytest tests/test_plugins.py` (every element id in the page must have a described part).
- Guide page: serve the repo root and open `plugins/guide.html`.
- Embed one part: `<script type=module src=plugins/sovctx-plugin.js></script><sovctx-plugin id="view.review" src="plugins/packs/all.json" embed>`.
- Chrome extension (not verified in a real profile): `sh plugins/build_extension.sh dist/extension law`.
- Deploy tool: `sovctx deploy`, see [`DEPLOY.md`](DEPLOY.md).

See also: [MAP](MAP.md). Terms: [GLOSSARY](GLOSSARY.md).
