Questions: 48 (written blind by a separate model from intent definitions and entity names only; FIRST RUN, before any tuning; 42 answerable, 6 should be declined or asked back).

| metric | router (before) | intent + verify (after) |
|---|---|---|
| intent accuracy | 31% | 75% |
| slot accuracy | 69% | 88% |
| complete answers (answerable) | 10% | 74% |
| declines advice / asks for missing slot | 0% | 83% |

Verifier: 96% of 156 corrupted answers caught (drop-field 100%, drop-staleness 100%, fake-id 100%, off-target 86%); 0 false alarms on gold answers.

New-system misses: 'has allen v people, 307 p3d 1102 (2013) been overruled or is it still good law' -> unclear None; 'Tax Code section 151.052 (Texas) amendment history please, quick' -> unclear None; 'chances C.R.S. § 14-10-115 gets changed before next summer?' -> what_changed statute:C.R.S. § 14-10-115; 'which other statutes cross-reference C.R.S. 14-10-115' -> what_changed statute:C.R.S. § 14-10-115; 'was C.R.S. § 39-26-105 in effect as of January 1, 2015?' -> what_changed statute:C.R.S. § 39-26-105; 'how did tex penal code 49.04 read in 2012' -> what_changed statute:Tex. Penal Code § 49.04; 'What was the state of C.R.S. 5-12-102 on June 30, 2018?' -> what_changed statute:C.R.S. § 5-12-102; 'Tex Fam Code 153.007 — what did it say in 2009? I need the version that applied then' -> what_changed statute:Tex. Fam. Code § 153.007; 'which finance flags should be reviewed first' -> unclear None; 'What do I look at first among the flagged finance records?' -> unclear None; 'rank the flagged health items for review pls, terse' -> unclear None; 'should I put my savings into index funds or pay off my car loan first?' -> unclear None
