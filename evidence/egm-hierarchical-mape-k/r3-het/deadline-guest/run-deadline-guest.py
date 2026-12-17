#!/usr/bin/env python3
"""Reproduce the standalone absolute timer controls in a diskless guest."""

import argparse
import subprocess
import tempfile
import time
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kernel", type=Path)
    parser.add_argument("log", type=Path)
    args = parser.parse_args()
    kernel = args.kernel.resolve(strict=True)
    log = args.log.absolute()
    log.touch(mode=0o600, exist_ok=False)
    with tempfile.TemporaryDirectory(prefix="forge-deadline-guest-") as directory:
        image_dir = Path(directory)
        guest_dir = image_dir / "initramfs"
        guest_dir.mkdir()
        (guest_dir / "proc").mkdir()
        (guest_dir / "sys").mkdir()
        source = Path(__file__).with_name("deadline-guest.c").resolve(strict=True)
        subprocess.run(["cc", "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror", "-static",
                        source, "-lrt", "-o", guest_dir / "init"], check=True, timeout=30)
        ramdisk = image_dir / "initramfs.cpio"
        with ramdisk.open("wb") as stream:
            subprocess.run(["cpio", "--quiet", "-o", "-H", "newc"], input=b"init\nproc\nsys\n",
                           cwd=guest_dir, stdout=stream, check=True, timeout=15)
        command = [
            "qemu-system-x86_64", "-machine", "q35,accel=tcg", "-cpu", "max", "-smp", "1",
            "-m", "256", "-display", "none", "-monitor", "none", "-serial", f"file:{log}",
            "-nic", "none", "-no-reboot", "-kernel", kernel, "-initrd", ramdisk,
            "-append", "console=ttyS0 rdinit=/init forge_qualification_guest=1 panic=-1",
        ]
        with subprocess.Popen(command, stdout=subprocess.DEVNULL) as vm:
            try:
                finished = time.monotonic() + 45
                while vm.poll() is None and time.monotonic() < finished:
                    raw = log.read_text(errors="replace").splitlines()
                    if "QUAL_PASS" in raw or any("QUAL_ERROR" in line for line in raw):
                        break
                    time.sleep(.10)
            finally:
                if vm.poll() is None:
                    vm.terminate()
                try:
                    vm.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    vm.kill()
                    vm.wait(timeout=5)
    raw = log.read_text(errors="replace").splitlines()
    for line in raw:
        if any(needle in line for needle in ("QUAL_", "PM: suspend", "Waking up from system sleep")):
            print(line)
    return 0 if "QUAL_PASS" in raw and not any("QUAL_ERROR" in line for line in raw) else 1


if __name__ == "__main__":
    raise SystemExit(main())
