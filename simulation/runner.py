"""Phase 1 only: guided association smoke test, not SSF or adaptive control."""
import argparse
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import random
import subprocess
import time

from simulation.config import load, position
from simulation.preflight import inspect
from simulation.topology import create
from simulation.traffic import parse_link, parse_ping


def run(config, output):
    checks = inspect()
    if not all(checks.values()):
        raise RuntimeError('Preflight failed: ' + ', '.join(k for k, v in checks.items() if not v))
    output.mkdir(parents=True, exist_ok=False)
    (output / 'config.json').write_text(json.dumps(config, indent=2))
    random.seed(config['seed'])
    net = None
    processes = []
    rows = []
    try:
        net, aps, stations, server = create(config)
        sta = stations[0]
        initial_ip = sta.IP()
        ap_macs = {ap.wintfs[0].mac.lower(): ap.name for ap in aps}
        server_log = open(output / 'iperf-server.log', 'w')
        client_log = open(output / 'iperf-client.json', 'w')
        try:
            processes.append(server.popen(['iperf3', '-s'], stdout=server_log, stderr=subprocess.STDOUT))
            sta.setAssociation(aps[0])
            time.sleep(2)
            if processes[0].poll() is not None:
                raise RuntimeError('iperf3 server failed; inspect iperf-server.log')
            duration = math.ceil(config['spacing_m'] * (len(aps)-1) / config['speed_mps']) + 6
            client = sta.popen(['iperf3', '-c', server.IP(), '-u', '-b', '1M',
                               '-t', str(duration), '-J'], stdout=client_log, stderr=subprocess.STDOUT)
            processes.append(client)
            started = time.monotonic()
            with open(output / 'samples.jsonl', 'w') as stream:
                while time.monotonic() - started < duration:
                    tick = time.monotonic()
                    x = position(max(0, tick - started - 2), config)
                    sta.setPosition(f'{x},0,0')
                    # Guided nearest-AP association checks plumbing only. Phase 3 owns policy.
                    target = min(range(len(aps)), key=lambda i: abs(x-i*config['spacing_m']))
                    sta.setAssociation(aps[target])
                    link, link_err, link_status = sta.pexec(['iw', 'dev', sta.wintfs[0].name, 'link'])
                    ping, ping_err, ping_status = sta.pexec(['ping', '-n', '-c', '1', '-W', '1', server.IP()])
                    row = {'timestamp': datetime.now(timezone.utc).isoformat(),
                           'elapsed_s': time.monotonic()-started, 'node': sta.name,
                           'position': list(sta.position), 'ip_address': sta.IP(),
                           'requested_ap': aps[target].name,
                           'iw_raw': link, 'iw_error': link_err, 'iw_status': link_status,
                           'ping_raw': ping, 'ping_error': ping_err, 'ping_status': ping_status,
                           **parse_link(link), **parse_ping(ping)}
                    row['observed_ap'] = ap_macs.get(row['bssid'])
                    rows.append(row)
                    stream.write(json.dumps(row) + '\n')
                    stream.flush()
                    time.sleep(max(0, config['sample_seconds'] - (time.monotonic()-tick)))
            client.wait(timeout=15)
            client_log.flush()
            traffic = json.loads((output / 'iperf-client.json').read_text())
            received = traffic.get('end', {}).get('sum_received', traffic.get('end', {}).get('sum', {}))
            throughput = received.get('bits_per_second')
            connected = [r['observed_ap'] for r in rows if r['observed_ap']]
            transitions = sum(a != b for a, b in zip(connected, connected[1:]))
            passed = (transitions > 0 and all(r['ip_address'] == initial_ip for r in rows)
                      and all(any(r['observed_ap'] == ap.name and r['ping_status'] == 0 for r in rows) for ap in aps)
                      and client.returncode == 0 and 'error' not in traffic
                      and throughput is not None and throughput > 0)
            summary = {'passed': passed, 'observed_association_changes': transitions,
                       'sample_count': len(rows), 'iperf_receiver_summary': received,
                       'note': 'Guided Phase 1 smoke test; no interruption-time or algorithm claim.'}
            (output / 'summary.json').write_text(json.dumps(summary, indent=2))
            print(json.dumps(summary, indent=2))
            return 0 if passed else 1
        finally:
            for process in reversed(processes):
                if process.poll() is None:
                    process.terminate()
                    try:
                        process.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait()
            client_log.close()
            server_log.close()
    finally:
        if net is not None:
            net.stop()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', default='configs/basic.json')
    parser.add_argument('--output', required=True, type=Path, help='New directory; existing results are never overwritten')
    args = parser.parse_args()
    try:
        return run(load(args.config), args.output)
    except (ValueError, OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
        parser.exit(2, f'{exc}\n')


if __name__ == '__main__':
    raise SystemExit(main())
