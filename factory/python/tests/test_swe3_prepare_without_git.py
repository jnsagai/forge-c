"""SWE.3 preparation from a source tree without Git, as a production lane runs it."""
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from forge_factory import workorder
from forge_factory.common import REPO_ROOT

PROFILE = "local-rtx-v2-omniverse2-ornith-q38-mtp3"
UNAVAILABLE = {"commit": "UNKNOWN", "dirty": None, "branch": "UNKNOWN", "basis": "NOT_AVAILABLE"}


def _seal(tree):
    """Give an exported tree the content index a lane export has: source-<tag> beside overlay-<tag>.sha256."""
    rows = "".join(f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {path.relative_to(tree)}\n"
                   for path in sorted(tree.rglob("*")) if path.is_file())
    digest = hashlib.sha256(rows.encode()).hexdigest()
    (tree.parent / f"overlay-{digest[:16]}.sha256").write_text(rows)
    return tree.rename(tree.parent / f"source-{digest[:16]}"), digest


@pytest.fixture
def export(tmp_path, monkeypatch):
    tree = tmp_path / "export"
    (tree / "config").mkdir(parents=True)
    (tree / "config/fixture.yaml").write_text("a: 1\n")
    tree, digest = _seal(tree)
    monkeypatch.setattr(workorder, "REPO_ROOT", tree)
    return tree, digest


def test_tree_without_git_records_that_no_revision_is_available(export):
    tree, digest = export
    index = {"name": tree.name, "index_sha256": digest, "indexed_files": 1, "indexed_files_match": True}
    assert workorder.prepared_factory_revision() == {**UNAVAILABLE, "source_tree": index}
    (tree / "config/fixture.yaml").write_text("a: 2\n")
    assert workorder.prepared_factory_revision()["source_tree"] == {**index, "indexed_files_match": False}
    (tree.parent / f"overlay-{digest[:16]}.sha256").write_text("a changed index\n")
    assert workorder.prepared_factory_revision() == {**UNAVAILABLE, "source_tree": None}


def test_tree_inside_another_repository_never_records_that_repository(export, monkeypatch):
    tree, _ = export
    git = ["git", "-c", "user.name=fixture", "-c", "user.email=fixture@example.invalid"]
    subprocess.run([*git, "init", "-q"], cwd=tree.parent, check=True)
    subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", "fixture"], cwd=tree.parent, check=True)
    assert workorder.factory_revision()["commit"] != "UNKNOWN"  # plain Git discovery reports the parent
    assert workorder.prepared_factory_revision()["basis"] == "NOT_AVAILABLE"
    (tree / ".git").mkdir()  # an empty folder: Git still moves up to the parent
    assert workorder.prepared_factory_revision()["basis"] == "NOT_AVAILABLE"
    (tree / ".git").rmdir()
    subprocess.run([*git, "init", "-q"], cwd=tree, check=True)
    subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", "own"], cwd=tree, check=True)
    assert workorder.prepared_factory_revision()["basis"] == "recorded_at_prepare"
    monkeypatch.setenv("GIT_DIR", str(tree.parent / ".git"))
    assert workorder.prepared_factory_revision()["basis"] == "NOT_AVAILABLE"


@pytest.mark.parametrize("case", ["parent path", "absolute path", "link", "repeated row", "empty index", "missing file"])
def test_index_that_does_not_describe_this_tree_never_matches(tmp_path, monkeypatch, case):
    outside = tmp_path / "outside.txt"
    outside.write_text("outside")
    sha = hashlib.sha256(b"outside").hexdigest()
    tree = tmp_path / "export"
    tree.mkdir()
    (tree / "own.txt").write_text("outside")
    (tree / "link").symlink_to(outside)
    rows = {"parent path": f"{sha}  ../outside.txt\n", "absolute path": f"{sha}  {outside}\n", "link": f"{sha}  link\n",
            "repeated row": f"{sha}  own.txt\n" * 2, "empty index": "", "missing file": f"{sha}  absent.txt\n"}[case]
    digest = hashlib.sha256(rows.encode()).hexdigest()
    (tmp_path / f"overlay-{digest[:16]}.sha256").write_text(rows)
    monkeypatch.setattr(workorder, "REPO_ROOT", tree.rename(tmp_path / f"source-{digest[:16]}"))
    assert workorder.prepared_factory_revision()["source_tree"]["indexed_files_match"] is False


@pytest.mark.parametrize("failure", [FileNotFoundError("git"), subprocess.TimeoutExpired(["git"], 20),
                                     subprocess.CalledProcessError(128, ["git"])])
def test_failed_git_only_stops_a_route_that_needs_the_revision(monkeypatch, failure):
    def run(*args, **kwargs):
        raise failure

    monkeypatch.setattr(workorder.subprocess, "run", run)
    assert workorder.prepared_factory_revision() == {**UNAVAILABLE, "source_tree": None}
    with pytest.raises(type(failure)):
        workorder.prepared_factory_revision(required=True)


def test_checkout_records_its_observed_revision():
    if not (REPO_ROOT / ".git").exists():
        pytest.skip("this tree has no Git")
    assert workorder.prepared_factory_revision() == {**workorder.factory_revision(), "basis": "recorded_at_prepare"}
    assert workorder.prepared_factory_revision(required=True)["basis"] == "recorded_at_prepare"


def test_every_factory_module_imports_from_a_tree_without_git(tmp_path):
    """The lane exports only some folders, so an import must need neither Git nor other files of the checkout."""
    tree = _export(tmp_path)
    script = ("import importlib, json, pkgutil, forge_factory\nfailed = {}\n"
              "for m in pkgutil.walk_packages(forge_factory.__path__, 'forge_factory.', onerror=lambda n: None):\n"
              "    if m.name.endswith('__main__'): continue\n"
              "    try: importlib.import_module(m.name)\n"
              "    except Exception as exc: failed[m.name] = repr(exc)[:200]\n"
              "print(json.dumps(failed))\n")
    result = _run(tree, tmp_path, "-c", script)
    assert result.returncode == 0, result.stderr[-1500:]
    assert json.loads(result.stdout.splitlines()[-1]) == {}


def _export(folder):
    tree = folder / "export"
    names = subprocess.run(["git", "ls-files", "-z", "config", "docs/adr", "factory", "profiles", "specs", ".fabro", "examples"],
                           cwd=REPO_ROOT, capture_output=True, check=True).stdout.decode().split("\0")[:-1]
    for name in names:
        path = Path(name)
        if path.parts[0] == "specs" and path.parts[2:3] not in (("contracts",), ("checklists",)):
            continue
        if path.parts[:3] == ("factory", "python", "tests") or path.parts[0] == "examples" and path.name != "workorder.json":
            continue
        if (REPO_ROOT / path).is_file():
            (tree / path).parent.mkdir(parents=True, exist_ok=True)
            (tree / path).write_bytes((REPO_ROOT / path).read_bytes())
    return _seal(tree)[0]


def _run(tree, folder, *argv):
    env = {**os.environ, "PYTHONPATH": str(tree / "factory/python"), "FORGE_REPO_ROOT": str(tree),
           "FORGE_STATE_DIR": str(folder / "state"), "PYTHONDONTWRITEBYTECODE": "1", "GIT_CEILING_DIRECTORIES": str(folder)}
    return subprocess.run([sys.executable, *argv], cwd=folder, env=env, capture_output=True, text=True, timeout=300)


def test_ordinary_order_prepares_from_a_sealed_export_without_git(tmp_path):
    upstream = os.environ.get("FORGE_HET_NATIVE_REVIEW_ARCHITECTURE")
    if not upstream:
        pytest.skip("Set FORGE_HET_NATIVE_REVIEW_ARCHITECTURE to an isolated accepted SWE.2 architecture")
    tree = _export(tmp_path)
    assert not (tree / ".git").exists()
    result = _run(tree, tmp_path, "-c",
                  "import sys\nfrom pathlib import Path\nfrom forge_factory.lrtx.swe3_order import load_order, prepare\n"
                  "workspace, _ = prepare('WO-NO-GIT', Path(sys.argv[1]), sys.argv[2])\n"
                  "load_order(workspace.parent / 'detailed-design')\nprint(workspace)", str(Path(upstream).resolve()), PROFILE)
    assert result.returncode == 0, result.stderr[-2000:]
    manifest = json.loads((Path(result.stdout.strip()) / ".forge-run/manifest.json").read_bytes())
    revision = manifest["factory_revision"]
    assert {key: revision[key] for key in UNAVAILABLE} == UNAVAILABLE
    assert revision["source_tree"]["name"] == tree.name and revision["source_tree"]["indexed_files_match"] is True
