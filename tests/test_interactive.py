"""Interactive topology checks with isolated test databases and fake stations."""
import json
from types import SimpleNamespace

import pytest

from backend.app import create_app
from backend.database import Database
from experiments.analysis import comparisons
from experiments.scenarios import configuration
from simulation.config import validate_station_count
from simulation.emulator import STATION_HEIGHT_M, Emulator
from simulation.mobility import coordinates


def client_for(db):
    return create_app(db.path).test_client()


def online(db):
    import time
    db.execute('INSERT OR REPLACE INTO worker_state VALUES (1,?,?,?)', (time.time(), 1, 'test readiness'))


def running(db, **settings):
    config = configuration('normal', **settings)
    experiment = db.enqueue('ssf', 'normal', config, 42, 'test')
    db.claim()
    online(db)
    return experiment


@pytest.mark.parametrize('count', [1, 7, 20])
def test_custom_node_count_reaches_configuration_and_catalog(db, count):
    online(db)
    response = client_for(db).post('/api/simulation/start', json={
        'algorithm': 'ssf', 'scenario': 'normal', 'station_count': count})
    assert response.status_code == 202
    config = json.loads(db.query('SELECT configuration FROM experiments')[0]['configuration'])
    assert config['station_count'] == count
    db.catalog(config)
    for index in range(count):
        db.metric(response.json['experiment_id'], {'node_id': f'sta{index+1}', 'ap_id': None,
                  'timestamp': 'now', 'elapsed_s': 0})
    assert len(client_for(db).get('/api/nodes').json) == count
    assert db.query('SELECT ip_address FROM nodes WHERE node_id=?', (f'sta{count}',))[0]['ip_address'] == f'10.0.0.{count+1}'


@pytest.mark.parametrize('count', [True, None, 0, 21, 2.5, '6'])
def test_reject_invalid_node_counts(db, count):
    response = client_for(db).post('/api/simulation/start', json={
        'algorithm': 'ssf', 'scenario': 'normal', 'station_count': count})
    assert response.status_code == 400
    assert db.query('SELECT * FROM experiments') == []


def test_congestion_source_and_subnet_capacity():
    with pytest.raises(ValueError, match='at least 5'):
        configuration('congested', station_count=4)
    with pytest.raises(ValueError, match='too few addresses'):
        validate_station_count(20, '10.0.0.0/28')


def test_manual_layout_persists_and_stays_still(db):
    online(db)
    response = client_for(db).post('/api/simulation/start', json={
        'algorithm': 'adaptive', 'scenario': 'normal', 'station_count': 2,
        'mobility_mode': 'manual', 'initial_positions': {'sta1': [30, 12], 'sta2': [70, -10]}})
    assert response.status_code == 202
    run = db.query('SELECT * FROM experiment_details')[0]
    config = json.loads(run['configuration'])
    assert run['interactive'] == 1
    assert coordinates(0, 0, config) == coordinates(0, 30, config) == (30, 12, 0)
    assert coordinates(1, 30, config) == (70, -10, 0)
    assert 'mobility_mode' not in configuration('normal')


@pytest.mark.parametrize('settings', [
    {'mobility_mode': 'shell'}, {'mobility_mode': None},
    {'initial_positions': {'sta1': [10, 5]}},
    {'mobility_mode': 'manual', 'initial_positions': []},
    {'mobility_mode': 'manual', 'initial_positions': {'sta6': [10, 5]}},
    {'mobility_mode': 'manual', 'initial_positions': {'sta1': [200, 5]}},
    {'mobility_mode': 'manual', 'initial_positions': {'sta1': [True, 5]}},
    {'mobility_mode': 'manual', 'initial_positions': {'sta1': [10, 5, 0]}},
])
def test_invalid_initial_layouts_are_not_queued(db, settings):
    response = client_for(db).post('/api/simulation/start', json={
        'algorithm': 'ssf', 'scenario': 'normal', **settings})
    assert response.status_code == 400
    assert db.query('SELECT * FROM experiments') == []


def test_move_and_resume_are_queued_for_worker(db):
    experiment = running(db, station_count=8)
    client = client_for(db)
    response = client.post('/api/simulation/move', json={
        'experiment_id': experiment, 'node_id': 'sta8', 'x': 75.5, 'y': -12})
    assert response.status_code == 202
    command = client.get(f'/api/movements?experiment_id={experiment}').json[0]
    assert (command['node_id'], command['x_position'], command['y_position']) == ('sta8', 75.5, -12)
    assert command['applied_at'] is None
    assert client.get('/api/experiments').json[0]['interactive'] == 1
    assert client.post('/api/simulation/resume', json={'experiment_id': experiment}).status_code == 202
    assert [r['action'] for r in client.get('/api/movements').json] == ['resume', 'move']


@pytest.mark.parametrize('override', [
    {'node_id': 'sta99'}, {'node_id': None}, {'node_id': ['sta1']},
    {'x': True}, {'y': '2'}, {'x': float('nan')}, {'y': float('inf')},
    {'x': 10**400},
    {'x': -36}, {'x': 116}, {'y': -36}, {'y': 36}, {'command': 'sh'},
    {'experiment_id': True},
])
def test_invalid_moves_do_not_mark_experiment_interactive(db, override):
    experiment = running(db)
    response = client_for(db).post('/api/simulation/move', json={
        'experiment_id': experiment, 'node_id': 'sta1', 'x': 40, 'y': 5, **override})
    assert response.status_code == 400
    assert db.query('SELECT * FROM movement_commands') == []
    assert db.query('SELECT interactive FROM experiment_details')[0]['interactive'] == 0


def test_moves_require_live_worker_and_running_experiment(db):
    experiment = running(db)
    client = client_for(db)
    data = {'experiment_id': experiment, 'node_id': 'sta1', 'x': 40, 'y': 5}
    db.execute('UPDATE worker_state SET ready=0')
    assert client.post('/api/simulation/move', json=data).status_code == 503
    online(db)
    assert client.post('/api/simulation/move', json={**data, 'experiment_id': 999}).status_code == 404
    for status in ('queued', 'stop_requested', 'stopped', 'completed', 'failed'):
        db.execute('UPDATE experiments SET status=?', (status,))
        assert client.post('/api/simulation/move', json=data).status_code == 409
        assert client.post('/api/simulation/resume', json={'experiment_id': experiment}).status_code == 409
    assert db.query('SELECT * FROM movement_commands') == []


def test_adapter_applies_hold_and_resume_to_real_position_interface(tmp_path):
    config = configuration('normal', station_count=2, mobility_mode='manual', initial_positions={'sta1': [30, 12]})
    adapter = Emulator(config, tmp_path/'unused')

    class Station:
        def __init__(self, name):
            self.name = name
            self.wintfs = [SimpleNamespace(associatedTo=None)]
        def setPosition(self, value):
            self.position = tuple(float(v) for v in value.split(','))

    adapter.stations = {name: Station(name) for name in ('sta1', 'sta2')}
    adapter.move(0)
    assert adapter.stations['sta1'].position == (30, 12, STATION_HEIGHT_M)
    adapter.set_position('sta1', 85, -15)
    adapter.move(10)
    adapter.move(20)
    assert adapter.stations['sta1'].position == (85, -15, STATION_HEIGHT_M)
    adapter.resume_movement()
    adapter.move(10)
    assert adapter.stations['sta1'].position == (*coordinates(0, 10, configuration('normal'))[:2], STATION_HEIGHT_M)
    with pytest.raises(ValueError):
        adapter.set_position('not-a-node', 0, 0)


def test_interactive_runs_never_enter_automatic_comparison(db):
    for mode in ('automatic', 'manual'):
        for algorithm in ('ssf', 'adaptive'):
            config = configuration('normal', mobility_mode=mode)
            experiment = db.enqueue(algorithm, 'normal', config, 42)
            db.finish(experiment, 'completed')
    report = comparisons(db)
    assert report['paired_configurations'] == 1
    assert report['interactive_runs_excluded'] == 2
    db.execute("UPDATE experiments SET status='running' WHERE experiment_id=1")
    db.movement(1, 'sta1', 20, 5)
    db.finish(1, 'completed')
    report = comparisons(db)
    assert report['paired_configurations'] == 0
    assert report['interactive_runs_excluded'] == 3


def test_new_tables_are_added_to_existing_database_without_losing_runs(db):
    experiment = db.enqueue('ssf', 'normal', configuration('normal'), 42, 'test')
    db.finish(experiment, 'completed')
    with db.connect() as connection:
        connection.execute('DROP VIEW experiment_details')
        connection.execute('DROP TABLE movement_commands')
    reopened = Database(db.path)
    assert reopened.query('SELECT experiment_id,status,interactive FROM experiment_details') == [
        {'experiment_id': experiment, 'status': 'completed', 'interactive': 0}]


def test_monitoring_lists_custom_nodes_in_numeric_order(db):
    experiment = running(db, station_count=12)
    db.catalog(configuration('normal', station_count=12))
    for i in range(12):
        db.metric(experiment, {'node_id': f'sta{i+1}', 'ap_id': None, 'timestamp': 'now', 'elapsed_s': 0})
    assert [row['node_id'] for row in client_for(db).get('/api/nodes').json] == [f'sta{i+1}' for i in range(12)]


def test_station_can_leave_coverage_only_after_start(db):
    with pytest.raises(ValueError, match='sta1 must start within AP coverage'):
        configuration('normal', mobility_mode='manual', initial_positions={'sta1': [-35, 35]})
    experiment = running(db)
    assert db.movement(experiment, 'sta1', -35, 35)


@pytest.mark.parametrize('scenario', ['normal', 'congested', 'high_speed', 'overlap', 'multiple'])
def test_variable_speeds_are_distinct_and_change_for_every_station(scenario):
    config = configuration(scenario, station_count=20, mobility_mode='variable')
    def speeds(t):
        return [abs(coordinates(i, t + .001, config)[0] - coordinates(i, t, config)[0]) / .001
                for i in range(config['station_count'])]
    early, later = speeds(.25), speeds(1.25)
    assert all(0 < a < b for a, b in zip(early, early[1:]))
    assert all(0 < a < b for a, b in zip(later, later[1:]))
    assert all(abs(a-b) > .01 for a, b in zip(early, later))


def test_ap_layout_and_applied_moves_are_run_specific(db):
    online(db)
    client = client_for(db)
    settings = {'algorithm': 'adaptive', 'scenario': 'normal', 'mobility_mode': 'variable',
                'ap_positions': {'ap2': [48, -8]}}
    response = client.post('/api/simulation/start', json=settings)
    assert response.status_code == 202
    run = response.json['experiment_id']
    db.claim()
    url = f'/api/access-points?experiment_id={run}'
    def ap2():
        ap = client.get(url).json[1]
        return ap['x_position'], ap['y_position']
    move = {'experiment_id': run, 'node_id': 'ap2', 'x': 56, 'y': -12}
    queued = client.post('/api/simulation/move', json=move)
    assert queued.status_code == 202
    assert ap2() == (48, -8)
    db.execute("UPDATE movement_commands SET applied_at='now' WHERE command_id=?", (queued.json['command_id'],))
    assert ap2() == (56, -12)
    db.finish(run, 'completed')
    running(db)
    assert ap2() == (56, -12)
    assert client.get('/api/access-points').json[1]['x_position'] == 40


def test_moving_ap_calls_emulator_and_resume_keeps_variable_speed(tmp_path):
    adapter = Emulator(configuration('normal', mobility_mode='variable'), tmp_path)
    updates = []
    adapter.aps = [SimpleNamespace(name='ap1', setPosition=updates.append)]
    adapter.set_position('ap1', 15, -7)
    adapter.resume_movement()
    assert updates == ['15,-7,0']
    assert adapter.motion_config['mobility_mode'] == 'variable'


def test_custom_ap_layout_controls_initial_coverage():
    with pytest.raises(ValueError, match='sta1 must start within AP coverage'):
        configuration('normal', ap_positions={'ap1': [60, 0]})
    configuration('normal', mobility_mode='manual', initial_positions={'sta1': [-30, 30]},
                  ap_positions={'ap1': [-25, 25]})
