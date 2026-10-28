# Intelligent Mobile IP Tracking and Adaptive Handover Monitoring

A Python/Mininet-WiFi academic project for Wi-Fi mobility, measured network
performance and controlled SSF/adaptive handover comparisons. Stations use one
bridged IPv4 subnet and retain their addresses. This is not RFC 6275 Mobile IPv6.

**Start here: [Linux Mint setup and run guide](HOW_TO_RUN.md).**
A VM is optional on Ubuntu-based Linux Mint. Native setup supports Mint 21/22
and Ubuntu 22.04/24.04; its host installation still needs validation on your PC.

```bash
bash scripts/install-mint.sh   # normal user; requests sudo for system setup
bash scripts/start-mint.sh     # worker + local dashboard; Ctrl+C stops services
```

## Implementation and validation status

| Phase | Implementation | Validation in this cloud machine |
| --- | --- | --- |
| 1: wireless simulation | Basic and expanded topologies; deterministic mobility; ping and UDP iperf3 | Config/parser tests pass; real wireless tests blocked |
| 2: monitoring | Kernel BSSID/RSSI, positions/IP, continuous timestamped probes, handover detection, SQLite | Parser, detection, constraints and adapter integration tests pass |
| 3: decisions | SSF, normalized adaptive scoring, hysteresis, persistence, cooldown, association commands | Policy and control integration tests pass using a labeled test adapter |
| 4: API/dashboard | Validated lifecycle API; separate privileged worker; four responsive dashboard views | API tests and Chromium browser checks pass |
| 5: evaluation | Five scenarios, 50-run paired matrix, statistical summaries, exportable plots/report | Plan/statistics/export tests pass; genuine matrix remains unrun |

**Real emulator acceptance and final experimental conclusions remain pending.**
This cloud host lacks root/network capabilities, kernel modules and Mininet-WiFi.
The software has been implemented across the phases, but this does not satisfy
all original acceptance criteria until the real runs pass. No fabricated results
are included. See [validation status](docs/VALIDATION.md).

## Development without wireless privileges

```bash
bash scripts/setup-dev.sh
.venv/bin/python -m backend.app
```

This starts an empty local dashboard for inspection. Start is disabled without
a ready emulator worker. Unit tests do not require root. Do not run the web
application as root. Flask only queues known scenarios in SQLite; it never
executes shell commands or accepts arbitrary topology scripts from HTTP.

## Project layout

- `simulation/`: topology, mobility, Phase 1 smoke runner, real emulator adapter,
  experiment engine, diagnostics and privileged queue worker.
- `monitoring/`: actual link/probe collection and observed handover detection.
- `algorithms/`: pure SSF and adaptive decision policies, configurable scoring.
- `backend/`: SQLite schema and Flask API.
- `frontend/`: topology, station monitoring, event history and comparison pages;
  Chart.js is vendored with its MIT license for offline use.
- `experiments/scenarios/`: normal, congested, high-speed, overlap and concurrent
  mobility JSON configurations. `experiments/run.py` pairs both algorithms with
  identical configurations and seeds; `analysis.py` exports summaries/graphs.
- `tests/`: policy, storage, API, parser and orchestration tests plus three opt-in
  tests that require an actual emulator host.
- `scripts/`: development installation, native Mint setup and service launcher.
- `var/` (ignored): local database, raw run artifacts, installation logs/builds.

## Measurement and evaluation rules

Decisions distinguish modeled candidate RSSI, bandwidth estimates and actual
current-link RTT. Missing metrics use documented neutral priors, never invented
measurements. Whole-run receiver throughput/loss/jitter appear after iperf3
finishes; live values remain unavailable when not measured. Interruption values
are conservative probe-gap bounds, not precise L2 outage measurements.

The comparison exporter includes only completed, paired emulator runs with
identical configuration and seed. Synthetic test-adapter results are excluded.
It reports means, sample standard deviations, missing values and whether all
five scenarios have at least five paired runs. It does not assume adaptive wins.

See [architecture](docs/ARCHITECTURE.md), [methodology](docs/METHODOLOGY.md),
[demonstration procedure](docs/DEMONSTRATION.md) and
[API reference](docs/API.md). Historical cloud/Ubuntu observations are in
[environment.md](docs/environment.md); the current native procedure takes
precedence over its older manual installation instructions.
