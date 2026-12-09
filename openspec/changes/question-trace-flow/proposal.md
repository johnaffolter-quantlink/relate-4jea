# One question flow and a readable trace

Ask and Query lab compete as front doors, and the trace plugin has no page renderer.
Reuse the public component catalog, query templates and native answer-trace backend.

- One Ask entry, starting with a question. Templates, Query and Trace are secondary modes.
- Keep legacy lens and query hashes usable. A source round trip preserves the question, answer and query inputs.
- A query opened from an answer carries the actual statement and parameters. Edited queries have their own run trace.
- Browser traces show the actual route, template calls, rows and errors. They do not claim native trust checks ran.
- The existing native trace is available through a bounded read-only local API. Its result is labeled a separate backend execution; recorded examples are labeled recorded.
- Use existing Text, Table, Kpis, Badge, Callout and NodeRef renderers. No new diagram stack, cloud deployment or model calls.
- The shell keeps visible navigation, shared control sizes and keyboard access at 320 through 1440 px in both themes. Phone navigation opens a compact menu; long Explore view lists use a select.
- Keep before/after captures, run exact-revision tests and browser checks, independently review the result, scan public content and push a branch before fast-forwarding main.
