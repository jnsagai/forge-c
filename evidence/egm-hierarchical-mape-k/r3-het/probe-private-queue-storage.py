"""Verify SQLite directory-descriptor anchoring in a disposable private directory."""

import argparse
import errno
import json
import os
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path


def descriptors():
    result = {}
    for entry in os.listdir("/proc/self/fd"):
        fd = int(entry)
        try:
            info = os.fstat(fd)
        except OSError as exc:
            if exc.errno != errno.EBADF:
                raise
            continue
        result[fd] = info.st_dev, info.st_ino
    return result


def create_fixture(path, label):
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("CREATE TABLE sample (label TEXT)")
        db.execute("INSERT INTO sample VALUES (?)", (label,))
    info = path.stat()
    return info.st_dev, info.st_ino


def check(root):
    named = root / "queue"
    named.mkdir(mode=0o700)
    original_id = create_fixture(named / "conductor.sqlite3", "original")
    directory = os.open(named, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        anchored = f"file:/proc/self/fd/{directory}"
        original = root / "original"
        named.rename(original)
        named.mkdir(mode=0o700)
        replacement_path = named / "conductor.sqlite3"
        replacement_id = create_fixture(replacement_path, "replacement")
        replacement_bytes = replacement_path.read_bytes()
        previous = descriptors()
        with closing(sqlite3.connect(f"{anchored}/conductor.sqlite3?mode=rw", uri=True)) as db:
            opened = {identity for fd, identity in descriptors().items() if previous.get(fd) != identity}
            assert original_id in opened and replacement_id not in opened
            assert os.fstat(directory).st_ino != named.stat().st_ino
            assert db.execute("SELECT label FROM sample").fetchone()[0] == "original"
            for sidecar in ("conductor.sqlite3-wal", "conductor.sqlite3-shm"):
                assert (original / sidecar).stat().st_uid == os.getuid()
                assert not (named / sidecar).exists()
        assert replacement_bytes == replacement_path.read_bytes()

        missing_uri = f"{anchored}/absent.sqlite3?mode=rw"
        try:
            with closing(sqlite3.connect(missing_uri, uri=True)):
                raise AssertionError("Existing-only SQLite accepted an absent database")
        except sqlite3.OperationalError as exc:
            assert exc.sqlite_errorcode == sqlite3.SQLITE_CANTOPEN
        assert not (original / "absent.sqlite3").exists()
    finally:
        os.close(directory)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence", type=Path, required=True)
    args = parser.parse_args()
    os.umask(0o077)
    with tempfile.TemporaryDirectory(prefix="forge-private-queue-") as temp:
        check(Path(temp))
    with args.evidence.open("x", encoding="utf-8") as file:
        json.dump({"schema": "forge-c/private-queue-storage-probe/1", "sqlite": sqlite3.sqlite_version,
                   "fd_anchored_wal_and_shm": True, "opened_original_inode": True,
                   "replacement_unchanged": True, "missing_db_not_created": True}, file, indent=2, sort_keys=True)
        file.write("\n")


if __name__ == "__main__":
    main()
