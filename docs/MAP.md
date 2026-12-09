# Map: what is where and how it connects

One idea: `(dependent)-[:RESTS_ON]->(support)` plus dated changes. Everything below is a way to load it, check it, show it or ask it.

## Data
| Part | Where | What it is |
|---|---|---|
| Committed store | `store/sovctx.rl` | 3,023 nodes, 6,344 edges. The page and `make first` use it. |
| Data packs | `packs/*` (21) | Nodes, edges and a demo query each. Law 7, finance 6, health 3, geo 2, shared 3. |
| Load every pack | `make packs` | Fresh build with all packs, about 30 s: 41,686 nodes, 75,863 edges. Then `make app-union`. |
| Left out on purpose | not in repo | `finance-exhibit21-subsidiaries` (79 MB), `health-fda-recalls` (16 MB), `law-housing-answers-footing` (CC BY-SA, share-alike undecided), `law-list-alignment` (terms unconfirmed). |

Load order: `meta-model` first, `law-forms-intent` before `law-forms-ca-wide`, `geo-census-counties` before `geo-hazards`, `concepts-regimes` and `cross-domain-links` last. Merge nodes by id and edges by (src, type, dst). Year-precision dates mean "sometime that year".

Known limits: `concepts-regimes` skips 14,727 edges whose events live in packs not shipped. `finance-affiliates` skips 374 edges that point at the left-out Exhibit 21 pack. 20 of 21 packs have a demo query and all return rows in the union build (four were fixed: dates compared as date vs text, a renamed edge property `diff_class`, and a New York query on a TX/CO/CA-only map).

## Connecting entities
| Part | Where | What it does |
|---|---|---|
| Link kinds | `spec/links/links.yaml`, `LEGEND.md` | Five kinds (same as, aligned with, child of, parent of, surrogate for). A link is an edge with method, confidence and review. It never replaces a node. |
| Checker | `python3 tools/links_check.py` | Checks every pack against the spec. Last run: 21 packs, 7,482 links, 231 violations, all in `health-clinvar-nutrigen` and `finance-finqa-stale` (missing method/review fields). |
| Cross-domain pack | `packs/cross-domain-links` | 1,886 links (44 more skipped) between law, finance, health and geo records. |

## Pages and slots
| Part | Where | What it does |
|---|---|---|
| Component contract | `ontology/ui-catalog.json` | Props, slots, refs and state for every page part. |
| Page slots | `page_slots/{law,finance,health}.json` | Finance 284 pages, health 14, law 909. Each has hero, call to action, sections, disclaimer and related links. |
| Slot schema | `spec/ui/slots.yaml`, `python3 tools/gen_ui.py` | One definition makes the JSON Schema, SHACL and graph-type files. `--check FILE` validates a slot file (0 violations on all three). |
| The page | `explorer/wasm_template.html`, `python3 -m sovctx.export wasm` | Offline page built with the Relate WASM engine. |

## Checks
| Check | Command |
|---|---|
| Tests | `make test` |
| Lint and Cypher | `make lint`, `make cylint` |
| UX laws in a browser | `make ui-check` |
| Full page probe (opt-in, about 100 s, needs Chrome) | `PROBE=1 pytest tests/test_ui_probe.py` |
| Links | `python3 tools/links_check.py` |

## Lenses
Law (220 of 654 decisions flagged), finance (restatements, subsidiaries), health (ClinVar changes, retractions), clinical (`clinical/`), agents (`harness/`, trust gate). Each is a separate view of the same store.
