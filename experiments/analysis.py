"""Analyze genuine completed runs; synthetic evidence is excluded by default."""
import argparse
from collections import defaultdict
import csv
from datetime import datetime
import json
from pathlib import Path
from statistics import mean, stdev

from backend.database import Database


def average(values):
    clean = [v for v in values if v is not None]
    return mean(clean) if clean else None


def percentile(values, fraction):
    if not values:
        return None
    values = sorted(values)
    index = (len(values)-1)*fraction
    low = int(index)
    high = min(low+1, len(values)-1)
    return values[low] + (values[high]-values[low])*(index-low)


def result(database, experiment_id):
    experiments = database.query('SELECT * FROM experiments WHERE experiment_id=?', (experiment_id,))
    if not experiments:
        raise LookupError('Experiment not found')
    experiment = experiments[0]
    metrics = database.query('SELECT * FROM network_metrics WHERE experiment_id=? ORDER BY metric_id', (experiment_id,))
    traffic = database.query('SELECT * FROM traffic_results WHERE experiment_id=? ORDER BY node_id', (experiment_id,))
    events = database.query('SELECT * FROM handover_events WHERE experiment_id=? ORDER BY event_id', (experiment_id,))
    rtts = [rtt for row in metrics for rtt in json.loads(row['raw']).get('rtts_ms', [])]
    # Older/fixture rows may only have an aggregate RTT.
    if not rtts:
        rtts = [r['latency_ms'] for r in metrics if r['latency_ms'] is not None]
    history = {}
    pingpong, handovers, gaps = 0, 0, []
    for event in events:
        ap = event['new_ap_id']
        if not ap:
            continue
        node_history = history.setdefault(event['node_id'], [])
        if node_history and node_history[-1][0] != ap:
            handovers += 1
            if event['interruption_ms'] is not None:
                gaps.append(event['interruption_ms'])
            if len(node_history) >= 2 and node_history[-2][0] == ap:
                delta = datetime.fromisoformat(event['timestamp'])-datetime.fromisoformat(node_history[-1][1])
                if delta.total_seconds() <= 10:
                    pingpong += 1
        if not node_history or node_history[-1][0] != ap:
            node_history.append((ap,event['timestamp']))
    return {'experiment': experiment, 'sample_count': len(metrics), 'rtt_reply_count': len(rtts),
            'average_latency_ms': average(rtts), 'p95_latency_ms': percentile(rtts,.95),
            'packet_loss_pct': average([r['packet_loss_pct'] for r in traffic]),
            'throughput_mbps': average([r['throughput_mbps'] for r in traffic]),
            'jitter_ms': average([r['jitter_ms'] for r in traffic]),
            'handover_count': handovers, 'ping_pong_count': pingpong,
            'interruption_ms': average(gaps), 'measured_interruption_count': len(gaps)}


FIELDS = ('average_latency_ms','p95_latency_ms','packet_loss_pct','throughput_mbps',
          'jitter_ms','handover_count','ping_pong_count','interruption_ms')


def comparisons(database):
    """Pair by scenario, seed and identical configuration, never by row order."""
    runs = database.query("SELECT * FROM experiments WHERE status='completed' AND evidence='emulator' ORDER BY experiment_id")
    grouped = defaultdict(dict)
    duplicates = []
    for run in runs:
        canonical = json.dumps(json.loads(run['configuration']), sort_keys=True)
        key = (run['scenario'], run['random_seed'], canonical)
        if run['algorithm'] in grouped[key]:
            duplicates.append(run['experiment_id'])
        else:
            grouped[key][run['algorithm']] = result(database, run['experiment_id'])
    pairs = {key: value for key,value in grouped.items() if set(value) == {'ssf','adaptive'}}
    rows = []
    for scenario in sorted({key[0] for key in pairs}):
        selected = [pair for key,pair in pairs.items() if key[0] == scenario]
        for algorithm in ('ssf','adaptive'):
            row = {'scenario':scenario, 'algorithm':algorithm, 'paired_runs':len(selected)}
            for field in FIELDS:
                values = [pair[algorithm][field] for pair in selected if pair[algorithm][field] is not None]
                row[field] = average(values)
                row[field+'_sd'] = stdev(values) if len(values)>1 else None
                row[field+'_n'] = len(values)
            rows.append(row)
    return {'groups':rows, 'paired_configurations':len(pairs),
            'unpaired_configurations':len(grouped)-len(pairs), 'duplicate_run_ids_ignored':duplicates,
            'complete_design': all(sum(key[0]==s for key in pairs)>=5 for s in ('normal','congested','high_speed','overlap','multiple'))}


def export(database, destination):
    report = comparisons(database)
    destination = Path(destination)
    destination.mkdir(parents=True,exist_ok=False)
    (destination/'comparison.json').write_text(json.dumps(report,indent=2,allow_nan=False))
    groups = report['groups']
    if not groups:
        (destination/'REPORT.md').write_text('# No paired emulator results\n\nRun the real experiment matrix first. No performance conclusion is supported.\n')
        return report
    with open(destination/'comparison.csv','w',newline='') as stream:
        writer = csv.DictWriter(stream,fieldnames=list(groups[0]))
        writer.writeheader()
        writer.writerows(groups)
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    for field in FIELDS:
        fig, axis = plt.subplots(figsize=(11,5))
        for offset,algorithm in enumerate(('ssf','adaptive')):
            selected = [row for row in groups if row['algorithm']==algorithm and row[field] is not None]
            axis.bar([i*3+offset for i in range(len(selected))], [r[field] for r in selected],
                     yerr=[r[field+'_sd'] or 0 for r in selected], label=algorithm, capsize=3)
            axis.set_xticks([i*3+.5 for i in range(len(selected))], [r['scenario'] for r in selected])
        axis.set_ylabel(field)
        axis.set_title('Paired runs: mean and sample standard deviation')
        axis.legend()
        fig.tight_layout()
        fig.savefig(destination/f'{field}.png',dpi=160)
        plt.close(fig)
    lines = ['# Measured algorithm comparison', '', f"Complete five-scenario design: {report['complete_design']}",
             '', 'Positive adaptive-minus-SSF differences mean higher values; interpret each metric separately.', '']
    for scenario in sorted({row['scenario'] for row in groups}):
        pair = {row['algorithm']:row for row in groups if row['scenario']==scenario}
        lines.append(f'## {scenario} ({pair["ssf"]["paired_runs"]} paired runs)')
        for field in FIELDS:
            a,b = pair['adaptive'][field],pair['ssf'][field]
            lines.append(f'- {field}: adaptive={a}, SSF={b}, difference={a-b if a is not None and b is not None else "unavailable"}')
    (destination/'REPORT.md').write_text('\n'.join(lines)+'\n')
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db',default='var/monitor.sqlite3')
    parser.add_argument('--output',required=True)
    args = parser.parse_args()
    print(json.dumps(export(Database(args.db),args.output),indent=2))
