"""Live-run world with a scripted backend (no model): leases stop duplicate work, baseline duplicates it, query memory is reused."""

import importlib.util
import json
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location("live_agents", Path(__file__).resolve().parents[1] / "live" / "agents.py")
L = importlib.util.module_from_spec(spec)
spec.loader.exec_module(L)


class Scripted(L.Backend):
    """Both agents greedily take the first filing they are allowed to, like a model that follows the prompt."""

    name, model_name = "scripted", "scripted"

    def __init__(self):
        self.state = {}

    def act(self, system, messages, tools, seed, agent="a"):
        st = self.state.setdefault(agent, {"step": 0, "target": None, "done": 0})
        last = json.loads(messages[-1]["content"][7:]) if messages[-1]["content"].startswith("RESULT ") else {}
        coord = "claim" in tools
        if st["done"] >= 1:
            return {"tool": "finish", "args": {}}, {"in": 10, "out": 5}
        s = st["step"]
        st["step"] += 1
        if s == 0:
            return {"tool": "plan_work", "args": {"n": 4}}, {"in": 10, "out": 5}
        if s == 1:
            st["target"] = (last.get("next_free") or [f["id"] for f in last["filings"]])[0]
            return (
                {"tool": "claim", "args": {"id": st["target"]}}
                if coord
                else {"tool": "cypher", "args": {"statement": L.ALIGN_QUERY, "params": {"id": st["target"]}}}
            ), {"in": 10, "out": 5}
        if s == 2:
            if coord and not last.get("granted"):
                st["step"] = 0
                return {"tool": "plan_work", "args": {"n": 4}}, {"in": 10, "out": 5}
            return {"tool": "record_finding", "args": {"id": st["target"], "text": "checked"}}, {"in": 10, "out": 5}
        st["done"] += 1
        return {"tool": "publish", "args": {}}, {"in": 10, "out": 5}


@pytest.mark.parametrize("cond,dups", [("baseline", 1), ("coord", 0)])
def test_leases_prevent_duplicate_work(db, tmp_path, monkeypatch, cond, dups):
    monkeypatch.setenv("SOVCTX_LIVE_DOMAIN", "law")
    (tmp_path / "w").mkdir()
    with open(tmp_path / "log.jsonl", "w") as log:
        r = L.run_episode(Scripted(), db, cond, 1, tmp_path / "w", log)
    assert r["duplicate_filings"] == dups
    assert r["distinct_filings_covered"] == (1 if cond == "baseline" else 2)
    if cond == "coord":
        assert r["lease_refused"] == 1
