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
| `GET /api/results/<id>` | Run summary including RTT, traffic, handover and gap statistics |
| `GET /api/comparison` | Paired completed emulator-run means, SD, counts and design completeness |
| `POST /api/simulation/start` | Queue a validated known scenario; 202 with experiment_id |
| `POST /api/simulation/stop` | Cancel queued or request stop of running job; 202 |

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

Stop body:

```json
{"experiment_id":1}
```

A terminal experiment returns 409. A running stop transitions to `stop_requested`
until cleanup finishes. A queued cancellation becomes `stopped` immediately.
Whole-run traffic summaries do not appear until completion; per-second missing
values are JSON null. Experiment `evidence` indicates emulator or test origin.
