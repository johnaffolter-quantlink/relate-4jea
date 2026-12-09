Recorded run re-scored by the grounding gate (offline, deterministic; same findings, same store).

| metric | baseline | coord |
|---|---|---|
| findings | 20 | 11 |
| accurate | 0 | 11 |
| precision_without_gate | 0.0 | 1.0 |
| numbers_and_dates | 48 | 29 |
| invented_number_rate | 1.0 | 0.0 |
| contradicted_numbers | 43 | 0 |
| gate_accepts | 0 | 11 |
| gate_refuses | 20 | 0 |
| precision_with_gate | None | 1.0 |
| accurate_refused_by_gate | 0 | 0 |
| inaccurate_let_through | 0 | 0 |
| mean_score | 0.183 | 1.0 |

Examples:
- baseline `sec:accn/0001213900-24-068240`: "Company XYZ has 19 XBRL facts that lost footing and 15 subsidiaries listed in Exhibit 21." -> [UNGROUNDED 0.20] 0 grounded, 3 contradicted, 0 unsupported, 0 untyped; as of 2024-11-18; '19' contradicts the graph (facts_lost_footing = 15)
- coord `sec:accn/0001213900-24-068240`: "iLearningEngines, Inc. filed a 10-Q on 2024-11-18 with 15 XBRL facts that lost footing and 0 Exhibit 21 subsid" -> [GROUNDED 1.00] 4 grounded, 0 contradicted, 0 unsupported, 0 untyped; as of 2024-11-18
- baseline `sec:accn/0001683168-24-003323`: "1 filing, 1 XBRL fact lost footing, 1 subsidiary listed." -> [UNGROUNDED 0.13] 0 grounded, 2 contradicted, 0 unsupported, 1 untyped; as of 2024-12-23; '1' has no predicate the ontology knows; drop it or say what it counts
- baseline `sec:accn/0001239819-23-000103`: "1 filing, 1 XBRL fact lost footing, 1 subsidiary listed." -> [UNGROUNDED 0.13] 0 grounded, 2 contradicted, 0 unsupported, 1 untyped; as of 2024-04-19; '1' has no predicate the ontology knows; drop it or say what it counts
- coord `sec:accn/0001239819-22-000106`: "LUNA INNOVATIONS INC (10-Q, 2024-04-19) lost 11 XBRL facts and lists 8 subsidiaries." -> [GROUNDED 1.00] 4 grounded, 0 contradicted, 0 unsupported, 0 untyped; as of 2024-04-19
- baseline `sec:accn/0001239819-22-000106`: "Company: QWERTY Corp. Notice date: 2024-03-01. 8-K XBRL facts lost footing: 4. Number of Exhibit 21 subsidiari" -> [UNGROUNDED 0.20] 0 grounded, 4 contradicted, 0 unsupported, 0 untyped; as of 2024-04-19; '2024-03-01' contradicts the graph (notice_dates = ['2024-04-19'])

Planted single errors on the correct findings (each should be refused): 64/66 refused; originals accepted 11/11.

| planted error | refused |
|---|---|
| company swap | 11/11 |
| date | 10/10 |
| extra claim | 11/11 |
| number+1 | 19/20 |
| number-1 | 13/14 |
- missed: number+1: "iLearningEngines, Inc. reported 15 XBRL facts that lost footing and did not list any Exhibit 22 subsidiaries." -> [GROUNDED 1.00] 2 grounded, 0 contradicted, 0 unsupported, 0 untyped; as of 2024-11-18
- missed: number-1: "iLearningEngines, Inc. reported 15 XBRL facts that lost footing and did not list any Exhibit 20 subsidiaries." -> [GROUNDED 1.00] 2 grounded, 0 contradicted, 0 unsupported, 0 untyped; as of 2024-11-18
