# Workspace shell: Ask, Canvas, Review on one shared workspace

Seven top-level tabs split one job (ask, build the case, decide) into places that do not share state. The canvas
kept a JSON snapshot in localStorage, so it had no merge, no file other runtimes could read, and ids that collided
after a reload. Review verdicts from the canvas lived in a separate localStorage key with no evidence.

- Three destinations: Ask (question, overview, templates, query, trace, the Explore views and the lenses), Canvas,
  Review (queue, agent replay). Old hashes keep working. Search and commands (Ctrl/Cmd-K) reach every view, every
  query template, every canvas action and graph nodes.
- The canvas state is a Yjs document: one Y.Map per item keyed by stable id, written as a diff in one transaction
  per action. Undo is scoped to this person's own changes. IndexedDB keeps it; a BroadcastChannel keeps open tabs
  in step. The viewport stays per person in localStorage. The old canvas state is moved once.
- The `.sovws` file (magic line, JSON header, Yjs update v1) is the workspace on disk. A file merges, it does not
  replace. Python reads and writes it through pycrdt (`sovctx[workspace]`, optional) and `sovctx ws`.
- A verdict on the canvas is a review in the workspace: verdict, evidence, time and a sha256 receipt over canonical
  JSON, so the browser and Python compute the same receipt. Review lists them. The Relate store is not changed.
- Canvas controls are icon buttons with names and shortcuts: add, undo, redo, zoom, fit, lasso, group, ungroup,
  freeze, connect, align, delete, examples, more. A frozen card keeps its place.
- Bundled ES modules (esbuild) are inlined into the offline page; nothing is fetched at run time.
- No new remote calls, no model calls, no change to the committed store.
