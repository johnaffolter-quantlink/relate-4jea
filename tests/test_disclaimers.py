"""Every domain lens must carry its disclaimer in the page, README and DEVPOST."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TPL = (ROOT / "explorer" / "wasm_template.html").read_text()
REQUIRED = {
    "law": "not legal advice",
    "finance": "not investment, tax or accounting advice",
    "health": "not medical advice",
}


def test_template_disclaimers_present():
    block = re.search(r"const DISC=\{(.*?)\}\};", TPL, re.S)
    assert block, "DISC catalog missing"
    for dom, phrase in REQUIRED.items():
        m = re.search(dom + r":\{t:'([^']*)'", block.group(1))
        assert m and phrase in m.group(1).lower(), dom


def test_pages_call_disclaimer_hooks():
    for hook in ("needDisc(", "discHtml(['law','finance','health'])", "firstrun", "Drafted by a model"):
        assert hook in TPL, hook
    assert 'id="foot"' in TPL


def test_docs_carry_text():
    for name in ("README.md", "DEVPOST.md"):
        txt = (ROOT / name).read_text().lower()
        for phrase in REQUIRED.values():
            assert phrase in txt, (name, phrase)


def test_clinical_page_has_health_disclaimer():
    page = (ROOT / "clinical" / "examples" / "site" / "index.html").read_text().lower()
    assert "not medical advice" in page
    assert "quant" + "link" not in page
