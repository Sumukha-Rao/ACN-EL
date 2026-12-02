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
from simulation.config import STATION_HEIGHT_M
from simulation.mobility import coordinates
from simulation.runtime import ensure_ready
from simulation.topology import backhaul_report, create
from simulation.traffic import parse_link, station_ipv4

class Emulator:
    evidence = 'emulator'
    def __init__(self, config, output):
        self.config, self.output = config, Path(output)
        self.output_created = False
        self.net = None
        self.processes, self.files, self.threads = [], [], []
        self.probes, self.clients, self.ping_logs = {}, {}, {}
        self.bssids = {}
        self.motion_config = dict(config)
        self.manual_positions = {}
        self.aps = []

    def _file(self, name):
        stream = open(self.output/name, 'w')
        self.files.append(stream)
        return stream

    def start(self):
        ensure_ready()
        self.output.mkdir(parents=True, exist_ok=False)
        self.output_created = True
        (self.output/'config.json').write_text(json.dumps(self.config, indent=2))
        self.net, self.aps, stations, self.server = create({**self.config, 'controlled': True})
        self.stations = {sta.name: sta for sta in stations}
        self.bssids = {ap.wintfs[0].mac.lower(): ap.name for ap in self.aps}
        (self.output/'tc.txt').write_text(backhaul_report(self.net, self.config))
        self.move(0)
        for name, sta in self.stations.items():
            self.associate(name, self.nearest(sta).name)
        self._await_connectivity()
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
                               stdout=self._file(f'{sta.name}-iperf.json'), stderr=self._file(f'{sta.name}-iperf.err'))
            self.clients[sta.name] = client
            self.processes.append(client)

    def nearest(self, sta):
        return min(self.aps, key=sta.get_distance_to)

    def _await_connectivity(self, timeout=15, retry_s=3, clock=time):
        """Start traffic only after every station is associated and reaches the server."""
        outside = [name for name, sta in self.stations.items()
                   if sta.get_distance_to(self.nearest(sta)) > self.nearest(sta).wintfs[0].range]
        if outside:
            raise RuntimeError('Stations start outside all AP coverage: '+', '.join(outside))
        deadline = clock.monotonic()+timeout
        waiting = dict(self.stations)
        retried = clock.monotonic()
        while waiting and clock.monotonic() < deadline:
            unassociated = []
            for name in list(waiting):
                if not parse_link(self._link(waiting[name]))['bssid']:
                    unassociated.append(waiting[name])
                elif waiting[name].pexec(['ping', '-n', '-c', '1', '-W', '1', self.server.IP()])[2] == 0:
                    waiting.pop(name)
            if unassociated and clock.monotonic()-retried >= retry_s:
                for sta in unassociated:
                    self.associate(sta.name, self.nearest(sta).name, clock)
                retried = clock.monotonic()
            if waiting:
                clock.sleep(.5)
        if waiting:
            raise RuntimeError(f'Stations not associated or unable to reach the server after {timeout} s: '
                               + ', '.join(waiting))

    def rate(self, name):
        return 20 if self.config['scenario'] == 'congested' and name == 'sta5' else self.config['traffic_mbps']

    def move(self, elapsed):
        for index, sta in enumerate(self.stations.values()):
            x, y, _ = self.manual_positions.get(sta.name, coordinates(index, elapsed, self.motion_config))
            sta.setPosition(f'{x},{y},{STATION_HEIGHT_M}')
            # Automatic association is disabled. Explicitly detect loss of range.
            associated = sta.wintfs[0].associatedTo
            if associated and sta.get_distance_to(associated.node) > associated.range:
                sta.pexec(['iw','dev',sta.wintfs[0].name,'disconnect'])
                sta.wintfs[0].setDisconnected(associated)

    def set_position(self, node_id, x, y):
        for ap in self.aps:
            if ap.name == node_id:
                ap.setPosition(f'{x},{y},0')
                return
        if node_id not in self.stations:
            raise ValueError('Unknown station')
        self.manual_positions[node_id] = (x, y, 0)

    def resume_movement(self):
        self.manual_positions.clear()
        if self.motion_config.get('mobility_mode') == 'manual':
            self.motion_config['mobility_mode'] = 'automatic'

    def _link(self, sta):
        raw, error, status = sta.pexec(['iw','dev',sta.wintfs[0].name,'link'])
        if status != 0:
            raise RuntimeError(f'iw failed for {sta.name}: {error}')
        return raw

    def observe(self, node_id):
        sta = self.stations[node_id]
        return {'iw_raw': self._link(sta), 'position': list(sta.position), 'ip_address': station_ipv4(sta)}

    def candidates(self, node_id, latest):
        sta = self.stations[node_id]
        candidates = []
        for ap in self.aps:
            distance = sta.get_distance_to(ap)
            if distance > ap.wintfs[0].range:
                continue
            rssi = min(0.0, sta.wintfs[0].get_rssi(ap.wintfs[0], max(1.0, distance)))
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

    def associate(self, node_id, ap_id, clock=time):
        """Switch AP without Mininet-WiFi's back-to-back disconnect/connect.

        Issuing connect while the previous link is still being torn down, and
        without a frequency (forcing a scan of channels 1/6/11), stalled
        handovers for ~10 s. Wait for the disconnect, then connect on the AP's
        known frequency and BSSID.
        """
        sta = self.stations[node_id]
        intf = sta.wintfs[0]
        ap_intf = next(ap for ap in self.aps if ap.name == ap_id).wintfs[0]
        distance = sta.get_distance_to(ap_intf.node)
        if distance > ap_intf.range:
            return
        if parse_link(self._link(sta))['bssid'] == ap_intf.mac.lower():
            if intf.associatedTo is not ap_intf:
                if intf.associatedTo:
                    intf.setDisconnected(intf.associatedTo)
                intf.setConnected(ap_intf)
                intf.update_client_params(ap_intf)
            return
        # Also resets a stuck connect attempt; harmless when already idle.
        sta.pexec(['iw', 'dev', intf.name, 'disconnect'])
        deadline = clock.monotonic()+1
        while parse_link(self._link(sta))['bssid'] and clock.monotonic() < deadline:
            clock.sleep(.05)
        if intf.associatedTo:
            intf.setDisconnected(intf.associatedTo)
        _, _, status = sta.pexec(['iw', 'dev', intf.name, 'connect', ap_intf.ssid,
                                  str(ap_intf.format_freq()), ap_intf.mac])
        if status == 0:
            intf.setConnected(ap_intf)
            intf.update_client_params(ap_intf)
            intf.configWLink(distance)

    def _await_traffic_reports(self, timeout=15, clock=time):
        """At the final positions, restore lost links for iperf3's TCP report exchange."""
        started = clock.monotonic()
        retry_at = {}
        while True:
            waiting = [name for name, client in self.clients.items() if client.poll() is None]
            if not waiting:
                return
            now = clock.monotonic()
            if now - started >= timeout:
                raise RuntimeError(f'iperf3 receiver report timed out after {timeout} s for '
                                   f'{", ".join(waiting)}; inspect station iperf and ping logs in {self.output}')
            for name in waiting:
                if now < retry_at.get(name, started + 1):
                    continue
                retry_at[name] = now + 3
                if parse_link(self._link(self.stations[name]))['bssid']:
                    continue
                sta = self.stations[name]
                ap = self.nearest(sta)
                if sta.get_distance_to(ap) <= ap.wintfs[0].range:
                    with (self.output/'traffic-finalization.log').open('a') as log:
                        print(f'{clock.time():.6f} {name} requesting {ap.name} for iperf3 report', file=log)
                    self.associate(name, ap.name, clock)
            clock.sleep(.2)

    def traffic_results(self):
        self._await_traffic_reports()
        results = {}
        for name, process in self.clients.items():
            raw = (self.output/f'{name}-iperf.json').read_text()
            if process.returncode:
                try:
                    detail = json.loads(raw).get('error')
                except ValueError:
                    detail = None
                raise RuntimeError(f'iperf3 failed for {name}' + (f' ({detail})' if detail else '')
                                   + f'; inspect {self.output}')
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
