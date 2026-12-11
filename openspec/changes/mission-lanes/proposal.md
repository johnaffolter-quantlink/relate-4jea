# Radar: lanes on one clock, in Rust and WebAssembly

Spec: openspec/changes/mission-lanes/

## Goal
A public, dependency-free version of the "mission timeline" idea: every lane on one clock, one filter that all parts obey, and a hover that points from a bar, a lane or an inbox card to the rest. Built clean-room from the idea (shared filter, shared highlight, lanes on one clock), with no code from any licensed component.

## Scope
`crates/lanes-core` (Rust, no dependencies, C ABI over f64 arrays, about 19 KB as WebAssembly), `explorer/lanes.js` (loader, JS twin, board builder), `explorer/lanes_view.js` (Review > Radar). The private QuantLink repo already has the licensed `MissionTimeline`; this does not replace it.

## Core requirements
- Lane status is its most urgent task (failed, waiting, running, done). Filters: all, running, needs you (waiting or failed), failed. Counts are per filter. Activity bins count tasks of the kept lanes that start inside the window.
- The WebAssembly module and the JS twin return identical results; `tools/lanes_check.js` compares them on 800 random boards.
- If WebAssembly is missing, the JS twin runs and the page says which engine is in use.
- Data comes from the graph with one bounded, parameterised, read-only query (amendments and how many decisions each outdated). A lane is a jurisdiction and code book (`US-CO crs`). A recent amendment (within 365 days of the newest) that outdated decisions "needs review". Review state is not stored, so it stays until the amendment ages out.
- Keyboard: filter is a radio group with arrow keys; lanes and inbox cards are focusable and highlight on focus.

## Ontology ids
None new. Reads `Event`, `Opinion`, `OUTDATES` as in `ontology/schema.cypher`.

## Acceptance checks
`cargo test` in `crates/lanes-core` (4 tests); `node tools/lanes_check.js` (conformance, board); `--browser` (Rust engine in use, lanes and ticks drawn, filter, inbox, hover fades other lanes, 1440 and 390 px, no page errors).

## Cost
About 250 lines of Rust and 150 of JS, plus a 19 KB module embedded as base64. No dependencies. Rebuild: `sh crates/lanes-core/build.sh` (needs `rustup target add wasm32-unknown-unknown`).

## Not done
Yjs: the lane filter and "answered" state are local to the tab; a shared document is the next step. Next.js: a React wrapper over the same module (it loads in the browser or on the server through WebAssembly) is not written. A C build of the core. Real agent data: the graph has no agents, so lanes are amendments, not agent runs.
