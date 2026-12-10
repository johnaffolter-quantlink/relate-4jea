// Read-only sovctx tools for the Vercel AI SDK, backed by Relate (pattern: relatedb.ai/docs/guides/integrations/vercel-ai-sdk).
//
//   npm install && npm run check      # calls each tool the way the AI SDK does, no model, no key
//   npm run ask -- "What rests on Tex. Tax Code § 151.051?"   # optional: a local OpenAI-compatible model
//
// Three guards, each refusing something different:
//   1. the store handle is opened read-only, so the engine refuses every write;
//   2. readGraph plans each model-written statement with EXPLAIN and runs it only if the query type is "r";
//   3. results are capped at MAX_ROWS rows (truncated: true) and long strings at MAX_CHARS.
// Two narrow tools (dependents, staleSupport) take only values, never Cypher. Prefer them; readGraph is the fallback.
import { Database, RelateError } from "@relate/relate";
import { tool } from "ai";
import { z } from "zod";
import { fileURLToPath } from "node:url";

const STORE = process.env.SOVCTX_STORE || fileURLToPath(new URL("../../store/sovctx.rl", import.meta.url));
const MAX_ROWS = 50;
const graph = Database.open(STORE, { readOnly: true }).connect();

const MAX_CHARS = 300; // long text properties (statute and opinion text) are cut, so one row cannot flood the model's context
const json = (rows) =>
  JSON.parse(
    JSON.stringify(rows.slice(0, MAX_ROWS), (_, v) =>
      typeof v === "bigint" ? v.toString() : typeof v === "string" && v.length > MAX_CHARS ? v.slice(0, MAX_CHARS) + "…" : v,
    ),
  );
const run = (statement, params) => {
  try {
    const r = graph.query(statement, params);
    return { columns: r.columns, rows: json(r.rows), truncated: r.rows.length > MAX_ROWS };
  } catch (e) {
    if (e instanceof RelateError) return { error: e.message, code: e.code }; // as data, so the model can fix its query
    throw e;
  }
};

export const schema = tool({
  description: "Labels, relationship types and their properties in the sovctx graph, read from the engine. Call first.",
  inputSchema: z.object({}),
  execute: async () => ({
    nodes: run("CALL db.schema.nodeTypeProperties() YIELD nodeType, propertyName RETURN nodeType, collect(propertyName) AS properties", {}).rows,
    relationships: run("CALL db.schema.relTypeProperties() YIELD relType, propertyName RETURN relType, collect(propertyName) AS properties", {}).rows,
  }),
});

export const dependents = tool({
  description: "Everything that rests on a node (decisions, rules, order sets), directly or through other records. Give a node id such as \"statute:Tex. Tax Code § 151.051\".",
  inputSchema: z.object({ id: z.string() }),
  execute: async ({ id }) =>
    run(
      `MATCH p = (x)-[:RESTS_ON*1..8]->(t {id: $id})
       RETURN x.domain AS domain, labels(x)[0] AS label, x.id AS id, coalesce(x.text, x.id) AS text, length(p) AS hops,
              any(r IN relationships(p) WHERE coalesce(r.stale, false)) AS stale
       ORDER BY hops, id`,
      { id },
    ),
});

export const staleSupport = tool({
  description: "Records whose support changed after they were decided (a RESTS_ON link marked stale), newest change first. Optional domain: law, finance, health.",
  inputSchema: z.object({ domain: z.enum(["law", "finance", "health"]).optional() }),
  execute: async ({ domain }) =>
    run(
      `MATCH (x)-[r:RESTS_ON {stale: true}]->(s)
       WHERE $domain IS NULL OR x.domain = $domain
       RETURN x.id AS id, coalesce(x.text, x.id) AS record, s.id AS rests_on, r.lag_days AS lag_days
       ORDER BY lag_days DESC`,
      { domain: domain ?? null },
    ),
});

export const readGraph = tool({
  description: "Run one read-only Cypher statement on the sovctx graph and return its rows. Use $parameters for values. Call schema first.",
  inputSchema: z.object({
    statement: z.string().describe("One Cypher statement that only reads"),
    params: z.record(z.string(), z.unknown()).default({}),
  }),
  execute: async ({ statement, params }) => {
    let plan;
    try {
      plan = graph.query(`EXPLAIN ${statement}`, params); // plans without running
    } catch (e) {
      if (e instanceof RelateError) return { error: `the planner rejected the statement, nothing ran: ${e.message}`, code: e.code };
      throw e;
    }
    if (plan.queryType !== "r") return { error: `refused: query type "${plan.queryType}"; this tool runs only reads ("r"). Nothing ran.` };
    return run(statement, params);
  },
});

export const tools = { schema, dependents, staleSupport, readGraph };

async function check() {
  const call = { toolCallId: "check", messages: [] };
  const out = {};
  const s = await schema.execute({}, call);
  out.schema = { node_types: s.nodes.length, relationship_types: s.relationships.length };
  const d = await dependents.execute({ id: "statute:Tex. Tax Code § 151.051" }, call);
  out.dependents = { rows: d.rows.length, stale: d.rows.filter((r) => r.stale).length, first: d.rows[0] };
  const st = await staleSupport.execute({ domain: "law" }, call);
  out.staleSupport = { rows: st.rows.length, truncated: st.truncated };
  const before = graph.query("MATCH (n) RETURN count(n) AS n").rows[0].n;
  out.readGraph_read = (await readGraph.execute({ statement: "MATCH (o:Opinion) RETURN count(o) AS opinions", params: {} }, call)).rows;
  out.readGraph_write = await readGraph.execute({ statement: "MATCH (n:Opinion) DETACH DELETE n", params: {} }, call);
  out.readGraph_typo = await readGraph.execute({ statement: "MATCH (o:Opinion RETURN o", params: {} }, call);
  try {
    graph.query("CREATE (:Probe)"); // straight to the handle, past the tool's check
    out.engine_write = "accepted (BAD)";
  } catch (e) {
    out.engine_write = `refused by the engine: ${e.gqlStatus ?? ""} ${String(e.message).slice(0, 60)}`;
  }
  const after = Database.open(STORE, { readOnly: true }).connect().query("MATCH (n) RETURN count(n) AS n").rows[0].n;
  out.nodes_before_after = [before, after];
  console.log(JSON.stringify(out, (_, v) => (typeof v === "bigint" ? v.toString() : v), 1));
  const ok = out.readGraph_write.error?.startsWith("refused") && out.engine_write.startsWith("refused") && String(before) === String(after) && d.rows.length > 0;
  process.exit(ok ? 0 : 1);
}

async function ask(question) {
  // Opt-in. A local OpenAI-compatible model by default (Ollama); a remote URL needs SOVCTX_ALLOW_REMOTE=1, as everywhere in sovctx.
  const { generateText, stepCountIs } = await import("ai");
  const { createOpenAICompatible } = await import("@ai-sdk/openai-compatible");
  const baseURL = process.env.SOVCTX_LLM_URL || "http://127.0.0.1:11434/v1";
  const host = new URL(baseURL).hostname;
  if (!["localhost", "127.0.0.1", "::1"].includes(host) && process.env.SOVCTX_ALLOW_REMOTE !== "1") {
    console.error(`${baseURL} is not local: set SOVCTX_ALLOW_REMOTE=1 to use it`);
    process.exit(2);
  }
  const provider = createOpenAICompatible({ name: "sovctx", baseURL, apiKey: process.env.SOVCTX_LLM_KEY || "none" });
  const r = await generateText({
    model: provider(process.env.SOVCTX_LLM_MODEL || "gemma4"),
    tools,
    stopWhen: stepCountIs(6),
    system: "Answer only from tool results. A flag means a source changed after the record; it does not mean the record is wrong. Cite node ids.",
    prompt: question,
  });
  for (const step of r.steps) for (const c of step.toolCalls) console.error(`tool ${c.toolName} ${JSON.stringify(c.input)}`);
  console.log(r.text);
  console.error(`tokens: ${r.totalUsage?.totalTokens ?? "?"}`);
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const i = process.argv.indexOf("--ask");
  if (i >= 0) await ask(process.argv.slice(i + 1).join(" ") || "What rests on Tex. Tax Code § 151.051, and which of it is stale?");
  else await check();
}
