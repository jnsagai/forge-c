#!/usr/bin/env python3
"""Record scripts/demo_no_model.py as an animated SVG terminal (plays in a browser and on GitHub; no extra tools).

Usage:  python3 scripts/make_demo_svg.py OUT.svg
        python3 scripts/make_demo_svg.py OUT.svg --text CAPTURE.txt --title "command shown in the title bar"
Runs the demo in a temporary folder, then writes each output line with a CSS fade-in at its own time.
"""
from __future__ import annotations

import html
import subprocess
import sys
import tempfile
from pathlib import Path

PKG = Path(__file__).resolve().parent.parent
W, LH, PAD, FS = 1240, 19, 16, 13.5


def colour(line: str) -> str:
    s = line.strip()
    if s.startswith("✔"):
        return "#3fb950"
    if s.startswith("✘"):
        return "#ff7b72"
    if s.startswith("?"):
        return "#e3b341"
    if s.startswith("$"):
        return "#8b949e"
    if s[:2].strip().isdigit():
        return "#79c0ff"
    if s.startswith("Every break"):
        return "#3fb950"
    return "#e6edf3"


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    title = "python3 scripts/demo_no_model.py forge-c-hi-demo"
    if "--text" in sys.argv:
        lines = [ln[:150] for ln in Path(sys.argv[sys.argv.index("--text") + 1]).read_text().rstrip().splitlines()]
        title = sys.argv[sys.argv.index("--title") + 1] if "--title" in sys.argv else title
        return write(lines, title)
    with tempfile.TemporaryDirectory() as tmp:
        r = subprocess.run([sys.executable, "-B", str(PKG / "scripts" / "demo_no_model.py"), "forge-c-hi-demo",
                            "--fast"], cwd=tmp, capture_output=True, text=True, env={"NO_COLOR": "1", "PATH": "/usr/bin:/bin"})
    if r.returncode != 0:
        print(r.stdout + r.stderr)
        return 1
    return write([ln[:150] for ln in r.stdout.rstrip().splitlines()], title)


def write(lines: list[str], title: str) -> int:
    t, times = 0.4, []
    for ln in lines:
        s = ln.strip()
        t += 1.1 if (s[:2].strip().isdigit()) else (0.55 if s.startswith(("✔", "✘")) else 0.3)
        times.append(t)
    total = times[-1] + 6
    h = PAD * 2 + 28 + LH * len(lines)
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{h}" viewBox="0 0 {W} {h}">',
           "<style>text{font:%spx ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;white-space:pre}" % FS,
           ".l{opacity:0;animation:show %.1fs infinite}" % total]
    for i, tm in enumerate(times):
        a, b = 100 * tm / total, 100 * (tm + 0.15) / total
        out.append(f"@keyframes k{i}{{0%,{a:.2f}%{{opacity:0}}{b:.2f}%,97%{{opacity:1}}100%{{opacity:0}}}}"
                   f".l{i}{{animation-name:k{i}}}")
    out.append("</style>")
    out.append(f'<rect width="{W}" height="{h}" rx="8" fill="#0d1117"/>')
    for i, c in enumerate(("#ff5f56", "#ffbd2e", "#27c93f")):
        out.append(f'<circle cx="{PAD + 8 + i * 18}" cy="{PAD + 4}" r="5.5" fill="{c}"/>')
    out.append(f'<text x="{W / 2}" y="{PAD + 9}" fill="#8b949e" text-anchor="middle">{html.escape(title)}</text>')
    for i, ln in enumerate(lines):
        y = PAD + 28 + LH * (i + 1)
        out.append(f'<text class="l l{i}" x="{PAD}" y="{y}" fill="{colour(ln)}">{html.escape(ln)}</text>')
    out.append("</svg>")
    Path(sys.argv[1]).write_text("\n".join(out), encoding="utf-8")
    print(sys.argv[1], len(lines), "lines", f"{total:.0f} s loop")
    return 0


if __name__ == "__main__":
    sys.exit(main())
