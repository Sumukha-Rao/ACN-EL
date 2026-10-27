# How to run ACN-EL

This guide describes the code currently in this repository. Start with the
development checks, then use an Ubuntu VM for the wireless test.

## 1. What you can run today

The current implementation is a **Phase 1 command-line mobility smoke test**:

| Component | Current behavior |
| --- | --- |
| Basic topology | Two access points, one station and one traffic server |
| Expanded topology | Three access points, five stations and one traffic server |
| Mobility | STA1 moves in a straight line and requests association with the nearest AP |
| Traffic | STA1 sends ping requests and a concurrent 1 Mbps UDP iperf3 stream |
| Measurements | Kernel association/RSSI from `iw`, ping RTT/loss, iperf3 report |
| Storage | JSON and JSONL files in a new directory for each run |
| Automated tests | Configuration, trajectory and traffic-output parser tests |

The other four stations in the expanded topology remain stationary. They do not
generate traffic in this runner. SSF/adaptive comparison, SQLite, Flask, the
dashboard and the final experiment suite have not been implemented yet. There
is no web address to open or Flask server to start.

An **association** is a station's connection to an AP. A **handover** changes that
AP. All APs bridge into the same Layer 2 network, allowing the station to keep its
IPv4 address. This implements Wi-Fi mobility, without RFC 6275 Mobile IPv6.

## 2. Choose where to run

| Goal | Environment |
| --- | --- |
| Edit code and run unit tests | Linux with Python 3 and `venv`; no root required |
| Run the actual wireless topology | Dedicated Ubuntu VM with sudo, matching kernel modules and working Open vSwitch |

For the emulator, start with Ubuntu 24.04 LTS, 4 vCPUs and 4 GB RAM. This is a
candidate configuration, not an already verified VM image. A VM simulates the
wireless radios through `mac80211_hwsim`; a physical Wi-Fi adapter is unnecessary.
Use the VM's terminal for all commands below. A desktop is optional because this
runner has no graphical window.

The current Codex cloud machine cannot run the topology: it lacks root/network
capabilities, the wireless kernel module and the emulator tools. Installing
Python dependencies or running a command with a different interpreter cannot
provide those kernel capabilities. On Windows or macOS, use an Ubuntu VM for
this procedure. These instructions do not establish support for WSL or Docker.

## 3. Get the project and run the development checks

On a fresh Ubuntu VM, install the basic development tools:

```bash
sudo apt-get update
sudo apt-get install -y git python3-venv python3-pip
```

Clone the repository once:

```bash
mkdir -p "$HOME/projects"
cd "$HOME/projects"
git clone https://github.com/Sumukha-Rao/ACN-EL.git
cd ACN-EL
```

If you already have a checkout, use its directory instead of cloning over it.
All project commands below assume your current directory is `ACN-EL`.

```bash
bash scripts/setup-dev.sh
```

This creates `.venv`, installs `requirements-dev.txt` and runs pytest. The
expected result for the current source is **9 passed**. To rerun the tests:

```bash
.venv/bin/python -m pytest -q
```

You do not need to activate the virtual environment when using its full Python
path. Run these development commands as your normal user. The tests use
synthetic fixtures; passing them does not verify a wireless handover.

## 4. Install the emulator on the Ubuntu VM

This is a system installation performed once per VM. The upstream installer
builds dependencies and may take several minutes. Do not continue if it fails.

```bash
sudo apt-get install -y iproute2 iputils-ping iperf3 iw kmod \
  openvswitch-switch "linux-modules-extra-$(uname -r)"
mkdir -p "$HOME/acn-deps"
cd "$HOME/acn-deps"
git clone https://github.com/intrig-unicamp/mininet-wifi.git
cd mininet-wifi
git checkout 90c2d1df56fe11aa49ef07cf86fd166e842e8761
sudo PYTHON=python3 bash util/install.sh -Wlnfv
sudo modprobe mac80211_hwsim
sudo systemctl start openvswitch-switch
```

The commit above is the Mininet-WiFi source revision inspected for this project.
Its upstream installer supplies Mininet-WiFi, Mininet, wmediumd and related
tools. It also fetches other dependencies, so this commit does not pin every
system/build dependency. The VM installation commands have **not** been executed
in the current cloud environment.

If `linux-modules-extra-$(uname -r)` is unavailable, check whether you are using
an Ubuntu generic kernel. Install a supported kernel and its matching modules,
reboot, then repeat the module check. Do not install a module for an unrelated
kernel version. See [environment details](docs/environment.md) for more context.

Return to your project checkout:

```bash
cd "$HOME/projects/ACN-EL"
sudo python3 -m simulation.preflight
```

**Every reported value must be `true`**, and the command must exit with status
0. The preflight checks imports, commands, root, network capabilities, the loaded
wireless module and the OVS service. It exits with status 2 if anything is missing.
Resolve missing prerequisites before starting a run.

Use `sudo python3` for the emulator: the upstream installer targets system Python.
Use `.venv/bin/python` for pytest. The development venv is not configured to expose
the system-installed Mininet modules.

## 5. Run the basic mobility test first

From the `ACN-EL` directory:

```bash
sudo python3 -m simulation.runner \
  --config configs/basic.json \
  --output experiments/results/basic-001
```

The runner builds the network, starts traffic, moves STA1 from AP1 towards AP2,
samples the connection and stops its processes/network when finished. With the
default settings, allow roughly half a minute plus setup and cleanup time.
There is no interactive Mininet CLI in this runner. Wait for it to finish and
print its summary.

Successful acceptance requires all of the following:

- At least one observed AP change.
- At least one successful ping while associated with each AP.
- A stable station IPv4 address throughout the samples.
- A successful iperf3 command with a nonzero reported throughput.

The summary must contain `"passed": true`, and the runner must exit with status
0. Exit status 1 means the acceptance conditions failed. Status 2 covers handled
setup/configuration errors; an unexpected exception can also produce status 1
and a traceback. A missing summary means the run did not reach its acceptance
report, so inspect the terminal output and any partial files.

Do not rerun into `basic-001`: the output directory must not exist beforehand.
Use `basic-002`, `basic-003`, etc. Preserve failed runs for diagnosis.

## 6. Inspect the measurements

For the basic run above:

```bash
python3 -m json.tool experiments/results/basic-001/summary.json
python3 -m json.tool experiments/results/basic-001/iperf-client.json
```

Files written by a completed run:

| File | Purpose |
| --- | --- |
| `config.json` | Configuration used for this run |
| `samples.jsonl` | One JSON object per observation, including raw `iw` and ping output |
| `iperf-server.log` | Traffic server output and startup errors |
| `iperf-client.json` | Full iperf3 traffic report, or failure output |
| `summary.json` | Acceptance result, sample count and reported traffic summary |

Use this optional reader to display station movement and observed connections:

```bash
python3 - experiments/results/basic-001/samples.jsonl <<'PY'
import json
import sys

print('elapsed_s  AP       IPv4           RSSI_dBm  RTT_ms  loss_pct')
with open(sys.argv[1]) as stream:
    for line in stream:
        row = json.loads(line)
        print(f"{row['elapsed_s']:9.1f}  {str(row['observed_ap']):7}  "
              f"{row['ip_address']:13}  {str(row['rssi_dbm']):8}  "
              f"{str(row['latency_ms']):6}  {row['packet_loss_pct']}")
PY
```

`requested_ap` records the association request; `observed_ap` comes from matching
the actual `iw` BSSID to an AP. Check the observed value when verifying handovers.
`null`/`None` means unavailable, not zero. Ping RTT is round-trip latency in ms.
Each sample sends one ping, so its loss is 0% or 100%. Whole-run UDP throughput,
loss and jitter are in the iperf3 report. Throughput there is in bits/second;
divide by 1,000,000 for Mbps.

Samples are approximately one second apart and can be delayed by commands.
They do not establish millisecond handover interruption duration. The current
runner does not measure or claim that duration.

## 7. Run the expanded topology after basic acceptance passes

```bash
sudo python3 -m simulation.runner \
  --config configs/expanded.json \
  --output experiments/results/expanded-001
python3 -m json.tool experiments/results/expanded-001/summary.json
```

Allow roughly one minute plus setup and cleanup. STA1 crosses all three APs.
The same acceptance checks apply, including successful ping on each AP. The
presence of five stations does not make this a simultaneous-mobility experiment.

## 8. Configuration and reruns

| Parameter | Default | Meaning |
| --- | --- | --- |
| `ap_count` | 2 basic / 3 expanded | APs along the x-axis |
| `station_count` | 1 basic / 5 expanded | Stations created |
| `subnet` | `10.0.0.0/24` | Shared IPv4 network; server `.1`, stations `.2` onward |
| `spacing_m` | 40 | Distance between adjacent APs in metres |
| `range_m` | 35 | Nominal AP coverage radius in metres |
| `speed_mps` | 2 | STA1 speed in metres/second |
| `sample_seconds` | 1 | Target interval; must be at least one second |
| `propagation_exponent` | 3 | Log-distance signal propagation exponent |
| `seed` | 42 | Python random seed; does not fix all kernel/wmediumd timing |

To try another configuration, copy a supplied JSON file and pass its path with
`--config`. Keep positive numeric values and overlapping nominal coverage
(`2 * range_m > spacing_m`). The runner uses guided nearest-AP requests; this
does not compare SSF with adaptive decisions. Traffic rate is currently fixed
in `simulation/runner.py`, not exposed in JSON.

## 9. Troubleshooting

| Symptom | Check or action |
| --- | --- |
| `No module named simulation` | Run from the checkout root with `python3 -m simulation.runner`, rather than executing `simulation/runner.py` directly. |
| `No module named pytest` | Run `bash scripts/setup-dev.sh`, then use `.venv/bin/python -m pytest`. |
| `python:mininet` or `python:mn_wifi` is false under sudo | Check `sudo python3 -c 'import mininet, mn_wifi'`; confirm the upstream installation completed for that interpreter. |
| `root`, `CAP_NET_ADMIN` or `CAP_NET_RAW` is false | Use sudo on the Ubuntu VM. A restricted cloud container requires a different host; sudo alone cannot supply excluded capabilities. |
| `kernel:hwsim_loaded` is false | Run `sudo modprobe mac80211_hwsim`; resolve missing/mismatched kernel modules. Repeat after reboot if necessary. |
| `service:ovs` is false | Run `sudo systemctl status openvswitch-switch` and `sudo ovs-vsctl show`; start or repair the service. |
| A `command:*` check is false | Install that tool; inspect upstream installer errors for hostapd/wmediumd. |
| Output directory already exists | Choose a fresh `--output` path. |
| No association change or failed ping | Inspect `iw_raw`, `observed_ap`, positions, signal and ping errors in `samples.jsonl`. Verify the module, OVS and AP setup. |
| iperf3 fails or JSON cannot be parsed | Read both iperf files and the terminal traceback; failure output or an interrupted run may not be valid JSON. |
| Files are owned by root | The emulator ran under sudo. Read with sudo if needed; change ownership only for your specific result directory when you need to edit it. |

Run only one experiment at a time on the dedicated VM. Normal completion and
handled errors attempt cleanup. If a killed run leaves interfaces or processes
behind, stop other Mininet work before using the manual recovery command:

```bash
sudo mn -c
```

That command can disrupt other Mininet networks on the host. Do not delete old
result directories merely to make a failed run appear successful. Result files
are ignored by Git; retain them locally for later validation.

## 10. What was verified for this guide

The repository's setup script, nine unit tests, runner help and read-only
preflight were executed in the cloud environment. The unit tests passed;
preflight exited 2 because emulator prerequisites are missing. Ubuntu installation,
actual mobility, association changes and traffic acceptance remain unverified.

Once both VM runs pass, retain their output and record OS/kernel/tool versions.
That evidence unblocks monitoring and database work in Phase 2. The remaining
project checklist is in [README.md](README.md).
