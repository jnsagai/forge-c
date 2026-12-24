"""Ordinary and private queue stores stay apart, and an ordinary store stays usable by main's code.

The first half runs one ordinary lifecycle with main's own source and with this tree, in every hand-over order, and
compares every stored row. The second half tries to open, convert or migrate each kind of store by the other's route."""
import json
import os
import shutil
import signal
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path

import pytest
from forge_factory.afo import private_prepared_launch as prepared
from forge_factory.afo import queue
from forge_factory.afo.durable import Refused
from forge_factory.common import REPO_ROOT

MAIN = "66991dcdab6dddff5e3314cda65e05d1bcf610e2"  # main before this change; production runs its schema, version 9
TESTS = Path(__file__).parent
SCENARIO = TESTS / "ordinary_queue_scenario.py"
ROUTE = "^PRIVATE_PREPARED_ROUTE_REQUIRED$"
PRIVATE_VERSIONS = (10, 11, 12, 13, 14, 15, 16, 17, 18, 19)


@pytest.fixture(scope="module")
def main_tree(tmp_path_factory):
    """Main's package, contracts and configuration, exported from this repository's history."""
    if subprocess.run(["git", "cat-file", "-e", MAIN + "^{commit}"], cwd=REPO_ROOT, capture_output=True).returncode:
        pytest.skip("main's commit is not in this clone")
    root = tmp_path_factory.mktemp("main")
    archive = subprocess.run(["git", "archive", MAIN, "factory/python/forge_factory", "config", "specs"],
                             cwd=REPO_ROOT, capture_output=True, check=True).stdout
    subprocess.run(["tar", "-x", "-C", str(root)], input=archive, check=True)
    return root


def _python(tree, state, *argv):
    env = {**os.environ, "PYTHONPATH": str(tree / "factory/python"), "FORGE_REPO_ROOT": str(tree),
           "FORGE_STATE_DIR": str(state), "PYTHONDONTWRITEBYTECODE": "1"}
    for name in ("FORGE_AFO_QUEUE_SCOPE", "FORGE_DURABLE_AUTONOMY", "FORGE_OPERATIONS_INTENT", "FORGE_OPERATIONS_PROFILE"):
        env.pop(name, None)
    return subprocess.Popen([sys.executable, *map(str, argv)], env=env, cwd=state.parent, text=True,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE)


def _lifecycle(work, trees):
    """Run the three parts in turn, each by the given tree, always at the same paths."""
    shutil.rmtree(work, ignore_errors=True)
    (work / "repo/afo-manifests").mkdir(parents=True)
    parts = []
    for part, tree in enumerate(trees, 1):
        process = _python(tree, work / "state", SCENARIO, work / "queue.sqlite3", work / "repo", part)
        out, err = process.communicate(timeout=120)
        assert process.returncode == 0, err[-2000:]
        result = json.loads(out)
        assert result.pop("module") == str((tree / "factory/python").resolve())
        parts.append(result)
    return parts


def test_ordinary_lifecycle_is_identical_to_main_in_every_handover_order(main_tree, tmp_path):
    work = tmp_path / "work"
    expected = _lifecycle(work, (main_tree,) * 3)
    codes = {name for part in expected for name, value in part["seen"] if str(value).startswith("REFUSED:")}
    assert {"conflict", "backlog", "stale epoch", "wrong nonce", "start again", "early release"} <= codes
    assert [row[0] for row in expected[0]["rows"]["afo_schema_version"]] == list(range(1, 10))
    assert len(expected[2]["rows"]["afo_request_ledger"]) == 2 and len(expected[2]["rows"]["afo_attempts"]) == 2
    for trees in ((REPO_ROOT,) * 3, (main_tree, REPO_ROOT, main_tree), (REPO_ROOT, main_tree, REPO_ROOT)):
        actual = _lifecycle(work, trees)
        for before, after in zip(expected, actual, strict=True):
            assert after["seen"] == before["seen"]
            assert after["schema"] == before["schema"]
            assert after["rows"] == before["rows"]


def test_main_and_this_tree_write_one_store_at_the_same_time(main_tree, tmp_path):
    script = tmp_path / "writer.py"
    script.write_text("import sys\nfrom forge_factory.afo.queue import Store\n"
                      "for n in range(20):\n    Store(sys.argv[1]).set_control(f'{sys.argv[2]}-{n}', '1', 'fixture', 'fixture')\n")
    path = tmp_path / "shared.sqlite3"
    running = [_python(tree, tmp_path / "state", script, path, f"{name}{n}")
               for n in range(3) for name, tree in (("main", main_tree), ("new", REPO_ROOT))]
    for process in running:
        _, err = process.communicate(timeout=120)
        assert process.returncode == 0, err[-2000:]
    store = queue.Store(path, must_exist=True)
    assert len(store.control()) == 6 * 20
    with store.tx() as c:
        assert [row[0] for row in c.execute("SELECT version FROM afo_schema_version ORDER BY rowid")] == list(range(1, 10))


@pytest.mark.parametrize("version", range(1, 10))
def test_killed_ordinary_migration_leaves_a_store_that_opens_normally(tmp_path, version):
    path = tmp_path / "killed.sqlite3"
    child = os.fork()
    if child == 0:
        calls = iter(range(1, 20))
        queue.utc_now = lambda: os.kill(os.getpid(), signal.SIGKILL) if next(calls) == version else "fixture"
        queue.Store(path)
        os._exit(0)
    assert os.waitpid(child, 0)[1] == signal.SIGKILL
    with pytest.raises(queue.QueueError, match="AUTHORITATIVE_DATABASE_"):
        queue.Store(path, must_exist=True)
    assert queue.Store(path).schema_version() == 9
    assert _schema(path) == _schema_of_new_store(tmp_path)


def _schema(path):
    with closing(sqlite3.connect(path)) as c:
        return prepared._queue_schema(c)


def _schema_of_new_store(folder):
    return _schema(queue.Store(folder / "reference.sqlite3").path)


def _private_image(version):
    with closing(sqlite3.connect(":memory:", isolation_level=None)) as c:
        c.execute("BEGIN")
        queue.Store._migrate(c, through=10)
        c.execute("INSERT INTO afo_control VALUES (?,?,?,?)", (queue.PRIVATE_INTAKE_OWNER, "fixture", "fixture", "fixture"))
        queue.Store._migrate(c, through=version)
        c.execute("COMMIT")
        return c.serialize()


def test_no_ordinary_route_applies_a_private_migration(tmp_path):
    assert queue.ORDINARY_SCHEMA_VERSION == len(queue.MIGRATIONS) == 9 and len(queue.PRIVATE_MIGRATIONS) == 2
    store = queue.Store(tmp_path / "ordinary.sqlite3")
    for reopened in (queue.Store(store.path), queue.Store(store.path, must_exist=True)):
        assert reopened.schema_version() == 9
    assert not [name for _, name, _, _ in _schema(store.path) if "private" in name]
    with store.tx() as c:
        assert not queue.private_schema_in(c) and queue.launch_scope_in(c, "any") is None


@pytest.mark.parametrize("version", PRIVATE_VERSIONS)
def test_renamed_private_store_is_refused_by_every_ordinary_open_and_unchanged(tmp_path, monkeypatch, version):
    monkeypatch.setenv("FORGE_STATE_DIR", str(tmp_path / "state"))
    path = queue.default_path()
    path.parent.mkdir(parents=True)
    path.write_bytes(_private_image(version))
    path.chmod(0o640)
    before = path.read_bytes()
    ordinary = queue.Store(tmp_path / "ordinary.sqlite3")
    ordinary._existing_only, ordinary.path = False, path  # a handle that is redirected after it was opened
    for attempt in (queue.Store, lambda: queue.Store(path), lambda: queue.Store(path, must_exist=True),
                    ordinary.schema_version, lambda: ordinary.backup(tmp_path / "copy.sqlite3"),
                    lambda: queue.ReadSnapshot(path).__enter__(), lambda: queue.Store.restore(path, tmp_path / "restored")):
        with pytest.raises(queue.QueueError, match=ROUTE):
            attempt()
    assert path.read_bytes() == before and path.stat().st_mode & 0o777 == 0o640
    assert [entry.name for entry in path.parent.iterdir()] == [path.name]
    assert not (tmp_path / "restored").exists() and not (tmp_path / "copy.sqlite3").exists()


@pytest.mark.parametrize("case", ["scope_columns_dropped", "later_version_recorded", "orders_table_dropped"])
def test_store_that_records_a_later_version_is_refused_without_its_private_columns(tmp_path, case):
    path = tmp_path / "damaged.sqlite3"
    if case == "later_version_recorded":
        queue.Store(path)
    else:
        path.write_bytes(_private_image(11))
    with closing(sqlite3.connect(path, isolation_level=None)) as c:
        c.execute("PRAGMA journal_mode=DELETE")
        if case == "later_version_recorded":
            c.execute("INSERT INTO afo_schema_version VALUES (10,'fixture'),(11,'fixture')")
        else:
            for kind, name in c.execute("SELECT type,name FROM sqlite_schema WHERE type IN ('trigger','view')").fetchall():
                c.execute(f"DROP {kind} {name}")
            if case == "orders_table_dropped":
                c.execute("DROP TABLE afo_work_orders")
            else:
                c.execute("ALTER TABLE afo_work_orders DROP COLUMN launch_envelope_sha256")
                c.execute("ALTER TABLE afo_work_orders DROP COLUMN launch_scope")
    before = path.read_bytes()
    for attempt in (lambda: queue.Store(path), lambda: queue.Store(path, must_exist=True),
                    lambda: queue.ReadSnapshot(path).__enter__(), lambda: queue.Store.restore(path, tmp_path / "restored")):
        with pytest.raises(queue.QueueError, match="^AFO_SCHEMA_VERSION_UNSUPPORTED:1[01]$"):
            attempt()
    assert path.read_bytes() == before


def test_backup_never_replaces_a_renamed_private_store(tmp_path):
    copy = tmp_path / "copy.sqlite3"
    copy.write_bytes(_private_image(11))
    before = copy.read_bytes()
    with pytest.raises(queue.QueueError, match=ROUTE):
        queue.Store(tmp_path / "ordinary.sqlite3").backup(copy)
    assert copy.read_bytes() == before


def test_snapshot_still_starts_at_the_first_read(tmp_path):
    store = queue.Store(tmp_path / "ordinary.sqlite3")
    with queue.ReadSnapshot(store.path, max_rows=1) as snapshot:
        store.set_control("paused", "1", "fixture", "fixture")
        assert snapshot.control() == {"paused": "1"}  # and the opening check used none of the row bound


@pytest.mark.parametrize("name", ["conductor.sqlite3", queue.PRIVATE_QUEUE_FILENAME])
@pytest.mark.parametrize("through", (10, 11, 12, 13))
def test_ordinary_store_cannot_be_converted_to_a_private_one(tmp_path, name, through):
    path = tmp_path / "ordinary.sqlite3"
    queue.Store(path).set_control("paused", "0", "fixture", "fixture")
    path = path.rename(tmp_path / name)
    before = path.read_bytes()
    with closing(sqlite3.connect(path, isolation_level=None)) as c:
        c.row_factory = sqlite3.Row
        with pytest.raises(queue.QueueError, match=ROUTE):
            queue.Store._migrate(c, through=through)
        with pytest.raises(Refused, match="PRIVATE_QUEUE_CUSTODY_CHANGED"):
            prepared._PrivateQueueCustody._check_queue(c, b"fixture")
    assert path.read_bytes() == before


def test_an_empty_or_missing_file_never_becomes_a_private_store_on_disk(tmp_path):
    for name in ("new.sqlite3", queue.PRIVATE_QUEUE_FILENAME):
        with closing(sqlite3.connect(tmp_path / name, isolation_level=None)) as c:
            with pytest.raises(queue.QueueError, match=ROUTE):
                queue.Store._migrate(c, through=10)
            assert not c.execute("SELECT 1 FROM sqlite_schema").fetchone()


def test_private_store_still_advances_on_its_own_route(tmp_path):
    path = tmp_path / queue.PRIVATE_QUEUE_FILENAME
    path.write_bytes(_private_image(10))
    with closing(sqlite3.connect(path, isolation_level=None)) as c:
        c.execute("BEGIN IMMEDIATE")
        queue.Store._migrate(c, through=11)
        c.execute("ROLLBACK")
        assert prepared._queue_schema(c) == prepared._prepared_queue_schema(10)
        c.execute("BEGIN IMMEDIATE")
        queue.Store._migrate(c, through=11)
        c.execute("COMMIT")
        assert prepared._queue_schema(c) == prepared._prepared_queue_schema(11)
