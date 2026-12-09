# Release readiness

The published revision fails the Linux phone layout audit, and code mode fails
before execution on macOS because RLIMIT_AS aliases RLIMIT_RSS there and rejects
the requested limit. Repair these paths before adding more features.

## Requirements

- Code mode keeps its read-only engine, AST checks, CPU and wall limits. On
  macOS the parent samples the child's resident memory and kills it above the
  limit; this is a sampled limit, not a kernel address-space limit. Failure to
  measure memory stops the program. Linux keeps its kernel address-space limit.
- Alignment fits a phone without hiding content or disabling the layout audit.
- Question answers link to source nodes using the existing NodeRef component.
  Ambiguous or partial statute numbers ask back instead of choosing the first
  substring match. Tables scroll inside the answer rather than the whole page.
- The guide check requires the expected nonzero number of completed cells.
- Generated facts fail if collection fails. Documentation uses current counts
  and distinguishes the main suite, clinical suite and skipped checks.
- Run the full suite on Linux and macOS in CI. A nightly no-key regression
  workflow keeps scorecards and compares the committed baseline; recorded model
  trajectories are labelled recorded and no new model call is made.
- Keep before/after screenshots and run the final revision's checks before
  pushing a branch and fast-forwarding main. No cloud deployment or model call.

## Deferred

Private queued patches and video sources need the original shared folder.
Trace rendering, page-slot pages and additional packs remain roadmap items;
this repair does not claim they were completed.

## Visual refinement requested after the first screenshots

Reuse the existing UI catalog and renderers. The shared workspace control
patterns are the reference for labelled navigation, 32/36 px controls, consistent
focus states, stacked form labels and underline tabs. The public offline entry
keeps its own existing component contract and remains self-contained.

- Use one neutral surface palette, clear page headings and consistent gutters.
- Make navigation labels visible; keep navigation usable at phone widths.
- Give templates a proper controls/editor layout, with connection details
  secondary and human-readable labels from the canonical template catalog.
- Show the question box before secondary metrics. Source buttons use readable
  names while preserving canonical keys and source navigation.
- Keep disclaimers visible with an information-note treatment. Check the
  actual rendered pages at 320, 390, 768, 1024 and 1440 px, light and dark.
