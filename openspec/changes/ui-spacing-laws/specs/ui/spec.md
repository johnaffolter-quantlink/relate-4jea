## ADDED Requirements
### Requirement: Spacing sits on one scale
Every gap, margin and padding in the shell SHALL be a step of the 4px scale (`--s1..--s7`).
#### Scenario: audit
- WHEN `tools/ui_audit.js` runs THEN off-grid spacing is at most 1.0% of elements.

### Requirement: Overlays do not cover content
The disclaimer, the floating toolbar and the hint card SHALL NOT overlap the canvas edge, the tool rail or the graph.

### Requirement: Controls that cannot act are not shown
Selection-dependent tools SHALL be hidden until a selection makes them usable.
