// localguide graph schema (Relate by Neo4j). Applied idempotently on every open.
// Nodes:  Domain, Measure, ConcernType, Subject, Document, Chunk, Observation, Event, Answer, Seq, Meta,
//         Factor (Measure | Intervention | Context), Decision, Option, Scenario, Session, ToolCall
// Edges:  (Measure)-[:IN_DOMAIN]->(Domain)
//         (ConcernType)-[:IN_DOMAIN]->(Domain), (ConcernType)-[:TRACKS]->(Measure)
//         (Subject)-[:HAS_CONCERN {status, since}]->(ConcernType)
//         (Subject)-[:OWNS]->(Document)<-[:PART_OF]-(Chunk)
//         (Subject)-[:HAS_OBS]->(Observation)-[:OF]->(Measure), (Observation)-[:FROM]->(Document)
//         (Subject)-[:HAS_EVENT]->(Event)
//         (Subject)-[:ASKED]->(Answer)-[:CITED]->(Observation|Chunk)
//         (Factor)-[:CAUSES {sign, evidence, source}]->(Factor)           causal assumptions, reviewable
//         (Event)-[:CHANGES]->(Factor)                                    e.g. "started an ACE inhibitor"
//         (Subject)-[:FACES]->(Decision)-[:HAS_OPTION]->(Option)-[:ACTS_ON]->(Factor)
//         (Decision)-[:HAS_SCENARIO]->(Scenario)
//         (Session)-[:HAS_CALL {ts}]->(ToolCall)-[:TOUCHED]->(any)          per relatedb.ai tool-call provenance recipe
//         (Answer)-[:IN_SESSION]->(Session)
CREATE CONSTRAINT domain_id IF NOT EXISTS FOR (n:Domain) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT measure_id IF NOT EXISTS FOR (n:Measure) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT concern_type_id IF NOT EXISTS FOR (n:ConcernType) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT subject_name IF NOT EXISTS FOR (n:Subject) REQUIRE n.name IS UNIQUE;
CREATE CONSTRAINT document_id IF NOT EXISTS FOR (n:Document) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT document_sha IF NOT EXISTS FOR (n:Document) REQUIRE n.sha256 IS UNIQUE;
CREATE CONSTRAINT chunk_id IF NOT EXISTS FOR (n:Chunk) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT observation_id IF NOT EXISTS FOR (n:Observation) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT event_id IF NOT EXISTS FOR (n:Event) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT answer_id IF NOT EXISTS FOR (n:Answer) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT seq_name IF NOT EXISTS FOR (n:Seq) REQUIRE n.name IS UNIQUE;
CREATE CONSTRAINT factor_id IF NOT EXISTS FOR (n:Factor) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT decision_id IF NOT EXISTS FOR (n:Decision) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT session_id IF NOT EXISTS FOR (n:Session) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT toolcall_key IF NOT EXISTS FOR (c:ToolCall) REQUIRE (c.session, c.seq) IS NODE KEY;
CREATE CONSTRAINT has_call_ts IF NOT EXISTS FOR ()-[r:HAS_CALL]-() REQUIRE r.ts IS :: INTEGER;
CREATE FULLTEXT INDEX chunk_text IF NOT EXISTS FOR (c:Chunk) ON EACH [c.text];
