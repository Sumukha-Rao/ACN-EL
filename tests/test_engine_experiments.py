"""Explicitly synthetic adapter integration tests; never experimental evidence."""
import json
from pathlib import Path
import pytest
from backend.app import create_app
from experiments.analysis import comparisons, export, percentile, result
from experiments.run import plan
from experiments.scenarios import configuration
from monitoring.metrics import ProbeWindow
from simulation.engine import execute
from simulation.mobility import coordinates


class Clock:
    def __init__(self): self.t=0
    def monotonic(self): return self.t
    def time(self): return 1000+self.t
    def sleep(self,seconds): self.t+=seconds


class TestAdapter:
    __test__=False
    evidence='test'
    def __init__(self,clock,fail=False):
        self.clock,self.fail=clock,fail
        self.stations={'sta1':object()}
        self.probes={'sta1':ProbeWindow()}
        self.bssids={'02:00:00:00:00:01':'ap1','02:00:00:00:00:02':'ap2'}
        self.ap='ap1'
        self.requests=[]
        self.closed=False
    def start(self):
        if self.fail: raise RuntimeError('Deliberate test startup failure')
    def move(self,elapsed):
        self.probes['sta1'].feed(f'[{self.clock.time():.3f}] 64 bytes from server: icmp_seq={int(elapsed)+1} ttl=64 time=2.0 ms')
    def observe(self,node):
        bssid='02:00:00:00:00:01' if self.ap=='ap1' else '02:00:00:00:00:02'
        return {'iw_raw':f'Connected to {bssid}\n signal: -45 dBm','position':[self.clock.t,0,0],'ip_address':'10.0.0.2'}
    def candidates(self,node,latest):
        return [{'ap_id':'ap1','rssi':-75,'bandwidth_mbps':1},{'ap_id':'ap2','rssi':-35,'bandwidth_mbps':20}]
    def associate(self,node,ap):
        self.requests.append((node,ap))
        self.ap=ap
    def traffic_results(self):
        return {'sta1':{'throughput_mbps':1,'jitter_ms':.1,'packet_loss_pct':0,'raw':'synthetic test fixture'}}
    def close(self): self.closed=True


def job(db,algorithm='ssf',evidence='test'):
    config=configuration('normal')
    config.update(duration_s=5,handover={'consecutive':1,'cooldown_s':0})
    db.enqueue(algorithm,'normal',config,42,evidence)
    return db.claim()


@pytest.mark.parametrize('algorithm',['ssf','adaptive'])
def test_complete_control_monitor_database_api_path(db,algorithm):
    clock=Clock()
    experiment=job(db,algorithm)
    adapter=TestAdapter(clock)
    assert execute(db,experiment,adapter,clock)=='completed'
    assert adapter.closed
    assert adapter.requests==[('sta1','ap2')]
    assert db.query('SELECT new_ap_id FROM handover_events ORDER BY event_id')==[{'new_ap_id':'ap1'},{'new_ap_id':'ap2'}]
    report=result(db,experiment['experiment_id'])
    assert report['handover_count']==1
    assert report['average_latency_ms']==2
    assert report['throughput_mbps']==1
    # Test evidence cannot enter exported emulator comparison.
    assert comparisons(db)['paired_configurations']==0
    client=create_app(db.path).test_client()
    assert client.get('/api/nodes/sta1').json['ap_id']=='ap2'
    assert len(client.get('/api/metrics/sta1').json)==5
    assert len(client.get('/api/handovers').json)==2


def test_startup_failure_cleans_up_and_releases_lifecycle(db):
    clock=Clock(); experiment=job(db)
    adapter=TestAdapter(clock,fail=True)
    assert execute(db,experiment,adapter,clock)=='failed'
    assert adapter.closed
    stored=db.query('SELECT * FROM experiments')[0]
    assert 'Deliberate test startup failure' in stored['error']
    assert stored['ended_at']


def test_positive_iw_signal_does_not_abort_experiment(db):
    clock = Clock()
    experiment = job(db)
    adapter = TestAdapter(clock)
    observe = adapter.observe

    def with_transient_signal(node):
        row = observe(node)
        if clock.t == 2:
            row['iw_raw'] = row['iw_raw'].replace('signal: -45', 'signal: 31')
        return row

    adapter.observe = with_transient_signal
    assert execute(db, experiment, adapter, clock) == 'completed'
    rows = db.query('SELECT rssi,ap_id,raw FROM network_metrics ORDER BY metric_id')
    assert [row['rssi'] for row in rows] == [-45, -45, None, -45, -45]
    assert rows[2]['ap_id'] == 'ap2'
    raw = json.loads(rows[2]['raw'])
    assert 'signal: 31 dBm' in raw['iw_raw']
    assert 'rssi_unavailable_reason' in raw
    assert adapter.closed


def test_live_move_is_consumed_observed_and_released_by_worker_loop(db):
    clock = Clock()
    experiment = job(db)

    class InteractiveAdapter(TestAdapter):
        position = None
        def set_position(self, node_id, x, y):
            assert node_id == 'sta1'
            self.position = [x, y, 0]
        def resume_movement(self):
            self.position = None
        def observe(self, node_id):
            row = super().observe(node_id)
            row['position'] = self.position or [self.clock.t, 0, 0]
            return row

    adapter = InteractiveAdapter(clock)
    sleep = clock.sleep

    def interact(seconds):
        sleep(seconds)
        if clock.t == 1:
            db.movement(experiment['experiment_id'], 'sta1', 75, -10)
        elif clock.t == 3:
            db.movement(experiment['experiment_id'])

    clock.sleep = interact
    assert execute(db, experiment, adapter, clock) == 'completed'
    positions = db.query('SELECT x_position,y_position FROM network_metrics ORDER BY metric_id')
    assert [(row['x_position'], row['y_position']) for row in positions] == [(0, 0), (75, -10), (75, -10), (3, 0), (4, 0)]
    commands = db.query('SELECT * FROM movement_commands ORDER BY command_id')
    assert [row['elapsed_s'] for row in commands] == [1, 3]
    assert all(row['applied_at'] for row in commands)
    assert db.query('SELECT interactive FROM experiment_details')[0]['interactive'] == 1


def test_stop_request_and_evidence_guard(db):
    clock=Clock(); experiment=job(db)
    db.execute("UPDATE experiments SET status='stop_requested'")
    adapter=TestAdapter(clock)
    assert execute(db,experiment,adapter,clock)=='stopped'
    assert adapter.closed
    second=job(db,evidence='emulator')
    assert execute(db,second,TestAdapter(clock),clock)=='failed'
    assert comparisons(db)['paired_configurations']==0


def test_pairing_and_plan_trajectories():
    jobs=plan()
    assert len(jobs)==50
    for first,second in zip(jobs[::2],jobs[1::2]):
        assert first['configuration']==second['configuration']
        assert first['seed']==second['seed']
        assert first['algorithm']!=second['algorithm']
        for node in range(5):
            for elapsed in (0,5,15,59):
                assert coordinates(node,elapsed,first['configuration'])==coordinates(node,elapsed,second['configuration'])
    assert coordinates(0,5,configuration('high_speed'))!=coordinates(0,5,configuration('normal'))
    assert coordinates(4,5,configuration('congested'))==(40,2,0)


def test_analysis_empty_and_percentile(db,tmp_path):
    assert percentile([0,10],.95)==9.5
    assert percentile([],.95) is None
    report=export(db,tmp_path/'empty-analysis')
    assert not report['complete_design']
    assert 'No paired emulator results' in (tmp_path/'empty-analysis/REPORT.md').read_text()


def test_analysis_pairing_variability_and_export(db,tmp_path):
    # Deliberately create analysis fixtures. They exercise statistics only;
    # no files from this temporary test database are published as measurements.
    for seed,latency in ((42,2),(43,4)):
        for algorithm in ('ssf','adaptive'):
            config=configuration('normal',seed)
            exp=db.enqueue(algorithm,'normal',config,seed)
            db.metric(exp,dict(node_id='sta1',ap_id='ap1',timestamp='2026-10-28T00:00:00+00:00',elapsed_s=0,latency_ms=latency))
            db.finish(exp,'completed')
    report=comparisons(db)
    assert report['paired_configurations']==2
    assert report['groups'][0]['average_latency_ms']==3
    assert report['groups'][0]['average_latency_ms_sd']==pytest.approx(2**.5)
    assert not report['complete_design']
    exported=export(db,tmp_path/'charts')
    assert len(list((tmp_path/'charts').glob('*.png')))==8
    assert (tmp_path/'charts/comparison.csv').exists()


def test_probe_gap_includes_first_attempt_and_ends_after_link_observation(db):
    clock = Clock()
    experiment = job(db)

    class DelayedAdapter(TestAdapter):
        def move(self, elapsed):
            pass

        def observe(self, node):
            clock.sleep(.25)
            return super().observe(node)

        def associate(self, node, ap):
            self.requests.append((node, ap))
            clock.sleep(.25)
            if len(self.requests) == 2:
                self.ap = ap

    adapter = DelayedAdapter(clock)
    for seq, timestamp in enumerate([1000.0, 1000.4, 1002.4, 1003.1, 1003.5], 1):
        adapter.probes['sta1'].feed(f'[{timestamp}] icmp_seq={seq} time=1 ms')
    assert execute(db, experiment, adapter, clock) == 'completed'
    assert len(adapter.requests) == 2
    event, = db.query("SELECT interruption_ms FROM handover_events WHERE new_ap_id='ap2'")
    assert event['interruption_ms'] == pytest.approx(3500)


def test_late_stop_during_cleanup_wins_before_results_are_published(db):
    clock = Clock()
    experiment = job(db)
    adapter = TestAdapter(clock)
    client = create_app(db.path).test_client()

    def stop_from_ui():
        response = client.post('/api/simulation/stop', json={'experiment_id': experiment['experiment_id']})
        assert response.status_code == 202
        assert db.query('SELECT * FROM traffic_results') == []

    adapter.close = stop_from_ui
    assert execute(db, experiment, adapter, clock) == 'stopped'
    assert db.query('SELECT * FROM traffic_results') == []
    assert db.query('SELECT status FROM experiments') == [{'status': 'stopped'}]


def test_report_exchange_replies_cannot_resolve_a_measured_outage(db):
    clock = Clock()
    experiment = job(db)

    class Adapter(TestAdapter):
        def move(self, elapsed):
            if elapsed == 0:
                super().move(elapsed)

        def traffic_results(self):
            clock.sleep(2)
            self.probes['sta1'].feed(f'[{clock.time():.3f}] icmp_seq=2 time=1 ms')
            return super().traffic_results()

    assert execute(db, experiment, Adapter(clock), clock) == 'completed'
    event, = db.query("SELECT interruption_ms FROM handover_events WHERE new_ap_id='ap2'")
    assert event['interruption_ms'] is None


def test_paired_difference_requires_metric_from_both_members(db):
    for seed, values in [(42, (1, 3)), (43, (20, None)), (44, (None, 100))]:
        for algorithm, latency in zip(('ssf', 'adaptive'), values):
            exp = db.enqueue(algorithm, 'normal', configuration('normal', seed), seed)
            db.metric(exp, dict(node_id='sta1', timestamp='now', elapsed_s=0, latency_ms=latency))
            db.finish(exp, 'completed')
    stats = comparisons(db)['paired_differences']['normal']['average_latency_ms']
    assert stats == {'mean': 2, 'n': 1}
    assert result(db, exp)['rtt_reply_count'] == 0


def test_five_configuration_variants_at_one_seed_do_not_complete_design(db):
    from experiments.scenarios import NAMES
    for scenario in NAMES:
        for count in range(5, 10):
            cfg = configuration(scenario, station_count=count)
            for algorithm in ('ssf', 'adaptive'):
                exp = db.enqueue(algorithm, scenario, cfg, 42)
                db.finish(exp, 'completed')
    report = comparisons(db)
    assert report['paired_configurations'] == 25
    assert not report['complete_design']


def test_interruption_bound_restarts_after_policy_stops_requesting_target(db):
    """A request abandoned by the policy must not date a later request for the same AP."""
    clock = Clock()
    config = configuration('normal')
    config.update(duration_s=8, handover={'consecutive': 1, 'cooldown_s': 0})
    db.enqueue('ssf', 'normal', config, 42, 'test')
    experiment = db.claim()

    class RetryAdapter(TestAdapter):
        def candidates(self, node, latest):
            # ap2 is strongest at t=0, ap1 at t=1..3, then ap2 again.
            ap2 = -35 if clock.t == 0 or clock.t >= 4 else -79
            return [{'ap_id': 'ap1', 'rssi': -60}, {'ap_id': 'ap2', 'rssi': ap2}]
        def associate(self, node, ap):
            self.requests.append((clock.t, ap))
            if clock.t >= 4:  # The first request at t=0 never completes.
                self.ap = ap

    adapter = RetryAdapter(clock)
    assert execute(db, experiment, adapter, clock) == 'completed'
    assert adapter.requests == [(0, 'ap2'), (4, 'ap2')]
    event = db.query("SELECT * FROM handover_events WHERE new_ap_id='ap2'")[0]
    # Last reply before the t=4 decision (1004) to first reply at observation (1005).
    assert event['interruption_ms'] == pytest.approx(1000)
