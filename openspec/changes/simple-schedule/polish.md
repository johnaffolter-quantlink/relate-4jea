# Panel polish: one consistent dialog and drag to schedule

Scope (a slice of "clean, consistent flows, motion, focus, scrolling, dragging"; the canvas is not touched here)
- **Dialog behaviour, once:** focus moves in, Tab and Shift+Tab stay inside, Escape closes, focus returns to where it was,
  the page behind does not scroll, scrolling inside does not chain out (`overscroll-behavior: contain`).
- **Motion:** a 120 ms fade and 6 px rise on open; none under `prefers-reduced-motion`.
- **Drag to schedule:** any node link (`a.node[data-id]`) can be dragged onto the header clock button, which highlights as a
  drop target; dropping opens the Schedule panel for that item. The Schedule button and the palette stay the keyboard way.
- **Sizing:** every control in the panel is at least 40 px high; no new font size or radius.

Not here: dragging on the canvas (pin, link, group), connecting data sources, multi-page layout; each needs its own spec.
Acceptance: browser check at 390 px and 1280 px for focus trap, scroll lock, drop; `ui_audit` unchanged.
