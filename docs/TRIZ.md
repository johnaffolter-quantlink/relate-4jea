---
title: Design moves (TRIZ inventive principles)
description: "Design moves, mapped to what the repo does"
type: concept
status: stable
verified: 2026-12-10 on d7d0389
prerequisites:
  - docs/MAP.md
related:
  - docs/EXPERIENCES.md
---
# Design moves (TRIZ inventive principles)
| Principle | Move in sovctx |
|---|---|
| 1 Segmentation | one private Relate copy per agent, merged through one reconciler |
| 10 Prior action | `forecast` and `plan` before any edit; leases taken before work starts |
| 24 Intermediary | the lease graph sits between agents so they never negotiate directly |
| 15 Dynamics | the as-of slider: the same graph at any date |
| 23 Feedback | reviewer verdicts feed back into what the agenda shows first |

See also: [EXPERIENCES](EXPERIENCES.md). Terms: [GLOSSARY](GLOSSARY.md).
