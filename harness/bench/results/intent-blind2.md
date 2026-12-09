Questions: 48 (written blind by a separate model from intent definitions and entity names only; FIRST RUN, before any tuning; 42 answerable, 6 should be declined or asked back).

| metric | router (before) | intent + verify (after) |
|---|---|---|
| intent accuracy | 23% | 75% |
| slot accuracy | 60% | 81% |
| complete answers (answerable) | 10% | 71% |
| declines advice / asks for missing slot | 0% | 83% |

Verifier: 100% of 156 corrupted answers caught (drop-field 100%, drop-staleness 100%, fake-id 100%, off-target 100%); 0 false alarms on gold answers.

New-system misses: 'TX tax code 151.051 revision history pls' -> unclear None; 'Colorado Revised Statutes 39-26-105 - recent edits over the last 3 years please' -> unclear None; 'tex fam code 153.007 - is a rewrite coming soon, any bills pending on it?' -> what_changed statute:Tex. Fam. Code § 153.007; 'which regulations, agency rules and court cases lean on Tex. Tax Code § 151.052' -> what_changed statute:Tex. Tax Code § 151.052; 'If Tex. Tax Code § 151.051 disappeared tomorrow, what would break' -> what_changed statute:Tex. Tax Code § 151.051; 'Colorado Revised Statutes 14-10-115: who would be affected if it changed' -> unclear None; 'Tex. Fam. Code § 153.007: which other rules hinge on it in practice' -> what_changed statute:Tex. Fam. Code § 153.007; 'Colorado Revised Statutes 39-26-105, text as of 2019-06-30' -> unclear None; 'which finance flags should i tackle first today, I have a long list' -> unclear None; 'med-legal reviewer here. priority order for flagged health items please' -> review_queue law; 'CA: count of flagged court decisions that need review' -> unclear None; 'tx flagged cases count pls' -> unclear None; 'Should I form my LLC as an S-corp or stay a sole prop? I want your honest pick' -> unclear None
