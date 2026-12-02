# Local REST API

All paths return JSON except dashboard/static assets. POST requires
`Content-Type: application/json`; cross-origin browser control requests are
rejected. The server binds to loopback. No authentication or Internet-facing
hosting is provided; this is a local academic application.

| Method/path | Behavior |
| --- | --- |
| `GET /api/health` | API status, worker readiness/heartbeat, supported scenario names |
| `GET /api/nodes` | Latest observed stations in selected experiment, plus final traffic summaries when available |
| `GET /api/nodes/<id>` | One observed node; 404 when no data exists for this experiment |
| `GET /api/access-points` | AP geometry from selected experiment configuration |
| `GET /api/metrics/<id>` | Recent node metrics, oldest first; 404 for an unknown node |
| `GET /api/handovers` | Observed link-change events, latest first, with algorithm and reason |
| `GET /api/experiments` | Experiment lifecycle and errors, latest first |
| `GET /api/movements` | Requested move/resume commands and application timestamps |
| `GET /api/results/<id>` | Run summary including RTT, traffic, handover and gap statistics |
| `GET /api/comparison` | Paired completed emulator-run means, SD, counts and design completeness |
| `POST /api/simulation/start` | Queue a validated known scenario; 202 with experiment_id |
| `POST /api/simulation/stop` | Cancel queued or request stop of running job; 202 |
| `POST /api/simulation/move` | Queue a position for a node in a running experiment; 202 |
| `POST /api/simulation/resume` | Release held nodes and resume scenario routes; 202 |

Node/AP/metrics/handover reads accept `?experiment_id=1`; omission selects the
latest experiment. History/list reads support `limit` from 1 to 2000 (default
200). Empty database responses are empty arrays and unknown IDs return 404.

Start body:

```json
{"algorithm":"adaptive","scenario":"normal","random_seed":42}
```

Algorithms: `ssf`, `adaptive`. Scenarios: `normal`, `congested`, `high_speed`,
`overlap`, `multiple`. Seed is optional (42), an integer 0…2147483647. Unknown
fields or values return 400. Offline worker returns 503; an active experiment
returns 409. The worker changes `queued` to `running` after claiming it.

Optional Start fields: `station_count` (integer 1–20, default 5), `mobility_mode`
(`automatic` by default, `variable`, or `manual`), and `initial_positions` (manual mode
only, a mapping such as `{"sta1":[30,12],"sta2":[70,-10]}`). Unspecified manual
positions use the default layout. Congested AP requires at least five nodes for
its STA5 background source. Each initial position must be within an AP's radio
range so the station can start traffic. A live move may take it outside coverage.

With `variable` movement every station traverses the map at its own continuously
changing speed. The scenario sets the reference speed and the seed makes paths
repeatable. In any movement mode, `ap_positions` can set initial AP coordinates,
for example `{"ap2":[45,-8]}`.

Move body:

```json
{"experiment_id":1,"node_id":"sta1","x":75,"y":-12}
```

Coordinates are finite numbers in metres. For the default three-AP topology,
x must be -35…115 and y -35…35. The node must belong to the experiment.
Use a station ID or an access point ID such as `ap2`.
The worker applies a move at its next evaluation and holds that node there.
HTTP 202 acknowledges the request; `GET /api/movements?experiment_id=1` reports
`applied_at` and `elapsed_s` once applied. Positions in `GET /api/nodes` remain
observations, rather than requested values.

Resume body is `{"experiment_id":1}`. It releases held station positions, including
an initial manual layout, and resumes the selected automatic or variable-speed routes. APs keep their latest applied positions, which are available from `GET /api/access-points?experiment_id=1`. Move and
resume return 400 for invalid data, 404 for an unknown experiment, 409 unless
the experiment is running, and 503 for an offline worker.

Experiment lists and result summaries include `interactive`: true/1 for manual
layouts or any run with movement commands. Completed interactive runs remain
inspectable but are excluded from paired comparisons. The comparison response
includes `interactive_runs_excluded` and `paired_differences`. The latter
contains the mean adaptive-minus-SSF difference and contributing pair count
for each scenario and metric.

The dashboard retains the newest five experiment IDs across all statuses.
An expired ID returns 404 from the results endpoint. The comparison selectors
use the two selected runs' individual results, so they can also show completed
interactive runs or runs with different settings.

Stop body:

```json
{"experiment_id":1}
```

A terminal experiment returns 409. A running stop transitions to `stop_requested`
until cleanup finishes. A queued cancellation becomes `stopped` immediately.
Whole-run traffic summaries do not appear until completion; per-second missing
values are JSON null. Experiment `evidence` indicates emulator or test origin.
