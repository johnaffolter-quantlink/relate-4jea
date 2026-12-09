"""Design tokens and the component contract. New CSS uses tokens; the raw-color count may only go down."""

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TPL = (ROOT / "explorer" / "wasm_template.html").read_text()
CSS = TPL.split("<style>", 1)[1].split("</style>", 1)[0]
TOKENED = (".disc", ".disc-bar", ".gr", ".firstrun", ".cv-rip", ".cv-ai", ".cv-rev")
BASELINE_RAW_COLORS = json.loads((ROOT / "tools" / "ui_tokens_baseline.json").read_text())["raw_colors_outside_root"]
HEX = re.compile(r"#[0-9A-Fa-f]{3,8}\b")


def _rules():
    for m in re.finditer(r"([^{}]+)\{([^{}]*)\}", CSS):
        yield m.group(1).strip(), m.group(2)


def test_raw_colors_only_go_down():
    n = sum(len(HEX.findall(body)) for sel, body in _rules() if not sel.startswith(":root") and ":root" not in sel)
    assert n <= BASELINE_RAW_COLORS, (
        f"{n} raw colors outside token blocks; baseline {BASELINE_RAW_COLORS}. Use var(--token)."
    )


def test_new_blocks_use_tokens_only():
    for sel, body in _rules():
        if sel.startswith(TOKENED):
            assert not HEX.findall(body), (sel, "raw color; use a token")


def test_spacing_scale_is_on_the_4px_grid():
    for name, val in re.findall(r"--(s\d):(\d+)px", CSS):
        assert int(val) % 4 == 0, (name, val)


def test_dark_theme_overrides_status_tokens():
    dark = re.search(r":root\[data-theme=dark\]\{([^}]*)\}", CSS).group(1)
    for tok in ("--warn-bg", "--warn-ink", "--bad-bg", "--bad-ink"):
        assert tok + ":" in dark, tok


def test_ui_catalog_matches_page_renderer():
    spec = json.loads((ROOT / "ontology" / "ui-catalog.json").read_text())["components"]
    for name, c in spec.items():
        assert {"props", "slots", "refs", "relations", "state"} <= set(c), name
        assert f"n.type==='{name}'" in TPL, f"renderer has no branch for {name}"
    assert "__UISPEC__" in TPL
