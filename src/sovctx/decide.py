"""Cheap decision-model cascade. A model PROPOSES a verdict for a flag from its proof; it never settles anything.

Stages run cheapest first and stop at the first answer whose confidence reaches MIN_CONF; otherwise the result is needs-info.
  rules      deterministic baseline, free, always available
  openai     any OpenAI-compatible chat endpoint: Ollama, llama.cpp server, vLLM, LM Studio (open source models, local), or a hosted one
  anthropic  Messages API (default model claude-haiku-5-5), for a cheap hosted stage
Only the proof (rule, premises, strength, node text) is sent. Remote endpoints need allow_remote=True; local ones (localhost, 127.0.0.1) do not.
Proposals are stored as Disposition nodes with author `model:<stage>:<name>`; reason.agenda does not treat them as settled, so a person or a
non-model agent still has the last word. Every call is appended to improve/model-calls.jsonl (stage, model, chars in/out) for cost review.
Env: SOVCTX_LLM_URL (default http://localhost:11434/v1), SOVCTX_LLM_MODEL, SOVCTX_LLM_KEY, ANTHROPIC_API_KEY, SOVCTX_ANTHROPIC_MODEL.
"""

from __future__ import annotations

import json
import os
import re
import time
import urllib.parse
import urllib.request

from . import queries as q
from . import reason as R

MIN_CONF = 0.75
SYSTEM = (
    "You review one flag in a context graph: a decision, rule or recommendation may no longer be supported by what it rests on. "
    'Use ONLY the proof provided. Answer with a single JSON object: {"verdict": "confirmed"|"dismissed"|"needs-info", "confidence": 0..1, "reason": "one sentence"}. '
    "confirmed = the support really changed after the dependent and the dependent should be re-checked. dismissed = the change cannot affect it. "
    "If the proof is thin, answer needs-info. Do not give legal, tax or medical advice."
)
LOG = R.ROOT / "improve" / "model-calls.jsonl"


def _prompt(w):
    d = w["derivations"][0]
    return json.dumps(
        {
            "node": w["node"]["text"],
            "kind": w["node"]["label"],
            "rule": d["rule"],
            "strength": d["strength"],
            "basis": d["basis"],
            "lag_days": d["lag_days"],
            "premises": d["premises"],
        },
        default=str,
    )


def _parse(text):
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise ValueError("no JSON object in model output")
    o = json.loads(m.group(0))
    if o.get("verdict") not in R.VERDICTS:
        raise ValueError(f"bad verdict {o.get('verdict')!r}")
    return {
        "verdict": o["verdict"],
        "confidence": max(0.0, min(1.0, float(o.get("confidence", 0)))),
        "reason": str(o.get("reason", ""))[:300],
    }


def _post(url, body, headers, timeout=30):
    req = urllib.request.Request(url, json.dumps(body).encode(), {"Content-Type": "application/json", **headers})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


def _is_local(url):
    return urllib.parse.urlparse(url).hostname in ("localhost", "127.0.0.1", "::1")


def stage_rules(w, **_):
    d = w["derivations"][0]
    if d["strength"] >= 0.9:
        return (
            "rules",
            "deterministic",
            {
                "verdict": "confirmed",
                "confidence": d["strength"],
                "reason": f"{d['basis']} amendment after the dependent ({d['rule']})",
            },
        )
    return (
        "rules",
        "deterministic",
        {
            "verdict": "needs-info",
            "confidence": 0.4,
            "reason": f"only {d['basis']} supports the flag (strength {d['strength']})",
        },
    )


def stage_openai(w, allow_remote=False, **_):
    url = os.environ.get("SOVCTX_LLM_URL", "http://localhost:11434/v1").rstrip("/")
    model = os.environ.get("SOVCTX_LLM_MODEL", "llama3.2")
    if not _is_local(url) and not allow_remote:
        raise q.QueryError(
            f"{url} is not local", "pass allow_remote=True (CLI --allow-remote) to send the proof to a remote endpoint"
        )
    h = {"Authorization": f"Bearer {os.environ['SOVCTX_LLM_KEY']}"} if os.environ.get("SOVCTX_LLM_KEY") else {}
    msg = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": _prompt(w)}]
    r = _post(url + "/chat/completions", {"model": model, "messages": msg, "temperature": 0, "max_tokens": 200}, h)
    return "openai", model, _parse(r["choices"][0]["message"]["content"])


def stage_anthropic(w, allow_remote=False, **_):
    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key:
        raise q.QueryError("ANTHROPIC_API_KEY not set", "skip this stage or export the key")
    if not allow_remote:
        raise q.QueryError(
            "anthropic stage is remote", "pass allow_remote=True (CLI --allow-remote); only the proof is sent"
        )
    model = os.environ.get("SOVCTX_ANTHROPIC_MODEL", "claude-haiku-5-5")
    r = _post(
        "https://api.anthropic.com/v1/messages",
        {
            "model": model,
            "max_tokens": 200,
            "temperature": 0,
            "system": SYSTEM,
            "messages": [{"role": "user", "content": _prompt(w)}],
        },
        {"x-api-key": key, "anthropic-version": "2023-06-01"},
    )
    return "anthropic", model, _parse("".join(b.get("text", "") for b in r["content"]))


STAGES = {"rules": stage_rules, "openai": stage_openai, "anthropic": stage_anthropic}


def _log(stage, model, n_in, n_out, ok):
    LOG.parent.mkdir(exist_ok=True)
    with open(LOG, "a") as f:
        f.write(
            json.dumps(
                {
                    "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                    "stage": stage,
                    "model": model,
                    "chars_in": n_in,
                    "chars_out": n_out,
                    "ok": ok,
                }
            )
            + "\n"
        )


def decide(conn, subject, stages=("rules", "openai"), allow_remote=False, store=True, min_conf=MIN_CONF):
    """Run the cascade on one flagged node. Returns the accepted proposal, every stage's attempt, and the stored disposition id."""
    if not subject:
        raise q.QueryError(
            "no node id given", "pass a flagged id, e.g. `sovctx decide opinion:cap:9488519`, or --batch N"
        )
    w = R.explain(conn, subject)
    if not w["derivations"]:
        raise q.QueryError(f"{subject} has no derivation", "only flagged nodes can be judged; see `sovctx agenda`")
    attempts, final = [], None
    for name in stages:
        fn = STAGES.get(name)
        if fn is None:
            raise q.QueryError(f"unknown stage {name}", f"one of {sorted(STAGES)}")
        try:
            st, model, res = fn(w, allow_remote=allow_remote)
            if store:  # a dry run leaves the tracked call log alone
                _log(st, model, len(_prompt(w)), len(json.dumps(res)), True)
        except q.QueryError:
            raise
        except Exception as e:  # network or parse failures escalate instead of blocking the queue
            attempts.append({"stage": name, "error": str(e)[:200]})
            if store:
                _log(name, "?", len(_prompt(w)), 0, False)
            continue
        attempts.append({"stage": st, "model": model, **res})
        if res["confidence"] >= min_conf and res["verdict"] != "needs-info":
            final = (st, model, res)
            break
    if final is None:
        best = max((a for a in attempts if "verdict" in a), key=lambda a: a["confidence"], default=None)
        final = (
            (
                best["stage"],
                best["model"],
                {
                    "verdict": "needs-info",
                    "confidence": best["confidence"],
                    "reason": "no stage reached the confidence bar: " + best["reason"],
                },
            )
            if best
            else None
        )
    out = {
        "subject": subject,
        "proposal": None if final is None else {"stage": final[0], "model": final[1], **final[2]},
        "attempts": attempts,
        "stored": None,
    }
    if final and store:
        out["stored"] = R.review(
            conn,
            subject,
            final[2]["verdict"],
            f"[proposal conf={final[2]['confidence']:.2f}] {final[2]['reason']}",
            f"model:{final[0]}:{final[1]}",
        )["created"]
    return out


def batch(conn, domain=None, n=10, **kw):
    """Run the cascade over the top n open flags that have no proposal yet."""
    todo = [
        i
        for i in R.agenda(conn, domain, 10**6)["items"]
        if not (i["last_disposition"] and str(i["last_disposition"]["author"]).startswith("model:"))
    ][:n]
    res = [decide(conn, i["subject"], **kw) for i in todo]
    import collections

    return {
        "judged": len(res),
        "verdicts": dict(collections.Counter((r["proposal"] or {}).get("verdict", "none") for r in res)),
        "results": [{"subject": r["subject"], "proposal": r["proposal"]} for r in res],
    }
