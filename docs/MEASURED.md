---
title: Measured
description: "Every number in the pitch, with the command that produced it"
type: reference
status: stable
verified: 2026-12-10 on d7d0389
prerequisites:
  - docs/MAP.md
related:
  - docs/JUDGING.md
  - docs/UX.md
---
# Measured

Every number on this page is in the record it cites (`docs/measured/<id>.json`: command, machine, raw values, the strings
shown). `python tools/check_measured.py` fails when a number is not in its record or the store changed since.
Rebuild a record with `python tools/measure_record.py <headline|evidence|coordination|codemode>`.

<!-- measured: 20261210-headline -->
Decisions that rest on a statute amended after they were decided: 220 of 654 (34%).

<!-- measured: 20261210-evidence -->
Law flags with direct amendment history behind them: 24 of 291. The rest are weaker, and the page says so.

<!-- measured: 20261210-coordination -->
Root causes taken twice by three simulated agents over 20 seeds: 10.85 of 24 with no coordination, 0 of 24 with leases, at 43.9 claim calls.

<!-- measured: 20261210-codemode -->
Tool calling against code mode over 7 scripted tasks, answers equal on all: 73 to 14 calls, 115,942 to 32,992 input tokens (-72%).

## Not recorded yet
The SEC non-reliance precision and recall are reported by the author. The labeling script is not in this repo or its git history, so they are not reproducible here and the README says so.

See also: [JUDGING](JUDGING.md), [UX](UX.md). Terms: [GLOSSARY](GLOSSARY.md).
