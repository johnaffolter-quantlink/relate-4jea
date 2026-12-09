"""Self-Improvement Memory (SIM) in the graph, after Yu et al., "Self-Improvement Memory Enables Continual Recursive Self-Improvement"
(Google, 2026, arXiv:2611.18856). SIM records harness edits grouped by recurring problem, with rationale, predicted and observed
outcomes and evaluation context, so a later optimizer (or another agent) knows why an edit was made and how it did.

Here the 'harness' is the reasoner's parameter set (reason.DEFAULTS), the 'optimizer' is tools/improve.py, and the memory is nodes in the store:
  (Problem)  recurring problem, e.g. weak-basis-overflagging
  (Edit)     one proposed parameter change and its status (accepted, rejected, no-change)
  (Rationale)(Prediction)(Observation)(EvalContext) hung off the edit
  Edit-[:ADDRESSES]->Problem, -[:HAS_RATIONALE]->, -[:PREDICTS]->, -[:OBSERVED]->, -[:EVALUATED_IN]->, -[:SUPERSEDES]->(earlier Edit on the same problem)
Because Edits live in the same graph as the flags they tune, `sovctx sim` and the MCP tool sovctx_sim return the history to any agent.
"""

from __future__ import annotations

import datetime as dt
import json

from . import queries as q

PROBLEMS = {
    "weak-basis-overflagging": {
        "text": "Flags that rest on decision metadata only are confirmed less often than flags backed by statute history, so they crowd the queue.",
        "params": ("w_decision", "threshold"),
    },
    "inherited-flag-noise": {
        "text": "Flags inherited through RESTS_ON hops are confirmed less often the further they travel.",
        "params": ("decay",),
    },
    "review-window-weight": {
        "text": "Review-window flags (recent amendment under a rule) need their own weight relative to confirmed staleness.",
        "params": ("w_review",),
    },
    "insufficient-labels": {
        "text": "Not enough recorded verdicts to tune anything; the loop must wait rather than guess.",
        "params": (),
    },
}


def _id(prefix):
    return f"{prefix}:{dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%S%f')}"


def _ensure_problem(conn, key):
    if not q.run(conn, "MATCH (p:Problem {id: $i}) RETURN p.id AS id", {"i": f"problem:{key}"})["rows"]:
        conn.execute(
            "CREATE (p:Problem {id: $i, text: $t, params: $p})",
            {"i": f"problem:{key}", "t": PROBLEMS[key]["text"], "p": json.dumps(PROBLEMS[key]["params"])},
        )
    return f"problem:{key}"


def record(conn, problem, params_before, params_after, status, rationale, predicted, observed, context):
    """Store one edit with its rationale, prediction, observation and evaluation context. Links to the previous edit on the same problem."""
    pid = _ensure_problem(conn, problem)
    prev = q.run(
        conn,
        "MATCH (e:Edit)-[:ADDRESSES]->(p:Problem {id: $p}) RETURN e.id AS id ORDER BY e.at DESC LIMIT 1",
        {"p": pid},
    )["rows"]
    now = dt.datetime.now(dt.timezone.utc).isoformat()
    eid = _id("edit")
    conn.autocommit = False
    try:
        conn.execute(
            "MATCH (p:Problem {id: $p}) CREATE (e:Edit {id: $e, at: $at, status: $s, before: $b, after: $a, key: $k})-[:ADDRESSES]->(p)",
            {
                "p": pid,
                "e": eid,
                "at": now,
                "s": status,
                "b": json.dumps(params_before, sort_keys=True),
                "a": json.dumps(params_after, sort_keys=True),
                "k": json.dumps(params_after, sort_keys=True),
            },
        )
        for label, rel, props in (
            ("Rationale", "HAS_RATIONALE", {"text": rationale}),
            ("Prediction", "PREDICTS", predicted),
            ("Observation", "OBSERVED", observed),
            ("EvalContext", "EVALUATED_IN", context),
        ):
            props = {
                k: (json.dumps(v) if isinstance(v, (dict, list)) else v) for k, v in props.items() if v is not None
            }
            sets = ", ".join(f"{k}: ${k}" for k in props)
            conn.execute(
                f"MATCH (e:Edit {{id: $e}}) CREATE (e)-[:{rel}]->(n:{label} {{id: $nid{', ' + sets if sets else ''}}})",
                {"e": eid, "nid": f"{label.lower()}:{eid}", **props},
            )
        if prev:
            conn.execute(
                "MATCH (a:Edit {id: $a}) MATCH (b:Edit {id: $b}) CREATE (a)-[:SUPERSEDES]->(b)",
                {"a": eid, "b": prev[0]["id"]},
            )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.autocommit = True
    return eid


def memory(conn, problem=None, limit=50):
    """History for one problem (or all): edits newest first with rationale, prediction, observation and context."""
    w = "WHERE p.id = $p" if problem else ""
    rows = q.run(
        conn,
        f"MATCH (e:Edit)-[:ADDRESSES]->(p:Problem) {w} OPTIONAL MATCH (e)-[:HAS_RATIONALE]->(r:Rationale) OPTIONAL MATCH (e)-[:PREDICTS]->(pr:Prediction) OPTIONAL MATCH (e)-[:OBSERVED]->(o:Observation) OPTIONAL MATCH (e)-[:EVALUATED_IN]->(c:EvalContext) "
        "RETURN e.id AS id, p.id AS problem, e.at AS at, e.status AS status, e.before AS before, e.after AS after, r.text AS rationale, pr.gain AS predicted_gain, o.gain AS observed_gain, o.held_f1_before AS held_before, o.held_f1_after AS held_after, c.eval_hash AS eval_hash, c.labels AS labels ORDER BY e.at DESC",
        {"p": f"problem:{problem}"} if problem else {},
        limit,
    )["rows"]
    return {"problems": sorted({r["problem"] for r in rows}), "edits": rows}


def seen_rejected(conn, problem, key, eval_hash):
    """True when this exact candidate was already tried and rejected under the same evidence: skip it instead of re-running it."""
    return bool(
        q.run(
            conn,
            "MATCH (e:Edit)-[:ADDRESSES]->(:Problem {id: $p}) WHERE e.status = 'rejected' AND e.key = $k MATCH (e)-[:EVALUATED_IN]->(c:EvalContext {eval_hash: $h}) RETURN e.id AS id LIMIT 1",
            {"p": f"problem:{problem}", "k": key, "h": eval_hash},
        )["rows"]
    )
