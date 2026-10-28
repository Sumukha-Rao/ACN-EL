# Faculty demonstration procedure

1. Install on a supported native Mint host using HOW_TO_RUN.md, or a matching
   Ubuntu VM. Record `uname -r`, `/etc/os-release`, `iperf3 --version`, Python
   versions and upstream dependency revisions. Keep a copy of the setup log.
2. Run `bash scripts/setup-dev.sh` and retain the test report. On the real host,
   run the opt-in emulator tests and retain raw artifacts from a separate basic
   smoke run. Do not cite synthetic test fixtures as measurements.
3. Start `bash scripts/start-mint.sh`. Explain the worker/API privilege boundary,
   one bridged subnet and why stations keep their IP during Wi-Fi handover.
4. Start normal mobility with SSF. On topology, point out actual positions and
   associations; on monitoring, inspect RTT/RSSI and stable IP. Open handover
   history and explain acquisition versus AP change versus disconnection.
5. After completion, inspect receiver throughput/loss/jitter. Repeat the same
   scenario and seed with adaptive. Inspect recorded decision reasons, hysteresis
   and cooldown; explain candidate estimate limitations.
6. Stop the launcher before running the 50-job matrix. Prefer preparing this
   hour-long step before the presentation. Export the analysis to a new folder.
7. Show paired run counts, error bars, p95 latency, loss, delivered throughput,
   handovers, ping-pong returns and probe-gap bounds. Discuss observed tradeoffs;
   do not assume adaptive performs better.
8. Show reproducibility evidence: identical paired JSON configs/seeds, database
   rows, raw ping/iperf3 reports and the generated CSV/PNG/report files.
9. End by stopping services normally. If execution fails, show the error and
   partial artifacts and diagnose it instead of substituting example measurements.

This project implements Wi-Fi association mobility and IPv4 monitoring. It does
not demonstrate Mobile IPv6 home-agent registration or care-of-address routing.
