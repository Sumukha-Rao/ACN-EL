"""Run isolation, startup connectivity and diagnostics, with fake stations only."""
import json
import os
from types import SimpleNamespace

import pytest

from experiments.scenarios import configuration
from simulation.emulator import Emulator
from simulation.engine import execute
from simulation.worker import run_isolated


class Clock:
    def __init__(self): self.t = 0
    def monotonic(self): return self.t
    def time(self): return 1000+self.t
    def sleep(self, seconds): self.t += seconds


class Station:
    def __init__(self, name, x, connect_after=0, ping_ok=True):
        self.name, self.position = name, [x, 0, 1]
        self.wintfs = [SimpleNamespace(associatedTo=None, name=f'{name}-wlan0',
                                       setConnected=self._connected, setDisconnected=self._disconnected,
                                       update_client_params=lambda ap: setattr(self.wintfs[0], 'frequency', ap.format_freq()),
                                       configWLink=lambda distance: None)]
        self.connect_after, self.ping_ok, self.associations = connect_after, ping_ok, 0
        self.commands, self.linked = [], None
    def _connected(self, ap_intf): self.wintfs[0].associatedTo = ap_intf
    def _disconnected(self, ap_intf): self.wintfs[0].associatedTo = None
    def get_distance_to(self, node):
        return abs(self.position[0]-node.position[0])
    def IP(self): return '10.0.0.2'
    def pexec(self, command):
        self.commands.append(command)
        if command[0] == 'ping':
            return '', '', 0 if self.ping_ok else 1
        if command[-1] == 'disconnect':
            self.linked = None
        elif 'connect' in command:
            self.associations += 1
            if self.associations > self.connect_after:
                self.linked = command[-1]
        elif self.linked:
            return f'Connected to {self.linked}\n\tsignal: -40 dBm\n', '', 0
        return 'Not connected.\n', '', 0


def access_point(name, x, mac, freq):
    ap = SimpleNamespace(name=name, position=[x, 0, 0])
    ap.wintfs = [SimpleNamespace(range=35, node=ap, ssid=f'acn-{name}', mac=mac, format_freq=lambda: freq)]
    return ap


def adapter(tmp_path, *stations):
    emulator = Emulator(configuration('normal'), tmp_path)
    emulator.aps = [access_point('ap1', 0, '02:00:00:00:07:00', 2412),
                    access_point('ap2', 40, '02:00:00:00:08:00', 2437)]
    emulator.server = SimpleNamespace(IP=lambda: '10.0.0.1')
    emulator.stations = {sta.name: sta for sta in stations}
    for sta in stations:
        emulator.associate(sta.name, 'ap1', Clock())
    return emulator


def test_startup_retries_unassociated_stations_until_connected(tmp_path):
    late = Station('sta2', 5, connect_after=2)
    emulator = adapter(tmp_path, Station('sta1', 0), late)
    emulator._await_connectivity(clock=Clock())
    assert late.associations == 3


def test_startup_fails_fast_naming_unreachable_stations(tmp_path):
    clock = Clock()
    emulator = adapter(tmp_path, Station('sta1', 0), Station('sta2', 5, ping_ok=False))
    with pytest.raises(RuntimeError, match=r'after 15 s: sta2$'):
        emulator._await_connectivity(clock=clock)
    assert clock.t <= 16


def test_startup_rejects_stations_outside_coverage(tmp_path):
    with pytest.raises(RuntimeError, match='outside all AP coverage: sta2'):
        adapter(tmp_path, Station('sta1', 0), Station('sta2', 80))._await_connectivity(clock=Clock())


def test_modelled_rssi_never_positive_at_ap_position(tmp_path):
    emulator = adapter(tmp_path, Station('sta1', 0))
    distances = []
    def rssi(ap_intf, distance):
        distances.append(distance)
        return 12.0
    emulator.stations['sta1'].wintfs[0].get_rssi = rssi
    latest = {'sta1': {'ap_id': None, 'latency_ms': None}}
    assert emulator.candidates('sta1', latest)[0]['rssi'] == 0.0
    assert distances == [1.0]


def test_iperf_failure_reports_tool_error(tmp_path):
    emulator = Emulator(configuration('normal'), tmp_path)
    (tmp_path/'sta1-iperf.json').write_text(json.dumps({'error': 'unable to connect: No route to host'}))
    emulator.clients = {'sta1': SimpleNamespace(poll=lambda: 1, returncode=1)}
    with pytest.raises(RuntimeError, match=r'sta1 \(unable to connect: No route to host\)'):
        emulator.traffic_results()


def test_report_exchange_reconnects_only_the_disconnected_pending_station(tmp_path):
    moving, finished, connected = Station('sta1', 30), Station('sta2', 0), Station('sta3', 5)
    emulator = adapter(tmp_path, moving, finished, connected)
    moving.linked = finished.linked = None
    before = [sta.associations for sta in (moving, finished, connected)]
    clock = Clock()
    emulator.clients = {
        moving.name: SimpleNamespace(poll=lambda: 0 if moving.linked else None),
        finished.name: SimpleNamespace(poll=lambda: 0),
        connected.name: SimpleNamespace(poll=lambda: 0 if clock.t >= 2 else None),
    }
    emulator._await_traffic_reports(clock=clock)
    assert moving.linked == emulator.aps[1].wintfs[0].mac
    assert [sta.associations for sta in (moving, finished, connected)] == [before[0]+1, *before[1:]]
    assert 'sta1 requesting ap2' in (tmp_path/'traffic-finalization.log').read_text()


def test_report_timeout_names_station_outside_coverage(tmp_path):
    station = Station('sta1', 0)
    emulator = adapter(tmp_path, station)
    station.position[0] = 100
    station.linked = None
    emulator.clients = {'sta1': SimpleNamespace(poll=lambda: None)}
    clock = Clock()
    with pytest.raises(RuntimeError, match='receiver report timed out after 2 s for sta1'):
        emulator._await_traffic_reports(timeout=2, clock=clock)
    assert clock.t < 2.3
    assert station.associations == 1


def test_failed_run_keeps_traceback(db, tmp_path):
    class Failing:
        evidence, output, stations = 'test', tmp_path, {}
        def start(self): raise RuntimeError('deliberate startup failure')
        def close(self): pass
    db.enqueue('ssf', 'normal', configuration('normal'), 42, 'test')
    assert execute(db, db.claim(), Failing()) == 'failed'
    error = db.query('SELECT error FROM experiments')[0]['error']
    assert error.startswith('RuntimeError: deliberate startup failure; traceback in')
    assert 'Traceback' in (tmp_path/'error.log').read_text()


def crash_experiment(database_path, job, output):
    os._exit(3)


def test_crashed_experiment_process_is_marked_failed(db, tmp_path):
    db.enqueue('ssf', 'normal', configuration('normal'), 42, 'test')
    job = db.claim()
    # Picklable target that crashes the spawned process with a nonzero exit.
    assert run_isolated(db, job, tmp_path, target=crash_experiment) == 'failed'
    assert db.query('SELECT status,error FROM experiments') == [
        {'status': 'failed', 'error': 'Experiment process exited with code 3'}]


def test_handover_waits_for_disconnect_then_connects_on_known_frequency(tmp_path):
    sta = Station('sta1', 30)
    emulator = adapter(tmp_path, sta)
    sta.commands.clear()
    emulator.associate('sta1', 'ap2', Clock())
    iw = [c for c in sta.commands if c[0] == 'iw' and c[-1] != 'link']
    assert iw == [['iw', 'dev', 'sta1-wlan0', 'disconnect'],
                  ['iw', 'dev', 'sta1-wlan0', 'connect', 'acn-ap2', '2437', '02:00:00:00:08:00']]
    assert sta.wintfs[0].associatedTo is emulator.aps[1].wintfs[0]
    assert sta.wintfs[0].frequency == 2437
    sta.commands.clear()
    emulator.associate('sta1', 'ap2', Clock())
    assert [c for c in sta.commands if c[-1] != 'link'] == []


def test_unshaped_backhaul_is_rejected():
    from simulation.topology import backhaul_report
    class Node:
        def __init__(self, name, shown): self.name, self.shown = name, shown
        def pexec(self, command): return self.shown, '', 0
    switch = Node('s1', 'qdisc tbf 8001: root refcnt 2 rate 20Mbit burst 32Kb lat 100ms')
    aps = [Node('ap1', 'qdisc tbf 8001: root refcnt 2 rate 20Mbit burst 32Kb lat 100ms'),
           Node('ap2', 'qdisc noqueue 0: root refcnt 2')]
    for ap in aps:
        ap.connectionsTo = lambda node, ap=ap: [(SimpleNamespace(name=f'{ap.name}-eth2'), SimpleNamespace(name='s1-eth'))]
    net = SimpleNamespace(aps=aps, get=lambda name: switch)
    with pytest.raises(RuntimeError, match='ap2-eth2: expected rate 5Mbit'):
        backhaul_report(net, configuration('congested'))
    net.aps = aps[:1]
    assert 'rate 20Mbit' in backhaul_report(net, configuration('normal'))


def test_existing_output_directory_survives_startup_failure(db, tmp_path, monkeypatch):
    db.enqueue('ssf', 'normal', configuration('normal'), 42)
    monkeypatch.setattr('simulation.emulator.ensure_ready', lambda: None)
    log = tmp_path/'error.log'
    log.write_text('original evidence')
    assert execute(db, db.claim(), Emulator(configuration('normal'), tmp_path)) == 'failed'
    assert log.read_text() == 'original evidence'
