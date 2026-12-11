---
title: Glossary
description: "Terms used across these docs, one line each"
type: reference
status: stable
verified: 2026-12-10 on d7d0389
prerequisites: []
related:
  - docs/MAP.md
---
# Glossary

- **RESTS_ON**: edge from a dependent (opinion, rule, computation) to the support it relies on. Stale and review flags live on the edge.
- **Event**: dated node (`AMENDS`, `OUTDATES`, `NEXT`) that changes what a support means from a date on.
- **Disposition**: a reviewer's or agent's recorded decision about a flagged dependent.
- **Store**: one Relate database file, `store/sovctx.rl`.
- **Trace**: the gates, receipt and Cypher behind one answer.
- **Fork / delta / merge**: how agents work on a copy of the graph and bring changes back ([FORKS](FORKS.md)).
- **Change impact**: everything that transitively rests on a changed support. Proven by `python3 tools/replay_texas.py`.
- **Proven vs claimed**: proven means a test or command in this repo reproduces it; claimed means the pitch says it.
