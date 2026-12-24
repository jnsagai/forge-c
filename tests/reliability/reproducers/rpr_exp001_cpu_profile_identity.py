"""Black-box replay CLI regression: bind the effective managed CPU profile, not just its file."""
from contextlib import redirect_stdout
from io import StringIO
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory

from forge_factory.afo import exp001_replay_launcher as launcher
from forge_factory.common import REPO_ROOT
from forge_factory.lrtx import profile as native_profile


def main():
    with TemporaryDirectory(dir=Path.cwd()) as temp:
        root = Path(temp)
        code = root / "code"
        profiles = code / "config/factory/profiles"
        profiles.mkdir(parents=True)
        source = REPO_ROOT / "config/factory/profiles"
        shutil.copyfile(source / f"{native_profile.MANAGED_REFERENCE_PROFILE}.yaml", profiles / f"{native_profile.MANAGED_REFERENCE_PROFILE}.yaml")
        content = launcher.profile_patch((source / "cpu.yaml").read_text(), root)
        (profiles / "cpu.yaml").write_text(content)
        expected = native_profile.load("cpu", profiles)["_sha256"]
        observed = []
        real = launcher.launch_recorded
        try:
            launcher.launch_recorded = lambda root, code, stage, profile: observed.append(profile["_sha256"]) or {"state": "COMPLETE"}
            with redirect_stdout(StringIO()):
                status = launcher.main(["run", "--stage", "m0", "--root", str(root), "--code", str(code)])
        finally:
            launcher.launch_recorded = real
        if status != 0 or len(observed) != 1:
            print("ERROR:REPLAY_CLI_CONTRACT_CHANGED")
            return 2
        if observed[0] != expected:
            print("SYMPTOM_PRESENT:REPLAY_CPU_PROFILE_IDENTITY_MISMATCH")
            return 1
        print("SYMPTOM_ABSENT")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
