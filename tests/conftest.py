import sys
from pathlib import Path

for p in (Path(__file__).resolve().parents[1] / "src",):
    sys.path.insert(0, str(p))
