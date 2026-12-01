#!/usr/bin/env python3
"""Values with a unit that a requirement states but no input contains: a proxy for invented values.

Added after the jury review of 2026-12-01: the rule-violation metric is measured with the package's own rules, so it
favours the package by construction. This metric uses none of the package's gates. It extracts every number with a
unit (time, frequency, size, percentage, voltage, current, temperature) from each requirement and checks whether the
same value with the same unit appears anywhere in that run's inputs (needs, constraints, product decisions).

Limits, stated with the result: a value converted from an input (1 s written as 1000 ms) counts as unsupported, and a
value that appears in the inputs in another context counts as supported. So the number is a proxy, read together with
the listed examples, not a verdict on each requirement.

Usage:  python3 unsupported_values.py LABEL=REQUIREMENTS.json:NEEDS_DIR ...   (prints JSON)
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

UNIT = (r"(ns|µs|us|ms|s|sec|seconds?|min|minutes?|h|hours?|Hz|kHz|MHz|GHz|%|KiB|MiB|kB|KB|MB|bytes?|bits?|"
        r"V|mV|mA|A|°C|cycles?|periods?|ticks?)")
QTY = re.compile(r"(?<![\w.-])(\d+(?:[.,]\d+)?)\s?" + UNIT + r"(?![\w])")
NORM = {"us": "µs", "sec": "s", "second": "s", "seconds": "s", "minute": "min", "minutes": "min", "hour": "h",
        "hours": "h", "byte": "bytes", "bit": "bits", "cycle": "cycles", "period": "periods", "tick": "ticks",
        "KB": "kB"}


def quantities(text: str) -> set[tuple[str, str]]:
    out = set()
    for num, unit in QTY.findall(text):
        num = num.replace(",", ".")
        num = num.rstrip("0").rstrip(".") if "." in num else num
        out.add((num, NORM.get(unit, unit)))
    return out


def measure(req_file: Path, needs_dir: Path) -> dict:
    items = json.loads(req_file.read_text())["items"]
    known: set[tuple[str, str]] = set()
    for p in sorted(needs_dir.glob("*.md")):
        known |= quantities(p.read_text(encoding="utf-8"))
    per_item, examples = 0, []
    total_q = 0
    for it in items:
        qs = quantities(it.get("text", ""))
        total_q += len(qs)
        bad = sorted(qs - known)
        if bad:
            per_item += 1
            if len(examples) < 6:
                examples.append({"id": it["id"], "values": [" ".join(b) for b in bad], "text": it["text"][:160]})
    return {"items": len(items), "quantities": total_q, "items_with_unsupported_values": per_item,
            "per_100_items": round(100.0 * per_item / max(1, len(items)), 1), "examples": examples}


def main() -> int:
    out = {}
    for arg in sys.argv[1:]:
        label, spec = arg.split("=", 1)
        req, needs = spec.rsplit(":", 1)
        out[label] = measure(Path(req), Path(needs))
    print(json.dumps(out, indent=1, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
