"""The skill file stays valid and documents every cookbook verb."""

import re
from pathlib import Path

from sovctx import cookbookapi as api

TEXT = (Path(__file__).resolve().parents[1] / "skill" / "SKILL.md").read_text()


def test_frontmatter_has_name_version_and_a_when_to_use_description():
    fm = re.match(r"---\n(.*?)\n---\n", TEXT, re.S).group(1)
    f = dict(line.split(": ", 1) for line in fm.splitlines())
    assert f["name"] == "sovctx" and re.fullmatch(r"\d+\.\d+\.\d+", f["version"])
    assert len(f["description"]) <= 1024 and "Use when" in f["description"]


def test_every_cookbook_verb_is_documented():
    for verb in api.VERBS:
        assert re.search(rf"`{verb}[ `]", TEXT), verb


def test_rules_point_to_the_engine_skill_and_stay_numbered():
    assert "relate skill install" in TEXT and "get_schema" in TEXT and "read_cypher" in TEXT
    assert re.findall(r"^\d\. ", TEXT, re.M) == ["1. ", "2. ", "3. ", "4. ", "5. ", "6. "]
