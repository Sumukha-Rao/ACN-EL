"""Short-lived WAL connections with enforced foreign keys and atomic lifecycle."""
from contextlib import contextmanager
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3


def utcnow():
    return datetime.now(timezone.utc).isoformat()


SCHEMA = """
CREATE TABLE IF NOT EXISTS worker_state (singleton INTEGER PRIMARY KEY CHECK(singleton=1),
 heartbeat_epoch REAL NOT NULL, ready INTEGER NOT NULL, detail TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS nodes (
 node_id TEXT PRIMARY KEY, name TEXT NOT NULL UNIQUE, ip_address TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS access_points (
 ap_id TEXT PRIMARY KEY, ssid TEXT NOT NULL UNIQUE,
 x_position REAL NOT NULL, y_position REAL NOT NULL);
CREATE TABLE IF NOT EXISTS experiments (
 experiment_id INTEGER PRIMARY KEY, algorithm TEXT NOT NULL CHECK(algorithm IN ('ssf','adaptive')),
 scenario TEXT NOT NULL, configuration TEXT NOT NULL CHECK(json_valid(configuration)),
 random_seed INTEGER NOT NULL, started_at TEXT, ended_at TEXT,
 status TEXT NOT NULL CHECK(status IN ('queued','running','stop_requested','completed','stopped','failed')),
 created_at TEXT NOT NULL, error TEXT, heartbeat_at TEXT, evidence TEXT NOT NULL DEFAULT 'emulator'
 CHECK(evidence IN ('emulator','test')));
CREATE UNIQUE INDEX IF NOT EXISTS one_active_experiment ON experiments((1))
 WHERE status IN ('queued','running','stop_requested');
CREATE TABLE IF NOT EXISTS network_metrics (
 metric_id INTEGER PRIMARY KEY, experiment_id INTEGER NOT NULL REFERENCES experiments,
 node_id TEXT NOT NULL REFERENCES nodes, ap_id TEXT REFERENCES access_points,
 timestamp TEXT NOT NULL, elapsed_s REAL NOT NULL, x_position REAL, y_position REAL,
 rssi REAL CHECK(rssi <= 0), latency_ms REAL CHECK(latency_ms >= 0),
 jitter_ms REAL CHECK(jitter_ms >= 0), packet_loss_pct REAL CHECK(packet_loss_pct BETWEEN 0 AND 100),
 throughput_mbps REAL CHECK(throughput_mbps >= 0), raw TEXT NOT NULL CHECK(json_valid(raw)));
CREATE INDEX IF NOT EXISTS metrics_lookup ON network_metrics(experiment_id,node_id,metric_id);
CREATE TABLE IF NOT EXISTS handover_events (
 event_id INTEGER PRIMARY KEY, experiment_id INTEGER NOT NULL REFERENCES experiments,
 node_id TEXT NOT NULL REFERENCES nodes, old_ap_id TEXT REFERENCES access_points,
 new_ap_id TEXT REFERENCES access_points, timestamp TEXT NOT NULL,
 interruption_ms REAL CHECK(interruption_ms >= 0), reason TEXT NOT NULL,
 probe_resolution_ms REAL NOT NULL, CHECK(old_ap_id IS NOT new_ap_id));
CREATE INDEX IF NOT EXISTS handover_lookup ON handover_events(experiment_id,node_id,event_id);
CREATE TABLE IF NOT EXISTS decisions (
 decision_id INTEGER PRIMARY KEY, experiment_id INTEGER NOT NULL REFERENCES experiments,
 node_id TEXT NOT NULL REFERENCES nodes, timestamp TEXT NOT NULL, target_ap_id TEXT,
 reason TEXT NOT NULL, candidates TEXT NOT NULL CHECK(json_valid(candidates)));
CREATE TABLE IF NOT EXISTS traffic_results (
 experiment_id INTEGER NOT NULL REFERENCES experiments, node_id TEXT NOT NULL REFERENCES nodes,
 throughput_mbps REAL CHECK(throughput_mbps >= 0), jitter_ms REAL CHECK(jitter_ms >= 0),
 packet_loss_pct REAL CHECK(packet_loss_pct BETWEEN 0 AND 100), raw TEXT NOT NULL,
 PRIMARY KEY(experiment_id,node_id));
"""


class Database:
    def __init__(self, path):
        self.path = str(Path(path).resolve())
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.execute('PRAGMA journal_mode=WAL')
            db.executescript(SCHEMA)

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA foreign_keys=ON')
        try:
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def query(self, sql, args=()):
        with self.connect() as db:
            return [dict(row) for row in db.execute(sql, args)]

    def execute(self, sql, args=()):
        with self.connect() as db:
            return db.execute(sql, args).lastrowid

    def enqueue(self, algorithm, scenario, config, seed, evidence='emulator'):
        return self.execute('''INSERT INTO experiments
            (algorithm,scenario,configuration,random_seed,status,created_at,evidence)
            VALUES (?,?,?,?,'queued',?,?)''',
            (algorithm, scenario, json.dumps(config, allow_nan=False), seed, utcnow(), evidence))

    def claim(self):
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute("SELECT * FROM experiments WHERE status='queued' ORDER BY experiment_id LIMIT 1").fetchone()
            if row is None:
                return None
            db.execute("UPDATE experiments SET status='running', started_at=?, heartbeat_at=? WHERE experiment_id=?",
                       (utcnow(), utcnow(), row['experiment_id']))
            return dict(row)

    def finish(self, experiment_id, status, error=None):
        if status not in ('completed', 'stopped', 'failed'):
            raise ValueError('Invalid terminal state')
        self.execute('UPDATE experiments SET status=?, ended_at=?, error=? WHERE experiment_id=?',
                     (status, utcnow(), error, experiment_id))

    def catalog(self, config):
        import ipaddress
        subnet = ipaddress.ip_network(config['subnet'])
        with self.connect() as db:
            for i in range(config['station_count']):
                db.execute('INSERT INTO nodes VALUES (?,?,?) ON CONFLICT(node_id) DO UPDATE SET ip_address=excluded.ip_address',
                           (f'sta{i+1}', f'STA{i+1}', str(subnet[i+2])))
            for i in range(config['ap_count']):
                db.execute('INSERT INTO access_points VALUES (?,?,?,?) ON CONFLICT(ap_id) DO UPDATE SET x_position=excluded.x_position',
                           (f'ap{i+1}', f'acn-ap{i+1}', i*config['spacing_m'], 0))

    def metric(self, experiment_id, row):
        fields = ('node_id','ap_id','timestamp','elapsed_s','x_position','y_position','rssi',
                  'latency_ms','jitter_ms','packet_loss_pct','throughput_mbps')
        return self.execute('''INSERT INTO network_metrics
            (experiment_id,node_id,ap_id,timestamp,elapsed_s,x_position,y_position,rssi,
             latency_ms,jitter_ms,packet_loss_pct,throughput_mbps,raw)
             VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)''',
             (experiment_id, *(row.get(k) for k in fields), json.dumps(row.get('raw', {}), allow_nan=False)))
