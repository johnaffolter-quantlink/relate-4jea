# Fork, delta and merge semantics

- **Fork:** a byte copy of the store for one agent, with a `Fork` node recording agent id, base hash and time. Nothing an agent does touches the shared store.
- **Delta:** only agent-written nodes and edges: `Disposition`, `Lease`, `Note`, and the SIM improvement nodes. Source data is never in a delta.
- **Merge (`sovctx merge`):** keyed on node id. A node already present is skipped (`already_present`), so merging twice changes nothing. Edges whose endpoints are missing are reported as `dangling_edges`, not created.
- **Disputes:** two human verdicts on the same item that disagree are both kept and the item stays on the agenda. Model verdicts (`author` starts `model:`) never close an item.
- **Collisions:** `claim` refuses a lease when another agent holds one on a node within 3 hops over `RESTS_ON` or `USES`, unless both are reviews.
- **Shared layer:** `delta-cypher` writes a `MERGE`-by-id script with uniqueness constraints and provenance. A person reviews it before it runs on Neo4j.
