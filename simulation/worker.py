"""Local privileged queue consumer; locks prevent concurrent Mininet ownership."""
import argparse
import fcntl
import json
import multiprocessing
from pathlib import Path
import signal
import threading
import time

from backend.database import Database, utcnow
from simulation.emulator import Emulator
from simulation.engine import execute
from simulation.runtime import ensure_ready


def _child(database_path, job, output):
    # The parent records stop requests. A caught signal resets to its default
    # on exec so the network tools can still be terminated during cleanup.
    for signum in (signal.SIGTERM, signal.SIGINT):
        signal.signal(signum, lambda *_: None)
    execute(Database(database_path), job, Emulator(json.loads(job['configuration']), output))


def run_isolated(database, job, output, target=_child):
    """Run one claimed job in a fresh process and return its terminal status.

    Mininet-WiFi keeps module/class state and finds radios by PID, so a second
    network in the same process can pick up stale interfaces.
    """
    child = multiprocessing.get_context('spawn').Process(
        target=target, args=(database.path, job, Path(output)), name=f'experiment-{job["experiment_id"]}')
    try:
        child.start()
    except (OSError, RuntimeError) as exc:
        return database.finish(job['experiment_id'], 'failed', f'Could not start experiment process: {exc}')
    try:
        child.join()
    except KeyboardInterrupt:
        database.execute("UPDATE experiments SET status='stop_requested' WHERE experiment_id=? AND status='running'",
                         (job['experiment_id'],))
        child.join()
        raise
    status = database.query('SELECT status FROM experiments WHERE experiment_id=?',
                            (job['experiment_id'],))[0]['status']
    if status in ('running', 'stop_requested'):
        database.finish(job['experiment_id'], 'failed', f'Experiment process exited with code {child.exitcode}')
        status = 'failed'
    return status


def serve(database, output, once=False):
    ensure_ready()
    lockpath = Path(database.path).with_suffix('.worker.lock')
    with open(lockpath, 'a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError('Another worker or experiment matrix owns this database') from None
        active = database.query("SELECT experiment_id FROM experiments WHERE status IN ('running','stop_requested')")
        if active:
            raise RuntimeError('Unfinished experiment after prior worker exit: run worker --recover on a dedicated idle host')
        quit_event = threading.Event()
        def stop(signum, frame):
            quit_event.set()
        old_handlers = {s: signal.signal(s,stop) for s in (signal.SIGTERM, signal.SIGINT)}
        def heartbeat():
            while not quit_event.is_set():
                database.execute('INSERT OR REPLACE INTO worker_state VALUES (1,?,?,?)', (time.time(),1,'Emulator preflight passed'))
                quit_event.wait(2)
            database.execute("UPDATE experiments SET status='stop_requested' WHERE status='running'")
        thread = threading.Thread(target=heartbeat, daemon=True)
        thread.start()
        try:
            while not quit_event.is_set():
                job = database.claim()
                if job:
                    if quit_event.is_set():
                        database.finish(job['experiment_id'], 'stopped')
                        break
                    try:
                        ensure_ready()
                    except (RuntimeError, OSError) as exc:
                        database.finish(job['experiment_id'], 'failed', f'{type(exc).__name__}: {exc}')
                    else:
                        run_isolated(database, job, Path(output)/f'experiment-{job["experiment_id"]}')
                if once:
                    break
                quit_event.wait(.5)
        finally:
            quit_event.set()
            thread.join()
            database.execute('INSERT OR REPLACE INTO worker_state VALUES (1,?,?,?)', (time.time(),0,'Worker stopped'))
            for signum, handler in old_handlers.items():
                signal.signal(signum, handler)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db', default='var/monitor.sqlite3')
    parser.add_argument('--output', help='Run artifacts (default: runs next to the database)')
    parser.add_argument('--once', action='store_true')
    parser.add_argument('--recover', action='store_true', help='Mark abandoned jobs failed; only while no worker/matrix is running')
    args = parser.parse_args()
    database = Database(args.db)
    if args.recover:
        with open(Path(database.path).with_suffix('.worker.lock'), 'a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX | fcntl.LOCK_NB)
            database.execute("UPDATE experiments SET status='failed',error='Recovered abandoned experiment',ended_at=? WHERE status IN ('queued','running','stop_requested')", (utcnow(),))
        return
    try:
        serve(database, args.output or Path(database.path).parent/'runs', args.once)
    except RuntimeError as exc:
        parser.exit(2, f'{exc}\n')


if __name__ == '__main__':
    main()
