## ADDED Requirements
### Requirement: Local first, remote opt-in
Provider choice SHALL prefer in-process and loopback providers and SHALL refuse any remote provider unless SOVCTX_ALLOW_REMOTE=1.
#### Scenario: Key present, no opt-in
- WHEN ANTHROPIC_API_KEY or OPENROUTER_API_KEY is set and SOVCTX_ALLOW_REMOTE is not
- THEN no remote provider is chosen
### Requirement: Privacy pinned on routers
OpenRouter requests SHALL carry provider.data_collection=deny, zdr=true and require_parameters=true; Vercel AI Gateway
requests SHALL ask for zero data retention. Keys SHALL never appear in describe() output or logs.
### Requirement: Structured actions
Every provider SHALL be asked for one JSON object matching the action schema (json_schema, grammar or output_config.format).
