#!/usr/bin/env python3
"""Count what a fresh inspection left in a requirement set, by one rule for every arm (impact report, section 7.4).

Rule: leave out findings that only say the governance file is absent (the residual set-up gives no arm one) and
coverage-matrix rows; a requirement counts once however many blocking findings name it.
Usage:  python3 residual_summary.py RECORD.json ...   (each with its RECORD.found.json next to it; prints JSON)
"""
from __future__ import annotations

import json
import sys
from pathlib import Path


def summary(record: Path) -> dict:
    rec = json.loads(record.read_text())
    found = json.loads(record.with_suffix(".found.json").read_text())["found"]
    kept = [f for f in found if "governance" not in f.get("description", "").lower()
            and not f.get("description", "").lower().startswith("coverage")]
    blocking = [f for f in kept if f.get("severity") == "blocking"]
    reqs = {f.get("target_id") for f in blocking if f.get("target_id") not in (None, "SET")}
    serious = {f.get("target_id") for f in kept if f.get("severity") in ("blocking", "major")
               and f.get("target_id") not in (None, "SET")}
    n = rec["metrics"]["items"]
    return {"judge": rec.get("inspector_model"), "items": n, "requirements_with_blocking": len(reqs),
            "per_100": round(100.0 * len(reqs) / max(1, n), 1),
            "requirements_with_blocking_or_major": len(serious),
            "serious_per_100": round(100.0 * len(serious) / max(1, n), 1), "blocking_findings": len(blocking),
            "set_level_blocking": sum(1 for f in blocking if f.get("target_id") == "SET"),
            "major_findings": sum(1 for f in kept if f.get("severity") == "major")}


if __name__ == "__main__":
    print(json.dumps({Path(a).stem: summary(Path(a)) for a in sys.argv[1:]}, indent=1))
