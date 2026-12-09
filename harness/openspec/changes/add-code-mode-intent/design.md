# Design
- graphapi.GraphAPI wraps existing sovctx query functions; returns plain lists/dicts (no envelopes), never writes. `cypher()` reuses q.cypher (write regex).
- codemode: parse -> AST allowlist -> run in `python3 -I` child (RLIMIT_CPU 10s, RLIMIT_AS 1.5GB, wall 20s) that opens the store read-only path,
  binds `g`, safe builtins, captured print (4KB cap). Result = `result` var or last expression; JSON, capped at 8KB with a truncation note.
  The AST rules are defense in depth, not a security boundary; the boundary is: read-only API, child process, rlimits, no import.
- intent: rules + slot extraction (citation via resolve, ISO dates, state names/USPS, domain). Each intent = {classes, slots, required answer
  fields, plan program}. `ask(text)` = classify -> plan -> run -> verify. `verify(intent, answer)` returns problems list (empty = aligned).
  `verify_text(facts, text)` checks a model's prose against computed facts (ids/citations, dates, numbers, staleness words).
- Bench (deterministic, no LLM): same tasks solved by a scripted tool-calling agent (MCP core tools; independent calls batched per turn) and
  by one code-mode program; answers must be equal. Tokens = cl100k on the JSON the model would see (tool defs, args, results, program).
