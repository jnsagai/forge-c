"""Verify SQLite directory-descriptor anchoring in a disposable private directory."""

import argparse
import errno
import json
import multiprocessing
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


def check_empty_slot(root):
    parent = os.open(root, os.O_DIRECTORY | os.O_NOFOLLOW)
    name = "fresh.sqlite3"
    try:
        main = os.open(name, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=parent)
        try:
            info = os.fstat(main)
            identity = info.st_dev, info.st_ino
            previous = descriptors()
            uri = f"file:/proc/self/fd/{parent}/{name}?mode=rw"
            with closing(sqlite3.connect(uri, uri=True, isolation_level=None)) as db:
                opened = {value for fd, value in descriptors().items() if previous.get(fd) != value}
                assert identity in opened
                assert db.execute("PRAGMA journal_mode").fetchone()[0] == "delete"
                db.execute("BEGIN IMMEDIATE")
                db.execute("CREATE TABLE sample (label TEXT)")
                db.execute("INSERT INTO sample VALUES ('uncommitted')")
                assert (root / f"{name}-journal").stat().st_uid == os.getuid()
                db.execute("ROLLBACK")
                assert db.execute("SELECT COUNT(*) FROM sqlite_schema WHERE name='sample'").fetchone() == (0,)
                assert not (root / f"{name}-journal").exists()
                db.execute("BEGIN IMMEDIATE")
                db.execute("CREATE TABLE sample (label TEXT)")
                db.execute("INSERT INTO sample VALUES ('committed')")
                db.execute("COMMIT")
                assert db.execute("SELECT label FROM sample").fetchone() == ("committed",)
            assert not any((root / f"{name}-{suffix}").exists() for suffix in ("wal", "shm", "journal"))
        finally:
            os.close(main)
    finally:
        os.close(parent)


def check_interrupted_write(root):
    name = "fresh.sqlite3"
    original = (root / name).read_bytes()
    directory = os.open(root, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        uri = f"file:/proc/self/fd/{directory}/{name}"

        def interrupted():
            with closing(sqlite3.connect(f"{uri}?mode=rw", uri=True, isolation_level=None)) as db:
                db.execute("PRAGMA cache_size=3")
                db.execute("BEGIN IMMEDIATE")
                db.execute("UPDATE sample SET label='uncommitted'")
                db.execute("CREATE TABLE partial_payload (value BLOB)")
                db.executemany("INSERT INTO partial_payload VALUES (zeroblob(4096))", [()] * 128)
                os._exit(73)

        worker = multiprocessing.get_context("fork").Process(target=interrupted)
        worker.start()
        worker.join(timeout=5)
        if worker.is_alive():
            worker.kill()
            worker.join(timeout=5)
        assert worker.exitcode == 73
        journal = root / f"{name}-journal"
        assert journal.is_file() and (root / name).read_bytes() != original
        try:
            with closing(sqlite3.connect(f"{uri}?mode=ro", uri=True)) as db:
                db.execute("SELECT label FROM sample").fetchone()
        except sqlite3.OperationalError as exc:
            assert exc.sqlite_errorcode == sqlite3.SQLITE_READONLY_ROLLBACK
        else:
            raise AssertionError("Expected SQLite to require writer authority for recovery")
        assert journal.is_file()
        with closing(sqlite3.connect(f"{uri}?mode=rw", uri=True)) as db:
            assert db.execute("SELECT label FROM sample").fetchone() == ("committed",)
            assert db.execute("SELECT COUNT(*) FROM sqlite_schema WHERE name='partial_payload'").fetchone() == (0,)
        assert not journal.exists()
    finally:
        os.close(directory)


def check_replacement_after_open(root):
    root = root / "post-open"
    root.mkdir()
    named = root / "queue"
    named.mkdir()
    filename = "conductor.sqlite3"

    def create(path, value):
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("CREATE TABLE sample (n INTEGER)")
            db.execute("INSERT INTO sample VALUES (?)", (value,))

    create(named / filename, 1)
    directory = os.open(named, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        uri = f"file:/proc/self/fd/{directory}/{filename}?mode=rw"
        with closing(sqlite3.connect(uri, uri=True, isolation_level=None)) as db:
            sqlite_path = db.execute("PRAGMA database_list").fetchone()[2]
            assert sqlite_path == str(named / filename)
            moved = root / "original"
            named.rename(moved)
            named.mkdir()
            replacement = named / filename
            create(replacement, 2)
            replacement_bytes = replacement.read_bytes()
            db.execute("BEGIN IMMEDIATE")
            try:
                db.execute("UPDATE sample SET n=3")
            except sqlite3.OperationalError as exc:
                assert exc.sqlite_errorcode == sqlite3.SQLITE_READONLY_DBMOVED
            else:
                raise AssertionError("Expected SQLite to reject the moved database")
            assert not any((parent / f"{filename}-journal").exists() for parent in (moved, named))
            db.execute("ROLLBACK")
        assert replacement.read_bytes() == replacement_bytes
        assert not any((parent / f"{filename}-journal").exists() for parent in (moved, named))
    finally:
        os.close(directory)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence", type=Path, required=True)
    args = parser.parse_args()
    os.umask(0o077)
    with tempfile.TemporaryDirectory(prefix="forge-private-queue-") as temp:
        check(Path(temp))
        check_empty_slot(Path(temp))
        check_interrupted_write(Path(temp))
        check_replacement_after_open(Path(temp))
    with args.evidence.open("x", encoding="utf-8") as file:
        json.dump({"schema": "forge-c/private-queue-storage-probe/1", "sqlite": sqlite3.sqlite_version,
                   "fd_anchored_wal_and_shm": True, "opened_original_inode": True,
                   "replacement_unchanged": True, "missing_db_not_created": True,
                   "fresh_rollback_journal_bootstrap": True, "precommit_rollback_removed_data": True,
                   "committed_fresh_slot_has_no_sidecars": True,
                   "interrupted_write_needs_writer_authority_to_recover": True,
                   "interrupted_write_recovered_only_committed_data": True,
                   "sqlite_canonicalized_path_at_open": True,
                   "post_open_replacement_refused_without_sidecars": True}, file, indent=2, sort_keys=True)
        file.write("\n")


if __name__ == "__main__":
    main()
