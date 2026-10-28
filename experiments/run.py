"""Real-emulator 5x2x5 design. Stop the dashboard worker before using this CLI."""
import argparse
import fcntl
import json
from pathlib import Path

from backend.database import Database
from experiments.scenarios import NAMES, configuration
from simulation.emulator import Emulator
from simulation.engine import execute
from simulation.preflight import inspect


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
    parser.add_argument('--db',default='var/monitor.sqlite3')
    parser.add_argument('--output',default='var/runs')
    parser.add_argument('--repetitions',type=int,default=5)
    parser.add_argument('--seed',type=int,default=42)
    parser.add_argument('--plan',action='store_true',help='Print intended jobs without running or claiming results')
    args = parser.parse_args()
    jobs = plan(args.repetitions,args.seed)
    if args.plan:
        print(json.dumps(jobs,indent=2))
        return
    checks = inspect()
    if not all(checks.values()):
        parser.exit(2,'Preflight failed; no experiments executed\n')
    database = Database(args.db)
    with open(Path(database.path).with_suffix('.worker.lock'),'a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        if database.query("SELECT 1 FROM experiments WHERE status IN ('queued','running','stop_requested')"):
            parser.exit(2,'Resolve active or abandoned jobs first\n')
        for job in jobs:
            experiment_id = database.enqueue(job['algorithm'],job['scenario'],job['configuration'],job['seed'])
            experiment = database.claim()
            if execute(database,experiment,Emulator(job['configuration'],Path(args.output)/f'experiment-{experiment_id}'))!='completed':
                parser.exit(1,f'Experiment {experiment_id} failed; inspect database error and raw logs\n')


if __name__ == '__main__':
    main()
