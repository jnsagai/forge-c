#!/usr/bin/env python3
"""Live demo with a real model (about 2 to 4 minutes): five loose needs in, gate-checked requirements and questions out.

Usage:  python3 scripts/demo_live.py DIR [--model sonnet]
Needs Claude Code (`claude`) logged in with your own account; makes one author call, no API key.
It copies the package's skills into DIR/.claude/skills, sets up the battery-monitor example at level HI-0 (author and
gates only; the independent inspection runs with the conductor), lets the author skill write the system requirements,
then runs the deterministic gates and shows the questions the model raised instead of guessing.
Reset: delete DIR.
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
EX = PKG / "examples" / "battery-monitor"
COLOR = sys.stdout.isatty() and not os.environ.get("NO_COLOR")
PROMPT = """Act as the forge-c-hi author for the stage sys-req. Follow the skill in .claude/skills/hi-sys-req-author/SKILL.md
and the rules in CLAUDE.md. Inputs: needs/stakeholder-needs.md (kind needs), needs/constraints.md (kind constraints) and
needs/product-decisions.md (kind constraints, still empty). Write hi/sys-req/requirements.json directly with your file
tools. Where the inputs do not give a value or a decision, write a blocking open point that asks the product owner,
instead of guessing. Do not run scripts. Reply with one line: DONE."""


def c(text: str, code: str) -> str:
    return f"\033[{code}m{text}\033[0m" if COLOR else text


def hi(root: Path, *args: str) -> str:
    r = subprocess.run([sys.executable, "-B", str(root / ".claude/skills/hi-gates/scripts/hi.py"), "--human", *args],
                       cwd=root, capture_output=True, text=True)
    return r.stdout.strip()


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    model = sys.argv[sys.argv.index("--model") + 1] if "--model" in sys.argv else "sonnet"
    if not args:
        print(__doc__)
        return 2
    if not shutil.which("claude"):
        print("Claude Code (claude) is not on PATH; the no-model demo is scripts/demo_no_model.py")
        return 2
    root = Path(args[0]).resolve()
    if root.exists():
        print(f"{root} exists; choose a new folder")
        return 2
    shutil.copytree(PKG / ".apm" / "skills", root / ".claude" / "skills")
    (root / "CLAUDE.md").write_text((PKG / ".apm" / "instructions" / "hi-core.instructions.md").read_text())
    shutil.copytree(EX / "needs", root / "needs")
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    hi(root, "init", "--from", str(EX / "hi-project.example.json"), "--level", "HI-0")
    subprocess.run(["git", "-c", "user.name=demo", "-c", "user.email=demo@example.invalid", "add", "-A"], cwd=root)
    subprocess.run(["git", "-c", "user.name=demo", "-c", "user.email=demo@example.invalid", "commit", "-qm", "set-up"],
                   cwd=root)

    print(c("forge-c-hi live: five loose needs, one model, the gates", "1"))
    for line in (root / "needs" / "stakeholder-needs.md").read_text().splitlines():
        if line.startswith("- **STK-"):
            print("   " + line[2:].replace("**", ""))
    print(c(f"\n1  The author skill writes the system requirements (Claude {model}, one call)", "1;36"))
    t0 = time.monotonic()
    r = subprocess.run(["claude", "-p", "--model", model, "--permission-mode", "acceptEdits",
                        "--allowedTools", "Read,Grep,Glob,Write,Edit"], input=PROMPT, cwd=root,
                       capture_output=True, text=True, timeout=1800)
    wp = root / "hi" / "sys-req" / "requirements.json"
    if r.returncode != 0 or not wp.is_file():
        print(c(f"   the author call did not write the requirements (exit {r.returncode})", "31"))
        return 1
    doc = json.loads(wp.read_text())
    items, ops = doc.get("items", []), doc.get("open_points", [])
    print(f"   {len(items)} requirements and {len(ops)} open points in {time.monotonic() - t0:.0f} s")
    for it in items[:3]:
        print("   " + c(f"{it.get('id')}: {it.get('text', '')[:150]}", "2"))

    print(c("\n2  The deterministic gates check them, without a model", "1;36"))
    for line in hi(root, "gate", "sys-req").splitlines()[:4] + hi(root, "quality", "sys-req").splitlines()[:3]:
        if not line.lstrip().startswith("written"):
            print("   " + line)

    print(c("\n3  What the model asks instead of guessing", "1;36"))
    for o in [o for o in ops if o.get("blocks")][:6]:
        print("   " + c(f"? {o.get('id')} {o.get('text', '')[:140]}", "33"))
    print(f"\nNext: answer them in needs/product-decisions.md, then run the conductor for the independent inspection:\n"
          f"   cd {args[0]} && python3 .claude/skills/hi-conductor/scripts/conduct.py --stage sys-req")
    return 0


if __name__ == "__main__":
    sys.exit(main())
