"""verify_delivery (FR-006, FR-013, FR-014): the delivered files in the workspace against their intake fingerprints.

FROZEN: any difference is a MISMATCH (BLOCKED). FIX_ALLOWED: a changed delivered code file is CHANGED_BY_FIX only
when a CODE defect that targets that file is FIXED/VERIFIED (or IN_FIX during the fix loop); otherwise MISMATCH. The
change report lists each changed file with its defects, original and corrected fingerprints and a unified diff."""
from __future__ import annotations

import difflib
import json
import re
from pathlib import Path

from ..common import pretty_json, sha256_bytes, utc_now
from . import DELIVERY_DIR, code_mode, is_brownfield, manifest_of
from . import delivery as D

FIX_STATES = ("IN_FIX", "FIXED", "VERIFIED")


def _code_defects(ws: Path) -> list[dict]:
    out = []
    for p in sorted((Path(ws) / ".forge-run/defects").glob("DEF-*.json")):
        try:
            d = json.loads(p.read_text())
        except ValueError:
            continue
        if d.get("kind") == "CODE":
            out.append(d)
    return out


def _defect_files(d: dict, delivered: list[str] | None = None) -> set[str]:
    """Delivered files a CODE defect names (evidence `file:line` or paths in its summary). A defect found by failing
    tests names no source file: it then covers every delivered code file (the change report still links each change
    to it, and changes are confined to the scope's functions)."""
    txt = json.dumps({k: d.get(k) for k in ("location", "evidence_refs", "summary", "files")})
    named = set(re.findall(r"software/(?:ll|hal|src)/[A-Za-z0-9_.-]+\.[ch]", txt))
    return named or set(delivered or [])


def _outside_scope(old: str, new: str, rel: str, scope: set[str]) -> list[str]:
    """Functions outside the scope whose bodies a change touches (FR-014: fixes stay in scope)."""
    import difflib as _d

    from . import scope as S

    changed: set[int] = set()
    for tag, _i1, _i2, j1, j2 in _d.SequenceMatcher(None, old.splitlines(), new.splitlines()).get_opcodes():
        if tag != "equal":
            changed |= set(range(j1 + 1, max(j2, j1 + 1) + 1))
    out = []
    for d in S.index(new, rel):
        if d.name in scope or d.kind == "macro":
            continue
        end = d.line + d.body.count("\n") + 1
        if any(d.line <= n <= end for n in changed):
            out.append(d.name)
    return out


def _function_surroundings(text: str, operation: str) -> tuple[str, str] | None:
    from . import scope as S

    code = S.strip_comments(text)
    definitions = [d for d in S.FUNC_HEAD.finditer(code) if d["name"] == operation]
    if len(definitions) != 1:
        return None
    start = definitions[0].end()
    depth = 1
    for offset in range(start, len(code)):
        depth += (code[offset] == "{") - (code[offset] == "}")
        if depth == 0:
            return text[:start], text[offset:]
    return None


def _recovery_scope(old: bytes, new: bytes, path: str, defects: list[dict]) -> list[str]:
    from .recovery_conformance import DEFECT_FIELD

    linked = [d for d in defects if d.get("status") in FIX_STATES and (d.get(DEFECT_FIELD) or {}).get("path") == path]
    if len(linked) != 1:
        return []
    proof = linked[0][DEFECT_FIELD]
    if proof["original_sha256"] != sha256_bytes(old):
        return []
    a = _function_surroundings(old.decode("utf-8"), proof["operation"])
    b = _function_surroundings(new.decode("utf-8"), proof["operation"])
    return [linked[0]["id"]] if a is not None and a == b else []


def verify(ws: Path, step: str) -> dict:
    ws = Path(ws)
    m = manifest_of(ws)
    if not is_brownfield(m):
        return {"status": "NOT_APPLICABLE", "issues": []}
    mode = code_mode(m)
    store = D.stored(m["work_order"])
    defects = _code_defects(ws)
    rows, changes, issues = [], [], []
    for d in m.get("delivered") or []:
        rel, exp = d["path"], d["sha256"]
        p = ws / rel
        act = sha256_bytes(p.read_bytes()) if p.is_file() else None
        if act == exp:
            rows.append({"path": rel, "expected": exp, "actual": act, "status": "UNCHANGED"})
            continue
        if act is None:
            rows.append({"path": rel, "expected": exp, "actual": None, "status": "MISSING"})
            issues.append(f"DELIVERY_FILE_MISSING:{rel}")
            continue
        code_files = [x["path"] for x in m.get("delivered") or [] if x.get("role") == "delivered_code"]
        fixing = [x["id"] for x in defects if x.get("status") in FIX_STATES and rel in _defect_files(x, code_files)]
        outside = []
        if not m.get("vendor_code_recovery"):
            outside = _outside_scope(store.get(rel, b"").decode("utf-8", errors="replace"), p.read_text(errors="replace"),
                                     rel, set((m.get("delivery") or {}).get("scope", {}).get("functions") or []))
            if outside:
                issues.append(f"DELIVERY_CHANGE_OUTSIDE_SCOPE:{rel}:{','.join(outside[:5])}")
        from ..inspection.provided_changes import enabled as change_control
        from ..inspection.provided_changes import linked_defects

        if mode == "FROZEN" and change_control(ws):  # owner 2026-11-03 (revised): explicitly linked defects only
            fixing = [x["id"] for x in linked_defects(ws, rel)]
        if m.get("vendor_code_recovery"):
            fixing = _recovery_scope(store.get(rel, b""), p.read_bytes(), rel, defects)
            if not fixing:
                issues.append(f"VENDOR_RECOVERY_REPAIR_OUTSIDE_DEFECT:{rel}")
        ok = (mode == "FIX_ALLOWED" or (mode == "FROZEN" and not m.get("vendor_code_recovery") and change_control(ws))) \
            and d["role"] == "delivered_code" \
            and fixing and not outside
        rows.append({"path": rel, "expected": exp, "actual": act, "status": "CHANGED_BY_FIX" if ok else "MISMATCH",
                     "defects": fixing})
        if not ok:
            issues.append(f"DELIVERY_MISMATCH:{rel}" + ("" if mode == "FIX_ALLOWED" else " (FROZEN)"))
            continue
        old = store.get(rel, b"").decode("utf-8", errors="replace").splitlines(keepends=True)
        new = p.read_text(errors="replace").splitlines(keepends=True)
        changes.append({"path": rel, "defects": fixing, "original_sha256": exp, "corrected_sha256": act,
                        "diff": "".join(difflib.unified_diff(old, new, f"delivered/{rel}", f"corrected/{rel}"))})
    status = "MISMATCH" if issues else ("CHANGED_BY_FIX" if changes else "UNCHANGED")
    rec = {"schema": "forge-c/delivery-verification/0.1", "step": step, "checked_at": utc_now(), "code_mode": mode,
           "status": status, "files": rows}
    d_ = ws / DELIVERY_DIR
    d_.mkdir(parents=True, exist_ok=True)
    (d_ / f"verification-{step}.json").write_text(pretty_json(rec))
    if mode == "FIX_ALLOWED":
        (d_ / "change_report.json").write_text(pretty_json({"schema": "forge-c/change-report/0.1",
                                                            "code_mode": mode, "changes": changes}))
    return {"status": status, "issues": issues, "changes": changes, "files": rows}
