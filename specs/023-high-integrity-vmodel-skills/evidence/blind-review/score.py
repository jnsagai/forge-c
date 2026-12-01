#!/usr/bin/env python3
"""Unblind SHEET.md after scoring: check key.json against key.sha256, then summarise the scores per arm."""
import hashlib
import json
import re
from pathlib import Path

here = Path(__file__).resolve().parent
raw = (here / "key.json").read_text()
assert hashlib.sha256(raw.encode()).hexdigest() == (here / "key.sha256").read_text().split()[0], "key.json changed"
arm = {k["id"]: k["arm"] for k in json.loads(raw)["key"]}
scores: dict[str, list[int]] = {"one-call": [], "package": []}
for line in (here / "SHEET.md").read_text().splitlines():
    m = re.match(r"^\| (R\d\d) \|.*?\| *([0-3]) *\|[^|]*\|[^|]*\|\s*$", line)
    if m:
        scores[arm[m.group(1)]].append(int(m.group(2)))
for a, s in scores.items():
    if s:
        print(f"{a:9} scored {len(s):2}  mean {sum(s) / len(s):.2f}  major or blocking {sum(1 for x in s if x >= 2)}")
    else:
        print(f"{a:9} not scored yet")
