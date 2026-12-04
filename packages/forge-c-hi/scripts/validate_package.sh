#!/bin/sh
# Validate the package before a release: required files, unit and integration tests (including an APM install into a
# clean consumer when apm is available), the evaluation cases, and the publish check. Exit 0 only if all pass.
#   FORGE_HI_PY  python with pytest (default: .venv/bin/python if present, else python3)
#   HI_APM       apm binary (default: apm on PATH; without it the install tests are skipped)
set -u
here=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$here"
[ -x .venv/bin/python ] && : "${FORGE_HI_PY:=$here/.venv/bin/python}"
[ -x .venv/bin/apm ] && : "${HI_APM:=$here/.venv/bin/apm}"
export FORGE_HI_PY HI_APM
fail=0
step() { printf '\n== %s\n' "$1"; }
step "required files"
for f in README.md LICENSE apm.yml .gitignore .env.example requirements.txt requirements-dev.txt \
         .apm/agents/hi-author.agent.md .apm/agents/hi-inspector.agent.md .apm/agents/hi-release.agent.md \
         .apm/instructions/hi-core.instructions.md examples/demo_scenario.md tests/evaluation/cases.json \
         docs/architecture.md docs/deployment.md docs/security.md docs/limitations.md docs/evaluation.md \
         docs/images/demo-no-model.svg docs/guide.md docs/impact.md scripts/demo_no_model.py scripts/demo_live.py docs/images/demo-live.svg scripts/render_report.py \
         .apm/agents/hi-inspector-kiro.agent.md .apm/skills/hi-gates/scripts/forge_hi/export.py \
         examples/safety-supervisor/accepted/.hi/project.json examples/battery-monitor/hi-project.example.json; do
  [ -f "$f" ] || { echo "MISSING $f"; fail=1; }
done
n=$(find .apm/skills -name SKILL.md | wc -l); echo "skills: $n"; [ "$n" -eq 23 ] || fail=1
step "tests"
sh tools/run_tests.sh tests/ || fail=1
step "evaluation cases"
python3 scripts/run_evaluation.py || fail=1
step "publish check"
python3 tools/publish_check.py . || fail=1
printf '\n%s\n' "$([ $fail -eq 0 ] && echo 'VALIDATION PASS' || echo 'VALIDATION FAIL')"
exit $fail
