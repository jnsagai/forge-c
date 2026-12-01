#!/bin/sh
# Check the prerequisites of forge-c-hi and, with --dev, create .venv with the test dependencies.
# Installs nothing system-wide and needs no sudo. Exit 0 = required tools present, 1 = something required is missing.
#   sh scripts/setup.sh          check only
#   sh scripts/setup.sh --dev    also create .venv and install requirements-dev.txt (apm-cli, pytest)
set -u
here=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
missing=0
have() { command -v "$1" >/dev/null 2>&1; }
need() { if have "$1"; then printf 'ok        %s\n' "$1"; else printf 'MISSING   %s  (%s)\n' "$1" "$2"; missing=1; fi; }
opt()  { if have "$1"; then printf 'ok        %s\n' "$1"; else printf 'optional  %s  not found: %s\n' "$1" "$2"; fi; }

if python3 -c 'import sys; sys.exit(sys.version_info < (3, 10))' 2>/dev/null; then
  printf 'ok        python3 %s\n' "$(python3 -c 'import platform; print(platform.python_version())')"
else
  printf 'MISSING   python3 >= 3.10\n'; missing=1
fi
need git "install git"
if [ "${1:-}" = "--dev" ]; then
  python3 -m venv "$here/.venv" && "$here/.venv/bin/pip" install -q -r "$here/requirements-dev.txt" \
    && printf 'ok        .venv created with %s\n' "$(tr '\n' ' ' < "$here/requirements-dev.txt" | sed 's/#[^ ]*//g' | tr -s ' ')" \
    || { printf 'FAILED    creating .venv\n'; missing=1; }
  PATH="$here/.venv/bin:$PATH"
fi
need apm "pip install apm-cli==0.37.0, or run: sh scripts/setup.sh --dev"
printf -- '-- coding-agent CLIs (at least one; the reference set-up uses both, logged in with your own account)\n'
opt claude "Claude Code: https://claude.com/claude-code"
opt codex "Codex CLI: https://github.com/openai/codex"
if ! have claude && ! have codex; then printf 'note      no coding-agent CLI found: only the deterministic gates and assisted mode work\n'; fi
printf -- '-- optional tools (without them the matching gate reports NOT_RUN, which is a gap, never a pass)\n'
opt pdftotext "poppler-utils, for reference documents"
opt gcc "C build and unit tests"
opt cppcheck "static analysis"
opt gcovr "statement and branch coverage"
opt "${RENODE:-renode}" "Renode, for simulator tests in the full-V example (set RENODE)"
exit $missing
