from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path


STATE = Path("/run/router-lab-isp/forwarding.json")
FORWARDING = (
    Path("/proc/sys/net/ipv4/ip_forward"),
    Path("/proc/sys/net/ipv6/conf/all/forwarding"),
)


def restore(values: dict[str, str], *, firewall: bool) -> None:
    errors = []
    for path in FORWARDING:
        try:
            value = values[str(path)]
            if path.read_text(encoding="ascii").strip() != value:
                path.write_text(value + "\n", encoding="ascii")
        except OSError as error:
            errors.append(error)
    if firewall:
        try:
            subprocess.run(
                ["nft", "delete", "table", "inet", "router_lab_isp"], check=True
            )
        except subprocess.CalledProcessError as error:
            errors.append(error)
    if errors:
        raise ExceptionGroup("failed to restore ISP network", errors)
    STATE.unlink()


def start() -> None:
    if STATE.exists():
        raise RuntimeError(f"ISP network state already exists: {STATE}")
    values = {str(path): path.read_text(encoding="ascii").strip() for path in FORWARDING}
    if any(value not in {"0", "1"} for value in values.values()):
        raise ValueError(f"invalid forwarding state: {values}")
    STATE.write_text(json.dumps(values), encoding="utf-8")
    firewall = False
    try:
        subprocess.run(["nft", "-f", "/etc/router-lab/isp-firewall.nft"], check=True)
        firewall = True
        for path in FORWARDING:
            if values[str(path)] != "1":
                path.write_text("1\n", encoding="ascii")
    except Exception as error:
        try:
            restore(values, firewall=firewall)
        except Exception as cleanup_error:
            raise ExceptionGroup("ISP network setup and rollback failed", [error, cleanup_error])
        raise


def stop() -> None:
    values = json.loads(STATE.read_text(encoding="utf-8"))
    if (
        not isinstance(values, dict)
        or set(values) != {str(path) for path in FORWARDING}
        or any(value not in {"0", "1"} for value in values.values())
    ):
        raise ValueError(f"invalid ISP network state: {STATE}")
    restore(values, firewall=True)


if len(sys.argv) != 2 or sys.argv[1] not in {"start", "stop"}:
    raise SystemExit("usage: isp-network.py start|stop")
if sys.argv[1] == "start":
    start()
else:
    stop()
