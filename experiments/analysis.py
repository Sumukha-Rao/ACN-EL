"""Analyze genuine completed runs; synthetic evidence is excluded by default."""
import argparse
from collections import defaultdict
import csv
from datetime import datetime
import json
from pathlib import Path
from statistics import mean, stdev

from backend.database import Database
from experiments.scenarios import NAMES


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
    experiments = database.query('SELECT * FROM experiment_details WHERE experiment_id=?', (experiment_id,))
    if not experiments:
        raise LookupError('Experiment not found')
    experiment = experiments[0]
    metrics = database.query("""SELECT latency_ms, json_extract(raw,'$.rtts_ms') AS replies
                                FROM network_metrics WHERE experiment_id=? ORDER BY metric_id""", (experiment_id,))
    traffic = database.query('SELECT packet_loss_pct,throughput_mbps,jitter_ms FROM traffic_results WHERE experiment_id=?', (experiment_id,))
    events = database.query('SELECT * FROM handover_events WHERE experiment_id=? ORDER BY event_id', (experiment_id,))
    rtts = [rtt for row in metrics if row['replies'] for rtt in json.loads(row['replies'])]
    reply_count = len(rtts)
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
                if 0 <= delta.total_seconds() <= 10:
                    pingpong += 1
        if not node_history or node_history[-1][0] != ap:
            node_history.append((ap,event['timestamp']))
    return {'experiment': experiment, 'sample_count': len(metrics), 'rtt_reply_count': reply_count,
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
    runs = database.query("SELECT * FROM experiment_details WHERE status='completed' AND evidence='emulator' AND interactive=0 ORDER BY experiment_id")
    excluded = database.query("SELECT COUNT(*) AS n FROM experiment_details WHERE status='completed' AND evidence='emulator' AND interactive=1")[0]['n']
    grouped = defaultdict(dict)
    duplicates = []
    for run in runs:
        canonical = json.dumps(json.loads(run['configuration']), sort_keys=True)
        key = (run['scenario'], run['random_seed'], canonical)
        if run['algorithm'] in grouped[key]:
            duplicates.append(run['experiment_id'])
        else:
            grouped[key][run['algorithm']] = run['experiment_id']
    pairs = {key: {algorithm: result(database, run_id) for algorithm, run_id in ids.items()}
             for key, ids in grouped.items() if set(ids) == {'ssf','adaptive'}}
    rows = []
    differences = {}
    for scenario in sorted({key[0] for key in pairs}):
        selected = [pair for key,pair in pairs.items() if key[0] == scenario]
        differences[scenario] = {}
        for field in FIELDS:
            deltas = [pair['adaptive'][field] - pair['ssf'][field] for pair in selected
                      if pair['adaptive'][field] is not None and pair['ssf'][field] is not None]
            differences[scenario][field] = {'mean': average(deltas), 'n': len(deltas)}
        for algorithm in ('ssf','adaptive'):
            row = {'scenario':scenario, 'algorithm':algorithm, 'paired_runs':len(selected)}
            for field in FIELDS:
                values = [pair[algorithm][field] for pair in selected if pair[algorithm][field] is not None]
                row[field] = average(values)
                row[field+'_sd'] = stdev(values) if len(values)>1 else None
                row[field+'_n'] = len(values)
            rows.append(row)
    design_seeds = defaultdict(set)
    for scenario, seed, canonical in pairs:
        config = json.loads(canonical)
        config.pop('seed', None)
        design_seeds[scenario, json.dumps(config, sort_keys=True)].add(seed)
    complete = {scenario for (scenario, _), seeds in design_seeds.items() if len(seeds) >= 5}
    return {'groups':rows, 'paired_configurations':len(pairs), 'paired_differences': differences,
            'interactive_runs_excluded': excluded,
            'unpaired_configurations':len(grouped)-len(pairs), 'duplicate_run_ids_ignored':duplicates,
            'complete_design': set(NAMES) <= complete}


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
    scenarios = sorted({row['scenario'] for row in groups})
    positions = {scenario: i*3 for i, scenario in enumerate(scenarios)}
    for field in FIELDS:
        fig, axis = plt.subplots(figsize=(11,5))
        for offset,algorithm in enumerate(('ssf','adaptive')):
            selected = [row for row in groups if row['algorithm']==algorithm and row[field] is not None]
            xs = [positions[row['scenario']] + offset for row in selected]
            axis.bar(xs, [row[field] for row in selected], label=algorithm)
            for x, row in zip(xs, selected):
                if row[field+'_sd'] is not None:
                    axis.errorbar(x, row[field], yerr=row[field+'_sd'], fmt='none', ecolor='black', capsize=3)
        axis.set_xticks([positions[s]+.5 for s in scenarios], scenarios)
        axis.set_ylabel(field)
        axis.set_title('Paired runs: mean and sample standard deviation')
        axis.legend()
        fig.tight_layout()
        fig.savefig(destination/f'{field}.png',dpi=160)
        plt.close(fig)
    lines = ['# Measured algorithm comparison', '', f"Complete five-scenario design: {report['complete_design']}",
             '', 'Positive adaptive-minus-SSF differences mean higher values; interpret each metric separately.', '']
    for scenario in scenarios:
        pair = {row['algorithm']:row for row in groups if row['scenario']==scenario}
        lines.append(f'## {scenario} ({pair["ssf"]["paired_runs"]} paired runs)')
        for field in FIELDS:
            a,b = pair['adaptive'][field],pair['ssf'][field]
            delta = report['paired_differences'][scenario][field]
            difference = delta['mean'] if delta['n'] else 'unavailable'
            lines.append(f'- {field}: adaptive={a}, SSF={b}, paired difference={difference} (n={delta["n"]})')
    (destination/'REPORT.md').write_text('\n'.join(lines)+'\n')
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db',default='var/matrix.sqlite3')
    parser.add_argument('--output',required=True)
    args = parser.parse_args()
    print(json.dumps(export(Database(args.db),args.output),indent=2))
