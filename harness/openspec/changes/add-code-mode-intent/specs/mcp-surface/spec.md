## ADDED Requirements
### Requirement: Structured output
New tools SHALL declare `outputSchema` and return `structuredContent` conforming to it, mirrored as JSON text.
### Requirement: Resources and prompts
The server SHALL list `sovctx://api` and `sovctx://intents` as resources and a `reliance-question` prompt.
#### Scenario: Old client
- WHEN a client initializes with protocol 2024-11-05
- THEN tools still work and structuredContent is additionally present (ignored by old clients)
