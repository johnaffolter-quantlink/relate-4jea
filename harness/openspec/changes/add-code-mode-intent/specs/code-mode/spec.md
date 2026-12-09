## ADDED Requirements
### Requirement: Read-only typed graph API
`g` SHALL expose only read methods, each with a typed signature and one-line doc, discoverable through `sovctx_api` by keyword.
#### Scenario: Discover before use
- WHEN an agent calls `sovctx_api` with query "amend"
- THEN it receives only the matching signatures (not the whole API)
### Requirement: Restricted execution
`sovctx_run` SHALL reject imports, dunder names/attributes, `format`/`format_map` attributes, and non-allowlisted builtins before running,
and SHALL stop programs that exceed CPU, memory, wall-time or output limits with an actionable error.
#### Scenario: Escape attempt
- WHEN a program contains `().__class__` or `import os`
- THEN it is rejected with the rule that failed and nothing runs
### Requirement: Only the result enters context
`sovctx_run` SHALL return the `result` value (or last expression) and captured print, capped, never intermediate query results.
#### Scenario: Fan-out
- WHEN a program loops over 10 statutes calling `g.forecast`
- THEN one tool result of the final list is returned
