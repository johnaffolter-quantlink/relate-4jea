---
title: What is not in this repository, and why
description: "What is not in this repository, and why"
type: reference
status: stable
verified: 2026-12-10 on d7d0389
prerequisites: []
related:
  - docs/ROADMAP.md
  - docs/JUDGING.md
---
# What is not in this repository, and why

- **Third-party UI kits without a public license:** not copied or vendored. The page re-implements the look from a small set of design tokens (color, type, 4 px radius, seal green only for "runs on this device") in plain CSS.
- **BlockSuite:** MPL-2.0, used only as a design reference. No code copied.
- **Earlier-project corpora (docs, Lean sources, other apps' specs):** removed except the two Lean proof corpora in `corpus/` (`proofdemo`, `costlemmas`), which are the author's own and form the "proofs and specs" domain. See `corpus/SCRUB.md`.
- **Real datasets with unclear rights:** none included. Only CC0 / public-domain / invented data. The example dataset record in the example data is a synthetic placeholder that the `rights` query blocks.
- **Keys and credentials:** none. Model stages read keys from the environment only.
- **Fonts:** the page uses system font fallbacks (Source Serif 4 and Inter if installed) so it stays offline and nothing is redistributed.

See also: [ROADMAP](ROADMAP.md), [JUDGING](JUDGING.md). Terms: [GLOSSARY](GLOSSARY.md).
