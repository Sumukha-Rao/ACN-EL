"""Experiment orchestration through an explicit adapter interface."""
import json
from datetime import datetime
from pathlib import Path
import sys
import time
import traceback

from algorithms.adaptive_handover import AdaptiveHandover
from algorithms.strongest_signal import StrongestSignal
from backend.database import utcnow
from monitoring.collector import collect
from monitoring.handover_detector import HandoverDetector, interruption_bound


def _run(database, experiment, adapter, clock):
    experiment_id = experiment['experiment_id']
    config = json.loads(experiment['configuration'])
    detectors, policies, pending, bound_events = {}, {}, {}, []
    previous = {}
    results = {}
    if getattr(adapter, 'evidence', None) != experiment.get('evidence', 'emulator'):
        raise RuntimeError('Adapter evidence type must match experiment evidence')
    if database.query('SELECT status FROM experiments WHERE experiment_id=?', (experiment_id,))[0]['status'] == 'stop_requested':
        return 'stopped', {}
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
            measurement_end = clock.time()
            terminal = 'stopped'
            break
        tick = clock.monotonic()
        elapsed = tick-started
        commands = database.query('''SELECT * FROM movement_commands WHERE experiment_id=?
            AND applied_at IS NULL ORDER BY command_id''', (experiment_id,))
        for command in commands:
            if command['action'] == 'move':
                adapter.set_position(command['node_id'], command['x_position'], command['y_position'])
            else:
                adapter.resume_movement()
        adapter.move(elapsed)
        if commands:
            with database.connect() as db:
                db.executemany('UPDATE movement_commands SET applied_at=?,elapsed_s=? WHERE command_id=?',
                               [(utcnow(),elapsed,command['command_id']) for command in commands])
        until = clock.time()
        latest = {name: collect(adapter, name, elapsed, since, until, clock) for name in adapter.stations}
        for name, row in latest.items():
            if name in previous and previous[name] != row['raw']['ip_address']:
                raise RuntimeError(f'Unexpected IPv4 change for {name}')
            previous[name] = row['raw']['ip_address']
            database.metric(experiment_id, row)
            request = pending.get(name)
            matched = request and request['target'] == row['ap_id']
            reason = request['reason'] if matched else 'Observed acquisition, disconnection or external link change'
            event = detectors[name].observe(row['ap_id'], row['timestamp'], reason)
            if event:
                event_id = database.execute('''INSERT INTO handover_events
                    (experiment_id,node_id,old_ap_id,new_ap_id,timestamp,interruption_ms,reason,probe_resolution_ms)
                    VALUES (?,?,?,?,?,?,?,?)''',
                    (experiment_id,name,event['old_ap_id'],event['new_ap_id'],event['timestamp'],None,
                     event['reason'],event['probe_resolution_ms']))
                if row['ap_id']:
                    policies[name].confirmed(row['ap_id'], elapsed)
                    if matched:
                        observed_at = datetime.fromisoformat(event['timestamp']).timestamp()
                        bound_events.append((event_id,name,request['at'],observed_at))
                    pending.pop(name, None)
                    request = None
            candidates = adapter.candidates(name, latest)
            target, reason = policies[name].decide(candidates, row['ap_id'], elapsed)
            database.execute('INSERT INTO decisions (experiment_id,node_id,timestamp,target_ap_id,reason,candidates) VALUES (?,?,?,?,?,?)',
                             (experiment_id,name,utcnow(),target,reason,json.dumps(candidates,allow_nan=False)))
            if request and target != request['target']:
                # The policy no longer asks for this AP. Keep the request so a late
                # association still matches it, but date any new request afresh.
                request['superseded'] = True
            # Retry failed associations at most once every two seconds.
            if target and (not request or clock.monotonic()-request['last_attempt'] >= 2):
                continued = request and request['target'] == target and not request.get('superseded')
                first_at = request['at'] if continued else clock.time()
                last_attempt = clock.monotonic()
                adapter.associate(name, target)
                pending[name] = {'at': first_at, 'last_attempt': last_attempt, 'target': target, 'reason': reason}
        since = until
        database.execute('UPDATE experiments SET heartbeat_at=? WHERE experiment_id=?', (utcnow(),experiment_id))
        clock.sleep(max(0, config['evaluation_seconds']-(clock.monotonic()-tick)))
    else:
        measurement_end = clock.time()
        results = adapter.traffic_results()
        count = database.query('SELECT COUNT(*) AS n FROM network_metrics WHERE experiment_id=?', (experiment_id,))[0]['n']
        if not count or not results or set(results) != set(adapter.stations):
            raise RuntimeError('Incomplete station measurements or traffic results')
        terminal = 'completed'
    for event_id,name,decision_at,resolved_at in bound_events:
        replies = adapter.probes[name].snapshot(0, measurement_end)
        gap = interruption_bound(replies, decision_at, resolved_at)
        database.execute('UPDATE handover_events SET interruption_ms=? WHERE event_id=?', (gap,event_id))
    return terminal, results


def execute(database, experiment, adapter, clock=time):
    experiment_id = experiment['experiment_id']
    terminal, error, results = 'failed', None, {}
    try:
        terminal, results = _run(database, experiment, adapter, clock)
    except Exception as exc:
        terminal = 'failed'
        error = f'{type(exc).__name__}: {exc}'
        detail = traceback.format_exc()
        print(f'Experiment {experiment_id} failed:\n{detail}', file=sys.stderr, flush=True)
        output = getattr(adapter, 'output', None)
        if output is not None and getattr(adapter, 'output_created', True) and Path(output).is_dir():
            log = Path(output)/'error.log'
            try:
                log.write_text(detail)
                error += f'; traceback in {log}'
            except OSError as log_error:
                error += f'; could not write traceback: {log_error}'
    finally:
        try:
            adapter.close()
        except Exception as exc:
            terminal, error = 'failed', f'Cleanup failed: {exc}; previous error: {error}'
        try:
            terminal = database.finish(experiment_id, terminal, error, results)
        except Exception as exc:
            terminal = database.finish(experiment_id, 'failed', f'Could not save experiment results: {exc}')
    return terminal
