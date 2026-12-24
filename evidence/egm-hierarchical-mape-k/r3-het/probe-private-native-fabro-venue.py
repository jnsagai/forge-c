"""Check the disposable B1 venue, then run the sealed intake handoff probe."""

import argparse
import errno
import json
import os
import runpy
import socket
import sys
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__, add_help=False)
    parser.add_argument("--venue-evidence", type=Path, required=True)
    args, handoff_args = parser.parse_known_args()

    os.umask(0o077)
    status = dict(line.split(":\t", 1) for line in Path("/proc/self/status").read_text().splitlines() if ":\t" in line)
    git_owner = Path("/usr/bin/git").stat().st_uid
    if not os.geteuid() or git_owner != 0 or int(status["CapEff"], 16) or status["NoNewPrivs"] != "1":
        raise RuntimeError("The venue must preserve root-owned tools for an unprivileged operator")
    interfaces = socket.if_nameindex()
    if {name for _, name in interfaces} != {"lo"} or len(Path("/proc/net/route").read_text().splitlines()) != 1:
        raise RuntimeError("The venue must have only loopback and no routable IPv4 interface")
    if any(row.split()[-1] != "lo" for row in Path("/proc/net/ipv6_route").read_text().splitlines()):
        raise RuntimeError("The venue must have no routable IPv6 interface")

    attempts = {}
    for family, address in ((socket.AF_INET, "198.51.100.1"), (socket.AF_INET6, "2001:db8::1")):
        with socket.socket(family) as connection:
            connection.settimeout(1)
            outcome = connection.connect_ex((address, 443))
        if outcome != errno.ENETUNREACH:
            raise RuntimeError("The kernel must refuse nonlocal TCP before starting the private Fabro processes")
        attempts[address] = outcome

    evidence = {"schema": "forge-c/private-native-fabro-venue-probe/1", "effective_uid": os.geteuid(),
                "git_owner": git_owner, "loopback_interfaces": interfaces, "effective_capabilities": 0,
                "no_new_privileges": True, "nonlocal_connect_errno": attempts}
    with args.venue_evidence.open("x", encoding="utf-8") as file:
        json.dump(evidence, file, sort_keys=True, indent=2)
        file.write("\n")
    handoff = Path(__file__).with_name("probe-private-native-fabro-handoff.py")
    sys.argv = [str(handoff), *handoff_args]
    runpy.run_path(str(handoff), run_name="__main__")


if __name__ == "__main__":
    main()
