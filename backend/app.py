"""Local dashboard API. Validated DB requests only; never spawns processes."""
import argparse
import json
from pathlib import Path
import sqlite3
import time

from flask import Flask, abort, jsonify, request, send_from_directory
from werkzeug.exceptions import HTTPException

from backend.database import Database, utcnow
from simulation.config import access_point_positions
from experiments.analysis import comparisons, result
from experiments.scenarios import NAMES, configuration

FRONTEND = Path(__file__).resolve().parents[1]/'frontend'
MAX_EXPERIMENT_ID = 2**63 - 1


def valid_id(value):
    return type(value) is int and 1 <= value <= MAX_EXPERIMENT_ID


def decimal_parameter(value, maximum, message):
    digits = value.lstrip('0')
    if not digits.isascii() or not digits.isdecimal() or len(digits) > len(str(maximum)):
        abort(400, message)
    number = int(digits)
    if number > maximum:
        abort(400, message)
    return number


def create_app(database_path='var/monitor.sqlite3', output=None):
    app = Flask(__name__, static_folder=None)
    app.config.update(MAX_CONTENT_LENGTH=4096)
    database = Database(database_path, history_output=output or Path(database_path).parent/'runs')
    app.extensions['database'] = database

    @app.before_request
    def local_request():
        if request.method == 'POST':
            origin = request.headers.get('Origin')
            if origin and origin != request.host_url.rstrip('/'):
                return jsonify(error='Cross-origin control requests are forbidden'),403
            if not request.is_json:
                return jsonify(error='Use application/json'),415

    @app.errorhandler(HTTPException)
    def http_error(exc):
        return jsonify(error=exc.description),exc.code

    def experiment_filter():
        value = request.args.get('experiment_id')
        if value is None:
            rows = database.query('SELECT experiment_id FROM experiments ORDER BY experiment_id DESC LIMIT 1')
            return rows[0]['experiment_id'] if rows else -1
        return decimal_parameter(value, MAX_EXPERIMENT_ID, 'experiment_id must be a valid positive integer')

    def limit():
        value = request.args.get('limit','200')
        return decimal_parameter(value, 2000, 'limit must be between 1 and 2000')

    def node_rows():
        experiment_id = experiment_filter()
        return database.query('''SELECT n.node_id,n.name,
            COALESCE(json_extract(m.raw,'$.ip_address'),n.ip_address) AS ip_address,
            m.ap_id,m.timestamp,m.x_position,m.y_position,m.rssi,
            m.latency_ms,m.jitter_ms,m.packet_loss_pct,m.throughput_mbps,m.experiment_id,
            t.throughput_mbps AS run_throughput_mbps,t.jitter_ms AS run_jitter_ms,
            t.packet_loss_pct AS run_packet_loss_pct
            FROM nodes n JOIN network_metrics m ON m.node_id=n.node_id
            LEFT JOIN traffic_results t ON t.node_id=n.node_id AND t.experiment_id=m.experiment_id
            WHERE m.metric_id=(SELECT MAX(metric_id) FROM network_metrics WHERE node_id=n.node_id AND experiment_id=?)
            ORDER BY CAST(substr(n.node_id,4) AS INTEGER)''',(experiment_id,))

    @app.get('/')
    def home():
        return send_from_directory(FRONTEND,'index.html')

    @app.get('/assets/<path:name>')
    def assets(name):
        return send_from_directory(FRONTEND,name)

    @app.get('/api/health')
    def health():
        rows = database.query('SELECT * FROM worker_state WHERE singleton=1')
        worker = rows[0] if rows else None
        online = bool(worker and worker['ready'] and 0<=time.time()-worker['heartbeat_epoch']<10)
        return jsonify(api='ok',worker_ready=online,worker=worker,scenarios=NAMES)

    @app.get('/api/nodes')
    def nodes():
        return jsonify(node_rows())

    @app.get('/api/nodes/<node_id>')
    def node(node_id):
        found = [row for row in node_rows() if row['node_id']==node_id]
        return (jsonify(found[0]),200) if found else (jsonify(error='No measurements for this node in selected experiment'),404)

    @app.get('/api/access-points')
    def access_points():
        experiment_id = experiment_filter()
        rows = database.query('SELECT configuration FROM experiments WHERE experiment_id=?',(experiment_id,))
        if not rows:
            return jsonify([])
        config = json.loads(rows[0]['configuration'])
        positions = access_point_positions(config)
        moves = database.query("""SELECT c.node_id,c.x_position,c.y_position FROM movement_commands c
            JOIN (SELECT MAX(command_id) AS id FROM movement_commands
                  WHERE experiment_id=? AND applied_at IS NOT NULL AND node_id LIKE 'ap%'
                  GROUP BY node_id) latest ON latest.id=c.command_id""", (experiment_id,))
        for move in moves:
            positions[move['node_id']] = (move['x_position'], move['y_position'])
        return jsonify([{'ap_id': ap_id, 'ssid': f'acn-{ap_id}', 'x_position': x,
                         'y_position': y, 'range_m': config['range_m']}
                        for ap_id, (x, y) in positions.items()])

    @app.get('/api/metrics/<node_id>')
    def metrics(node_id):
        if not database.query('SELECT node_id FROM nodes WHERE node_id=?',(node_id,)):
            return jsonify(error='Unknown node'),404
        return jsonify(list(reversed(database.query('''SELECT * FROM network_metrics
            WHERE node_id=? AND experiment_id=? ORDER BY metric_id DESC LIMIT ?''',(node_id,experiment_filter(),limit())))))

    @app.get('/api/handovers')
    def handovers():
        return jsonify(database.query('''SELECT h.*,e.algorithm FROM handover_events h
            JOIN experiments e USING(experiment_id) WHERE h.experiment_id=? ORDER BY event_id DESC LIMIT ?''',
            (experiment_filter(),limit())))

    @app.get('/api/experiments')
    def experiments():
        return jsonify(database.query('SELECT * FROM experiment_details ORDER BY experiment_id DESC LIMIT ?',(limit(),)))

    @app.get('/api/movements')
    def movements():
        return jsonify(database.query('''SELECT * FROM movement_commands WHERE experiment_id=?
            ORDER BY command_id DESC LIMIT ?''', (experiment_filter(), limit())))

    @app.get('/api/results/<experiment_id>')
    def results(experiment_id):
        if not experiment_id.isdecimal():
            abort(404)
        experiment_id = decimal_parameter(experiment_id, MAX_EXPERIMENT_ID, 'Invalid experiment ID')
        try:
            return jsonify(result(database,experiment_id))
        except LookupError:
            return jsonify(error='Unknown experiment'),404

    @app.get('/api/comparison')
    def comparison():
        return jsonify(comparisons(database))

    @app.post('/api/simulation/start')
    def start():
        data = request.get_json()
        if not isinstance(data,dict) or set(data)-{'algorithm','scenario','random_seed',
                'station_count','mobility_mode','initial_positions','ap_positions'}:
            return jsonify(error='Unexpected experiment settings'),400
        algorithm,scenario,seed = data.get('algorithm'),data.get('scenario'),data.get('random_seed',42)
        if algorithm not in ('ssf','adaptive') or scenario not in NAMES or type(seed) is not int or not 0<=seed<=2147483647:
            return jsonify(error='Invalid algorithm, scenario or seed'),400
        try:
            config = configuration(scenario, seed, data.get('station_count',5),
                                   data.get('mobility_mode','automatic'), data.get('initial_positions'), data.get('ap_positions'))
        except (ValueError, TypeError) as exc:
            return jsonify(error=str(exc)),400
        worker = database.query('SELECT * FROM worker_state WHERE singleton=1')
        if not worker or not worker[0]['ready'] or not 0<=time.time()-worker[0]['heartbeat_epoch']<10:
            return jsonify(error='Emulator worker is offline; start it on a host passing preflight'),503
        try:
            experiment_id = database.enqueue(algorithm,scenario,config,seed)
        except sqlite3.IntegrityError:
            return jsonify(error='An experiment is already queued or running'),409
        return jsonify(experiment_id=experiment_id,status='queued'),202

    def movement_request(resume=False):
        data = request.get_json()
        expected = {'experiment_id'} if resume else {'experiment_id','node_id','x','y'}
        if not isinstance(data,dict) or set(data)!=expected or not valid_id(data.get('experiment_id')):
            return jsonify(error='Expected '+', '.join(sorted(expected))),400
        if not resume and not isinstance(data['node_id'], str):
            return jsonify(error='node_id must name a station or access point'),400
        worker = database.query('SELECT * FROM worker_state WHERE singleton=1')
        if not worker or not worker[0]['ready'] or not 0<=time.time()-worker[0]['heartbeat_epoch']<10:
            return jsonify(error='Emulator worker is offline'),503
        try:
            command_id = (database.movement(data['experiment_id']) if resume else
                          database.movement(data['experiment_id'],data['node_id'],data['x'],data['y']))
        except LookupError as exc:
            return jsonify(error=str(exc)),404
        except RuntimeError as exc:
            return jsonify(error=str(exc)),409
        except ValueError as exc:
            return jsonify(error=str(exc)),400
        return jsonify(command_id=command_id,status='queued'),202

    @app.post('/api/simulation/move')
    def move():
        return movement_request()

    @app.post('/api/simulation/resume')
    def resume():
        return movement_request(resume=True)

    @app.post('/api/simulation/stop')
    def stop():
        data = request.get_json()
        if not isinstance(data,dict) or set(data)!={'experiment_id'} or not valid_id(data['experiment_id']):
            return jsonify(error='Expected a valid positive experiment_id'),400
        with database.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT status FROM experiments WHERE experiment_id=?',(data['experiment_id'],)).fetchone()
            if not row:
                return jsonify(error='Unknown experiment'),404
            if row['status'] not in ('queued','running','stop_requested'):
                return jsonify(error='Experiment is already terminal'),409
            state = 'stopped' if row['status']=='queued' else 'stop_requested'
            db.execute('UPDATE experiments SET status=?,ended_at=? WHERE experiment_id=?',
                       (state,utcnow() if state=='stopped' else None,data['experiment_id']))
        return jsonify(experiment_id=data['experiment_id'],status=state),202

    return app


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db',default='var/monitor.sqlite3')
    parser.add_argument('--host', default='127.0.0.1')
    parser.add_argument('--port',type=int,default=5000)
    parser.add_argument('--output', help='Run artifact directory shared with the worker')
    parser.add_argument('--init-only',action='store_true')
    args = parser.parse_args()
    app = create_app(args.db, args.output)
    if not args.init_only:
        app.run(host=args.host,port=args.port,debug=False,use_reloader=False)
