| task | equal | tool calls | code calls | tool result tok | code result tok | tool cum. input | code cum. input | saving |
|---|---|---|---|---|---|---|---|---|
| T1 single lookup | True | 2 | 2 | 449 | 284 | 3,191 | 4,695 | -47% |
| T2 agenda then forecast x5 | True | 6 | 2 | 7,372 | 299 | 18,352 | 4,633 | +75% |
| T3 filter one big result | True | 1 | 2 | 6,684 | 158 | 9,398 | 4,403 | +53% |
| T4 resolve x8 then dependents x8 | True | 17 | 2 | 9,959 | 429 | 20,464 | 4,995 | +76% |
| T5 as_of 3 statutes x 2 dates | True | 6 | 2 | 4,729 | 389 | 7,699 | 4,731 | +39% |
| T6 agenda then timeline per support | True | 28 | 2 | 31,253 | 432 | 46,217 | 4,750 | +90% |
| T7 dependents then why each | True | 13 | 2 | 5,466 | 348 | 10,621 | 4,785 | +55% |
| **total** | True | 73 | 14 | 65,912 | 2,339 | 115,942 | 32,992 | +72% |

Tool list tokens: 12-tool core (tool mode) 1,327; code profile, 7 tools (code mode) 1,346; default 19-tool profile 2,671.
