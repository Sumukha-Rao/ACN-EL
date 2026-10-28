"""Configuration is read from versioned JSON; the API only accepts known names."""
import json
from pathlib import Path
from simulation.config import load
from algorithms.scoring import settings

ROOT = Path(__file__).resolve().parent / 'scenarios'
NAMES = ('normal', 'congested', 'high_speed', 'overlap', 'multiple')


def configuration(name, seed=42):
    if name not in NAMES:
        raise ValueError('Unknown scenario')
    config = load(ROOT / f'{name}.json')
    config['seed'] = seed
    settings(config.get('handover'))
    if config['duration_s'] <= 0 or config['probe_interval_s'] < .02:
        raise ValueError('Invalid experiment timing')
    return config
