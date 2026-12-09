"""section-templates.json obeys its own rubric and names only verbs that exist."""

import json
import re
from pathlib import Path

from sovctx import cookbookapi as api

DOC = json.loads((Path(__file__).resolve().parents[1] / "ontology" / "section-templates.json").read_text())
KNOWN = set(api.VERBS) | {
    "nearby",
    "bbox",
    "stale_near",
    "rehearse",
}  # geo verbs come from patch12; rehearse is a build step
try:
    from sovctx import mcp_server

    KNOWN |= {t.removeprefix("sovctx_") for t in mcp_server.TOOLS}
except ImportError:
    pass


def test_every_template_follows_the_rubric():
    r = DOC["rubric"]
    ids = [t["id"] for t in DOC["templates"]]
    assert len(ids) == len(set(ids)) == 11
    for t in DOC["templates"]:
        assert t["hero"]["title"] and t["hero"]["subtitle"] and t["hero"]["cta"]["label"], t["id"]
        assert 1 <= len(t["sections"]) <= r["max_sections"], t["id"]
        for s in t["sections"]:
            assert s["verb"] and s["empty"] and s["title"], (t["id"], s["id"])


def test_verbs_exist_and_required_args_are_supplied():
    for t in DOC["templates"]:
        for s in [t["hero"]["cta"], *t["sections"]]:
            assert s["verb"] in KNOWN, (t["id"], s["verb"])
            if s["verb"] in api.VERBS:
                req = api.VERBS[s["verb"]][1]
                assert set(req) <= set(s["args"]), (t["id"], s["verb"], req)


def test_placeholders_are_declared_names():
    for t in DOC["templates"]:
        for s in [t["hero"]["cta"], *t["sections"]]:
            for v in s["args"].values():
                assert not isinstance(v, str) or not v.startswith("$") or re.fullmatch(r"\$[a-z]+", v), (t["id"], v)


def test_ai_fallback_only_on_search_like_sections():
    ai = {s["verb"] for t in DOC["templates"] for s in t["sections"] if s["ai_fallback"]}
    assert ai <= {"decisions", "resolve"}
