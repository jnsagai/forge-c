"""Who last wrote each item and file of a stage (owner decision 2026-11-29, model switch inside a run).

The independence gate compares the author and inspector bindings. After the bindings change inside a run, work
written by the old author is judged by the new inspector, and the two may be of the same model family although the
bindings differ. The ledger keeps, per stage, the model family that last changed each item of the work product and
each other file the author writes; the conductor updates it after every author call. Units whose last writer is of
the inspector's family, or whose writer is unknown, are not independently judged and go back to the author.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from .config import stages
from .io import read_json, write_json
from . import scope

FILE = ".hi/authorship.json"
SCHEMA = "forge-c-hi/authorship@1"
GATE_WRITTEN = ("results.json", "coverage.json")  # written by the unit-test, verification and coverage gates
SKIP_PARTS = ("gates", "inspection")


def _sha(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def units(root: Path, stage: str) -> dict[str, str]:
    """`item:<id>` for each item of the stage's work products, `file:<path>` for every other file in the author's
    write scope that the author writes (not gate results, inspection records or gate logs)."""
    root = Path(root)
    st = stages()[stage]
    outputs = set(st["outputs"])
    out: dict[str, str] = {}
    for o in sorted(outputs):
        p = root / o
        if not p.is_file():
            continue
        try:
            doc = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            out[f"file:{o}"] = hashlib.sha256(p.read_bytes()).hexdigest()
            continue
        for it in doc.get("items", []) if isinstance(doc, dict) else []:
            if isinstance(it, dict) and it.get("id"):
                out[f"item:{it['id']}"] = _sha(it)
    own = scope.write_scope("author", stage)
    for f, h in scope.snapshot(root).items():
        if f in outputs or scope.violations([f], own):
            continue
        parts = f.split("/")
        if f.startswith("hi/") and (any(x in SKIP_PARTS for x in parts[2:-1]) or parts[-1] in GATE_WRITTEN
                                    and len(parts) == 3):
            continue
        out[f"file:{f}"] = h
    return out


def load(root: Path) -> dict:
    p = Path(root) / FILE
    return read_json(p) if p.is_file() else {}


def present(root: Path) -> bool:
    return (Path(root) / FILE).is_file()


def record(root: Path, stage: str, before: dict[str, str], after: dict[str, str], *, family: str, model: str,
           run_id: str) -> list[str]:
    """Units the author call added or changed now belong to `family`; removed units leave the ledger."""
    led = load(root) or {"schema": SCHEMA, "stages": {}}
    st = led["stages"].setdefault(stage, {})
    changed = sorted(k for k in after if before.get(k) != after[k])
    for k in changed:
        st[k] = {"family": (family or "").strip().lower(), "model": model, "sha256": after[k], "run_id": run_id}
    for k in [k for k in st if k not in after]:
        del st[k]
    write_json(Path(root) / FILE, led)
    return changed


def seed(root: Path, *, family: str, model: str, note: str) -> dict[str, int]:
    """Start the ledger for a project whose existing content was all written by one model (stated by `note`, which
    the person running it backs with the run records). Refuses when a ledger exists."""
    root = Path(root)
    if present(root):
        raise ValueError(f"{FILE} exists; seed only starts a ledger")
    led = {"schema": SCHEMA, "seeded": {"family": family.strip().lower(), "model": model, "note": note},
           "stages": {}}
    counts = {}
    for stage in stages():
        u = units(root, stage)
        if u:
            led["stages"][stage] = {k: {"family": family.strip().lower(), "model": model, "sha256": h,
                                        "run_id": "seed"} for k, h in u.items()}
            counts[stage] = len(u)
    write_json(root / FILE, led)
    return counts


def not_independent(root: Path, stage: str, inspector_family: str) -> list[str]:
    """Units of `stage` that the inspector's family last wrote, or whose last writer the ledger does not know
    (changed outside an author call). Empty when no ledger exists (projects that never switched bindings)."""
    if not present(root):
        return []
    fam = (inspector_family or "").strip().lower()
    known = load(root).get("stages", {}).get(stage, {})
    bad = []
    for k, h in units(root, stage).items():
        e = known.get(k)
        if e is None or e.get("sha256") != h or e.get("family") == fam:
            bad.append(k)
    return sorted(bad)
