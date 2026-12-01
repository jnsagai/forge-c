#!/bin/sh
# Run the forge-c-hi demo (Safety Supervisor example) in a new project folder. See examples/demo_scenario.md.
#   sh scripts/run_demo.sh DIR                install, configure, show status and the BLOCKED seal; no model call
#   sh scripts/run_demo.sh DIR --with-models  also run the author and inspector models on sys-req and sw-req
# FORGE_HI_SOURCE selects the package (default: the release tag; a local path such as packages/forge-c-hi also works).
# Reset: delete DIR and run again.
set -eu
dir=${1:?usage: run_demo.sh DIR [--with-models]}
mode=${2:-}
src=${FORGE_HI_SOURCE:-jnsagai/forge-c/packages/forge-c-hi#forge-c-hi-v0.1.4}
[ ! -e "$dir" ] || { echo "$dir exists; delete it or choose another folder (the demo starts from an empty project)"; exit 2; }
mkdir -p "$dir" && cd "$dir" && git init -q
run() { printf '\n$ %s\n' "$*"; "$@"; }
run apm install "$src" --target claude,codex
HI=".claude/skills/hi-gates/scripts/hi.py"
EX=$(find apm_modules -type d -path '*forge-c-hi/examples/safety-supervisor' | head -1)
[ -n "$EX" ] || EX=$(CDPATH= cd -- "$(dirname -- "$0")/.." 2>/dev/null && pwd)/examples/safety-supervisor
run cp -r "$EX/needs" .
run python3 -B $HI init --from "$EX/hi-project.example.json"
git add -A && git -c user.name=demo -c user.email=demo@example.invalid commit -qm "demo set-up"
run python3 -B $HI status
if [ "$mode" = "--with-models" ]; then
  run python3 .claude/skills/hi-conductor/scripts/conduct.py --stage sys-req --until sw-req || true
fi
run python3 -B $HI seal || true
printf '\nDone. Expected results: %s\n' "$EX/../demo_scenario.md"
