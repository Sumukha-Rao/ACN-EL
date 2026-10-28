# Validation status

## Executed in the cloud development environment

- Python development dependencies installed successfully.
- 35 automated tests passed: scoring, decision persistence/cooldown, detection,
  ping/iperf parsing, SQLite constraints/queue concurrency, API validation and
  lifecycle, test-adapter control→monitoring→database→API integration, deterministic
  paired experiment planning, analysis variability and PNG/CSV/report generation.
- Three opt-in real-emulator tests skipped because required privileges and tools
  are unavailable. They are distinct from the passing adapter tests.
- Chromium browser checks passed for four dashboard views, offline Start control,
  locally served Chart.js and a 390 px mobile viewport without horizontal overflow.
  No JavaScript runtime errors were observed in these checks.
- JavaScript and shell syntax checks passed.
- The 50-job execution plan was generated and paired configurations checked.
- Real worker startup was attempted and correctly refused by preflight.

Synthetic test-adapter data exists only in temporary test fixtures. It verifies
software integration, not emulator association, radio modeling or performance.
Statistics/graph fixtures likewise provide no performance conclusions.

## Still required on the user's Linux Mint host

- Native installer and launcher execution, including kernel/OVS/tool compatibility.
- Phase 1 two-AP and expanded real wireless acceptance.
- Both algorithms affecting actual station associations and producing genuine
  database metrics/events; run the opt-in real-emulator tests.
- All five scenarios, both algorithms and at least five repetitions per scenario.
- Export and inspect measured graphs/report, complete counts and failure cases.
- Verify startup/cleanup/restart on the actual Mint release and kernel.

The cloud host is Debian 13, non-root, with an empty Linux capability bounding
set and no hwsim module/Mininet-WiFi. Python packages cannot remove that blocker.
The source is implemented across all phases, but the original real-network and
experimental acceptance criteria are **not yet met**. No full-system readiness
or adaptive performance advantage is claimed.
