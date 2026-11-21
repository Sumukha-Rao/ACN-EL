# Architecture

## Process boundary

The browser polls the unprivileged Flask API every two seconds. Flask validates
requests and writes a queued experiment to SQLite. A separately launched local
root worker claims the job with an immediate transaction and owns all emulator
operations. HTTP accepts algorithm/scenario names, a bounded seed, 1–20 stations,
and validated movement settings/coordinates, never shell commands, executable
paths or arbitrary configuration. Start returns 503 when the
worker heartbeat is stale and 409 while another experiment is active.

Each claimed experiment (from the worker or the matrix CLI) runs in a fresh child
process. Mininet-WiFi keeps module and class state and finds its radios by process
ID, so a second network in the same process can reuse stale interfaces. Before
traffic starts, every station must be associated and ping the server within 15 s,
or the run fails at once and names the stations. Handovers wait for the old link
to be torn down, then connect on the target AP's known frequency and BSSID,
retrying every 2 s. Stations sit 1 m above the AP
plane, so the log-distance model never sees a 0 m distance. A failed run keeps
its traceback in `var/runs/experiment-N/error.log`.

SQLite uses WAL, foreign keys and short transactions. A partial unique index
allows only one queued/running/stop-requested experiment per database. A file lock
also prevents a worker and matrix CLI from owning the same database concurrently.
Do not run different database files against concurrent Mininet instances on the
same host. The native launcher shares the user's group between processes for WAL
access. The UI stays on loopback, disables cross-origin control requests and does
not use debug/reloader mode.

## Modules

1. `simulation.topology.create`: a tree of OVS bridges, three APs, 1–20 stations
   and a traffic server. Per-AP backhaul links are shaped with a `tc` token bucket on both ends after the
   APs start. Each run reads the shaping back and records it in `tc.txt`, and the run
   fails if a limit is missing.
2. `simulation.emulator.Emulator`: the real adapter. It creates the network,
   updates positions, reads `iw`, launches namespaced ping/iperf3 and applies
   policy-selected associations through `iw` on the target channel and BSSID.
3. `simulation.engine.execute`: runs movement, observations, detection, policy
   evaluation and persistence approximately once per second. Its adapter boundary
   also supports explicit test fixtures, which cannot be labeled emulator runs.
4. `monitoring`: parses actual ping replies and observed associations. Requested
   handovers are separate decision records; events require observed changes.
5. `algorithms`: pure functions/classes for normalized scores and per-station
   state. Policies do not perform network operations themselves.
6. `backend.database`: schema, queue lifecycle and storage primitives.
7. `backend.app`: validated JSON API and static dashboard assets.
8. `experiments`: versioned scenarios, paired execution plan and result analysis.

Mininet-WiFi automatic association is disabled for controlled experiments. A
`ControlledStation` overrides the `configLinks` hook used by `setPosition` and
`setAssociation`, preventing the mobility framework from competing with our
policy. Inherited position updates still inform wmediumd. The adapter explicitly
detects when the current AP is out of range and disconnects it. These choices
were checked against upstream source; real-host tests must verify them in use.
The original guided Phase 1 smoke runner is retained independently.

## Storage

Required tables are `nodes`, `access_points`, `experiments`, `network_metrics`
and `handover_events`, with primary/foreign keys, value constraints and lookup
indexes. Additional tables:

- `decisions`: every evaluated target, reason and candidate provenance.
- `traffic_results`: per-node whole-run UDP receiver summaries and raw iperf3 JSON.
- `worker_state`: readiness and heartbeat for admission control.
- `movement_commands`: validated move/resume requests and timestamps recording
  when the worker applies them. Flask never calls Mininet directly.
- `experiment_details`: a view computing an `interactive` flag from manual
  configuration or movement history, alongside existing experiment fields.

Measurements permit NULL. Network metrics include x/y positions, raw `iw`, actual
IP and reply RTT samples. Per-second throughput/jitter/loss remain NULL because
the implemented tool route only yields the final receiver summary. The dashboard
labels these final values as run-level measurements. `evidence='test'` runs are
excluded from experimental comparisons. Synthetic fixtures reside in temporary
test databases, not the shipped database or result directory.

Nodes are added before a run, so each gets its namespace, IPv4 address and traffic
processes during normal topology setup. The UI supports initial placement and
live pointer/touch/keyboard dragging. Moves are consumed before the worker's next
position update; holds override scenario trajectories until Resume is requested.
The UI marks requested targets separately from observed positions. Interactive
runs are excluded from repeatable paired comparisons. New command tables and the
view are created on startup without replacing saved experiments or measurements.

## Lifecycle and failure handling

`queued → running → completed`, or `running → stop_requested → stopped`.
A queued cancellation goes directly to `stopped`. Setup, measurement or cleanup
exceptions produce `failed` with error text and an end timestamp. All started
processes and the network are cleaned up in finally blocks. An experiment is not
successful merely because the worker process or network port exists.

After a worker crash, unfinished jobs remain visible. A new worker refuses to
silently reuse them. On an idle host, `worker --recover` obtains the same lock and
marks abandoned jobs failed. It does not clean unrelated Mininet networks. Matrix
execution stops at the first failed run; partial results are retained.
