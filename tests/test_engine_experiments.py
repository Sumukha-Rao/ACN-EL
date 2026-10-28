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
