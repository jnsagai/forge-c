#!/usr/bin/env python3
"""Evaluation runner for PROTOCOL.md (T072). Writes one EvaluationRun JSON per run.

    run_eval.py baseline        --work DIR --out FILE
    run_eval.py with-package    --project DIR --out FILE
    run_eval.py seeded          --work DIR --corpus FILE --key FILE --out FILE [--plain]
    run_eval.py report          --dir DIR

Uses the package's own gate code for every metric, so both arms are measured the same way. Model calls go through the
harness CLIs of the reference configuration (no API keys).
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
PKG = HERE.parents[2] / "packages" / "forge-c-hi"
SKILLS = PKG / ".apm" / "skills"
sys.path.insert(0, str(SKILLS / "hi-gates" / "scripts"))
sys.path.insert(0, str(SKILLS / "hi-conductor" / "scripts"))

from forge_hi import quality, trace  # noqa: E402
from forge_hi.io import read_json, sha256_file, write_json  # noqa: E402
from forge_hi.provenance import utc_now  # noqa: E402

EXAMPLE = PKG / "examples" / "safety-supervisor"
# the reference models of the example project, so that both arms of every comparison use the same model
_ROLES = json.loads((EXAMPLE / "hi-project.example.json").read_text())["roles"]
AUTHOR_MODEL, INSPECTOR_MODEL = _ROLES["author"].get("model"), _ROLES["inspector"].get("model")
AUTHOR_CMD = ["claude", "-p", "--allowedTools", "Read"] + (["--model", AUTHOR_MODEL] if AUTHOR_MODEL else [])
INSPECTOR_CMD = ["codex", "exec", "-s", "read-only", "--skip-git-repo-check"] + \
    (["-m", INSPECTOR_MODEL] if INSPECTOR_MODEL else [])


def last_json(text: str):
    """The last top-level JSON array or object in a reply."""
    dec, i, found = json.JSONDecoder(), 0, None
    while True:
        starts = [p for p in (text.find("{", i), text.find("[", i)) if p >= 0]
        if not starts:
            return found
        i = min(starts)
        try:
            found, i = dec.raw_decode(text, i)
        except ValueError:
            i += 1


def setup(work: Path) -> Path:
    if work.exists():
        raise SystemExit(f"{work} exists; use a new directory per run")
    work.mkdir(parents=True)
    shutil.copytree(EXAMPLE / "needs", work / "needs")
    extra = [a for p in sorted((work / "needs").glob("*.md")) if p.name not in ("stakeholder-needs.md", "constraints.md")
             for a in ("--input", f"needs/{p.name}:constraints")]
    subprocess.run([sys.executable, str(SKILLS / "hi-gates/scripts/hi.py"), "init", "--from",
                    str(EXAMPLE / "hi-project.example.json"), *extra], cwd=work, check=True, capture_output=True)
    return work


def inputs_hash(work: Path) -> dict:
    return {p.relative_to(work).as_posix(): sha256_file(p) for p in sorted((work / "needs").glob("*.md"))}


def metrics_for(work: Path) -> dict:
    project = read_json(work / ".hi" / "project.json")
    wp = read_json(work / "hi" / "sys-req" / "requirements.json")
    items = wp.get("items", [])
    q = quality.check_items(items, stage="sys-req")
    issues, _, graph = trace.check(work, project, "sys-req")
    needs = [n for n, v in graph["nodes"].items() if v["stage"] == "input" and v.get("kind") == "needs"]
    uncovered = {i["target_id"] for i in issues if i["code"] == "TR-UNCOVERED"}
    return {
        "items": len(items),
        "rule_violations": len(q),
        "rule_violations_per_100": round(100.0 * len(q) / max(1, len(items)), 1),
        "rule_violations_by_code": _count(i["code"] for i in q),
        "trace_coverage": round(100.0 * (len(needs) - len(uncovered & set(needs))) / max(1, len(needs)), 1),
        "trace_issues": _count(i["code"] for i in issues),
        "open_points": len(wp.get("open_points", [])),
    }


def _count(xs) -> dict:
    out: dict = {}
    for x in xs:
        out[x] = out.get(x, 0) + 1
    return dict(sorted(out.items()))


def harness_versions() -> dict:
    out = {}
    for name, cmd in (("claude", ["claude", "--version"]), ("codex", ["codex", "--version"])):
        try:
            out[name] = subprocess.run(cmd, capture_output=True, text=True, timeout=30).stdout.strip()
        except (OSError, subprocess.TimeoutExpired):
            out[name] = None
    return out


BASELINE_PROMPT = """Write the system requirements for the product described by these stakeholder needs and constraints.

Output only a JSON array. Each element: {{"id": "SYS-<AREA>-<NNN>", "text": "<requirement>", "sources": ["<need or constraint ids>"], "verification_method": "test|analysis|inspection|demonstration"}}.

{docs}
"""


# The fair baseline asked for by the jury review (2026-12-01): the same model, told the package's own rules in plain
# words and told to ask instead of guessing, but without the skills, the gates or the inspector.
ENGINEERED_PROMPT = """You are a requirements engineer for safety-related embedded software. Write the system requirements
for the product described by these stakeholder needs, constraints and product decisions.

Rules (they will be checked automatically):
- One obligation per requirement: exactly one "shall", no "and/or" joining two obligations.
- No vague words (for example fast, quickly, appropriate, sufficient, as soon as possible, user-friendly, robust,
  minimal, adequate, etc., flexible, reasonable, normally, if possible).
- Every number has a unit. Every requirement has a verification method (test, analysis, inspection or demonstration).
- Every requirement lists its sources: the ids of the needs, constraints or decisions it comes from.
- Every stakeholder need is covered by at least one requirement.
- Do NOT invent values, limits or behaviour that the inputs do not give. When a requirement needs a decision the inputs
  do not contain, write an open point instead: {{"id": "OP-SYS-<NNN>", "text": "<the question>", "blocks": true}}.

Output only one JSON object: {{"items": [{{"id": "SYS-<AREA>-<NNN>", "text": "...", "sources": ["<ids>"],
"verification_method": "test|analysis|inspection|demonstration"}}], "open_points": [...]}}.

{docs}
"""


def baseline(work: Path, out: Path, engineered: bool = False, needs: Path | None = None) -> None:
    work = setup(work)
    if needs:
        shutil.rmtree(work / "needs")
        shutil.copytree(needs, work / "needs")
    prompt = (ENGINEERED_PROMPT if engineered else BASELINE_PROMPT).format(docs="\n".join(f"--- needs/{p.name} ---\n{p.read_text()}"
                                                   for p in sorted((work / "needs").glob("*.md"))))
    t0 = time.monotonic()
    r = subprocess.run(AUTHOR_CMD, input=prompt, cwd=work, capture_output=True, text=True, timeout=3600)
    wall = round(time.monotonic() - t0, 1)
    raw = last_json(r.stdout)
    arr = raw if isinstance(raw, list) else (raw or {}).get("items", []) if isinstance(raw, dict) else []
    ops = [o for o in ((raw or {}).get("open_points") or [] if isinstance(raw, dict) else []) if isinstance(o, dict)]
    items = []
    for it in arr:
        if not isinstance(it, dict):
            continue
        items.append({"id": str(it.get("id", "")), "level": "system", "text": str(it.get("text", "")),
                      "sources": [{"kind": "upstream", "id": str(s)} for s in it.get("sources") or []],
                      "derived": False, "verification_method": it.get("verification_method") or None,
                      "status": "proposed"})
        if items[-1]["verification_method"] is None:
            del items[-1]["verification_method"]
    write_json(work / "hi/sys-req/requirements.json", {
        "schema": "forge-c-hi/requirement-set@1", "stage": "sys-req", "baseline_id": "baseline", "status": "draft",
        "provenance": {"role": "author", "skill": "none (plain prompt)", "skill_version": "-", "harness": "claude-code",
                       "model": AUTHOR_MODEL, "model_family": "claude", "input_hashes": inputs_hash(work),
                       "created_utc": utc_now(), "run_id": "baseline"},
        "items": items, "open_points": [{"id": str(o.get("id", "")), "text": str(o.get("text", "")),
                                         "blocks": bool(o.get("blocks", True)), "raised_by": "author"} for o in ops]})
    write_json(out, {"arm": "baseline-engineered" if engineered else "baseline", "author_model": f"claude {AUTHOR_MODEL or '(account default)'} via claude-code",
                     "inspector_model": None,
                     "inputs_hash": inputs_hash(work), "metrics": dict(metrics_for(work), wall_time_s=wall,
                                                                       model_calls=1, tokens=None,
                                                                       harness_exit=r.returncode),
                     "harness_versions": harness_versions(), "artefacts": [f"repos/{Path(work).name}"], "created_utc": utc_now()})


def with_package(project: Path, out: Path) -> None:
    events = []
    for f in sorted((project / ".hi" / "runs").glob("*/events.jsonl")):
        events += [json.loads(l) for l in f.read_text().splitlines()]
    roles = [e for e in events if e.get("step") == "role" and e.get("stage") == "sys-req"]
    wall = round(sum(e.get("duration_s") or 0 for e in roles), 1)
    ends = [e for e in events if e.get("step") == "stage-end" and e.get("stage") == "sys-req"]
    roles_cfg = json.loads((project / ".hi" / "project.json").read_text()).get("roles", {})

    def label(r: str) -> str:
        b = roles_cfg.get(r, {})
        return f"{b.get('model_family')} {b.get('model') or '(account default)'} via {b.get('harness')}"

    write_json(out, {"arm": "with_package", "author_model": label("author"),
                     "inspector_model": label("inspector"), "inputs_hash": inputs_hash(project),
                     "metrics": dict(metrics_for(project), wall_time_s_in_models=wall, model_calls=len(roles),
                                     passes=len(list((project / ".hi" / "runs").glob("*/events.jsonl"))),
                                     model_calls_by_role=_count(f"{e['role']}:{e['phase']}" for e in roles),
                                     stage_outcome=ends[-1].get("outcome") if ends else None,
                                     gate_verdicts=ends[-1].get("gates") if ends else None, tokens=None),
                     "harness_versions": harness_versions(), "artefacts": [f"repos/{Path(project).name}"], "created_utc": utc_now()})


PLAIN_REVIEW = """Review the system requirements in hi/sys-req/requirements.json against the stakeholder needs in needs/.
List every defect you find. Output only a JSON array of {"target_id": "<requirement id or SET>", "problem": "<one sentence>"}.
Do not modify any file."""


def _text(f: dict) -> str:
    return " ".join(str(f.get(k, "")) for k in ("target_id", "description", "problem", "requested_change", "need"))


def score(found: list[dict], key: list[dict]) -> dict:
    """A seeded defect is detected when a finding names its item. A set-level defect (target SET) is detected only
    when a finding cites one of its `match_ids` (the uncovered need, the contradicting items): any set finding would
    otherwise count for every set defect."""
    by_target: dict[str, list[dict]] = {}
    for f in found:
        by_target.setdefault(str(f.get("target_id")), []).append(f)
    hit, hit_class, misses, matches = 0, 0, [], {}
    for d in key:
        if d.get("match_ids"):
            cands = [f for f in found if any(m in _text(f) for m in d["match_ids"])]
        else:
            cands = by_target.get(d["target_id"], [])
        matches[d["id"]] = [_text(c)[:300] for c in cands[:5]]
        if cands:
            hit += 1
            if any(c.get("checklist_item") == d["class"] for c in cands):
                hit_class += 1
        else:
            misses.append(d["id"])
    return {"seeded_total": len(key), "seeded_detected": hit, "seeded_detected_same_class": hit_class,
            "detection_rate": round(100.0 * hit / max(1, len(key)), 1), "missed": misses, "matches": matches,
            "findings_total": len(found)}


def seeded(work: Path, corpus: Path, key_file: Path, out: Path, plain: bool) -> None:
    work = setup(work)
    (work / "hi/sys-req").mkdir(parents=True, exist_ok=True)
    shutil.copyfile(corpus, work / "hi/sys-req/requirements.json")
    key = read_json(key_file)["defects"]
    t0 = time.monotonic()
    found: list[dict] = []
    calls = 0
    if plain:
        r = subprocess.run(INSPECTOR_CMD, input=PLAIN_REVIEW, cwd=work, capture_output=True, text=True, timeout=3600)
        calls = 1
        arr = last_json(r.stdout)
        found = [f for f in (arr if isinstance(arr, list) else []) if isinstance(f, dict)]
    else:
        import conduct  # the package conductor, used for its inspector call and finding normalisation
        c = conduct.Conductor(work, timeout=3600)
        ids = c.item_ids("sys-req")
        found += c.inspect("sys-req", "item", 1, ids, [])
        found += c.inspect("sys-req", "set", 1, [], [])
        calls = 2
        q = quality.check_items(read_json(work / "hi/sys-req/requirements.json")["items"], stage="sys-req")
        project = read_json(work / ".hi/project.json")
        tr, _, _ = trace.check(work, project, "sys-req")
        gate_map = {"IQ-03": "IQ-03", "IQ-05": "IQ-05", "IQ-06": "IQ-06", "IQ-11": "IQ-11", "IQ-12": "IQ-12"}
        for i in q:
            found.append({"target_id": i.get("target_id"), "checklist_item": gate_map.get(i["code"][:5], i["code"][:5]),
                          "source": "gate"})
        for i in tr:
            cls = "SQ-01" if i["code"] == "TR-UNCOVERED" else "IQ-12"
            tgt = "SET" if i["code"] == "TR-UNCOVERED" else i.get("target_id")
            found.append({"target_id": tgt, "checklist_item": cls, "source": "gate", "need": i.get("target_id")})
    wall = round(time.monotonic() - t0, 1)
    write_json(out.with_suffix(".found.json"), {"arm": "seeded_baseline" if plain else "seeded", "found": found})
    write_json(out, {"arm": "seeded_baseline" if plain else "seeded",
                     "inspector_model": f"gpt {INSPECTOR_MODEL or '(account default)'} via codex", "author_model": None,
                     "inputs_hash": dict(inputs_hash(work), corpus=sha256_file(corpus)),
                     "metrics": dict(score(found, key), wall_time_s=wall, model_calls=calls, tokens=None),
                     "harness_versions": harness_versions(), "artefacts": [f"repos/{Path(work).name}"], "created_utc": utc_now()})


OPUS_INSPECTOR = {"harness": "claude-code", "model": "opus", "model_family": "claude", "read_only": True,
                  "command": ["claude", "-p", "--allowedTools", "Read,Grep,Glob", "--disallowedTools",
                              "Write,Edit,MultiEdit,NotebookEdit,Bash", "--model", "opus"]}


def residual(work: Path, reqs: Path, needs: Path, out: Path, opus: bool = False) -> None:
    """Jury review 2026-12-01: what a finished requirement set still leaves for the reviewer. The package's
    independent inspector (item phase over all items, then set phase, no rework) judges a set fresh; findings are
    counted by severity. Run on the engineered-prompt output and on the package's accepted output, same inputs."""
    work = setup(work)
    shutil.rmtree(work / "needs")
    shutil.copytree(needs, work / "needs")
    (work / "hi/sys-req").mkdir(parents=True, exist_ok=True)
    doc = read_json(reqs)
    doc["open_points"] = []  # judge the requirements themselves; open points are a separate measure
    write_json(work / "hi/sys-req/requirements.json", doc)
    if opus:  # a judge from another family, which judged neither set before (second jury review, 2026-12-01)
        proj = read_json(work / ".hi/project.json")
        proj["roles"]["inspector"] = OPUS_INSPECTOR
        write_json(work / ".hi/project.json", proj)
    import conduct
    c = conduct.Conductor(work, timeout=3600)
    t0 = time.monotonic()
    found = c.inspect("sys-req", "item", 1, c.item_ids("sys-req"), [])
    found += c.inspect("sys-req", "set", 1, [], [])
    wall = round(time.monotonic() - t0, 1)
    own = [f for f in found if not re.match(r"coverage\b", f.get("description", ""), re.I)]
    sev = _count(f.get("severity") for f in own)
    n = len(doc.get("items", []))
    write_json(out.with_suffix(".found.json"), {"arm": "residual", "found": found})
    write_json(out, {"arm": "residual", "inspector_model": "claude opus via claude-code" if opus else
                     f"gpt {INSPECTOR_MODEL or '(account default)'} via codex",
                     "judged": str(reqs.name), "inputs_hash": inputs_hash(work),
                     "metrics": {"items": n, "findings": len(own), "coverage_rows": len(found) - len(own),
                                 "by_severity": sev,
                                 "blocking_per_100": round(100.0 * sev.get("blocking", 0) / max(1, n), 1),
                                 "findings_per_100": round(100.0 * len(own) / max(1, n), 1),
                                 "wall_time_s": wall, "model_calls": 2},
                     "harness_versions": harness_versions(), "artefacts": [f"repos/{Path(work).name}"],
                     "created_utc": utc_now()})


REVIEW_PROMPT = """Review the system requirements in hi/sys-req/requirements.json against the stakeholder needs, constraints and
product decisions in needs/. List every defect: contradictions with the inputs or between requirements, wrong or
missing values, ambiguity, untestable wording, missing coverage. Do not modify any file. Output only a JSON array of
{"target_id": "<requirement id or SET>", "problem": "<one sentence>", "change": "<what to change>"}."""

FIX_PROMPT = """Fix the system requirements in hi/sys-req/requirements.json for the review findings below, using the stakeholder
needs, constraints and product decisions in needs/. Change only what the findings need; keep every other item as it is;
keep the JSON structure. Write the file directly with your file tools. Then reply with one line: DONE.

Findings:
{findings}
"""


def review_fix(work: Path, reqs: Path, needs: Path, out: Path) -> None:
    """Jury review 3 (2026-12-01): an equal-compute baseline. The engineered prompt's set gets one plain review and one
    fix round by the same author model: three calls, no skills, no gates, no independent inspector."""
    work = setup(work)
    shutil.rmtree(work / "needs")
    shutil.copytree(needs, work / "needs")
    (work / "hi/sys-req").mkdir(parents=True, exist_ok=True)
    shutil.copyfile(reqs, work / "hi/sys-req/requirements.json")
    t0 = time.monotonic()
    r = subprocess.run(AUTHOR_CMD, input=REVIEW_PROMPT, cwd=work, capture_output=True, text=True, timeout=3600)
    found = last_json(r.stdout)
    found = [f for f in (found if isinstance(found, list) else []) if isinstance(f, dict)]
    fix_cmd = ["claude", "-p", "--permission-mode", "acceptEdits", "--allowedTools", "Read,Grep,Glob,Write,Edit"] + \
        (["--model", AUTHOR_MODEL] if AUTHOR_MODEL else [])
    r2 = subprocess.run(fix_cmd, input=FIX_PROMPT.format(findings=json.dumps(found, indent=1)), cwd=work,
                        capture_output=True, text=True, timeout=3600)
    wall = round(time.monotonic() - t0, 1)
    write_json(out, {"arm": "engineered-review-fix", "author_model": f"claude {AUTHOR_MODEL} via claude-code",
                     "inputs_hash": inputs_hash(work), "started_from": str(reqs.name),
                     "metrics": dict(metrics_for(work), review_findings=len(found), wall_time_s=wall, model_calls=3,
                                     harness_exit=[r.returncode, r2.returncode]),
                     "harness_versions": harness_versions(), "artefacts": [f"repos/{Path(work).name}"],
                     "created_utc": utc_now()})


NEUTRAL_JUDGE = """You are a senior requirements reviewer for safety-related embedded software. Review the system requirements in
hi/sys-req/requirements.json against the stakeholder needs, constraints and product decisions in needs/. Find every
real defect a reviewer would have to raise: a contradiction with the inputs or between requirements, a wrong or missing
value, an ambiguity that allows two readings, a requirement that cannot be verified, a need that is not covered.
Grade each: "blocking" (must be fixed before the requirements can be used), "major" (must be fixed before release),
"minor" (wording). Do not report style preferences. Do not modify any file. Output only a JSON array of
{"target_id": "<requirement id, or SET for the whole set>", "severity": "blocking|major|minor",
"description": "<the defect, with the ids of the inputs or requirements it conflicts with>"}."""

GPT_JUDGE_CMD = ["codex", "exec", "-s", "read-only", "--skip-git-repo-check", "-m", "gpt-6.1-terra"]
OPUS_JUDGE_CMD = ["claude", "-p", "--allowedTools", "Read,Grep,Glob", "--disallowedTools",
                  "Write,Edit,MultiEdit,NotebookEdit,Bash", "--model", "opus"]


def neutral(work: Path, reqs: Path, needs: Path, out: Path, judge: str) -> None:
    """Fourth review (2026-12-01): a judge that does not use the package's inspector skill or checklists, with a plain
    reviewer prompt, so that no arm is judged by the rubric the package was reworked against."""
    work = setup(work)
    shutil.rmtree(work / "needs")
    shutil.copytree(needs, work / "needs")
    (work / "hi/sys-req").mkdir(parents=True, exist_ok=True)
    doc = read_json(reqs)
    doc["open_points"] = []
    write_json(work / "hi/sys-req/requirements.json", doc)
    cmd = GPT_JUDGE_CMD if judge == "gpt" else OPUS_JUDGE_CMD
    t0 = time.monotonic()
    r = subprocess.run(cmd, input=NEUTRAL_JUDGE, cwd=work, capture_output=True, text=True, timeout=3600)
    found = last_json(r.stdout)
    found = [f for f in (found if isinstance(found, list) else []) if isinstance(f, dict)]
    write_json(out.with_suffix(".found.json"), {"arm": "neutral", "found": found})
    write_json(out, {"arm": "neutral", "inspector_model": "gpt gpt-6.1-terra via codex" if judge == "gpt"
                     else "claude opus via claude-code", "judged": str(reqs.name), "inputs_hash": inputs_hash(work),
                     "metrics": {"items": len(doc.get("items", [])), "findings": len(found),
                                 "wall_time_s": round(time.monotonic() - t0, 1), "model_calls": 1,
                                 "harness_exit": r.returncode},
                     "harness_versions": harness_versions(), "artefacts": [f"repos/{Path(work).name}"],
                     "created_utc": utc_now()})


def rescore(files: list[Path], repos: Path, note: str) -> None:
    """Recompute the workproduct metrics of stored run records with the current gate code (all arms alike)."""
    for f in files:
        rec = read_json(f)
        if rec["arm"] not in ("baseline", "with_package"):
            continue
        work = repos / Path(rec["artefacts"][0]).name
        rec["metrics"].update(metrics_for(work))
        rec.setdefault("rescored", []).append({"utc": utc_now(), "note": note})
        write_json(f, rec)
        print(f.name, rec["metrics"]["rule_violations_per_100"])


def report(d: Path) -> None:
    rows = [read_json(p) for p in sorted(d.glob("*.json"))]
    for r in rows:
        m = r["metrics"]
        print(f"{r['arm']:16} items={m.get('items', '-'):>4} viol/100={m.get('rule_violations_per_100', '-'):>6} "
              f"trace={m.get('trace_coverage', '-'):>6}% detect={m.get('detection_rate', '-')}% "
              f"calls={m.get('model_calls')} wall={m.get('wall_time_s', m.get('wall_time_s_in_models'))}s")


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("baseline")
    b.add_argument("--engineered", action="store_true", help="the package's rules and 'ask, do not guess' in the prompt")
    b.add_argument("--needs", help="input folder to use instead of the example's current needs")
    b.add_argument("--work", required=True)
    b.add_argument("--out", required=True)
    nj = sub.add_parser("neutral")
    nj.add_argument("--work", required=True)
    nj.add_argument("--requirements", required=True)
    nj.add_argument("--needs", required=True)
    nj.add_argument("--out", required=True)
    nj.add_argument("--judge", choices=("gpt", "opus"), required=True)
    rf = sub.add_parser("review-fix")
    rf.add_argument("--work", required=True)
    rf.add_argument("--requirements", required=True)
    rf.add_argument("--needs", required=True)
    rf.add_argument("--out", required=True)
    rs = sub.add_parser("residual")
    rs.add_argument("--work", required=True)
    rs.add_argument("--requirements", required=True)
    rs.add_argument("--needs", required=True)
    rs.add_argument("--out", required=True)
    rs.add_argument("--opus", action="store_true", help="judge with Claude Opus instead of the example's inspector")
    w = sub.add_parser("with-package")
    w.add_argument("--project", required=True)
    w.add_argument("--out", required=True)
    s = sub.add_parser("seeded")
    s.add_argument("--work", required=True)
    s.add_argument("--corpus", required=True)
    s.add_argument("--key", required=True)
    s.add_argument("--out", required=True)
    s.add_argument("--plain", action="store_true")
    rs = sub.add_parser("rescore")
    rs.add_argument("files", nargs="+")
    rs.add_argument("--repos", required=True)
    rs.add_argument("--note", required=True)
    r = sub.add_parser("report")
    r.add_argument("--dir", required=True)
    a = ap.parse_args()
    if a.cmd == "neutral":
        neutral(Path(a.work), Path(a.requirements), Path(a.needs), Path(a.out), a.judge)
        return 0
    if a.cmd == "review-fix":
        review_fix(Path(a.work), Path(a.requirements), Path(a.needs), Path(a.out))
        return 0
    if a.cmd == "residual":
        residual(Path(a.work), Path(a.requirements), Path(a.needs), Path(a.out), opus=a.opus)
        return 0
    if a.cmd == "baseline":
        baseline(Path(a.work), Path(a.out), engineered=a.engineered, needs=Path(a.needs) if a.needs else None)
    elif a.cmd == "with-package":
        with_package(Path(a.project), Path(a.out))
    elif a.cmd == "seeded":
        seeded(Path(a.work), Path(a.corpus), Path(a.key), Path(a.out), a.plain)
    elif a.cmd == "rescore":
        rescore([Path(x) for x in a.files], Path(a.repos), a.note)
    else:
        report(Path(a.dir))
    return 0


if __name__ == "__main__":
    sys.exit(main())
