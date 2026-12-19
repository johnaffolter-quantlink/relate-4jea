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


def _root_tokens() -> dict[str, str]:
    """The light-theme :root block, as a name to value map."""
    block = re.search(r":root\{([^}]*)\}", CSS).group(1)
    out = {}
    for part in block.split(";"):
        if ":" in part and part.strip().startswith("--"):
            name, _, val = part.partition(":")
            out[name.strip()] = val.strip()
    return out


def test_no_two_scale_tokens_share_a_value():
    """A scale with two names for one value cannot express a hierarchy.

    --t-xs and --t-sm were both 12px and --r-md, --r-lg and --r-pill were all 6px,
    so a caller picking the 'large' radius got the medium one and never knew.
    """
    tokens = _root_tokens()
    for prefix in ("--s", "--t-", "--r-", "--h-"):
        scale = {k: v for k, v in tokens.items() if k.startswith(prefix) and v.endswith("px")}
        seen: dict[str, str] = {}
        for name, val in scale.items():
            assert val not in seen, f"{name} and {seen[val]} are both {val}"
            seen[val] = name


def test_every_scale_token_is_used():
    """A token nothing references is a promise the page does not keep."""
    js = "".join(
        (ROOT / "explorer" / f).read_text()
        for f in ("workspace.js", "builder_view.js")
        if (ROOT / "explorer" / f).exists()
    )
    for name, val in _root_tokens().items():
        if name.startswith(("--s", "--t-", "--r-", "--h-")) and val.endswith("px"):
            assert f"var({name})" in CSS or f"var({name})" in js, f"{name} is declared but never used"


def test_a_coarse_pointer_raises_every_control_height():
    """docs/UX.md promises 44px on touch; the tokens are what deliver it.

    The old rule named components (`.chip,.tab,.sub,button`), so any component rule
    with a class outranked it and silently kept its small height.
    """
    coarse = re.search(r"@media \(pointer:coarse\)\{:root\{([^}]*)\}", CSS)
    assert coarse, "no coarse-pointer block raising the control tokens"
    raised = coarse.group(1)
    for tok in ("--h-control", "--h-field", "--h-tab"):
        m = re.search(re.escape(tok) + r":(\d+)px", raised)
        assert m and int(m.group(1)) >= 44, f"{tok} is not raised to at least 44px on a coarse pointer"
