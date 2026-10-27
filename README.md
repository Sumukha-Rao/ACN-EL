# Intelligent Mobile IP Tracking and Adaptive Handover Monitoring

**Status: Phase 1 scaffold; wireless execution blocked in the current cloud machine.**
Nine configuration/parser unit tests pass. No emulator acceptance test or experiment
has passed yet. No synthetic measurements are presented as experimental results.

This project concerns Wi-Fi mobility with stable IPv4 addresses on one Layer 2
subnet. It does **not** implement RFC 6275 Mobile IPv6, home agents, or care-of addresses.

For a step-by-step walkthrough, start with [How to run ACN-EL](HOW_TO_RUN.md).

## Implementation checklist

- [x] Inspect environment and official Mininet-WiFi APIs.
- [x] Create configurable Phase 1 topology and genuine traffic smoke-test runner.
- [x] Test configuration, trajectory and output parsers without privileges.
- [ ] Execute two-AP/one-station mobility acceptance test on a suitable VM.
- [ ] Execute three-AP/five-station topology with traffic.
- [ ] Phase 2: collectors, handover events, SQLite schema and accuracy tests.
- [ ] Phase 3: SSF and adaptive scoring, hysteresis, persistence and cooldown tests.
- [ ] Phase 4: controlled simulator interface, Flask API and four dashboard pages.
- [ ] Phase 5: five paired scenarios, five repetitions per algorithm, analysis and report.

Later phases are deliberately gated on actual wireless validation. The reserved
directories do not imply those components exist.

## Local development

From this repository:

```bash
bash scripts/setup-dev.sh
.venv/bin/python -m simulation.preflight
```

The preflight command returns 2 when prerequisites are missing. Python 3.12.14
on Debian 13 was used for the nine unit tests. Mininet-WiFi compatibility with
this runtime has not been established by execution.

See [VM setup and execution](docs/environment.md) for emulator installation and
the required acceptance commands. Those commands require a dedicated Linux VM.

## Components

- `simulation/config.py`: validates JSON parameters and produces deterministic
  straight-line positions. Coordinates are metres; speed is metres/second.
- `simulation/preflight.py`: read-only tool, privilege, kernel and OVS diagnostics.
- `simulation/topology.py`: builds a controllerless OVS tree with a server,
  APs and stations. APs bridge to a shared switch, so stations retain their IPv4
  addresses during reassociation; no DHCP or routed subnet transition is involved.
- `simulation/runner.py`: moves STA1, requests the nearest AP association, reads
  the actual kernel link using `iw`, samples ping and runs concurrent UDP iperf3.
  Other stations remain stationary in the expanded Phase 1 smoke configuration.
  It stops its traffic processes and network in `finally` blocks.
- `simulation/traffic.py`: parses tool output; absent RTT/RSSI is `None`.
- `configs/`: two APs/one station and three APs/five stations, with overlapping
  nominal coverage, channels 1/6/11, log-distance propagation and a common subnet.
- `tests/`: synthetic unit fixtures only, never experimental evidence.

The seed controls Python randomness; the current path contains no random choices.
It does not guarantee deterministic wmediumd timing or kernel scheduling. The
1 Mbps UDP workload and guided association are Phase 1 diagnostics, not the final
configurable comparison methodology.

## Evidence and limitations

Each run requires a new output directory and saves configuration, timestamped
JSONL samples including raw `iw`/ping output, raw iperf3 JSON and an acceptance
summary. Acceptance requires observed AP changes, successful ping on every AP,
unchanged station IPv4, and a successful iperf3 result with nonzero throughput.
An association request alone is not evidence of a completed handover.

Ping uses one request per sampling iteration; packet loss per sample is therefore
0% or 100%. Its RTT is not one-way latency. iperf3 UDP provides whole-run throughput,
loss and jitter in its raw report. Ping RTT deviation is not reported as jitter.
Samples are approximately one second apart but can slip while commands block.
No handover interruption duration is inferred from these coarse samples. Phase 2
must implement a continuous, sequence-numbered probe stream with documented
resolution before reporting interruption times. Observed AP changes across a
disconnect do not establish when reassociation completed between samples.

There is no completed SSF/adaptive implementation, database, HTTP service,
dashboard, or experimental comparison yet. Wireshark is optional for later packet
inspection and is not needed for the Phase 1 smoke check.
