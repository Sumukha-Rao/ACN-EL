"""Experiment orchestration through an explicit adapter interface."""
import json
import time

from algorithms.adaptive_handover import AdaptiveHandover
from algorithms.strongest_signal import StrongestSignal
from backend.database import utcnow
from monitoring.collector import collect
from monitoring.handover_detector import HandoverDetector, interruption_bound


def execute(database, experiment, adapter, clock=time):
    experiment_id = experiment['experiment_id']
    config = json.loads(experiment['configuration'])
    detectors, policies, pending, bound_events = {}, {}, {}, []
    previous = {}
    terminal = 'failed'
    error = None
    try:
        if getattr(adapter, 'evidence', None) != experiment.get('evidence', 'emulator'):
            raise RuntimeError('Adapter evidence type must match experiment evidence')
        database.catalog(config)
        adapter.start()
        for name in adapter.stations:
            detectors[name] = HandoverDetector(config['probe_interval_s']*1000)
            policies[name] = (AdaptiveHandover if experiment['algorithm'] == 'adaptive' else StrongestSignal)(config.get('handover'))
        started = clock.monotonic()
        since = clock.time()
        # Main loop uses monotonic time for mobility and cooldown. Ping -D timestamps use epoch.
        while clock.monotonic()-started < config['duration_s']:
            status = database.query('SELECT status FROM experiments WHERE experiment_id=?', (experiment_id,))[0]['status']
            if status == 'stop_requested':
                terminal = 'stopped'
                break
            tick = clock.monotonic()
            elapsed = tick-started
            adapter.move(elapsed)
            until = clock.time()
            latest = {name: collect(adapter, name, elapsed, since, until) for name in adapter.stations}
            for name, row in latest.items():
                if name in previous and previous[name] != row['raw']['ip_address']:
                    raise RuntimeError(f'Unexpected IPv4 change for {name}')
                previous[name] = row['raw']['ip_address']
                database.metric(experiment_id, row)
                request = pending.get(name)
                reason = request['reason'] if request else 'Observed acquisition, disconnection or external link change'
                event = detectors[name].observe(row['ap_id'], row['timestamp'], reason)
                if event:
                    event_id = database.execute('''INSERT INTO handover_events
                        (experiment_id,node_id,old_ap_id,new_ap_id,timestamp,interruption_ms,reason,probe_resolution_ms)
                        VALUES (?,?,?,?,?,?,?,?)''',
                        (experiment_id,name,event['old_ap_id'],event['new_ap_id'],event['timestamp'],None,
                         event['reason'],event['probe_resolution_ms']))
                    if row['ap_id']:
                        policies[name].confirmed(row['ap_id'], elapsed)
                        if request:
                            bound_events.append((event_id,name,request['at'],until))
                            pending.pop(name, None)
                candidates = adapter.candidates(name, latest)
                target, reason = policies[name].decide(candidates, row['ap_id'], elapsed)
                database.execute('INSERT INTO decisions (experiment_id,node_id,timestamp,target_ap_id,reason,candidates) VALUES (?,?,?,?,?,?)',
                                 (experiment_id,name,utcnow(),target,reason,json.dumps(candidates,allow_nan=False)))
                # Retry failed associations at most once every three seconds.
                if target and (not request or until-request['at'] >= 3):
                    adapter.associate(name, target)
                    pending[name] = {'at': clock.time(), 'target': target, 'reason': reason}
            since = until
            database.execute('UPDATE experiments SET heartbeat_at=? WHERE experiment_id=?', (utcnow(),experiment_id))
            clock.sleep(max(0, config['evaluation_seconds']-(clock.monotonic()-tick)))
        else:
            results = adapter.traffic_results()
            for name, result in results.items():
                database.execute('INSERT INTO traffic_results VALUES (?,?,?,?,?,?)',
                                 (experiment_id,name,result['throughput_mbps'],result['jitter_ms'],result['packet_loss_pct'],result['raw']))
            count = database.query('SELECT COUNT(*) AS n FROM network_metrics WHERE experiment_id=?', (experiment_id,))[0]['n']
            if not count or not results:
                raise RuntimeError('No measurements or traffic results collected')
            terminal = 'completed'
        for event_id,name,decision_at,resolved_at in bound_events:
            replies = adapter.probes[name].snapshot(0, clock.time())
            gap = interruption_bound(replies, decision_at, resolved_at)
            database.execute('UPDATE handover_events SET interruption_ms=? WHERE event_id=?', (gap,event_id))
    except Exception as exc:
        terminal = 'failed'
        error = f'{type(exc).__name__}: {exc}'
    finally:
        try:
            adapter.close()
        except Exception as exc:
            terminal, error = 'failed', f'Cleanup failed: {exc}; previous error: {error}'
        database.finish(experiment_id, terminal, error)
    return terminal
