#!/usr/bin/env bash
set -euo pipefail

repo=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
python=${1:-python3}
python=$(command -v -- "$python")
"$python" -c 'from mcp import ClientSession; from pydantic import BaseModel'

"$python" - "$repo" "$python" <<'PY'
from pathlib import Path
import os
import shutil
import sys

repo, python = map(Path, sys.argv[1:])
config_home = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
config = config_home / "forge-c/continuous-improvement.json"
systemd = config_home / "systemd/user"
config.parent.mkdir(parents=True, exist_ok=True)
systemd.mkdir(parents=True, exist_ok=True)
if not config.exists():
    shutil.copyfile(repo / "config/factory/continuous-improvement.json", config)
    config.chmod(0o600)
for file in ("forge-continuous-improvement.service", "forge-continuous-improvement-review@.service"):
    source = (repo / "deploy/systemd" / (file + ".in")).read_text()
    substitutions = {"@FORGE_PYTHONPATH@": f"PYTHONPATH={repo / 'factory/python'}",
                     "@FORGE_PYTHON@": python, "@FORGE_IMPROVEMENT_CONFIG@": config}
    for token, value in substitutions.items():
        value = str(value).replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%")
        source = source.replace(token, '"' + value + '"')
    (systemd / file).write_text(source)
print(config)
PY

systemctl --user daemon-reload
units=(
    forge-continuous-improvement.service
    forge-continuous-improvement-review@supervisor.service
    forge-continuous-improvement-review@maintainer.service
)
systemctl --user enable --now "${units[@]}"
