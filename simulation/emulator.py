"""Privileged adapter. Called only by a local worker, never by Flask.

Association and RSSI APIs are from Mininet-WiFi 90c2d1d. The adapter itself
requires validation on a host passing preflight; tests use an explicit test adapter.
"""
import json
import math
from pathlib import Path
import subprocess
import threading
import time

from monitoring.metrics import ProbeWindow, receiver_result
from simulation.mobility import coordinates
from simulation.preflight import inspect
from simulation.topology import create


class Emulator:
    evidence = 'emulator'
    def __init__(self, config, output):
        self.config, self.output = config, Path(output)
        self.net = None
        self.processes, self.files, self.threads = [], [], []
        self.probes, self.clients, self.ping_logs = {}, {}, {}
        self.bssids = {}

    def _file(self, name):
        stream = open(self.output/name, 'w')
        self.files.append(stream)
        return stream

    def start(self):
        checks = inspect()
        if not all(checks.values()):
            raise RuntimeError('Emulator prerequisites missing: '+', '.join(k for k,v in checks.items() if not v))
        self.output.mkdir(parents=True, exist_ok=False)
        (self.output/'config.json').write_text(json.dumps(self.config, indent=2))
        self.net, self.aps, stations, self.server = create({**self.config, 'controlled': True})
        self.stations = {sta.name: sta for sta in stations}
        self.bssids = {ap.wintfs[0].mac.lower(): ap.name for ap in self.aps}
        self.move(0)
        for sta in stations:
            nearest = min(self.aps, key=sta.get_distance_to)
            sta.setAssociation(nearest)
        time.sleep(2)
        for index, sta in enumerate(stations):
            server = self.server.popen(['iperf3', '-s', '-J', '-p', str(5201+index)],
                                       stdout=self._file(f'{sta.name}-server.log'), stderr=subprocess.STDOUT)
            self.processes.append(server)
        time.sleep(.5)
        if any(p.poll() is not None for p in self.processes):
            raise RuntimeError('iperf3 server exited during startup')
        for index, sta in enumerate(stations):
            probe = self.probes[sta.name] = ProbeWindow()
            raw_log = self._file(f'{sta.name}-ping.log')
            self.ping_logs[sta.name] = raw_log
            ping = sta.popen(['ping', '-n', '-D', '-O', '-i', str(self.config['probe_interval_s']),
                              '-W', '1', self.server.IP()], stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, text=True, bufsize=1, env={'PATH': '/usr/sbin:/usr/bin:/sbin:/bin', 'LC_ALL': 'C'})
            self.processes.append(ping)
            def read(process=ping, window=probe, log=raw_log):
                for line in process.stdout:
                    log.write(line)
                    log.flush()
                    window.feed(line)
            thread = threading.Thread(target=read, daemon=True)
            thread.start()
            self.threads.append(thread)
            rate = self.rate(sta.name)
            client = sta.popen(['iperf3','-c',self.server.IP(),'-p',str(5201+index),'-u',
                               '-b',f'{rate}M','-t',str(math.ceil(self.config['duration_s'])),'-J','--get-server-output'],
                               stdout=self._file(f'{sta.name}-iperf.json'), stderr=subprocess.STDOUT)
            self.clients[sta.name] = client
            self.processes.append(client)

    def rate(self, name):
        return 20 if self.config['scenario'] == 'congested' and name == 'sta5' else self.config['traffic_mbps']

    def move(self, elapsed):
        for index, sta in enumerate(self.stations.values()):
            xyz = coordinates(index, elapsed, self.config)
            sta.setPosition(','.join(str(v) for v in xyz))
            # Automatic association is disabled. Explicitly detect loss of range.
            associated = sta.wintfs[0].associatedTo
            if associated and sta.get_distance_to(associated.node) > associated.range:
                sta.pexec(['iw','dev',sta.wintfs[0].name,'disconnect'])
                sta.wintfs[0].associatedTo = None

    def observe(self, node_id):
        sta = self.stations[node_id]
        raw, error, status = sta.pexec(['iw','dev',sta.wintfs[0].name,'link'])
        if status != 0:
            raise RuntimeError(f'iw failed for {node_id}: {error}')
        return {'iw_raw': raw, 'position': list(sta.position), 'ip_address': sta.IP()}

    def candidates(self, node_id, latest):
        sta = self.stations[node_id]
        candidates = []
        for ap in self.aps:
            distance = sta.get_distance_to(ap)
            if distance > ap.wintfs[0].range:
                continue
            rssi = sta.wintfs[0].get_rssi(ap.wintfs[0], max(.1,distance))
            users = [name for name,row in latest.items() if row['ap_id'] == ap.name and name != node_id]
            capacity = (self.config['congested_link_mbps'] if self.config['scenario'] == 'congested' and ap.name == 'ap2'
                        else self.config['capacity_mbps'])
            offered = sum(self.rate(name) for name in users)
            available = max(0, capacity-offered) / (1+len(users))
            current = latest[node_id]['ap_id'] == ap.name
            candidates.append({'ap_id': ap.name, 'rssi': rssi, 'bandwidth_mbps': available,
                               'latency_ms': latest[node_id]['latency_ms'] if current else None,
                               'packet_loss_pct': None,
                               'provenance': {'rssi':'propagation-model estimate',
                                   'bandwidth':'configured backhaul minus current offered traffic, divided by contenders; estimate',
                                   'latency':'current ping sample' if current else 'unavailable: neutral prior',
                                   'loss':'unavailable: neutral prior'}})
        return candidates

    def associate(self, node_id, ap_id):
        self.stations[node_id].setAssociation(next(ap for ap in self.aps if ap.name == ap_id))

    def traffic_results(self):
        results = {}
        for name, process in self.clients.items():
            process.wait(timeout=15)
            for stream in self.files:
                stream.flush()
            raw = (self.output/f'{name}-iperf.json').read_text()
            if process.returncode:
                raise RuntimeError(f'iperf3 failed for {name}; inspect {self.output}')
            results[name] = {**receiver_result(json.loads(raw)), 'raw': raw}
        return results

    def close(self):
        for process in reversed(self.processes):
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
        for thread in self.threads:
            thread.join(timeout=3)
        for stream in self.files:
            stream.close()
        if self.net:
            self.net.stop()
