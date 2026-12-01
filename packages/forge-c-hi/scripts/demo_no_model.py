#!/usr/bin/env python3
"""Ten-second demo without any model call: an accepted project, five ways to break it, and the gates catching each.

Usage:  python3 scripts/demo_no_model.py DIR [--fast]
  DIR     a new folder; the accepted Safety Supervisor project (run 6) is copied there and made a git repository
  --fast  no pauses between steps

Needs only Python 3.10+ and git: no APM install, no coding agent, no model, no network.
Reset: delete DIR. Exit code 0 when every gate behaved as expected.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

PKG = Path(__file__).resolve().parent.parent
HI = PKG / ".apm" / "skills" / "hi-gates" / "scripts" / "hi.py"
GUARD = PKG / ".apm" / "skills" / "hi-gates" / "scripts" / "guard.py"
VERIFY = PKG / ".apm" / "skills" / "hi-release" / "scripts" / "verify_package.py"
ACCEPTED = PKG / "examples" / "safety-supervisor" / "accepted"
PAUSE = 0.0 if "--fast" in sys.argv else 1.2
COLOR = sys.stdout.isatty() and not os.environ.get("NO_COLOR")
failures: list[str] = []


def c(text: str, code: str) -> str:
    return f"\033[{code}m{text}\033[0m" if COLOR else text


def ok(text: str) -> None:
    print("   " + c("✔ " + text, "32"))


def caught(text: str) -> None:
    print("   " + c("✘ " + text, "31;1"))


def title(n: str, text: str) -> None:
    time.sleep(PAUSE)
    print("\n" + c(f"{n}  {text}", "1;36"))


def show(cmd: str) -> None:
    print("   " + c("$ " + cmd, "2"))


def hi(root: Path, *args: str) -> dict:
    show("hi " + " ".join(args))
    r = subprocess.run([sys.executable, "-B", str(HI), "--root", str(root), *args], capture_output=True, text=True)
    return json.loads(r.stdout or "{}")


def expect(cond: bool, what: str) -> None:
    if not cond:
        failures.append(what)
        print("   " + c("!! unexpected: " + what, "33;1"))


def git(root: Path, *args: str) -> None:
    subprocess.run(["git", "-c", "user.name=demo", "-c", "user.email=demo@example.invalid", *args], cwd=root,
                   check=True, capture_output=True)


def edit_requirements(root: Path, stage: str, change) -> None:
    p = root / "hi" / stage / "requirements.json"
    doc = json.loads(p.read_text())
    change(doc)
    p.write_text(json.dumps(doc, indent=2))


def restore(root: Path) -> None:
    git(root, "checkout", "--", ".")
    git(root, "clean", "-fdq", "hi/packages")


def gate_issue(root: Path, prefer: tuple[str, ...], target: str | None = None) -> str:
    """The first gate issue with a preferred code (and target), with its message, from the gate files on disk."""
    issues = []
    for g in sorted((root / "hi").glob("*/gates/*.json")):
        issues += (json.loads(g.read_text()).get("issues") or [])
    for code in prefer:
        for i in issues:
            if i.get("code", "").startswith(code) and (target is None or target in (i.get("target_id"), i.get("message", ""))
                                                       or target in i.get("message", "")):
                return f"{i['code']} on {i.get('target_id', '-')}: {i.get('message', '')}"[:170]
    return "no matching issue"


def main() -> int:
    if len(sys.argv) < 2 or sys.argv[1].startswith("-"):
        print(__doc__)
        return 2
    root = Path(sys.argv[1]).resolve()
    if root.exists():
        print(f"{root} exists; choose a new folder (the demo starts from a fresh copy)")
        return 2
    shutil.copytree(ACCEPTED, root)
    git(root, "init", "-q")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "accepted project (run 6)")

    print(c("forge-c-hi: what the gates do, without any model", "1"))
    print("The project below was written by Claude Sonnet and inspected by GPT-6.1 Terra (run 6): 15 stakeholder needs")
    print("became 93 system and 104 software requirements, accepted after 5 passes. Now we try to break it.")

    title("1", "The accepted project")
    st = hi(root, "status")
    for s in st.get("stages", []):
        gates = " ".join(f"{k}:{v}" for k, v in s["gates"].items())
        ok(f"{s['stage']:8} {s['state']:9} {gates}")
    seal = hi(root, "seal")
    expect(seal.get("status") == "READY_FOR_OFFLINE_REVIEW", "accepted project seals READY")
    ok(f"seal {seal.get('status')}: {seal.get('files')} files, {seal.get('gaps')} gaps")
    restore(root)

    title("2", "A vague word slips into a requirement (\"as fast as possible\")")
    edit_requirements(root, "sys-req", lambda d: d["items"][0].__setitem__(
        "text", d["items"][0]["text"].rstrip(".") + " as fast as possible."))
    res = hi(root, "gate", "sys-req")
    expect(res.get("gates", {}).get("quality") == "FAIL", "quality gate fails on a vague term")
    caught(f"quality {res.get('gates', {}).get('quality')}: {gate_issue(root, ('IQ-03',))}")
    restore(root)

    title("3", "A requirement appears that no need or decision asks for (no source)")
    edit_requirements(root, "sys-req", lambda d: d["items"].append({
        **d["items"][0], "id": "SYS-SUP-999", "sources": [],
        "text": "The controller shall restart the application within 100 ms after a fault."}))
    res = hi(root, "gate", "sys-req")
    expect(res.get("verdict") == "FAIL", "a requirement without a source fails")
    caught(f"gate {res.get('verdict')} ({', '.join(k for k, v in res.get('gates', {}).items() if v == 'FAIL')}): "
           f"{gate_issue(root, ('IQ-', 'TR-', 'VAL-'), 'SYS-SUP-999')}")
    restore(root)

    title("4", "A stakeholder need is silently dropped (its links removed)")
    need = "STK-SUP-005"
    edit_requirements(root, "sys-req", lambda d: [i.__setitem__("sources", [s for s in i["sources"] if s["id"] != need])
                                                  for i in d["items"]])
    res = hi(root, "trace")
    expect(res.get("verdict") == "FAIL", "trace fails on an uncovered need")
    caught(f"trace {res.get('verdict')}: {gate_issue(root, ('TR-UNCOVERED',))}")
    seal = hi(root, "seal")
    expect(seal.get("status") == "BLOCKED", "seal blocks while a gap remains")
    caught(f"seal {seal.get('status')}: {seal.get('gaps')} gap(s), first: "
           f"{(seal.get('top') or [{}])[0].get('code', '?')}")
    restore(root)

    title("5", "The inspector tries to fix the work itself")
    hi(root, "role", "set", "inspector", "sys-req")
    payload = {"tool_name": "Write", "cwd": str(root),
               "tool_input": {"file_path": str(root / "hi/sys-req/requirements.json"), "content": "{}"}}
    show("(guard hook) Write hi/sys-req/requirements.json")
    r = subprocess.run([sys.executable, "-B", str(GUARD)], input=json.dumps(payload), capture_output=True, text=True,
                       cwd=root)
    expect(r.returncode != 0, "the guard denies an inspector write")
    caught(f"write denied (exit {r.returncode}): {r.stderr.strip()[:110]}")
    hi(root, "role", "clear")

    title("6", "Someone edits a sealed review package afterwards")
    pkg = root / hi(root, "seal")["package"]
    (pkg / "files" / "hi" / "sys-req" / "requirements.json").write_text("{}")
    show("verify_package.py " + str(pkg.relative_to(root)))
    r = subprocess.run([sys.executable, "-B", str(VERIFY), str(pkg)], capture_output=True, text=True)
    out = json.loads(r.stdout or "{}")
    expect(r.returncode == 1, "verification detects the edit")
    caught(f"verification failed: {(out.get('errors') or ['?'])[0][:110]}")
    restore(root)

    title("7", "Undo the damage: everything passes again")
    for stage in ("sys-req", "sw-req"):
        res = hi(root, "gate", stage)
        expect(res.get("verdict") == "PASS", f"{stage} passes after restore")
        ok(f"{stage} {res.get('verdict')}")
    seal = hi(root, "seal")
    expect(seal.get("status") == "READY_FOR_OFFLINE_REVIEW", "seal READY after restore")
    ok(f"seal {seal.get('status')}; review it: {seal.get('package')}/")
    exp = hi(root, "export", "--format", "reqif")
    expect(exp.get("status") == "DONE", "ReqIF export")
    ok(f"ReqIF 1.2 export: {exp.get('requirements')} requirements, {exp.get('links')} trace links "
       f"({exp.get('written')}; for tools such as DOORS or Polarion, not yet import-tested)")
    report = subprocess.run([sys.executable, "-B", str(PKG / "scripts" / "render_report.py"), str(root)],
                            capture_output=True, text=True)
    if report.returncode == 0:
        ok(f"readable report: {Path(report.stdout.strip()).relative_to(root.parent)}")

    title("8", "And what the models do (recorded): five loose needs, real questions instead of guesses")
    rec = json.loads((PKG / "examples" / "battery-monitor" / "recorded-pass1" / "requirements.json").read_text())
    ops = rec.get("open_points", [])
    blocking = [o for o in ops if o.get("blocks")]
    print(f"   Claude Sonnet wrote {len(rec.get('items', []))} requirements from 5 needs; Claude Opus inspected them. "
          f"The stage stopped on {len(blocking)} questions for a person:")
    for o in blocking[:5]:
        print("   " + c("? " + o["id"] + " " + o["text"][:118].rstrip() + ("…" if len(o["text"]) > 118 else ""), "33"))
    print(f"   … and {len(blocking) - 5} more (examples/battery-monitor/recorded-pass1/QUESTIONS.md)")
    expect(len(blocking) >= 5, "the recorded pass asked questions")

    print()
    if failures:
        print(c(f"{len(failures)} step(s) did not behave as expected: {failures}", "33;1"))
        return 1
    print(c("Every break was caught by a deterministic check. No model was called.", "1;32"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
