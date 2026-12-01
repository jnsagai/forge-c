"""The no-model demo: an accepted project, five breaks, every one caught, then READY again (scripts/demo_no_model.py)."""
from __future__ import annotations

import subprocess
import sys

from conftest import PKG


def test_the_demo_catches_every_break_and_ends_ready(tmp_path):
    r = subprocess.run([sys.executable, "-B", str(PKG / "scripts" / "demo_no_model.py"), str(tmp_path / "demo"), "--fast"],
                       capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stdout[-2000:] + r.stderr[-2000:]
    out = r.stdout
    for expected in ("IQ-03.ambiguous-term", "IQ-12.source-missing", "TR-UNCOVERED on STK-SUP-005", "seal BLOCKED", "ReqIF",
                     "write denied", "hash mismatch", "questions for a person", "No model was called"):
        assert expected in out, expected
    report = (tmp_path / "demo" / "hi" / "packages" / "report.html").read_text()
    assert "98/98 resolved (+56 coverage rows)" in report and "15/15" in report
