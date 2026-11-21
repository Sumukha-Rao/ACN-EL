# Run the project on Linux Mint

You can run directly on your Mint PC. A VM is optional. This guide targets
**Ubuntu-based Mint 21.x/22.x** (Ubuntu bases 22.04/24.04) on a generic Linux
kernel. LMDE and other releases require separate validation; the installer
refuses them rather than guessing. Real wireless execution has not been verified
on your PC yet.

## 1. Download the repository

In your Mint terminal:

```bash
sudo apt-get update
sudo apt-get install -y git
mkdir -p "$HOME/projects"
cd "$HOME/projects"
git clone https://github.com/Sumukha-Rao/ACN-EL.git
cd ACN-EL
```

For an existing clone, enter its directory and update it without overwriting
local work. Run the remaining commands from the repository root.

## 2. Install once

```bash
bash scripts/install-mint.sh
```

Run as your normal user and enter your sudo password when requested. The script:

1. Detects Mint's Ubuntu base and checks the supported release.
2. Installs build tools, ping, iperf3 and OVS. Reuses installed wireless kernel
   modules, installing a matching extra-modules package only when needed.
3. Loads `mac80211_hwsim` and starts Open vSwitch.
4. Creates `.venv` for Flask/analysis/tests and runs automated tests.
5. Builds pinned Mininet-WiFi source with wmediumd into a separate emulator
   environment, using a local Ubuntu-base installer adaptation.
6. Checks emulator prerequisites.

It does not edit `/etc/os-release`, replace `/usr/bin/python`, disable TLS or
install dashboard packages into system Python. System networking tools such as
hostapd/wpa_supplicant and wmediumd are installed by upstream; use a VM instead
if you prefer to isolate these system changes. The emulator setup can take
several minutes and needs Internet access. On failure, stop and inspect the
error; no successful-install marker is written until the build finishes.

The successful installation is reused on later runs. Installation logs and
upstream builds are retained under `var/`. The fixed source revision is
`90c2d1df56fe11aa49ef07cf86fd166e842e8761`; its transitive dependencies are not
all pinned by upstream. Record tool versions with experimental results.

## 3. Start the project

```bash
bash scripts/start-mint.sh
```

The launcher reloads the wireless module if needed, starts OVS, validates
prerequisites, and starts the privileged worker plus the unprivileged dashboard.
On **your PC**, open **http://127.0.0.1:5000**. Keep the terminal open.

- Select **SSF** or **Adaptive**, a scenario and a seed.
- Click **Start experiment**. The request queues first, then the worker starts it.
- Watch topology and station RTT/RSSI; switch to event history for actual link changes.
- A default run takes approximately 45–60 seconds plus setup/cleanup.
- Throughput, packet loss and UDP jitter become available after the traffic run
  finishes. Unmeasured values display `—`.
- Click **Stop** to stop an experiment; partial runs are excluded from comparisons.
- Press **Ctrl+C in the launch terminal** to stop the services and clean up.

In **Performance comparison**, choose a completed SSF run and a completed
Adaptive run. The table and charts use those two runs. The dashboard keeps
the newest five runs across both algorithms, counting all statuses. On startup
and when a new run is queued, it removes older run records, measurements and
raw run folders. If the worker uses a custom output directory, pass the same
`--output` directory when starting `backend.app`.

Run one experiment at a time. The worker is the only owner of the emulator;
Flask never executes privileged commands from an HTTP request. Keep the web
application bound to loopback as supplied.

Mininet-WiFi unloads the simulated wireless module during experiment cleanup.
The worker reloads it automatically before the next run. After updating worker
code, restart the launcher once so the running worker uses the update.
Each experiment runs in its own child process, so back-to-back runs start clean.
If a run fails, the dashboard shows the error. The full traceback is in
`var/runs/experiment-N/error.log` and in `var/worker.log`.

### Add and move mobile nodes

1. Before starting, choose **New experiment · arrange nodes** and use **+ Add node**
   or the **Mobile nodes** input (1–20). Congested AP needs at least five nodes.
2. Drag nodes on the preview to place them. This selects **Drag manually**, so
   they keep those positions when the experiment starts. Choose **Scenario
   movement** to use the original automatic paths instead.
3. Start the experiment. Once its status is **running** and stations appear,
   drag a station to move it in the emulator. It stays at the requested position.
   You can also focus a station and use arrow keys (Shift moves a larger step).
4. Choose **Resume scenario movement** to release all held positions. Updates
   normally appear after the next simulation tick and dashboard refresh.

Add/remove controls are locked while a run is active. Completed runs remain
read-only. A dashed target marks a requested move until its position is observed.
Manual/dragged runs are available in monitoring and history but are excluded from
the automatic SSF/adaptive comparison, because their paths are user-controlled.

### Optional: basic topology acceptance first

With the dashboard launcher stopped, run the original two-AP/one-station check:

```bash
sudo .emulator-venv/bin/python -m simulation.runner \
  --config configs/basic.json --output var/basic-001
python3 -m json.tool var/basic-001/summary.json
```

Require `"passed": true` and exit status 0. This checks observed AP changes,
ping success on both APs, stable IPv4 and nonzero iperf3 throughput. Output paths
must be new; use `var/basic-002` for a retry. The expanded smoke configuration
is `configs/expanded.json`. Preserve failed artifacts when diagnosing problems.

## 4. Run the complete experiment matrix

Stop the dashboard launcher first so its worker releases the database lock:

```bash
sudo -u root -g "$(id -gn)" sh -c 'umask 0002; exec "$@"' sh \
  "$PWD/.emulator-venv/bin/python" -m experiments.run --db var/matrix.sqlite3 --output var/matrix-runs
```

This runs five scenarios × two algorithms × five repetitions = **50 genuine
experiments**, taking roughly an hour including setup/cleanup. Each pair uses
identical trajectories, traffic, settings and seed; order alternates between
repetitions. Failures stop the matrix and are stored with an error, not converted
into successful measurements. Re-running the matrix appends runs; analysis uses
the first successful run for each algorithm/configuration/seed and reports ignored
duplicates. A plan can be inspected without privileges or executing experiments:

```bash
.venv/bin/python -m experiments.run --plan
```

After real runs complete, export results to a **new** directory:

```bash
MPLCONFIGDIR="$PWD/var/matplotlib" .venv/bin/python -m experiments.analysis \
  --db var/matrix.sqlite3 --output var/comparison-001
```

Read `REPORT.md`, `comparison.json`, `comparison.csv` and the PNG graphs. If no
paired runs exist, the exporter creates an explicit no-results report instead of
inventing charts. The separate matrix database keeps the complete campaign for export.

## 5. Test and inspect

```bash
bash scripts/setup-dev.sh
# Real network tests ONLY after emulator setup, with other experiments stopped:
sudo env ACN_RUN_EMULATOR=1 .emulator-venv/bin/python -m pytest -q tests/test_real_emulator.py
```

The normal suite runs without root and skips the three real emulator tests. Those
opt-in tests fail when requested prerequisites are absent. Tests using synthetic
fixtures stay in temporary databases, and the test adapter is labeled `test`.

The shared database is `var/monitor.sqlite3`; each real experiment saves raw ping
logs and receiver traffic reports under `var/runs/experiment-<id>/`. Table records
include UTC timestamps, actual observations and decision candidate provenance.
See [API reference](docs/API.md) for inspecting results programmatically.

## 6. Troubleshooting

| Problem | Action |
| --- | --- |
| Unknown Mint release / LMDE | Inspect `cat /etc/os-release`. The automatic route supports Ubuntu-based Mint 21/22; do not override the release blindly. |
| Kernel module package is missing | Check `modinfo mac80211_hwsim`. If it succeeds, no extra-modules package is needed; rerun the updated installer. If the module is missing and no matching package is available, install a supported generic Mint/Ubuntu kernel and matching wireless modules through Mint Update Manager, reboot, then retry. |
| `modprobe mac80211_hwsim` fails | Check the command error, matching modules and `sudo dmesg`. Do not disable Secure Boot or module verification as a generic workaround. |
| Emulator build fails | Read `var/install-emulator.log` and the terminal output. A retry creates a fresh build directory and preserves the prior failure. |
| Worker will not start | Run `sudo .emulator-venv/bin/python -m simulation.preflight`; every check must be true. Read `var/worker.log`. |
| Dashboard starts with worker offline | Ensure only one launcher/worker is running and inspect its log. The API deliberately rejects Start while the worker is unavailable. |
| Port 5000 already used | Stop the conflicting program. For a dashboard-only manual run, use `.venv/bin/python -m backend.app --port 5001`. |
| `No module named simulation` | Run from the repository root with `-m`, not by executing an individual Python file. |
| `No module named mn_wifi` | Use `.emulator-venv/bin/python` for the worker, not the dashboard `.venv`; confirm installation completed. |
| `Permission denied` for SQLite | Stop both services; check ownership/group of `var` and its database/WAL files. Launcher uses your group and group-writable files. Do not solve this by running Flask as root. |
| Abandoned experiment after a crash | Stop all workers/matrices. On this idle host, run `sudo .emulator-venv/bin/python -m simulation.worker --recover`, then restart. This marks abandoned jobs failed. |
| Association or traffic failure | Inspect the experiment error, stored raw `iw` data in `network_metrics.raw`, ping logs and both iperf reports. Do not replace missing readings with random values. |
| Output folder already exists | Choose a fresh output path; existing results are preserved. |

If a hard-killed run leaves Mininet state behind, `sudo mn -c` is a manual
recovery tool **only after other Mininet work is stopped**; it can disrupt other
simulations. Normal cleanup is handled by the worker.

## Scope and interpretation

The dashboard reflects actual emulator observations. Candidate RSSI and bandwidth
are documented estimates available before decisions; absent candidate RTT/loss
receive neutral scoring priors. RTT is round-trip latency. UDP receiver loss is
reported at run completion. Probe-gap bounds include sampling delay and are not
precise handover-outage measurements. See [methodology](docs/METHODOLOGY.md).

The updated worker needs a privileged acceptance run. Start a fresh experimental
campaign when comparing policies across changes to measurement code. Historical
runs used Mininet's cached IPv4 address and different probe-gap timing.
See the [validation record](docs/VALIDATION.md).
