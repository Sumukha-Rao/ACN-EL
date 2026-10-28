# Experimental methodology and measurement limits

## Controlled design

The five JSON scenarios share three APs at x=0/40/80 m, a /24 subnet and five
stations. STA1 follows a triangle-wave trajectory; the multiple-station scenario
moves all five with deterministic seed-based offsets. Normal speed is 2 m/s;
high speed is 8 m/s. Overlap oscillates ±4 m about x=20 m. Congestion holds STA5
near AP2, sends a 20 Mbps UDP background flow and limits AP2's wired backhaul to
5 Mbps. Other stations send 0.5 Mbps; other AP backhauls are 20 Mbps. Congestion
therefore combines a backhaul bottleneck with offered radio traffic; it does not
isolate pure RF contention.

`experiments.run` uses five seeds (42–46 by default), pairs SSF/adaptive with
identical configuration and alternates which policy runs first. Configurations
are stored with each experiment. Seeded paths do not make kernel scheduling or
wmediumd timing perfectly reproducible. Save kernel, OS, tool versions and raw
artifacts with final results. Keep the same host and software between paired
runs. One experiment may run at a time; no matrix executes from an HTTP request.

## Decisions use information available now

SSF selects the strongest suitable modeled RSSI and retains the current AP on a
tie. Adaptive scores four 0–100 components with weights 0.40 signal, 0.25 bandwidth,
0.20 latency and 0.15 packet loss. RSSI normalizes -90…-30 dBm, bandwidth 0…20 Mbps,
RTT inversely 0…100 ms and loss inversely 0…20%; values clamp to the scale.

A candidate needs RSSI >= -80 dBm. It must exceed the current score by strictly
more than 10, remain preferable for three evaluations and respect a five-second
cooldown since the last observed association. Acquisition/recovery also requires
persistence for adaptive. The framework does not override these decisions.
Weights, normalization bounds and thresholds can be configured through the
`handover` object in each scenario. Evaluation interval defaults to one second.

Candidate information is limited and must not be mistaken for measurements:

- RSSI: Mininet-WiFi propagation-model estimate at the current positions. Actual
  associated-link RSSI is independently stored from `iw` for monitoring.
- Bandwidth: nonnegative (configured backhaul capacity minus other currently
  associated stations' offered rates), divided by one plus their count. This is
  a simple contention/available-capacity estimate, not an iperf3 measurement or a
  prediction using future throughput.
- RTT: latest actual ping-window mean for the current AP; other APs are unknown.
- Loss: unknown during decisions, because the current collector does not resolve
  all outstanding probes into loss windows. Whole-run UDP loss is available later.

Unknown metrics receive a logged **neutral quality prior of 50**, not an invented
physical measurement. Consequently the latency/loss weights do not represent
complete candidate telemetry. This can bias scoring when current RTT is known
but candidates are unknown; tune or evaluate it as a limitation, not an adaptive
advantage. Bandwidth estimates can over-penalize high offered load and do not model
all airtime effects. Every evaluation and each provenance label are stored in
`decisions`. No later traffic summary is fed back into earlier decisions.

## What is measured

Each station runs `ping -D -O -i 0.1` in its namespace. Successful timestamped
replies supply RTT values. Duplicate/out-of-order sequences are ignored. The API
reports approximately one-second RTT-window means. Analysis flattens the raw
reply RTTs for a reply-weighted mean and linearly interpolated 95th percentile.
Windows with no replies remain unavailable. This can bias latency summaries
towards successful delivery, so evaluate loss alongside RTT.

UDP iperf3 runs concurrently to a separate server port per station. The client
requests server-side JSON; receiver throughput (bits/s divided by 1e6), jitter
and loss are stored only after completion. Result throughput/loss/jitter are
arithmetic per-station means, including the congestion source, rather than
aggregate goodput or packet-weighted loss. Raw reports permit alternative
aggregation later. No sender offered rate is substituted for delivered throughput.
The database retains per-second throughput/jitter/loss as NULL. Probe RTT deviation
is never presented as UDP jitter.

## Handover events and interruption

`iw dev <interface> link` supplies the actual BSSID at roughly one-second
observation intervals. Mapping it to configured AP BSSIDs produces acquisition,
disconnection and reassociation events. An association request is only a decision,
not proof of a handover. Direct or reconnect-mediated changes between distinct
APs count as handovers; initial acquisition and reconnecting to the same AP do
not. A→B→A within ten seconds of entering B is a ping-pong return.

For a requested change that later resolves to a connected AP, the stored
`interruption_ms` is the gap from the last successful probe reply before the
request to the first successful reply after the observed association timestamp.
This is a **conservative probe-gap bound** including ordinary probe spacing and
up to an association-observation interval. It is not a precise L2 outage time.
Nominal probe resolution is 100 ms, while association detection is approximately
one second and may slip. Missing endpoints yield NULL (censored), not zero.
Unrequested link changes and unresolved disconnections have no inferred duration.
Wall-clock adjustments can affect ping timestamps; use a stable synchronized
host clock during experiments. Cooldowns/mobility use monotonic time.

## Analysis and conclusions

Only `completed` runs with `evidence='emulator'` are eligible. Both algorithm runs
must have identical canonical configuration and seed. Failed, stopped, test and
unpaired runs are excluded. The first successful run per algorithm/config/seed
is retained and ignored duplicate IDs are reported. If you change scenario
parameters between campaigns, use a fresh database to avoid combining variants
under a scenario label.

Each metric has a mean, sample standard deviation and number of available paired
runs. Missing values remain missing; SD requires at least two values. Error bars
show run-to-run SD, not a confidence interval. The minimum design requires five
paired runs for each of five scenarios; inspect counts and missing interruption
values even when the design is marked complete. The generated report prints
adaptive-minus-SSF differences without assuming which algorithm is superior.
Discuss signal degradation, congestion, delayed handovers, outages and ping-pong
returns when interpreting actual results. Current tests do not supply experimental
performance evidence; no real-host comparison has been run in this cloud machine.
