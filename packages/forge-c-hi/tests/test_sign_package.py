"""Optional SSH signature on a sealed package: authenticity on top of the seal's integrity hashes."""
from __future__ import annotations

import shutil
import subprocess

import pytest

from conftest import PKG

SIGN = PKG / "scripts" / "sign_package.sh"
pytestmark = pytest.mark.skipif(not shutil.which("ssh-keygen"), reason="ssh-keygen not installed")


def test_a_signed_package_verifies_and_a_changed_one_does_not(tmp_path):
    pkg = tmp_path / "pkg"
    pkg.mkdir()
    (pkg / "review.tar.gz").write_bytes(b"sealed content")
    key = tmp_path / "id"
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "reviewer", "-f", str(key)], check=True)
    assert subprocess.run(["sh", str(SIGN), "sign", str(pkg), str(key)], capture_output=True).returncode == 0
    allowed = tmp_path / "allowed"
    allowed.write_text("reviewer@example.invalid " + (tmp_path / "id.pub").read_text().split(" ", 2)[0] + " "
                       + (tmp_path / "id.pub").read_text().split(" ", 2)[1] + "\n")
    ok = subprocess.run(["sh", str(SIGN), "verify", str(pkg), str(allowed), "reviewer@example.invalid"],
                        capture_output=True, text=True)
    assert ok.returncode == 0, ok.stderr
    (pkg / "review.tar.gz").write_bytes(b"sealed content, changed")
    bad = subprocess.run(["sh", str(SIGN), "verify", str(pkg), str(allowed), "reviewer@example.invalid"],
                         capture_output=True, text=True)
    assert bad.returncode != 0
