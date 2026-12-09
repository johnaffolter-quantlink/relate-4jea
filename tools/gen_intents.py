"""Write ontology/intents.json from the intent graph definition (the page routes and composes from it).

python3 tools/gen_intents.py          write
python3 tools/gen_intents.py --check  fail if the file is stale (CI)
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "harness" / "src")]
from sovharness import intent_graph  # noqa: E402

OUT = ROOT / "ontology" / "intents.json"


def main() -> int:
    text = json.dumps(intent_graph.spec(), indent=1, ensure_ascii=False) + "\n"
    if "--check" in sys.argv:
        ok = OUT.exists() and OUT.read_text() == text
        print("intents.json is current" if ok else "intents.json is stale: run python3 tools/gen_intents.py")
        return 0 if ok else 1
    OUT.write_text(text)
    print(f"wrote {OUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
