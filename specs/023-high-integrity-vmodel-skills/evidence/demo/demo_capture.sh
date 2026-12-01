#!/bin/sh
# Terminal capture of the deterministic part of the P1 demo (no model call): status, gates, trace, seal.
cd "$1"
HI=".claude/skills/hi-gates/scripts/hi.py"
run() { printf '\n$ %s\n' "$*"; "$@"; printf '[exit %s]\n' "$?"; }
printf '# forge-c-hi demo capture, %s UTC, on a copy of the accepted P1 demo project (run 6)\n' "$(date -u '+%Y-%m-%d %H:%M')"
run python3 -B $HI --version
run python3 -B $HI status
run python3 -B $HI gate sys-req
run python3 -B $HI gate sw-req
run python3 -B $HI trace
run python3 -B $HI seal
printf '\n$ ls hi/packages/*/\n'; ls hi/packages/*/
