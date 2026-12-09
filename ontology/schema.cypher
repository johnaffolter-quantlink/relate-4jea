// sovctx data model, generated from ontology/sovctx.ogs.yaml and the committed store.
// Readable reference, not executable DDL. Keywords uppercase, labels capitalized, relationships UPPER_SNAKE_CASE.
// Properties keep the field names of their sources (for example decided_d, at_start).

// ---- Node labels (count) and their properties ----
(:Statute)  // 1079 nodes: id: STRING KEY, aligned: BOOLEAN, amended_latest: INTEGER, canon: STRING, domain: STRING, jur: STRING, text: STRING
(:Opinion)  // 654 nodes: id: STRING KEY, category: STRING, court: STRING, decided: STRING, domain: STRING, holding: STRING, jurisdiction: STRING, license: STRING, text: STRING, url: STRING, year: INTEGER
(:Event)  // 606 nodes: id: STRING KEY, at: STRING, at_end: STRING, at_start: STRING, domain: STRING, evidence: STRING, kind: STRING, precision: STRING, recorded: STRING, source: STRING, statute: STRING, text: STRING
(:Jurisdiction)  // 428 nodes: id: STRING KEY, domain: STRING, geoid: STRING, lat: FLOAT, level: STRING, lon: FLOAT, name: STRING, px: FLOAT, py: FLOAT, text: STRING, usps: STRING
(:Authority)  // 118 nodes: id: STRING KEY, chars: INTEGER, corpus_id: STRING, domain: STRING, retrieved: STRING, source: STRING, status: STRING, text: STRING
(:Study)  // 47 nodes: id: STRING KEY, domain: STRING, retracted: BOOLEAN, synthetic: BOOLEAN, text: STRING, year: INTEGER
(:Recommendation)  // 24 nodes: id: STRING KEY, domain: STRING, status: STRING, strength: STRING, synthetic: BOOLEAN, text: STRING
(:Decl)  // 14 nodes: id: STRING KEY, domain: STRING, kind: STRING, name: STRING, project: STRING
(:OrderSet)  // 14 nodes: id: STRING KEY, domain: STRING, synthetic: BOOLEAN, text: STRING
(:Claim)  // 7 nodes: id: STRING KEY, blocker: STRING, cid: STRING, dangling: BOOLEAN, domain: STRING, project: STRING, status: STRING, text: STRING, topic: STRING
(:Rule)  // 6 nodes: id: STRING KEY, as_of: STRING, domain: STRING, kind: STRING, rate_pct: FLOAT, state: STRING, text: STRING
(:Guideline)  // 6 nodes: id: STRING KEY, domain: STRING, synthetic: BOOLEAN, text: STRING, version: INTEGER
(:IcdCode)  // 6 nodes: id: STRING KEY, domain: STRING, synthetic: BOOLEAN, text: STRING
(:LeanFile)  // 4 nodes: id: STRING KEY, domain: STRING, path: STRING, project: STRING
(:Project)  // 3 nodes: id: STRING KEY, domain: STRING, external: BOOLEAN, name: STRING
(:Computation)  // 3 nodes: id: STRING KEY, domain: STRING, state: STRING, text: STRING
(:Axiom)  // 1 nodes: id: STRING KEY, domain: STRING, name: STRING, standard: BOOLEAN
(:Dataset)  // 1 nodes: id: STRING KEY, data_class: STRING, domain: STRING, legal_basis: STRING, name: STRING, notes: STRING, permitted_uses: STRING, third_party_personal_data: STRING
(:Source)  // 1 nodes: id: STRING KEY, domain: STRING, text: STRING, url: STRING

// ---- Relationship patterns (count) ----
(:Guideline)-[:ABOUT]->(:IcdCode)  // 6
(:Statute)-[:ALIGNED_TO]->(:Authority)  // 118
(:Event)-[:AMENDS]->(:Statute)  // 606
(:Decl)-[:DEFINED_IN]->(:LeanFile)  // 14
(:Project)-[:HAS_CLAIM]->(:Claim)  // 7
(:Project)-[:HAS_DATASET]->(:Dataset)  // 1
(:LeanFile)-[:IMPORTS]->(:LeanFile)  // 2
(:Statute)-[:IN_JURISDICTION]->(:Jurisdiction)  // 1073
(:Opinion)-[:IN_JURISDICTION]->(:Jurisdiction)  // 654
(:Rule)-[:IN_JURISDICTION]->(:Jurisdiction)  // 4
(:Event)-[:NEXT]->(:Event)  // 437
(:Event)-[:OUTDATES]->(:Opinion)  // 771
(:Jurisdiction)-[:PART_OF]->(:Jurisdiction)  // 427
(:Recommendation)-[:PART_OF]->(:Guideline)  // 24
(:Claim)-[:PROVEN_BY]->(:Decl)  // 8
(:Opinion)-[:RESTS_ON]->(:Statute)  // 2065
(:Recommendation)-[:RESTS_ON]->(:Study)  // 47
(:OrderSet)-[:RESTS_ON]->(:Recommendation)  // 28
(:Decl)-[:RESTS_ON]->(:Decl)  // 11
(:Claim)-[:RESTS_ON]->(:Decl)  // 8
(:Computation)-[:RESTS_ON]->(:Rule)  // 6
(:Rule)-[:RESTS_ON]->(:Statute)  // 4
(:Rule)-[:RESTS_ON]->(:Source)  // 2
(:Recommendation)-[:SUPERSEDES]->(:Recommendation)  // 4
(:Decl)-[:USES]->(:Decl)  // 11
(:Decl)-[:USES_AXIOM]->(:Axiom)  // 6

// ---- Start here: the reliance question in Cypher ----
// Decisions that rest on a statute amended after they were decided
MATCH (o:Opinion)-[r:RESTS_ON {stale: true}]->(s:Statute)
RETURN o.text AS decision, s.text AS statute
ORDER BY s.amended_latest DESC
LIMIT 10;

// The event clock for one statute
MATCH (s:Statute {id: $statuteId})<-[:AMENDS]-(e:Event)
RETURN e.id AS event, e.start_d AS effective
ORDER BY effective;
