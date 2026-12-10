---
title: UI checks run on `explorer/standalone.html`
description: "UI checks run on the offline explorer page"
type: reference
status: stable
verified: 2026-12-10 on d7d0389
prerequisites:
  - docs/MAP.md
related:
  - docs/EXPERIENCES.md
  - docs/MEASURED.md
---
# UI checks run on `explorer/standalone.html`
- axe-core 4.x on Ask, Review, Explore (spacetime, graph) and Query lab at 390, 820 and 1280 px wide, light theme: no violations; dark theme: no violations on Ask, Review, Space and time, Graph.
- No horizontal scroll at any of those widths.
- Keyboard: skip link, visible focus ring, arrow / Home / End move between tabs, scrollable tables are focusable.
- Motion: only short color transitions; none when the system asks for reduced motion.
- Touch: 44 px minimum targets on coarse pointers; on narrow screens choosing a question scrolls to its answer.
- Theme: light by default (paper tones), dark (dark tokens) by the button; the choice is remembered in this browser only.
Reproduce: install `axe-core` and `playwright`, open the page headless, inject axe, run `axe.run()`.

See also: [EXPERIENCES](EXPERIENCES.md), [MEASURED](MEASURED.md). Terms: [GLOSSARY](GLOSSARY.md).
