# Intelligent Mobile IP Tracking and Adaptive Handover Monitoring
## Comprehensive Technical Documentation, Architecture, and Implementation Guide

---

> **Project Classification**: Advanced Computer Networks (ACN) — Experiential Learning  
> **Repository**: [ACN-EL](README.md)  
> **Target Environment**: Linux Mint 21.x / 22.x (Ubuntu 22.04 / 24.04 LTS), Linux Kernel 5.15 / 6.8  
> **Core Technologies**: Python 3.12, Mininet-WiFi, wmediumd, Open vSwitch (OVS), Linux `mac80211_hwsim`, Flask, SQLite (WAL mode), Chart.js  

---

## Table of Contents
1. [Executive Summary & Domain Scope](#1-executive-summary--domain-scope)
2. [System Architecture & Security Boundary](#2-system-architecture--security-boundary)
3. [Network Topology & Simulation Modeling](#3-network-topology--simulation-modeling)
4. [Handover Decision Algorithms](#4-handover-decision-algorithms)
5. [Monitoring & Telemetry Engine](#5-monitoring--telemetry-engine)
6. [Database Schema & Data Pipeline](#6-database-schema--data-pipeline)
7. [REST API & Interactive Web Dashboard](#7-rest-api--interactive-web-dashboard)
8. [Experimental Methodology & Evaluation Matrix](#8-experimental-methodology--evaluation-matrix)
9. [Codebase Organization & File Map](#9-codebase-organization--file-map)
10. [Execution, Testing, and Faculty Demonstration Guide](#10-execution-testing-and-faculty-demonstration-guide)

---

## 1. Executive Summary & Domain Scope

### 1.1 Project Mission
In dense wireless local area networks (WLANs), mobile devices frequently move across overlapping radio cells. Standard Wi-Fi association relies primarily on **Strongest Signal First (SSF)** (or vendor-specific Received Signal Strength Indicator heuristics). While SSF ensures stations connect to the AP providing the highest radio power, it is inherently **unaware of backhaul congestion, network latency, packet loss, and channel load**. Consequently, SSF often precipitates the notorious **"sticky client"** problem, frequent sub-optimal handovers, ping-pong instability between cell edges, and throughput collapse under localized congestion.

This project implements an end-to-end research emulation platform that:
1. Emulates dynamic Wi-Fi mobility and RF interference using **Mininet-WiFi** and **wmediumd**.
2. Evaluates real-time link quality via continuous kernel and network probes.
3. Implements and compares a pure **SSF** baseline against an **Adaptive Multi-Criteria Handover Policy** incorporating RSSI, available bandwidth, round-trip latency, and packet loss.
4. Provides an interactive web dashboard with real-time SVG topology manipulation and telemetry visualization.
5. Executes automated, repeatable $5 \times 2 \times 5$ paired experimental campaigns with rigorous statistical exports.

```
+-------------------------------------------------------------------------------+
|                                  WLAN Cell                                    |
|                                                                               |
|      +--------+                  +--------+                  +--------+       |
|      |  AP 1  |                  |  AP 2  |                  |  AP 3  |       |
|      | (ch 1) |                  | (ch 6) |                  | (ch 11)|       |
|      +---+----+                  +---+----+                  +---+----+       |
|          |                           |                           |            |
|          |                           | (Congested Link)          |            |
|          \---------------------------+---------------------------/            |
|                                      |                                        |
|                          +-----------+-----------+                            |
|                          |   Open vSwitch (s1)   |                            |
|                          |    (802.1D Bridge)    |                            |
|                          +-----------+-----------+                            |
|                                      |                                        |
|                            +---------+---------+                              |
|                            |  Traffic Server   |                              |
|                            |    (iperf3/ping)  |                              |
|                            +-------------------+                              |
|                                                                               |
|   STA 1  ========> Movement Trajectory ========> (Continuous Active Traffic) |
+-------------------------------------------------------------------------------+
```

### 1.2 Crucial Distinction: L2 Handover vs. RFC 6275 Mobile IPv6
> [!IMPORTANT]
> **This project implements Layer-2 (L2) Wi-Fi BSSID reassociation on a single bridged IPv4 subnet (`10.0.0.0/24`). It is NOT RFC 6275 Mobile IPv6.**
>
> In RFC 6275 (Mobile IPv6), a mobile node roams across disparate Layer-3 IP subnets, requiring Home Agents (HA), care-of addresses (CoAs), and tunneling encapsulation. In contrast, this platform addresses campus/enterprise **Layer-2 micro-mobility**:
> - All Access Points (AP1, AP2, AP3) and stations reside within a single broadcast domain bridged by Open vSwitch (`s1`).
> - Mobile stations retain their exact IPv4 addresses throughout their movement trajectories.
> - Mobility events represent Wi-Fi association frame exchanges and kernel BSSID switches, maintaining active TCP/UDP sockets without Layer-3 tunnel overhead.

---

## 2. System Architecture & Security Boundary

The system employs a strict multi-tier privilege-separated architecture. The web application, privileged background worker, and isolation wrappers interact through an atomic SQLite state engine.

```mermaid
flowchart TD
    subgraph Browser ["Client Tier (Browser)"]
        UI["Web Dashboard\n(HTML5 / SVG / Chart.js)"]
    end

    subgraph UserSpace ["Unprivileged Tier (Normal User)"]
        Flask["Flask REST API & Static Server\n(backend/app.py :5000)"]
    end

    subgraph Storage ["Inter-Process Communication & Persistence"]
        DB[("SQLite WAL Database\n(var/monitor.sqlite3)")]
        FLock["File Lock\n(var/monitor.worker.lock)"]
    end

    subgraph PrivilegedWorker ["Privileged Tier (Root Worker)"]
        Worker["Queue Worker Daemon\n(simulation/worker.py)"]
        Engine["Experiment Orchestration Engine\n(simulation/engine.py)"]
        Subprocess["Isolated Child Process\n(Emulator Lifecycle)"]
    end

    subgraph LinuxKernel ["Kernel & Emulation Subsystems"]
        HWSIM["mac80211_hwsim\n(Virtual Wi-Fi Radios)"]
        WMEDIUMD["wmediumd\n(RF Path Loss & Interference)"]
        OVS["Open vSwitch\n(Kernel Bridge s1)"]
        TC["tc tbf\n(Backhaul Traffic Shaping)"]
    end

    UI -->|HTTP GET/POST :5000\nPoll every 2s| Flask
    Flask -->|Enqueue / Query State| DB
    Worker -->|Heartbeat / Poll Queue| DB
    Worker -.->|Guarded by| FLock
    Worker -->|Fork/Exec Isolated Run| Subprocess
    Subprocess --> Engine
    Engine -->|Configure & Execute| HWSIM
    Engine -->|Configure & Execute| WMEDIUMD
    Engine -->|Traffic Shaping| TC
    Engine -->|Switching| OVS
    Engine -->|Telemetry Ingestion| DB
```

### 2.1 Privilege Separation & Process Boundary
1. **Unprivileged Web Service ([backend/app.py](backend/app.py))**:
   - Runs as a standard non-root user bound strictly to loopback (`127.0.0.1:5000`).
   - Rejects cross-origin control requests (`Origin` header verification).
   - Never invokes shell commands, `sudo`, or Mininet binaries directly.
   - Accepts strictly validated parameters: scenario names, integer seeds ($0 \le \text{seed} \le 2^{31}-1$), bounded station counts ($1 \le N \le 20$), and bounded 2D coordinates.
   - Enqueues jobs into SQLite; returns `202 Accepted` immediately.

2. **Privileged Queue Worker ([simulation/worker.py](simulation/worker.py))**:
   - Runs as `root` in a dedicated virtual environment ([.emulator-venv](scripts/start-mint.sh)).
   - Shares the user's UNIX group with `umask 0002` and directory `setgid` bit, ensuring both the unprivileged Flask server and root worker can read/write the SQLite Write-Ahead Log (WAL) files without permission conflicts.
   - Publishes a continuous heartbeat into table `worker_state`. If the worker is offline, the API immediately responds with `503 Service Unavailable`.
   - Acquires an exclusive non-blocking file lock (`fcntl.flock(LOCK_EX | LOCK_NB)`) on `var/monitor.worker.lock` to prevent split-brain worker concurrency.

3. **Child Process Run Isolation ([simulation/worker.py:run_isolated](simulation/worker.py))**:
   - Mininet-WiFi maintains global internal state, radio caches, and Linux network namespaces keyed by process ID. Running sequential experiments in the same process leads to stale virtual interfaces and routing bleed.
   - Every experiment is spawned in an independent child process via `multiprocessing.Process`. Upon completion or failure, the child process terminates cleanly, releasing kernel handles.
   - Crash tracebacks are preserved in `var/runs/experiment-<id>/error.log`.

---

## 3. Network Topology & Simulation Modeling

### 3.1 Controllerless Layer-2 Tree Topology
The network topology ([simulation/topology.py](simulation/topology.py)) constructs an IEEE 802.1D bridge topology connecting three Access Points and a centralized Traffic Server:

```
[Traffic Server] (10.0.0.1/24)
       |
       | veth (Internal link)
       v
+--------------+
| OVS Bridge s1| (Open vSwitch)
+--+---+---+---+
   |   |   |
   |   |   \--- tc tbf (20 Mbps) -------> [AP 3] (10.0.0.1/24, ch 11, x=80m)
   |   \------- tc tbf (5/20 Mbps) -----> [AP 2] (10.0.0.1/24, ch 6,  x=40m)
   \----------- tc tbf (20 Mbps) -------> [AP 1] (10.0.0.1/24, ch 1,  x=0m)
```

- **Server**: Virtual host attached to bridge `s1`, assigned IP `10.0.0.1/24`. Runs `iperf3` server instances on dedicated ports (`5201 + index`) and responds to ICMP echo requests.
- **Access Points**: Three `OVSBridgeAP` nodes operating in 802.11g mode on non-overlapping channels:
  - **AP1**: Channel 1 (2412 MHz), Position $(0, 0, 0)\text{ m}$, Coverage Radius $R = 35\text{ m}$.
  - **AP2**: Channel 6 (2437 MHz), Position $(40, 0, 0)\text{ m}$, Coverage Radius $R = 35\text{ m}$.
  - **AP3**: Channel 11 (2462 MHz), Position $(80, 0, 0)\text{ m}$, Coverage Radius $R = 35\text{ m}$.
- **Mobile Stations**: 1 to 20 stations (`sta1` to `staN`) assigned IPs `10.0.0.2` to `10.0.0.21`.

### 3.2 RF Path Loss, Propagation, and Interference
The wireless medium is modeled using **wmediumd** with log-distance path loss and physical interference modeling:

$$\text{PL}(d) = \text{PL}(d_0) + 10 \cdot \gamma \cdot \log_{10}\left(\frac{d}{d_0}\right) + X_\sigma$$

Where:
- Path loss exponent $\gamma = 3.0$ (representing typical indoor/obstructed campus propagation).
- Reference distance $d_0 = 1.0\text{ m}$.
- **Singularity Avoidance**: In standard Mininet-WiFi setups, if a mobile station moves directly to the coordinate of an AP $(x, y) = (x_{ap}, y_{ap})$, the 2D distance becomes $0$, resulting in $\log_{10}(0) = -\infty$, producing undefined or positive RSSI calculations. To eliminate this numerical artifact, this implementation enforces an **antenna height offset of $z = 1.0\text{ m}$** for all stations ([simulation/config.py:STATION_HEIGHT_M](simulation/config.py)):

$$d_{3D} = \sqrt{(x - x_{ap})^2 + (y - y_{ap})^2 + (\Delta z)^2} \ge 1.0\text{ m}$$

### 3.3 Backhaul Traffic Shaping via Linux Traffic Control (`tc`)
To model real-world wired backhaul bottlenecks, each AP link to switch `s1` is policed bidirectionally using Linux Token Bucket Filter (`tbf` qdisc) ([simulation/topology.py:shape_backhaul](simulation/topology.py)):
```bash
tc qdisc replace dev <intf> root tbf rate <capacity>mbit burst 32kb latency 100ms
```
- Normal backhaul capacity: **20 Mbps**.
- In the `congested` scenario, AP2's backhaul is choked to **5 Mbps**.
- The system reads back the installed `tc` parameters and records them in `var/runs/experiment-<id>/tc.txt`; if shaping verification fails, the experiment aborts immediately.

### 3.4 The Five Controlled Benchmark Scenarios
Each scenario defines deterministic movement trajectories and traffic profiles:

| Scenario Name | Duration | Speed | Trajectory & Conditions | Research Focus |
| :--- | :---: | :---: | :--- | :--- |
| **`normal`** | 60 s | 2 m/s | STA1 moves in a continuous triangle wave between $x=0\text{m}$ and $x=80\text{m}$; STA2–5 remain stationary. | Baseline evaluation of smooth cell boundary transitions. |
| **`congested`** | 60 s | 2 m/s | AP2 backhaul limited to 5 Mbps. STA5 held at $x=40\text{m}$ sending 20 Mbps UDP blast. STA1 roams across cells. | Ability of adaptive scoring to avoid over-saturated APs despite strong RSSI. |
| **`high_speed`** | 60 s | 8 m/s | STA1 traverses the topology at $8\text{ m/s}$ ($28.8\text{ km/h}$). | Handover latency, probe tracking, and association dropouts under rapid motion. |
| **`overlap`** | 45 s | 2 m/s | All stations oscillate $\pm 4\text{ m}$ around $x=20\text{ m}$ ($x(t) = 20 + 4\sin(0.8t)$). | Evaluation of hysteresis and persistence filters against ping-pong oscillation. |
| **`multiple`** | 60 s | 2 m/s | All 5 stations roam concurrently with deterministic seed-based phase offsets. | Contention, multi-station interference, and distributed load balancing. |

---

## 4. Handover Decision Algorithms

### 4.1 Strongest Signal First (SSF) Baseline
The baseline policy ([algorithms/strongest_signal.py](algorithms/strongest_signal.py)) represents standard Wi-Fi RSSI threshold roaming:
1. Filter all APs in physical range with modeled $\text{RSSI} \ge -80\text{ dBm}$.
2. Select $\text{AP}^* = \arg\max (\text{RSSI}_i)$.
3. If $\text{RSSI}_{\text{candidate}} = \text{RSSI}_{\text{current}}$, tie-breaking strictly retains the current association.

### 4.2 Adaptive Multi-Criteria Handover Policy
The adaptive policy ([algorithms/adaptive_handover.py](algorithms/adaptive_handover.py)) evaluates a multi-objective cost function balancing radio signal, backhaul capacity, round-trip time, and packet loss.

#### Quality Normalization Functions
Each metric is normalized to a scalar quality score $Q \in [0, 100]$:

$$Q_{\text{direct}}(v, v_{\min}, v_{\max}) = \min\left(100, \max\left(0, 100 \cdot \frac{v - v_{\min}}{v_{\max} - v_{\min}}\right)\right)$$

$$Q_{\text{inverse}}(v, v_{\min}, v_{\max}) = 100 - Q_{\text{direct}}(v, v_{\min}, v_{\max})$$

| Component | Metric ($v$) | Scale $[v_{\min}, v_{\max}]$ | Direction | Weight ($w_i$) |
| :--- | :--- | :---: | :---: | :---: |
| **Signal ($S$)** | RSSI (dBm) | $[-90\text{ dBm}, -30\text{ dBm}]$ | Direct | $0.40$ |
| **Bandwidth ($B$)** | Available Capacity (Mbps) | $[0\text{ Mbps}, 20\text{ Mbps}]$ | Direct | $0.25$ |
| **Latency ($L$)** | Probe RTT (ms) | $[0\text{ ms}, 100\text{ ms}]$ | Inverse | $0.20$ |
| **Loss ($P$)** | Packet Loss Rate (%) | $[0\%, 20\%]$ | Inverse | $0.15$ |

The total candidate score is:

$$\text{Score}(c) = w_S \cdot Q_S + w_B \cdot Q_B + w_L \cdot Q_L + w_P \cdot Q_P$$

$$\sum w_i = 0.40 + 0.25 + 0.20 + 0.15 = 1.00$$

#### The Neutral Quality Prior ($Q = 50.0$)
In an actual wireless system, a station can only measure RTT and packet loss on the **currently associated link**; unassociated candidate APs cannot be actively probed without disconnecting. To prevent fictitious telemetry or zero-biasing:
- Latency and packet loss for unassociated candidates are assigned an explicit **neutral prior of $50.0$** ([algorithms/scoring.py:quality](algorithms/scoring.py)).
- Bandwidth is estimated via available capacity:

$$B_{\text{avail}} = \frac{\max(0, C_{\text{backhaul}} - \sum_{\text{users}} R_{\text{offered}})}{1 + N_{\text{users}}}$$

- Every decision and its candidate provenance trail are persisted in table `decisions`.

#### Stabilization Mechanisms
To prevent premature or oscillatory handovers, three guards are enforced:
1. **Hysteresis Margin ($\Delta_{\text{margin}} > 10.0$)**:
   $$\text{Score}(c_{\text{best}}) - \text{Score}(c_{\text{current}}) > 10.0$$
   A candidate must strictly exceed the current AP's score by more than 10 points.
2. **Persistence Filter ($N_{\text{consecutive}} \ge 3$)**:
   The candidate must remain superior for three consecutive evaluation ticks ($3\text{ seconds}$).
3. **Cooldown Guard ($T_{\text{cooldown}} \ge 5.0\text{ s}$)**:
   No handover can trigger within 5 seconds of the last **observed association confirmation**.

```mermaid
stateDiagram-v2
    [*] --> Associated : Initial Association Verified
    
    Associated --> Evaluating : Tick (every 1s)
    
    Evaluating --> Associated : Best Score is Current AP
    Evaluating --> Evaluating : Advantage <= 10.0 (Reset Persistence)
    
    Evaluating --> TrackingCandidate : Advantage > 10.0
    TrackingCandidate --> TrackingCandidate : Same Candidate (Count < 3)
    TrackingCandidate --> TrackingCandidate : In Cooldown (< 5s since last HO)
    TrackingCandidate --> Associated : Candidate Changes or Dropped
    
    TrackingCandidate --> TriggerHandover : Count >= 3 AND Cooldown Elapsed
    TriggerHandover --> DisconnectingOld : Send 'iw dev disconnect'
    DisconnectingOld --> ConnectingNew : Confirm Teardown
    ConnectingNew --> Associated : Association Confirmed (Reset Cooldown Timer)
```

---

## 5. Monitoring & Telemetry Engine

### 5.1 Asynchronous Probe Architecture
During runtime, each station operates concurrent measurement threads inside its dedicated network namespace ([simulation/emulator.py:start](simulation/emulator.py)):
1. **ICMP Active Probes**:
   - `ping -n -D -O -i 0.1 -W 1 <server_ip>`
   - `-D` emits sub-millisecond UNIX epoch timestamps: `[1700000000.123456] 64 bytes from... icmp_seq=1 ttl=64 time=1.23 ms`.
   - `-O` reports outstanding probe drops immediately.
   - A background thread feeds lines into a circular thread-safe `ProbeWindow` ([monitoring/metrics.py:ProbeWindow](monitoring/metrics.py)).
2. **Layer-2 Physical Link Inspection**:
   - Polled every 1 second via `iw dev <sta-wlan> link`.
   - Extracts current BSSID and hardware RSSI.
   - Out-of-bounds or positive RSSI values ($> 0\text{ dBm}$) are marked `NULL` and logged with diagnostic strings in `raw` JSON to ensure database constraint integrity.
3. **UDP Throughput, Loss, and Jitter**:
   - `iperf3 -c <server_ip> -p <port> -u -b <rate>M -t <duration> -J --get-server-output`
   - Server-side JSON receiver statistics are parsed upon experiment completion ([monitoring/metrics.py:receiver_result](monitoring/metrics.py)).

### 5.2 Handover Event Detection & Interruption Gap Bounds
An association request is merely a decision; a handover event is only logged when the kernel physically transitions between distinct BSSIDs ([monitoring/handover_detector.py](monitoring/handover_detector.py)):
- **Handover**: BSSID changes from $\text{AP}_A \to \text{AP}_B$ ($A \ne B$).
- **Acquisition**: Initial transition from disconnected ($\emptyset \to \text{AP}$).
- **Disconnection**: Transition from $\text{AP} \to \emptyset$.
- **Ping-Pong Event**: Handover sequence $A \to B \to A$ where the dwell time in $B$ is $\le 10\text{ seconds}$.

#### Interruption Gap Calculation
Because Layer-2 disassociations occur asynchronously within the kernel, measuring exact microsecond hardware outage requires external RF instrumentation. This project computes a mathematically bounded, conservative **Probe-Gap Interruption Bound**:

$$\tau_{\text{interruption}} = t_{\text{first\_reply\_after\_association}} - t_{\text{last\_reply\_before\_decision}}$$

If no replies exist before or after the boundary, the gap is recorded as `NULL` (censored) rather than an invented zero.

---

## 6. Database Schema & Data Pipeline

The SQLite database ([backend/database.py](backend/database.py)) enforces relational constraints, strict type checks, JSON validation, and WAL concurrency:

```mermaid
erDiagram
    experiments ||--o{ network_metrics : "has many"
    experiments ||--o{ handover_events : "has many"
    experiments ||--o{ decisions : "has many"
    experiments ||--o{ traffic_results : "has many"
    experiments ||--o{ movement_commands : "has many"
    nodes ||--o{ network_metrics : "measured at"
    nodes ||--o{ handover_events : "experiences"
    access_points ||--o{ handover_events : "source/target"

    experiments {
        int experiment_id PK
        string algorithm "ssf | adaptive"
        string scenario
        string configuration "JSON"
        int random_seed
        string status "queued | running | stop_requested | completed | stopped | failed"
        string created_at
        string evidence "emulator | test"
    }

    network_metrics {
        int metric_id PK
        int experiment_id FK
        string node_id FK
        string ap_id FK
        float elapsed_s
        float x_position
        float y_position
        float rssi "CHECK <= 0"
        float latency_ms "CHECK >= 0"
        string raw "JSON"
    }

    handover_events {
        int event_id PK
        int experiment_id FK
        string node_id FK
        string old_ap_id FK
        string new_ap_id FK
        float interruption_ms
        string reason
    }

    traffic_results {
        int experiment_id PK,FK
        string node_id PK,FK
        float throughput_mbps
        float jitter_ms
        float packet_loss_pct
        string raw "JSON"
    }

    movement_commands {
        int command_id PK
        int experiment_id FK
        string action "move | resume"
        string node_id
        float x_position
        float y_position
        string applied_at
    }
```

### 6.1 Lifecycle Guarantee & Single Active Experiment
The database enforces that only one experiment can run or queue at a time using a partial unique index:
```sql
CREATE UNIQUE INDEX IF NOT EXISTS one_active_experiment ON experiments((1))
WHERE status IN ('queued', 'running', 'stop_requested');
```
Any competing enqueue request raises `sqlite3.IntegrityError`, mapped by the API to HTTP `409 Conflict`.

---

## 7. REST API & Interactive Web Dashboard

### 7.1 REST API Specification
The Flask API ([backend/app.py](backend/app.py)) provides structured endpoints:

| Endpoint | Method | Status | Description |
| :--- | :---: | :---: | :--- |
| `/api/health` | `GET` | 200 | System health, worker heartbeat status, and scenario catalog. |
| `/api/simulation/start` | `POST` | 202 / 400 / 409 / 503 | Validates payload, enqueues experiment, returns `{"experiment_id": N}`. |
| `/api/simulation/stop` | `POST` | 202 / 409 | Requests clean cooperative stop of running experiment. |
| `/api/simulation/move` | `POST` | 202 / 400 / 404 / 409 | Queues manual coordinate hold for a station during runtime. |
| `/api/simulation/resume` | `POST` | 202 / 409 | Releases manual hold, resuming scenario trajectory. |
| `/api/experiments` | `GET` | 200 | List of past and active experiments with parameters and status. |
| `/api/nodes` | `GET` | 200 | Latest telemetry, coordinates, and link status for stations. |
| `/api/access-points` | `GET` | 200 | AP geometry, range and SSID for the selected experiment. |
| `/api/metrics/<node_id>` | `GET` | 200 / 404 | Historical RTT and RSSI time series for a selected node. |
| `/api/handovers` | `GET` | 200 | Ordered event log of observed handovers and interruption bounds. |
| `/api/results/<id>` | `GET` | 200 / 404 | Aggregated summary statistics for completed experiment. |
| `/api/comparison` | `GET` | 200 | Matrix comparison of paired SSF vs Adaptive runs. |

### 7.2 Interactive Web Dashboard Views
The web UI ([frontend/index.html](frontend/index.html)) provides four dedicated pages:

1. **Live Topology Page**:
   - Scalable Vector Graphics (SVG) coordinate map rendered in real-time.
   - Shows AP coverage circles ($R = 35\text{ m}$), station positions, and association links.
   - **Interactive Node Dragging**: Users can drag nodes with mouse/touch or focus nodes and nudge them using arrow keys (Shift + Arrow for large steps).
   - Moving a node posts to `/api/simulation/move`. The worker applies the position at the next tick and holds the node until "Resume scenario movement" is clicked.
2. **Mobile Node Monitoring**:
   - Real-time tabular display of node coordinates, IP, current AP, RSSI, RTT, and completion metrics.
   - Interactive Chart.js graph of rolling latency (ms).
3. **Handover History**:
   - Tabular log showing exact timestamps, old AP, new AP, interruption gap bounds, and decision reasons.
4. **Performance Comparison**:
   - Displays aggregated statistical summaries across paired runs.
   - Renders side-by-side grouped bar charts for Mean RTT, P95 RTT, Packet Loss, Throughput, and Handover counts.

> [!NOTE]
> **Automatic Scientific Isolation**: Any run with a manual initial layout or a move/resume command is tagged `interactive = 1` in view `experiment_details`. The statistical comparison engine **strictly excludes interactive runs** to prevent manual manipulation from skewing repeatable benchmark data.

---

## 8. Experimental Methodology & Evaluation Matrix

### 8.1 The $5 \times 2 \times 5$ Paired Matrix
To achieve scientific statistical validity, the runner ([experiments/run.py](experiments/run.py)) executes a 50-run balanced matrix:
- **5 Scenarios**: `normal`, `congested`, `high_speed`, `overlap`, `multiple`.
- **2 Algorithms**: `ssf` and `adaptive`.
- **5 Repetitions**: Pseudo-random seeds `42`, `43`, `44`, `45`, `46`.
- **Systematic Bias Elimination**: The execution order alternates per repetition (`SSF -> Adaptive`, then `Adaptive -> SSF`) to neutralize temporal cache and host thermal throttling effects.

### 8.2 Statistical Analysis Pipeline ([experiments/analysis.py](experiments/analysis.py))
The analysis engine pairs runs strictly by `(scenario, seed, canonical_configuration)`. It computes:
- Sample Mean ($\mu$) and Sample Standard Deviation ($s$):
  $$s = \sqrt{\frac{1}{N-1} \sum_{i=1}^N (x_i - \mu)^2}$$
- Linearly interpolated 95th Percentile ($P_{95}$) Latency.
- Ping-pong frequency ($A \to B \to A \le 10\text{ s}$).
- Mean Interruption Gap Bounds.
- Export of one PNG per metric, `comparison.csv`, `comparison.json` and `REPORT.md`.

---

## 9. Codebase Organization & File Map

```
ACN-EL/
├── HOW_TO_RUN.md               # User deployment and quick-start instructions
├── README.md                   # Repository overview and validation notice
├── requirements.txt            # Production Python dependencies (Flask, etc.)
├── requirements-dev.txt        # Development dependencies (pytest)
├── pytest.ini                  # Pytest configuration
│
├── algorithms/                 # Pure Decision Policies (Hardware Agnostic)
│   ├── scoring.py              # Normalized 0-100 quality scoring functions
│   ├── strongest_signal.py     # Strongest Signal First (SSF) implementation
│   └── adaptive_handover.py    # Multi-criteria adaptive policy with hysteresis
│
├── simulation/                 # Emulation Orchestration & Worker Tier
│   ├── topology.py             # Mininet-WiFi topology setup & tc backhaul shaping
│   ├── emulator.py             # Privileged Mininet/iw/ping/iperf3 adapter
│   ├── engine.py               # Main simulation evaluation loop
│   ├── worker.py               # Root queue worker & process isolator
│   ├── mobility.py             # Deterministic trajectory equations
│   ├── runtime.py              # Kernel module and OVS preflight validation
│   └── config.py               # Scenario JSON parser and validator
│
├── monitoring/                 # Telemetry Collection & Event Parsing
│   ├── collector.py            # Observation orchestrator (iw + ping)
│   ├── metrics.py              # Threaded ping window parser & iperf3 reader
│   └── handover_detector.py    # BSSID transition detector & interruption bound
│
├── backend/                    # Unprivileged API & Database Tier
│   ├── database.py             # SQLite WAL schema, constraints, and queue API
│   └── app.py                  # Flask JSON API and static file web server
│
├── frontend/                   # Client-Side Dashboard
│   ├── index.html              # Single-page application structure
│   ├── style.css               # Clean responsive styling & layout
│   ├── app.js                  # SVG renderer, polling engine, Chart.js logic
│   └── vendor/                 # Vendored offline Chart.js and licenses
│
├── experiments/                # Benchmark Scenarios & Batch Matrix
│   ├── scenarios/              # JSON definitions (normal, congested, etc.)
│   ├── run.py                  # 50-run automated paired execution runner
│   └── analysis.py             # Statistics, CSV export, and chart generator
│
├── tests/                      # Comprehensive Automated Test Suite (104 tests)
│   ├── conftest.py             # Shared fixtures and mock adapters
│   ├── test_algorithms.py      # Unit tests for scoring, hysteresis, cooldown
│   ├── test_monitoring.py      # Unit tests for ping/iperf parsers & detectors
│   ├── test_isolation.py       # Unit tests for failure recovery & tc shaping
│   ├── test_interactive.py    # Unit tests for manual drag-and-drop & API
│   ├── test_database_api.py    # Unit tests for SQLite WAL & Flask routes
│   ├── test_engine_experiments.py # End-to-end integration with test adapter
│   └── test_real_emulator.py   # Opt-in tests requiring genuine root/hwsim
│
└── scripts/                    # Platform Shell Scripts
    ├── install-mint.sh         # Linux Mint / Ubuntu automated installer
    ├── start-mint.sh           # Dual-service launcher (worker + web server)
    └── setup-dev.sh            # Development virtualenv setup script
```

---

## 10. Execution, Testing, and Faculty Demonstration Guide

### 10.1 Running the Automated Test Suite
To verify the complete software architecture in any environment (including non-root developer environments):
```bash
# Set up virtual environment and install dependencies
bash scripts/setup-dev.sh

# Run the complete test suite
.venv/bin/python -m pytest -v
```
The unprivileged suite covers database constraints, algorithm edge cases, parser robustness, and lifecycle concurrency. 3 tests are marked `SKIPPED` because they are opt-in tests requiring genuine `root`, `mac80211_hwsim`, and Open vSwitch kernel privileges.

### 10.2 Full System Execution on Linux Mint / Ubuntu
On a supported Linux host (Linux Mint 21/22 or Ubuntu 22.04/24.04):

```bash
# 1. One-time system installation (installs OVS, builds Mininet-WiFi & wmediumd)
bash scripts/install-mint.sh

# 2. Launch system services (Root worker + Web Dashboard)
bash scripts/start-mint.sh
```
1. Open **http://127.0.0.1:5000** in your browser.
2. Select **Algorithm** (`Strongest Signal First` or `Adaptive`).
3. Select **Scenario** (`Normal mobility`, `Congested AP`, etc.).
4. Click **Start experiment**.
5. Observe live station movement on the SVG canvas, continuous RSSI/RTT telemetry, and instant handover logging.

### 10.3 Step-by-Step Faculty Demonstration Script
When presenting this project for academic evaluation:

1. **Architecture & Security Demonstration**:
   - Point out that the web UI runs unprivileged on port 5000, while the worker runs separately under root.
   - Show `scripts/start-mint.sh` and explain how SQLite WAL mode coordinates state without exposing shell access to HTTP.
2. **Layer-2 Micro-Mobility vs Mobile IPv6**:
   - Point out that stations maintain stable IP addresses (`10.0.0.x`) throughout transitions.
   - Explain why this represents campus L2 BSSID roaming rather than Mobile IPv6 tunnel overhead.
3. **Baseline SSF Evaluation**:
   - Run the `normal` scenario with SSF. Show STA1 roaming to the nearest AP based solely on RSSI.
4. **Adaptive Multi-Criteria Decision Demonstration**:
   - Run the `congested` scenario with SSF. Record which APs STA1 uses, its measured receiver loss and its throughput.
   - Repeat with **Adaptive** and the same seed. Compare the AP choices and receiver measurements from the two runs.
   - Inspect table `decisions` to show the logged cost components, hysteresis margin, and 5-second cooldown.
5. **Interactive Drag-and-Drop Mobility**:
   - Open **New experiment · arrange nodes**. Drag a node to a custom coordinate or add extra nodes (up to 20).
   - Start the experiment. Drag the station live during execution to demonstrate dynamic `/api/simulation/move` queuing and kernel adaptation.
   - Show that this run is automatically marked `interactive = 1` and excluded from repeatable benchmarks.
6. **Execution of the 50-Run Benchmark Matrix**:
   - Explain the `experiments/run.py` CLI script and how it generates paired, alternating comparisons across all 5 scenarios with seeds 42–46.
   - Show `experiments/analysis.py` generating statistical plots and tabular reports.

---
*Document compiled and verified against the ACN-EL codebase architecture.*
