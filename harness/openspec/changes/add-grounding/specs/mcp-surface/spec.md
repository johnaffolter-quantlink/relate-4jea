## ADDED Requirements
### Requirement: MCP 2026-07-28 stateless requests
The server SHALL answer server/discover, accept requests carrying io.modelcontextprotocol/protocolVersion in _meta without
initialize, add resultType "complete" and serverInfo _meta for such requests, add ttlMs/cacheScope to list results, list
tools in a deterministic order, and reject unknown versions with -32022 and the supported list.
#### Scenario: Older client
- WHEN a client initializes with 2025-11-25 and sends no _meta version
- THEN responses are unchanged from before this change
