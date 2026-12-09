Model: qwen3b.gguf (local); 3 seeds; 2 agents x 3 filings each; max 16 turns per agent.

| metric (mean ± sd over seeds) | baseline | coord |
|---|---|---|
| published_findings | 5.67 ± 1.53 | 2.67 ± 0.58 |
| distinct_filings_covered | 3.33 ± 0.58 | 2.67 ± 0.58 |
| duplicate_filings | 2.33 ± 1.15 | 0.0 ± 0.0 |
| accurate_findings | 0.0 ± 0.0 | 2.67 ± 0.58 |
| lease_refused | 0.0 ± 0.0 | 1.0 ± 0.0 |
| publish_refused | 0.0 ± 0.0 | 2.67 ± 0.58 |
| queries_saved | 0.0 ± 0.0 | 0.0 ± 0.0 |
| queries_reused | 0.0 ± 0.0 | 4.0 ± 0.0 |
| cypher_written | 8.33 ± 4.93 | 0.0 ± 0.0 |
| cypher_errors | 6.67 ± 2.08 | 0.0 ± 0.0 |
| findings_without_data | 6.67 ± 2.08 | 0.0 ± 0.0 |
| turns | 26.33 ± 5.13 | 23.0 ± 0.0 |
| invalid_actions | 1.0 ± 1.73 | 0.0 ± 0.0 |
| tokens_in | 43418.0 ± 14216.92 | 39880.0 ± 269.84 |
| tokens_out | 1904.67 ± 732.67 | 1012.33 ± 31.5 |
| wall_s | 478.6 ± 152.78 | 349.6 ± 20.88 |
