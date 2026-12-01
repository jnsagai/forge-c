#!/usr/bin/env python3
"""Run the agent evaluation cases in tests/evaluation/cases.json and print the results.

Each case runs its tests through tools/run_tests.sh (fake model harness: no model call, no cost).
Usage:  python3 scripts/run_evaluation.py [--json]
Exit:   0 every case passed, 1 a case failed, 2 the case file or the test runner is missing.
"""
from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
CASES = HERE / "tests" / "evaluation" / "cases.json"
RUNNER = HERE / "tools" / "run_tests.sh"


def run_case(case: dict) -> dict:
    start = time.monotonic()
    proc = subprocess.run(["sh", str(RUNNER), "-p", "no:cacheprovider", *case["tests"]],
                          cwd=HERE, capture_output=True, text=True, timeout=900)
    tail = (proc.stdout.strip().splitlines() or [""])[-1]
    return {"id": case["id"], "kind": case["kind"], "status": "PASS" if proc.returncode == 0 else "FAIL",
            "tests": len(case["tests"]), "summary": tail, "seconds": round(time.monotonic() - start, 1)}


def main() -> int:
    if not CASES.is_file() or not RUNNER.is_file():
        print(json.dumps({"status": "ERROR", "reason": "cases.json or tools/run_tests.sh missing"}))
        return 2
    cases = json.loads(CASES.read_text())["cases"]
    results = [run_case(c) for c in cases]
    failed = [r["id"] for r in results if r["status"] != "PASS"]
    if "--json" in sys.argv:
        print(json.dumps({"status": "FAIL" if failed else "PASS", "failed": failed, "results": results}, indent=1))
    else:
        print("| Case | Kind | Test functions | Result | pytest summary |")
        print("|---|---|---|---|---|")
        for r in results:
            print(f"| {r['id']} | {r['kind']} | {r['tests']} | {r['status']} | {r['summary']} |")
        print(f"\n{len(results) - len(failed)} of {len(results)} cases passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
