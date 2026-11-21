"""Real-emulator 5x2x5 design. Stop the dashboard worker before using this CLI."""
import argparse
from contextlib import ExitStack
import fcntl
import json
from pathlib import Path

from backend.database import Database
from experiments.scenarios import NAMES, configuration
from simulation.runtime import ensure_ready
from simulation.worker import run_isolated


def plan(repetitions=5, base_seed=42):
    if repetitions<5:
        raise ValueError('At least five repetitions are required')
    # Alternate policy order each repetition to reduce systematic order effects.
    return [{'scenario':scenario,'algorithm':algorithm,'seed':base_seed+repeat,
             'configuration':configuration(scenario,base_seed+repeat)}
            for scenario in NAMES for repeat in range(repetitions)
            for algorithm in (('ssf','adaptive') if repeat%2==0 else ('adaptive','ssf'))]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db',default='var/matrix.sqlite3')
    parser.add_argument('--output',default='var/matrix-runs')
    parser.add_argument('--repetitions',type=int,default=5)
    parser.add_argument('--seed',type=int,default=42)
    parser.add_argument('--plan',action='store_true',help='Print intended jobs without running or claiming results')
    args = parser.parse_args()
    try:
        jobs = plan(args.repetitions,args.seed)
    except ValueError as exc:
        parser.error(str(exc))
    if args.plan:
        print(json.dumps(jobs,indent=2))
        return
    try:
        ensure_ready()
    except (RuntimeError, OSError) as exc:
        parser.exit(2,f'{exc}; no experiments executed\n')
    database = Database(args.db)
    # The matrix has its own history but uses the same emulator as the dashboard.
    with ExitStack() as locks:
        lock_paths = {Path(database.path).with_suffix('.worker.lock'), Path('var/monitor.worker.lock').resolve()}
        for path in sorted(lock_paths):
            path.parent.mkdir(parents=True, exist_ok=True)
            lock = locks.enter_context(open(path, 'a'))
            try:
                fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError:
                parser.exit(2,'Stop the active worker or matrix before starting a campaign\n')
        if database.query("SELECT 1 FROM experiments WHERE status IN ('queued','running','stop_requested')"):
            parser.exit(2,'Resolve active or abandoned jobs first\n')
        for job in jobs:
            experiment_id = database.enqueue(job['algorithm'],job['scenario'],job['configuration'],job['seed'])
            experiment = database.claim()
            if run_isolated(database,experiment,Path(args.output)/f'experiment-{experiment_id}')!='completed':
                parser.exit(1,f'Experiment {experiment_id} failed; inspect database error and raw logs\n')


if __name__ == '__main__':
    main()
