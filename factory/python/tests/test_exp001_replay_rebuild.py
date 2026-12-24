"""EXP-001 section 2: the EXP-D28 revision chain (C1-C5) on a synthetic lane, the R3 span, the R4 variant (with
`verify_treatment`), and the Rp harness (R1 rebuild, the R6 G gate, the audit hook, the `_checkout` replica) on a
fixture Rp repository whose `forge_factory` has the same call surface as production. Model-free; production is
never read."""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from forge_factory.afo import exp001_replay as X
from forge_factory.afo.durable import Refused
from forge_factory.lrtx.swe2_acceptance import identity

GIT_ENV = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "GIT_CONFIG_NOSYSTEM": "1", "HOME": "/nonexistent",
           "GIT_AUTHOR_NAME": "fixture", "GIT_AUTHOR_EMAIL": "fixture@invalid", "GIT_COMMITTER_NAME": "fixture",
           "GIT_COMMITTER_EMAIL": "fixture@invalid", "GIT_OPTIONAL_LOCKS": "0"}


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], env=GIT_ENV, capture_output=True, check=True).stdout


def commit_tree(repo: Path, files: dict[str, str], message="fixture") -> str:
    if not (repo / ".git").exists():
        repo.mkdir(parents=True, exist_ok=True)
        git(repo, "init", "-q", "-b", "main")
    for path, text in files.items():
        target = repo / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", message)
    return git(repo, "rev-parse", "HEAD").decode().strip()


# --- EXP-D28 chain --------------------------------------------------------------------------------------------

ORDER = "WO-FIXTURE-SWE3-25"
FILES = {"factory/python/forge_factory/__init__.py": "", "factory/python/forge_factory/lrtx/swe3_phase.py": "x = 1\n",
         "config/factory/profiles/p.yaml": "id: p\n", "factory/python/tests/test_x.py": "def test(): pass\n"}


def lane_fixture(tmp_path, *, base_record=False):
    lane, state = tmp_path / "lane", tmp_path / "state"
    case = lane / "fix-case-cre-v1"
    revision = commit_tree(case / "repo", FILES)
    rows = {path: hashlib.sha256(text.encode()).hexdigest() for path, text in FILES.items()
            if path.startswith("factory/python/forge_factory/")}
    overlay = "".join(f"{value}  {path}\n" for path, value in rows.items()).encode()
    tag = hashlib.sha256(overlay).hexdigest()[:16]
    source = f"source-{tag}"
    for path, text in FILES.items():
        (lane / source / path).parent.mkdir(parents=True, exist_ok=True)
        (lane / source / path).write_text(text)
    (lane / f"overlay-{tag}.sha256").write_bytes(overlay)
    (lane / "worker/commands").mkdir(parents=True)
    (lane / "worker/commands/59-verified-correction.json").write_text(json.dumps(
        {"work_order": ORDER, "previous": "x", "through": "handoff", "source": source}))
    (lane / "worker/commands/58-verified-correction.json").write_text(json.dumps({"work_order": "OTHER", "source": "s"}))
    run = state / "workorders" / ORDER / "workspace/.forge-run"
    run.mkdir(parents=True)
    node = f'script="PYTHONPATH={lane / source}/factory/python FORGE_REPO_ROOT={lane / source} python -m x"'
    (run / "workflow.fabro").write_text(f"digraph {{\n  a [{node}]\n  b [{node}]\n}}\n")
    if base_record:
        body = {"case": "P0_L_BASE_FROM_SEALED_SOURCE", "source": source, "revision": revision,
                "tree": git(case / "repo", "rev-parse", "HEAD^{tree}").decode().strip(),
                "overlay_sha256": hashlib.sha256(overlay).hexdigest(), "files": len(FILES)}
        (case / "base.json").write_text(json.dumps({**body, "sha256": identity(body)}))
    else:
        body = {"source": source, "revision": revision, "previous_source": "source-0", "state": "CANDIDATE_VERIFIED",
                "work_order": "x", "changed": [], "replay": "r"}
        (case / "unapplied-runtime-candidate.json").write_text(json.dumps({**body, "sha256": identity(body)}))
    return lane, state, source, revision, case


@pytest.mark.parametrize("base_record", [False, True])
def test_chain_resolves_from_the_sealed_runtime_identity(tmp_path, base_record):
    lane, state, source, revision, case = lane_fixture(tmp_path, base_record=base_record)
    (lane / source / "factory/python/forge_factory/__pycache__").mkdir()
    (lane / source / "factory/python/forge_factory/__pycache__/x.pyc").write_bytes(b"ignored")
    out = X.resolve_revision(ORDER, lane=lane, state=state)
    assert (out["source"], out["revision"], out["case"], out["files"]) == (source, revision, case.name, len(FILES))
    assert out["kind"] == ("BASE_FROM_SEALED_SOURCE" if base_record else "CANDIDATE_VERIFIED")
    assert out["command"] == "59-verified-correction.json" and out["repo"] == str(case / "repo")


def _break(tmp_path, mutate, step, base_record=False):
    lane, state, source, revision, case = lane_fixture(tmp_path, base_record=base_record)
    mutate(lane=lane, state=state, source=source, case=case)
    with pytest.raises(Refused) as exc:
        X.resolve_revision(ORDER, lane=lane, state=state)
    assert exc.value.code == "BUNDLE_UNREBUILDABLE" and exc.value.detail.startswith(f"CHAIN_{step}:"), exc.value.detail


def _rewrite_record(case, **over):
    path = case / "unapplied-runtime-candidate.json"
    record = json.loads(path.read_text())
    path.write_text(json.dumps({**record, **over}))


@pytest.mark.parametrize("mutate,step", [
    (lambda lane, **_: (lane / "worker/commands/59-verified-correction.json").unlink(), "C1"),
    (lambda lane, **_: (lane / "worker/commands/60-x.json").write_text(
        (lane / "worker/commands/59-verified-correction.json").read_text()), "C1"),
    (lambda state, **_: (state / "workorders" / ORDER / "workspace/.forge-run/workflow.fabro").write_text(
        'a [script="PYTHONPATH=/other/factory/python FORGE_REPO_ROOT=/other"]'), "C2"),
    (lambda lane, source, **_: (lane / f"overlay-{source[7:]}.sha256").write_text("tampered\n"), "C3"),
    (lambda lane, source, **_: (lane / source / "factory/python/forge_factory/lrtx/swe3_phase.py").write_text("x=2\n"),
     "C3"),
    (lambda case, **_: _rewrite_record(case, revision="0" * 40), "C4"),  # self-identity broken
    (lambda case, **_: (case / "unapplied-runtime-candidate.json").unlink(), "C4"),
    (lambda lane, source, **_: (lane / source / "config/factory/profiles/p.yaml").write_text("id: q\n"), "C5"),
    (lambda lane, source, **_: (lane / source / "factory/python/tests/test_x.py").write_text("# differs\n"), "C5"),
    (lambda lane, source, **_: (lane / source / "extra.txt").write_text("not in the commit\n"), "C5"),
    (lambda lane, source, **_: os.symlink("/etc/hostname", lane / source / "link"), "C5"),
])
def test_each_chain_break_is_not_feasible(tmp_path, mutate, step):
    _break(tmp_path, mutate, step)


def test_chain_refuses_a_missing_forge_factory_file_and_a_foreign_commit(tmp_path):
    _break(tmp_path, lambda lane, source, **_: (lane / source / "factory/python/forge_factory/__init__.py").unlink(),
           "C3")  # an overlay row, caught first
    lane, state, source, revision, case = lane_fixture(tmp_path / "b")
    commit_tree(case / "repo", {"factory/python/forge_factory/new.py": "y = 1\n"})
    record = json.loads((case / "unapplied-runtime-candidate.json").read_text())
    body = {**{k: v for k, v in record.items() if k != "sha256"},
            "revision": git(case / "repo", "rev-parse", "HEAD").decode().strip()}
    (case / "unapplied-runtime-candidate.json").write_text(json.dumps({**body, "sha256": identity(body)}))
    with pytest.raises(Refused) as exc:
        X.resolve_revision(ORDER, lane=lane, state=state)
    assert exc.value.detail == "CHAIN_C5:missing factory/python/forge_factory/new.py"


def test_base_records_need_the_overlay_digest_and_the_policy_switch(tmp_path, monkeypatch):
    def wrong_overlay(case, **_):
        record = json.loads((case / "base.json").read_text())
        body = {**{k: v for k, v in record.items() if k != "sha256"}, "overlay_sha256": "0" * 64}
        (case / "base.json").write_text(json.dumps({**body, "sha256": identity(body)}))

    _break(tmp_path / "a", wrong_overlay, "C4", base_record=True)
    monkeypatch.setattr(X, "BASE_RECORDS_ACCEPTED", False)
    _break(tmp_path / "b", lambda **_: None, "C4", base_record=True)


# --- R3 and R4 ------------------------------------------------------------------------------------------------

OP = "HAL_X_Op"
HEADER = "TASK SWE.3 / propose-uspec-" + OP + ":\n"


def control_body(instructions, tail="\n\nCRITERIA (all must hold):\n- c1\n\nSOURCE E01 (sha256 x):\ns"):
    request = {"model": "m", "max_tokens": 6000, "messages": [{"role": "system", "content": "sys"},
                                                             {"role": "user", "content": HEADER + instructions + tail}]}
    return json.dumps(request).encode()


@pytest.mark.parametrize("instructions", ['Plain wording.', 'Quote " and back\\slash.', "Non-ASCII: µ – é."])
def test_span_is_anchored_after_the_header_and_escaping_matches_json_dumps(instructions):
    control = control_body(instructions, tail="\n\nSOURCE E01 (sha256 x):\n" + instructions)  # also inside a source
    start, end = X.instruction_span(control, OP, instructions)
    assert control[start:end] == json.dumps(instructions)[1:-1].encode()
    assert control[:start].endswith(json.dumps(HEADER)[1:-1].encode())
    variant, (vs, ve) = X.variant_body(control, (start, end), 'New "wording" – ok.')
    assert variant[vs:ve] == json.dumps('New "wording" – ok.')[1:-1].encode()
    assert json.loads(variant)["messages"][1]["content"].startswith(HEADER + 'New "wording" – ok.')


@pytest.mark.parametrize("body,detail", [
    (control_body("Plain.", tail="\n\nNOTHING"), "prefix"),
    (json.dumps({"messages": [{"content": "s"}, {"content": "TASK SWE.3 / propose-uspec-Other:\nPlain.\n\nSOURCE "}]}).encode(),
     "prefix"),
    (json.dumps({"messages": [{"content": "s"}, {"content": HEADER + "Plain.\n\nSOURCE "}]}, indent=1).encode(),
     "serialization"),
])
def test_span_refusals(body, detail):
    with pytest.raises(Refused) as exc:
        X.instruction_span(body, OP, "Plain.")
    assert (exc.value.code, exc.value.detail) == ("INSTRUCTION_SPAN_INVALID", detail)


DESIGN = '''EARS_FORMAT = " Use EARS."


def spec_operation(op):
    proposal_instructions = (
        f"Specify {op} for the unit-test author. "
        "Give each item an oracle." + EARS_FORMAT
    )
    return proposal_instructions
'''


def variant_repo(tmp_path, candidate_text):
    repo = tmp_path / "rp"
    files = {".fabro/skills/swe3-author/SKILL.md": "a\n", ".fabro/skills/swe3-inspector/SKILL.md": "i\n",
             X.DESIGN_PATH: DESIGN}
    baseline = commit_tree(repo, files)
    candidate = commit_tree(repo, {X.DESIGN_PATH: candidate_text}, "variant")
    return repo, baseline, candidate


def test_r4_wording_only_variant_is_verified_and_rendered(tmp_path):
    text = DESIGN.replace('f"Specify {op} for the unit-test author. "\n        "Give each item an oracle."',
                          'f"Specify {op} concisely. Give every item an oracle."')
    repo, baseline, candidate = variant_repo(tmp_path, text)
    document = X.verify_variant(repo, baseline, candidate)
    assert document["treatment"]["path"] == X.DESIGN_PATH
    assert X.render_instruction(git(repo, "show", f"{candidate}:{X.DESIGN_PATH}"), OP, " Use EARS.") == \
        f"Specify {OP} concisely. Give every item an oracle. Use EARS."
    assert X.render_instruction(DESIGN.encode(), OP, " Use EARS.") == \
        f"Specify {OP} for the unit-test author. Give each item an oracle. Use EARS."


@pytest.mark.parametrize("change", [
    lambda t: t.replace("return proposal_instructions", "return proposal_instructions.upper()"),  # code change
    lambda t: t.replace('"Give each item an oracle." + EARS_FORMAT', '"Give each item an oracle."'),  # dropped EARS
    lambda t: t.replace("f\"Specify {op}", "f\"Specify {op!r}").replace("+ EARS_FORMAT", "+ EARS_FORMAT + op"),
    lambda t: t.replace('EARS_FORMAT = " Use EARS."', 'EARS_FORMAT = " Use EARS!"'),  # second changed line
])
def test_r4_refuses_anything_but_wording(tmp_path, change):
    repo, baseline, candidate = variant_repo(tmp_path, change(DESIGN))
    with pytest.raises(Refused):
        X.verify_variant(repo, baseline, candidate)


def test_render_refuses_names_other_than_op_and_ears_format():
    with pytest.raises(Refused):
        X.render_instruction(b'proposal_instructions = f"{op}" + __import__("os").name\n', OP, "")
    with pytest.raises(Refused):
        X.render_instruction(b'proposal_instructions = other + EARS_FORMAT\n', OP, "")


# --- the Rp harness -------------------------------------------------------------------------------------------

RP_FILES = {
    "factory/python/forge_factory/__init__.py": "",
    "factory/python/forge_factory/lrtx/__init__.py": "",
    "factory/python/forge_factory/lrtx/structured.py": '''import hashlib, json


def call(p, **kw):
    raise RuntimeError("SENT")


def request_body(p, temperature=None, schema_mode="json_schema"):
    body = {"model": "m", "max_tokens": 6000, "messages": p["messages"], "stream": True,
            "stream_options": {"include_usage": True}}
    if temperature is not None:
        body["temperature"] = temperature
    body["response_format"] = {"type": schema_mode}
    return body


def _parse_json(text):
    try:
        return json.loads(text), None
    except ValueError:
        return None, "INVALID_JSON:not json"


def validate(doc, schema, path="$"):
    missing = [key for key in schema.get("required", ["items"]) if not isinstance(doc, dict) or key not in doc]
    return ["SCHEMA:" + key + " missing" for key in missing]
''',
    "factory/python/forge_factory/lrtx/swe3_tasks.py": '''import hashlib, json
from pathlib import Path
from . import structured


class TaskRunner:
    def __init__(self, ws, run, profile_id, criteria_sha):
        self.ws, self.run = Path(ws), Path(run)

    def perform(self, role, task, instructions, sources, schema, verify, *, criteria=(), receipt_only=False, **kw):
        if receipt_only:
            return None
        content = "TASK SWE.3 / " + task + ":\\n" + instructions + "\\n\\nSOURCE E01 (sha256 x):\\n" + sources[0]
        p = {"messages": [{"role": "system", "content": "sys"}, {"role": "user", "content": content}],
             "output_schema": schema}
        p["input_hash"] = hashlib.sha256(json.dumps(p, sort_keys=True).encode()).hexdigest()
        return structured.call(p, url="http://127.0.0.1:9", stream=False, temperature=0.2)
''',
    "factory/python/forge_factory/lrtx/swe3_design.py": '''import importlib
from pathlib import Path

EARS_FORMAT = " Use EARS."


def operation_sources(bundle, op):
    return {"code": None}


def spec_item(op, row, code=None):
    if row.get("bad"):
        raise ValueError("SWE3_USPEC_AUTHORITY_DIGEST_UNRESOLVED:x")
    return {"op": op, "statement": row["statement"]}


def spec_operation(runner, bundle, unit, op, design, repair=None):
    if design.get("write_to"):
        Path(design["write_to"]).write_text("forbidden")
    for action in design.get("actions", ()):
        if action == "connect":
            import socket
            socket.create_connection(("127.0.0.1", 9), timeout=1)
        elif action == "process":
            import subprocess
            subprocess.run(["true"])
        elif action == "sqlite":
            import sqlite3
            sqlite3.connect(design["database"])
    if design.get("import"):
        importlib.import_module(design["import"])

    def covers_parents(doc):
        if doc.get("import"):
            importlib.import_module(doc["import"])
        return [] if doc["items"] else ["SWE3_USPEC_PROPOSAL_EMPTY:replace the template"]

    proposal_instructions = f"Specify {op}." + EARS_FORMAT
    runner.perform("author", "propose-uspec-" + op, proposal_instructions, [bundle["text"]], {"type": "object"},
                   covers_parents, receipt_only=True)
    return runner.perform("author", "propose-uspec-" + op, proposal_instructions, [bundle["text"]],
                          {"type": "object"}, covers_parents, criteria=["c1"])
''',
    "factory/python/forge_factory/lrtx/swe3_handoff.py": '''import json
from pathlib import Path


def accepted_architecture(run):
    return json.loads((Path(run) / "accepted.json").read_text())


def review_profile():
    return {"sha256": "c" * 64, "uspec_quality": {"individual": [{"id": f"IQ-{n:02d}"} for n in range(1, 13)]}}
''',
    "factory/python/forge_factory/lrtx/swe3_review.py": '''import json


def inspect_operation_items(runner, unit, op, operation, items, bundle, profile, *, guided):
    checks = [row["id"] for row in profile["uspec_quality"]["individual"]]
    verdicts = {}
    for spec, item in items.items():
        def verify(doc):
            errors = [] if sorted(doc) == checks else ["SWE3_REVIEW_CHECKS:all twelve"]
            for key, row in doc.items():
                if row.get("status") == "FINDING" and not row.get("action"):
                    errors.append("SWE3_REVIEW_FINDING_INCOMPLETE:" + key)
            return errors

        schema = {"type": "object", "required": checks}
        text = "Inspect " + spec + " against " + ",".join(checks) + "."
        sources = [json.dumps(item, sort_keys=True) + "\\n" + json.dumps(operation, sort_keys=True)]
        if guided:  # a retained-receipt probe: no receipts in an empty run, nothing sent
            runner.perform("inspector", "inspect-" + spec + "-1", text, sources, schema, verify,
                           receipt_only=True)
        if item.get("targeted"):
            runner.perform("inspector", "inspect-" + spec + "-92", text, sources, schema, verify)
        verdicts[spec] = runner.perform("inspector", "inspect-" + spec + "-1", text, sources, schema, verify)
    return verdicts
''',
    "factory/python/forge_factory/lrtx/swe3_sources.py": '''from pathlib import Path


def open_sources(architecture, source):
    return {"text": (Path(architecture) / "source.txt").read_text()}
''',
    "factory/python/forge_factory/lrtx/swe3_module.py": '''import hashlib


def binding(bundle):
    return hashlib.sha256(bundle["text"].encode()).hexdigest()
''',
    "factory/python/forge_factory/lrtx/swe3_order.py": '''import json
from pathlib import Path


def load_order(root):
    return json.loads((Path(root) / "order.json").read_text())
''',
}


@pytest.fixture
def rp(tmp_path):
    clone = tmp_path / "rp-clone"
    revision = commit_tree(clone, RP_FILES)
    data = tmp_path / "production"
    arch = data / "inputs/architecture"
    arch.mkdir(parents=True)
    (arch / "accepted.json").write_text(json.dumps({"source": {"order": "WO-SWE1"}}))
    (arch / "source.txt").write_text("the operation source")
    order_dir = data / "order"
    order_dir.mkdir()
    (order_dir / "order.json").write_text(json.dumps({"architecture": str(arch), "criteria_sha256": "c" * 64,
                                                      "profile": "p", "module_rules_sha256": hashlib.sha256(
                                                          b"the operation source").hexdigest()}))
    (data / "design.json").write_text(json.dumps({"answer": {}}))
    root = tmp_path / "replay"
    root.mkdir(mode=0o700)
    job = {"kind": "rebuild_author", "order_dir": str(order_dir), "design_receipt": str(data / "design.json"),
           "unit": "U", "op": OP, "workspace": str(root / "rp-ws"), "run": str(root / "rp-runs/i/control/author")}

    def harness(n, extra=None, revision_=None):
        return X.run_harness(sys.executable, clone, revision_ or revision, {**job, **(extra or {})},
                             pycache=root / f"pycache/h{n}", state=root / "rp-state",
                             protected=[str(data)], writable=[str(root)])

    return type("RP", (), {"clone": clone, "revision": revision, "harness": staticmethod(harness), "data": data,
                           "order_dir": order_dir})


def expected_request(instructions=f"Specify {OP}. Use EARS."):
    content = "TASK SWE.3 / propose-uspec-" + OP + ":\n" + instructions + "\n\nSOURCE E01 (sha256 x):\nthe operation source"
    messages = [{"role": "system", "content": "sys"}, {"role": "user", "content": content}]
    p = {"messages": messages, "output_schema": {"type": "object"}}
    input_hash = hashlib.sha256(json.dumps(p, sort_keys=True).encode()).hexdigest()
    request = {"model": "m", "max_tokens": 6000, "messages": messages, "stream": False, "temperature": 0.2,
               "response_format": {"type": "json_schema"}}
    return {"input_hash": input_hash, "request": request}


def test_r1_rebuild_through_the_recorder_and_the_g_gate(rp):
    out = rp.harness(1)
    capture = expected_request()
    assert X.r1_holds(out, capture), out
    assert out["instructions"] == f"Specify {OP}. Use EARS." and out["temperature"] == 0.2
    assert not X.r1_holds(out, {**capture, "input_hash": "0" * 64})
    changed = json.loads(json.dumps(capture))
    changed["request"]["max_tokens"] = 6001
    assert not X.r1_holds(out, changed)
    control = out["body"].encode()
    assert X.instruction_span(control, OP, out["instructions"])
    rows = json.dumps({"items": [{"statement": "a"}, {"statement": "b", "bad": True}]})
    for n, (text, finish, g, issues) in enumerate([
            (rows, "stop", "VALID", []),
            ('{"items": []}', "stop", "REVISE", ["SWE3_USPEC_PROPOSAL_EMPTY"]),
            ("not json", "stop", "REVISE", ["INVALID_JSON"]),
            (rows, "length", "REVISE", ["OUTPUT_TRUNCATED_AT_RESERVE"]),
            ('{"other": 1}', "stop", "REVISE", ["SCHEMA"])], start=2):
        scored = rp.harness(n, {"reply_text": text, "finish_reason": finish})
        assert (scored["g"], scored["issues"]) == (g, issues), text
        assert X.g_calibrated(scored, {"result": g, "issues": issues})
    assert rp.harness(9, {"reply_text": rows, "finish_reason": "stop"})["render_rate"] == 1.0


def test_harness_refuses_writes_dirty_clones_and_another_revision(rp, tmp_path):
    with pytest.raises(Refused) as exc:
        rp.harness(1, {"design_receipt": str(_design(rp.data, write_to=str(rp.data / "x.txt")))})
    assert "EXP001_HARNESS_WRITE_REFUSED" in exc.value.detail and not (rp.data / "x.txt").exists()
    with pytest.raises(Refused) as exc:
        rp.harness(2, revision_="0" * 40)
    assert "RP_REVISION_CHANGED" in exc.value.detail
    (rp.clone / "untracked.py").write_text("")
    with pytest.raises(Refused) as exc:
        rp.harness(3)
    assert "RP_CLONE_DIRTY" in exc.value.detail
    (rp.clone / "untracked.py").unlink()
    # an untracked module hidden from `git status` is still refused: loaded modules must be tracked
    (rp.clone / "factory/python/forge_factory/lrtx/extra.py").write_text("")
    (rp.clone / ".git/info/exclude").write_text("extra.py\nsitecustomize.py\n")
    with pytest.raises(Refused) as exc:
        rp.harness(4, {"design_receipt": str(_design(rp.data, **{"import": "forge_factory.lrtx.extra"}))})
    assert "RP_MODULE_UNTRACKED:forge_factory.lrtx.extra" in exc.value.detail
    # a sitecustomize on the clone path would run before the audit hook (B5): refused before the harness starts
    (rp.clone / "factory/python/sitecustomize.py").write_text("import forge_factory.lrtx.extra\n")
    with pytest.raises(Refused) as exc:
        rp.harness(6)
    assert (exc.value.code, exc.value.detail) == ("RP_SITE_HOOK_IN_CLONE", "sitecustomize.py")
    # a file hidden with assume-unchanged is refused like a dirty clone (the `_checkout` "H " rule)
    for name in ("extra.py", "sitecustomize.py"):
        next(rp.clone.rglob(name)).unlink()
    git(rp.clone, "update-index", "--assume-unchanged", "factory/python/forge_factory/lrtx/swe3_handoff.py")
    with pytest.raises(Refused) as exc:
        rp.harness(5)
    assert "RP_CLONE_DIRTY" in exc.value.detail


def _design(data, **over):
    path = data / "design-write.json"
    path.write_text(json.dumps({"answer": {}, **over}))
    return path


def test_harness_pycache_must_be_empty(rp, tmp_path):
    cache = tmp_path / "replay/pycache/h7"
    cache.mkdir(parents=True)
    (cache / "stale").write_text("x")
    with pytest.raises(Refused) as exc:
        rp.harness(7)
    assert exc.value.code == "RP_PYCACHE_NOT_EMPTY"
