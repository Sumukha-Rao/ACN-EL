import sqlite3
import time
import pytest
from backend.app import create_app
from experiments.scenarios import configuration


def test_foreign_keys_ranges_and_nullable_measurements(db):
    experiment=db.enqueue('ssf','normal',configuration('normal'),42,'test')
    row=dict(node_id='sta1',ap_id=None,timestamp='now',elapsed_s=0)
    db.metric(experiment,row)
    assert db.query('SELECT latency_ms FROM network_metrics')[0]['latency_ms'] is None
    with pytest.raises(sqlite3.IntegrityError): db.metric(experiment,{**row,'node_id':'unknown'})
    with pytest.raises(sqlite3.IntegrityError): db.metric(experiment,{**row,'packet_loss_pct':101})


def test_lifecycle_unique_active_and_claim(db):
    experiment=db.enqueue('adaptive','normal',configuration('normal'),42,'test')
    with pytest.raises(sqlite3.IntegrityError): db.enqueue('ssf','normal',configuration('normal'),42)
    assert db.claim()['experiment_id']==experiment
    assert db.claim() is None
    db.finish(experiment,'completed')
    assert db.enqueue('ssf','normal',configuration('normal'),43)>experiment


@pytest.fixture
def client(db):
    app=create_app(db.path)
    app.config['TESTING']=True
    return app.test_client()


def worker_online(db):
    db.execute('INSERT INTO worker_state VALUES (1,?,?,?)',(time.time(),1,'test worker readiness'))


def test_api_empty_and_assets(client):
    assert client.get('/').status_code==200
    assert client.get('/assets/app.js').status_code==200
    assert client.get('/assets/vendor/chart.umd.js').status_code==200
    for path in ('/api/nodes','/api/access-points','/api/handovers','/api/experiments'):
        assert client.get(path).json==[]
    assert client.get('/api/nodes/nope').status_code==404
    assert client.get('/api/results/999').status_code==404
    assert client.get('/api/comparison').json['paired_configurations']==0


def test_api_validates_and_refuses_offline_worker(client,db):
    assert client.post('/api/simulation/start',json={'algorithm':'arbitrary','scenario':'normal'}).status_code==400
    assert client.post('/api/simulation/start',json={'algorithm':'ssf','scenario':'normal','random_seed':True}).status_code==400
    assert client.post('/api/simulation/start',json={'algorithm':'ssf','scenario':'normal','command':'whoami'}).status_code==400
    assert client.post('/api/simulation/start',json={'algorithm':'ssf','scenario':'normal'}).status_code==503
    assert client.post('/api/simulation/start',data='x').status_code==415
    assert client.post('/api/simulation/start',json={},headers={'Origin':'https://outside.example'}).status_code==403
    assert client.get('/api/nodes?experiment_id=bad').status_code==400
    assert client.get('/api/experiments?limit=1000000').status_code==400


def test_api_queue_stop_and_conflict(client,db):
    worker_online(db)
    response=client.post('/api/simulation/start',json={'algorithm':'adaptive','scenario':'multiple','random_seed':12})
    assert response.status_code==202
    experiment=response.json['experiment_id']
    assert client.post('/api/simulation/start',json={'algorithm':'ssf','scenario':'normal'}).status_code==409
    assert client.post('/api/simulation/stop',json={'experiment_id':experiment}).json['status']=='stopped'
    assert client.post('/api/simulation/stop',json={'experiment_id':experiment}).status_code==409
    assert client.post('/api/simulation/stop',json={'experiment_id':999}).status_code==404


def test_running_stop_request_and_stale_worker(client,db):
    worker_online(db)
    experiment=db.enqueue('ssf','normal',configuration('normal'),42,'test')
    db.claim()
    assert client.post('/api/simulation/stop',json={'experiment_id':experiment}).json['status']=='stop_requested'
    db.execute('UPDATE worker_state SET heartbeat_epoch=?',(time.time()-60,))
    assert client.get('/api/health').json['worker_ready'] is False
