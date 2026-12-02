"""The example's simulator runner builds C and assembly product sources and supplies requested function sizes."""
from __future__ import annotations

import os
import shutil
import subprocess

import pytest

from conftest import PKG

SIM = PKG / "examples" / "safety-supervisor" / "sim"
pytestmark = pytest.mark.skipif(not shutil.which("arm-none-eabi-gcc"), reason="arm-none-eabi-gcc not installed")


def test_assembly_sources_are_built_and_a_requested_size_is_the_final_one(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "include").mkdir()
    (tmp_path / "src" / "work.c").write_text(
        "unsigned work(unsigned x) { unsigned s = 0; for (unsigned i = 0; i < x; i++) s += i * x; return s; }\n")
    (tmp_path / "src" / "fault.S").write_text(
        ".syntax unified\n.thumb\n.text\n.global HardFault_Handler\n.type HardFault_Handler, %function\n"
        "HardFault_Handler:\n  b HardFault_Handler\n.size HardFault_Handler, . - HardFault_Handler\n")
    prog = tmp_path / "t" / "test_size.c"
    prog.parent.mkdir()
    prog.write_text("#include <stdint.h>\nextern const uint8_t __hi_integ_work_size[] __attribute__((weak));\n"
                    "unsigned work(unsigned x);\nvolatile uintptr_t seen;\n"
                    "int main(void) { seen = (uintptr_t)__hi_integ_work_size + work(3); return 0; }\n")
    shutil.copytree(SIM, tmp_path / "sim")
    r = subprocess.run(["sh", "sim/run_sim.sh", "t/test_size.c"], cwd=tmp_path, capture_output=True, text=True,
                       env={**os.environ, "HI_SIM_BUILD_ONLY": "1"}, timeout=120)
    assert r.returncode == 0, r.stderr
    name, value = r.stdout.split()
    assert name == "__hi_integ_work_size" and int(value, 16) > 0
