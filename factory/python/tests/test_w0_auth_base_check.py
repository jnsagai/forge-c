"""W0 rev 3.1 P0 tool (`tools/w0_auth_base_check.py`) on a fake user manager: unit files and loaded units, path
collection without credential values, JSON-named origins, the read-only Line queue, the would-be-allowed flag, the
root owner/mode report and the failure rules. No systemctl and no production file is used."""
from __future__ import annotations

import importlib.util
import json
import sqlite3
import subprocess
from pathlib import Path

import pytest
from forge_factory.afo import authz
from forge_factory.common import REPO_ROOT

spec = importlib.util.spec_from_file_location("w0_auth_base_check", REPO_ROOT / "tools/w0_auth_base_check.py")
P0 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(P0)


@pytest.fixture
def host(tmp_path, monkeypatch):
    root = tmp_path / "root"
    root.mkdir(mode=0o700)
    root.chmod(0o700)
    monkeypatch.setattr(authz, "WAIVER_ROOTS", (root,))
    origin = tmp_path / "soak-intake.json"
    origin.write_text(json.dumps({"line_origin": {"auth_base": str(root / "soak-auth"), "campaign_path": "/srv/c.yaml"}}))
    envfile = tmp_path / "unit.env"
    envfile.write_text(f"FORGE_LINE_SOAK_DIR={tmp_path}/soak\nFORGE_SECRET_TOKEN=abc123\nOTHER=/x\n")
    state = tmp_path / "state"
    (state / "supervisor").mkdir(parents=True)
    with sqlite3.connect(state / "supervisor/line-queue.sqlite3") as conn:
        conn.execute("CREATE TABLE orders (doc TEXT)")
        conn.execute("INSERT INTO orders VALUES (?)", (json.dumps({"origin": {"auth_base": "/srv/line-auth"}}),))
    texts = {
        "forge-line-a.service": f"[Service]\nEnvironment=FORGE_STATE_DIR={state} FORGE_API_KEY=sk-secret\n"
                                f"EnvironmentFile=-{envfile}\nExecStart=/usr/bin/python -m x --intake {origin}\n"
                                "WorkingDirectory=/srv/repo\n",
        "forge-cpu-qual@.service": f"[Service]\nExecStart=/usr/bin/python -m y --root {root}/run-%i\n",
    }
    listing = {("list-units",): "forge-line-a.service loaded active running A\n",
               ("list-unit-files",): "forge-line-a.service enabled enabled\nforge-cpu-qual@.service static -\n"}

    def systemctl(*args):
        if args[0] in ("list-units", "list-unit-files"):
            return listing[(args[0],)]
        if args[0] == "cat":
            return texts.get(args[1], "")
        if args[0] == "show":
            return "LoadState=loaded\nEnvironment=\nWorkingDirectory=\n" if args[1] == "forge-line-a.service" else \
                "LoadState=not-found\n"
        raise AssertionError(args)

    monkeypatch.setattr(P0, "_systemctl", systemctl)
    monkeypatch.setattr(P0.subprocess, "run", lambda *a, **k: pytest.fail("no subprocess"))
    return type("H", (), {"root": root, "tmp": tmp_path, "state": state})


def run(tmp_path, *args):
    out = tmp_path / "report.json"
    rc = P0.main(["--out", str(out), *args])
    return rc, json.loads(out.read_text())


def test_unit_files_and_loaded_units_are_both_checked(host, capsys):
    rc, report = run(host.tmp)
    units = {u["unit"]: u for u in report["units"]}
    assert set(units) == {"forge-line-a.service", "forge-cpu-qual@.service"}
    assert report["counts"]["loaded"] == 1 and report["counts"]["unit_files"] == 2
    line = units["forge-line-a.service"]
    sources = {b["source"]: b for b in line["bases"]}
    assert sources["env:FORGE_LINE_SOAK_DIR"]["path"] == f"{host.tmp}/soak"
    assert "env:FORGE_API_KEY" not in sources and "env:FORGE_SECRET_TOKEN" not in sources
    assert "sk-secret" not in json.dumps(report) and "abc123" not in json.dumps(report)
    assert {b["path"] for b in line["bases"] if b["source"] == "line_origin"} == {"/srv/line-auth"}
    soak = [b for b in line["bases"] if b["source"].startswith("json_origin:")]
    assert {b["path"] for b in soak} == {str(host.root / "soak-auth"), "/srv/c.yaml"}
    # the soak auth base does not exist yet but lies below the root: would be allowed once created -> FAIL
    flagged = [f for f in report["failures"] if f.get("would_be_allowed_once_created")]
    assert [f["path"] for f in flagged if f["unit"] == "forge-line-a.service"] == [str(host.root / "soak-auth")]
    # the template unit names the root in its argv
    assert {"unit": "forge-cpu-qual@.service", "names_waiver_root": [str(host.root)]} in report["failures"]
    assert rc == 1 and report["result"] == "FAIL"


def test_qualification_units_may_use_the_roots_and_roots_must_be_private(host):
    rc, report = run(host.tmp, "--qualification-unit", "forge-line-a.service",
                     "--qualification-unit", "forge-cpu-qual@.service")
    assert rc == 0 and report["result"] == "PASS", report["failures"]
    root = report["waiver_roots"][0]
    assert root["exists"] and root["private"] and root["mode"] == "0o700" and root["owner_is_self"]
    host.root.chmod(0o770)
    rc, report = run(host.tmp, "--qualification-unit", "forge-line-a.service",
                     "--qualification-unit", "forge-cpu-qual@.service")
    assert rc == 1 and {"waiver_root": str(host.root), "reason": "NOT_PRIVATE", "owner": report["waiver_roots"][0]["owner"],
                        "mode": "0o770"} in report["failures"]
    host.root.chmod(0o700)
    host.root.rename(host.tmp / "moved")
    rc, report = run(host.tmp, "--qualification-unit", "forge-line-a.service",
                     "--qualification-unit", "forge-cpu-qual@.service")
    assert rc == 1 and {"waiver_root": str(host.root), "reason": "MISSING"} in report["failures"]


def test_existing_base_below_the_root_is_allowed_and_fails(host):
    (host.root / "soak-auth").mkdir(mode=0o700)
    rc, report = run(host.tmp, "--qualification-unit", "forge-cpu-qual@.service")
    row = next(f for f in report["failures"] if f.get("path") == str(host.root / "soak-auth"))
    assert row["waiver_base_allowed"] is True and row["would_be_allowed_once_created"] is False and rc == 1


def test_line_queue_is_read_from_a_private_copy_with_its_wal(host, monkeypatch):
    """Rows still in the `-wal` (not checkpointed) are seen; SQLite opens only the copy, `mode=ro`."""
    db = host.state / "supervisor/line-queue.sqlite3"
    writer = sqlite3.connect(db)
    writer.execute("PRAGMA journal_mode=WAL")
    writer.execute("PRAGMA wal_autocheckpoint=0")
    writer.execute("INSERT INTO orders VALUES (?)", (json.dumps({"origin": {"auth_base": "/srv/wal-only"}}),))
    writer.commit()
    try:
        wal = db.with_name(db.name + "-wal")
        assert wal.stat().st_size > 0
        seen = []
        real = sqlite3.connect
        monkeypatch.setattr(P0.sqlite3, "connect", lambda target, **kw: seen.append(target) or real(target, **kw))
        before = {p.name: (p.stat().st_size, p.stat().st_mtime_ns) for p in db.parent.iterdir()}
        P0.QUEUES.clear()
        assert P0.line_bases(host.state) == ["/srv/line-auth", "/srv/wal-only"]
        assert len(seen) == 1 and seen[0].endswith("/line-queue.sqlite3?mode=ro") and str(db.parent) not in seen[0]
        assert {p.name: (p.stat().st_size, p.stat().st_mtime_ns) for p in db.parent.iterdir()} == before
        assert P0.QUEUES[str(db)]["wal_bytes"] == wal.stat().st_size > 0
        assert not Path(seen[0].removeprefix("file:").split("?")[0]).parent.exists()  # the private copy is removed
    finally:
        writer.close()


def test_a_root_parent_without_the_sticky_bit_is_warned(host):
    rc, report = run(host.tmp, "--qualification-unit", "forge-line-a.service",
                     "--qualification-unit", "forge-cpu-qual@.service")
    assert report["warnings"] == [] and report["waiver_roots"][0]["parent_sticky"] is False
    host.tmp.chmod(0o2771)  # like /mnt/data: group-writable, no sticky bit
    try:
        rc, report = run(host.tmp, "--qualification-unit", "forge-line-a.service",
                         "--qualification-unit", "forge-cpu-qual@.service")
        assert rc == 0 and report["result"] == "PASS"  # a warning, not a failure
        assert [w["warning"] for w in report["warnings"]] == ["PARENT_NOT_STICKY"]
        host.tmp.chmod(0o3771)  # sticky
        rc, report = run(host.tmp, "--qualification-unit", "forge-line-a.service",
                         "--qualification-unit", "forge-cpu-qual@.service")
        assert report["warnings"] == [] and report["waiver_roots"][0]["parent_sticky"] is True
    finally:
        host.tmp.chmod(0o700)


def test_lexical_rule_and_redaction(host, monkeypatch):
    assert P0.under_root_lexically(str(host.root / "a/../b")) is True
    assert P0.under_root_lexically(str(host.root) + "-sibling/x") is False
    assert P0.under_root_lexically("relative/path") is False
    assert P0._redact({"a": ["/home/u/x", "/srv"]}, "/home/u") == {"a": ["~/x", "/srv"]}


def test_the_tool_never_writes_outside_its_report(host):
    before = sorted(str(p) for p in host.tmp.rglob("*"))
    rc, _ = run(host.tmp)
    after = sorted(str(p) for p in host.tmp.rglob("*"))
    assert set(after) - set(before) == {str(host.tmp / "report.json")}
    assert subprocess  # the fixture forbids any subprocess call
