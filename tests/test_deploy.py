import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "deploy"))
import build_site  # noqa: E402

from sovctx import deploy  # noqa: E402


def test_build_contains_page_wizard_headers(tmp_path):
    r = build_site.build(tmp_path / "d")
    assert {"index.html", "404.html", "_headers", "version.txt"} <= set(r["files"])
    assert (tmp_path / "d" / "index.html").stat().st_size == build_site.PAGE.stat().st_size


def test_build_refuses_secret(tmp_path, monkeypatch):
    fake = tmp_path / "w.html"
    fake.write_text("x")
    monkeypatch.setattr(build_site, "WIZARD", fake)
    monkeypatch.setattr(build_site, "FORBIDDEN", (".html",))  # any file now counts as forbidden
    with pytest.raises(SystemExit):
        build_site.build(tmp_path / "d")
    assert not (tmp_path / "d").exists()


@pytest.mark.parametrize("t", deploy.TARGETS)
def test_check_prints_steps(t):
    res = deploy.check(t)
    assert res["steps"] and "Nothing was deployed" in deploy.render(res)


def test_bad_target():
    with pytest.raises(ValueError):
        deploy.check("heroku")


def test_configs_pin_and_hold_no_secrets():
    for f in ("vercel.json", "wrangler.toml", "deploy/aws/template.yaml", "deploy/aws/deploy.sh"):
        t = (ROOT / f).read_text().lower()
        assert not any(k in t for k in ("account_id", "api_token", "apikey", "akia")), f


def test_deploy_plugin_manifest_valid_and_files_exist():
    import json

    from plugins.validate import validate

    P = ROOT / "plugins"
    assert validate(P) == []
    m = json.loads((P / "manifests" / "tool.deploy.json").read_text())
    assert m["kind"] == "tool" and len(m["parts"]) >= 3
    for f in m["needs"]["files"]:
        assert (ROOT / f).exists(), f
    assert "tool.deploy" in json.loads((P / "packs" / "deploy.json").read_text())["plugins"]
