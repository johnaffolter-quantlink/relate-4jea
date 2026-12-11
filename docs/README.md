---
title: Docs index
description: "Read order: start here, each page lists its prerequisites and related pages"
type: reference
status: stable
verified: 2026-12-10 on d7d0389
prerequisites: []
related:
  - docs/GLOSSARY.md
---
# Docs index

Every page opens with front matter (type, status, verified, prerequisites, related) and ends with links to its neighbours.

| Start with | Then | Then |
|---|---|---|
| [JUDGING](JUDGING.md), [MAP](MAP.md) | [TRACE](TRACE.md), [EXPERIENCES](EXPERIENCES.md) | [MEASURED](MEASURED.md), [UX](UX.md) |
| [EXTEND](EXTEND.md) | [SERVE](SERVE.md), [PLUGINS](PLUGINS.md), [FORKS](FORKS.md) | [OPERATE](OPERATE.md), [DEPLOY](DEPLOY.md) |
| [ROADMAP](ROADMAP.md), [EXCLUDED](EXCLUDED.md), [TRIZ](TRIZ.md) | [GLOSSARY](GLOSSARY.md) | |

As a graph: `python3 tools/docs_graph.py` loads these pages, sections and glossary terms into a Relate store (PREREQUISITE, RELATED, LINKS_TO, HAS_SECTION, USES_TERM) and answers "which pages need MAP first".
