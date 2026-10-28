"""Opt-in real topology tests. Never substitute the synthetic test adapter."""
import json
import os
from pathlib import Path
import pytest
from backend.database import Database
from experiments.scenarios import configuration
from simulation.config import load
from simulation.emulator import Emulator
from simulation.engine import execute
from simulation.preflight import inspect
from simulation.runner import run

pytestmark=[pytest.mark.emulator,pytest.mark.skipif(os.environ.get('ACN_RUN_EMULATOR')!='1',
            reason='Set ACN_RUN_EMULATOR=1 on a privileged host with Mininet-WiFi')]


def require_host():
    checks=inspect()
    assert all(checks.values()), f'Emulator requested but prerequisites failed: {checks}'


def test_basic_real_handover(tmp_path):
    require_host()
    root=Path(__file__).resolve().parents[1]
    assert run(load(root/'configs/basic.json'),tmp_path/'basic')==0


@pytest.mark.parametrize('algorithm',['ssf','adaptive'])
def test_real_controller_metrics_and_traffic(tmp_path,algorithm):
    require_host()
    config=configuration('normal')
    config.update(duration_s=20,speed_mps=4)
    database=Database(tmp_path/'real.sqlite3')
    database.enqueue(algorithm,'normal',config,42)
    job=database.claim()
    adapter=Emulator(config,tmp_path/'raw')
    assert execute(database,job,adapter)=='completed', database.query('SELECT error FROM experiments')
    events=database.query('SELECT * FROM handover_events WHERE old_ap_id IS NOT NULL AND new_ap_id IS NOT NULL')
    # Also allow disconnect/reconnect sequences; verify at least two observed APs.
    aps=database.query("SELECT DISTINCT ap_id FROM network_metrics WHERE node_id='sta1' AND ap_id IS NOT NULL")
    assert len(aps)>=2
    assert database.query('SELECT COUNT(*) AS n FROM traffic_results')[0]['n']==5
    assert any(r['latency_ms'] is not None for r in database.query('SELECT latency_ms FROM network_metrics'))
