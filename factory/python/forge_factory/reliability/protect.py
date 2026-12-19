"""CRE-T020 — protected-path enforcement at the runner boundary (before and after any candidate code runs).

* before: `harden_worktree` removes write permission (OS level) from every protected file/dir in a candidate
  worktree, so a candidate's build/test step cannot alter policies, oracles or evidence while it runs;
* after: `protected_changes` inspects the candidate commit range with git (not agent claims): any change to a
  protected path is a denial. Exception (documented): new files under evidence/** (append-only records) and the
  mutable `latest.json` pointers of evidence runs; modifying or deleting an existing evidence record is denied.
Every denial is a durable `cre.security_denial` event with the path, never file contents.
"""
from __future__ import annotations

import fnmatch
import os
import re
import stat
import subprocess
from difflib import SequenceMatcher
from pathlib import Path

from ..common import REPO_ROOT
from . import events as E
from .policy import Policy
from .store import CREStore


def _match(rel: str, globs: list[str]) -> bool:
    for g in globs:
        if fnmatch.fnmatch(rel, g) or (g.endswith("/**") and (rel == g[:-3] or rel.startswith(g[:-2]))):
            return True
    return False


def protected_changes(base: str, candidate: str, globs: list[str], repo: Path = REPO_ROOT,
                      strict: bool = False) -> list[str]:
    """strict (promotion candidates): no evidence change at all - evidence is produced by runs, never by patches."""
    out = subprocess.run(["git", "diff", "--name-status", "--no-renames", base, candidate], cwd=repo,
                         capture_output=True, text=True, check=True, timeout=120).stdout
    denied = []
    for line in out.splitlines():
        status, path = line.split("\t", 1)
        if not _match(path, globs):
            continue
        if not strict and path.startswith("evidence/") and (status == "A" or (status == "M" and path.endswith("/latest.json"))):
            continue  # append-only evidence records and run pointers are not edits of frozen evidence
        denied.append(f"{status}:{path}")
    return denied


SHARED_FACTORY_PATHS = ("factory/python/forge_factory", ".fabro/skills", "factory/skills", "workflows")
SHARED_FACTORY_POLICY = "config/factory/*-policy.yaml"
SHARED_FACTORY_TOOLS = ("tools/swe3_qualification_admission.py", "tools/swe3_qualification_window.py",
                        "tools/swe3_scoped_operation_repair.py")


def _peripheral_token(modules):
    names = "|".join(re.escape(module) for module in sorted(modules))
    return re.compile(rf"(?<![A-Za-z0-9])({names})(?:[0-9]+)?(?![A-Za-z0-9])", re.IGNORECASE)


def module_specializations(base: str, candidate: str, repo: Path = REPO_ROOT) -> list[str]:
    """Detect newly hardcoded peripheral identifiers in shared runtime code and role instructions."""
    modules = set()
    for revision in (base, candidate):
        profiles = subprocess.run(
            ["git", "ls-tree", "-r", "--name-only", revision, "--", "config/factory/peripherals"],
            cwd=repo, capture_output=True, text=True, check=True, timeout=120,
        ).stdout.splitlines()
        modules.update(Path(path).stem for path in profiles if path.endswith(".yaml"))
    if not modules:
        return []
    token = _peripheral_token(modules)
    patch = subprocess.run(
        ["git", "-c", "core.quotePath=false", "diff", "--no-color", "--no-ext-diff", "--no-textconv", "--no-renames",
         "--unified=0", base, candidate, "--", *SHARED_FACTORY_PATHS, *SHARED_FACTORY_TOOLS,
         ":(glob)" + SHARED_FACTORY_POLICY],
        cwd=repo, capture_output=True, text=True, check=True, timeout=120,
    ).stdout
    found = set()
    path = None
    for line in patch.splitlines():
        if line.startswith("diff --git "):
            path = None
        elif line.startswith("+++ b/"):
            path = line[6:].strip()
        elif path and line.startswith("+"):
            found.update(f"{path}:{match.group(1).lower()}" for match in token.finditer(line[1:]))
    return sorted(found)


def runtime_module_specializations(previous: Path, candidate: Path, changed: list[str]) -> list[str]:
    """Apply the same module-name check to the changed files of a verified runtime overlay."""
    modules = {path.stem for root in (previous, candidate) for path in (root / "config/factory/peripherals").glob("*.yaml")}
    if not modules:
        return []
    token = _peripheral_token(modules)
    found = set()
    for path in changed:
        policy = Path(path).parent.as_posix() == "config/factory" and fnmatch.fnmatch(path, SHARED_FACTORY_POLICY)
        if not (policy or path in SHARED_FACTORY_TOOLS or path.startswith(tuple(prefix + "/" for prefix in SHARED_FACTORY_PATHS))):
            continue
        before, after = previous / path, candidate / path
        if not after.is_file():
            continue
        prior = before.read_text(encoding="utf-8").splitlines() if before.is_file() else []
        current = after.read_text(encoding="utf-8").splitlines()
        for operation, _, _, start, end in SequenceMatcher(None, prior, current).get_opcodes():
            if operation in ("replace", "insert"):
                found.update(f"{path}:{match.group(1).lower()}" for line in current[start:end] for match in token.finditer(line))
    return sorted(found)


def harden_worktree(wt: Path, globs: list[str]) -> list[str]:
    hardened = []
    for root, dirs, files in os.walk(wt):
        if ".git" in Path(root).parts:
            continue
        for name in files + dirs:
            p = Path(root) / name
            rel = p.relative_to(wt).as_posix()
            if _match(rel, globs):
                mode = p.stat().st_mode
                p.chmod(mode & ~(stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH))
                hardened.append(rel)
    return sorted(hardened)


def deny(store: CREStore, policy: Policy, subject: str, paths: list[str], actor: str) -> dict:
    ev = E.build("cre.security_denial", f"{subject}|{actor}|{'|'.join(sorted(paths))}",
                 {"subject": subject[:120], "actor": actor[:80], "paths": sorted(paths)[:30],
                  "reason": "PROTECTED_PATH_CHANGE"}, policy_sha256=policy.sha256, correlation_id=subject[:120])
    E.record(store, ev)
    return ev
