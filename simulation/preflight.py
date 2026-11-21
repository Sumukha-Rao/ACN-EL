"""Read-only prerequisites; never tries to escalate or alter kernel state."""
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess


def inspect():
    checks = {f"python:{m}": importlib.util.find_spec(m) is not None
              for m in ("mininet", "mn_wifi")}
    for command in ("iw", "ip", "tc", "ping", "iperf3", "wmediumd", "ovs-vsctl", "hostapd", "modprobe"):
        checks[f"command:{command}"] = shutil.which(command) is not None
    status = Path('/proc/self/status').read_text()
    effective = int(next(line.split()[1] for line in status.splitlines()
                         if line.startswith('CapEff:')), 16)
    checks['root'] = os.geteuid() == 0
    checks['CAP_NET_ADMIN'] = bool(effective & (1 << 12))
    checks['CAP_NET_RAW'] = bool(effective & (1 << 13))
    checks['kernel:hwsim_loaded'] = Path('/sys/module/mac80211_hwsim').exists()
    checks['service:ovs'] = False
    if checks['command:ovs-vsctl']:
        checks['service:ovs'] = subprocess.run(
            ['ovs-vsctl', '--timeout=3', 'show'], capture_output=True).returncode == 0
    return checks


def main():
    checks = inspect()
    print(json.dumps(checks, indent=2))
    return 0 if all(checks.values()) else 2


if __name__ == '__main__':
    raise SystemExit(main())
