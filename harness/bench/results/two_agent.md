Goal (blank prompt for agent B): Find flagged law decisions that rest on frequently amended statutes and record a finding for each statute nobody has covered yet.

| agent B | no memory | with query memory + context |
|---|---|---|
| model requests | 5 | 5 |
| tool calls | 7 | 6 |
| program tokens written | 126 | 0 |
| cumulative input tokens | 11,223 | 11,637 |
| saved queries reused | 0 | 1 (cache hit) |
| statutes skipped before work (covered / held by A) | 0 / 0 | 3 / 1 |
| duplicate findings in shared store | 3 | 0 |
| work refused at publish (lease collision) | 1 | 0 |
| new statutes B covered (useful work) | 0 | 3 |
| cumulative input tokens per useful finding | n/a (none) | 3,879 |

Collisions avoided by B with memory: 4 (no memory: 3 duplicated + 1 wasted at publish). Agent A: 7 calls, saved 1 query, published 4 nodes under 3 leases.
