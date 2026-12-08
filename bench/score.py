"""Score arm answer files against truth.json.   python3 bench/score.py bench/runs/*.json
Exact match per question after light normalisation (case, whitespace, 'orderset:' prefix, int-like strings). No partial credit."""

import json
import re
import sys
from pathlib import Path

B = Path(__file__).resolve().parent
truth = json.loads((B / "truth.json").read_text())
qs = {q["id"]: q for q in json.loads((B / "questions.json").read_text())["questions"]}


def n(x):
    if isinstance(x, bool):
        return x
    if isinstance(x, (int, float)):
        return int(x) if float(x).is_integer() else x
    if isinstance(x, str):
        s = re.sub(r"^orderset:", "", x.strip(), flags=re.I).strip().lower()
        s = re.sub(r"\s+", " ", s)
        return int(s) if re.fullmatch(r"-?\d+", s) else s
    if isinstance(x, (list, tuple)):
        return [n(i) for i in x]
    return x


def ok(q, got, want):
    t = qs[q]["type"]
    if got is None:
        return False
    if t == "set":
        return isinstance(got, list) and sorted(map(str, n(got))) == sorted(map(str, n(want)))
    return n(got) == n(want)


def main(paths):
    rows = []
    for p in paths:
        d = json.loads(Path(p).read_text())
        ans = d.get("answers", d)
        res = {q: ok(q, ans.get(q), truth[q]) for q in qs}
        rows.append((Path(p).stem, res, d.get("calls"), d.get("minutes")))
    print("| run | " + " | ".join(qs) + " | correct | calls |")
    print("|---|" + "---|" * (len(qs) + 2))
    for name, res, calls, mins in rows:
        print(
            f"| {name} | "
            + " | ".join("✓" if v else "✗" for v in res.values())
            + f" | {sum(res.values())} / {len(qs)} | {calls} |"
        )
    return rows


if __name__ == "__main__":
    main(sys.argv[1:])
