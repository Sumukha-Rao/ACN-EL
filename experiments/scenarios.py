"""Configuration is read from versioned JSON; the API only accepts known names."""
import json
import math
from pathlib import Path
from simulation.config import load, validate_position, validate_station_count
from simulation.mobility import coordinates
from algorithms.scoring import settings

ROOT = Path(__file__).resolve().parent / 'scenarios'
NAMES = ('normal', 'congested', 'high_speed', 'overlap', 'multiple')


def configuration(name, seed=42, station_count=5, mobility_mode='automatic', initial_positions=None, ap_positions=None):
    if name not in NAMES:
        raise ValueError('Unknown scenario')
    if type(seed) is not int or not 0 <= seed <= 2147483647:
        raise ValueError('Seed must be an integer between 0 and 2147483647')
    config = load(ROOT / f'{name}.json')
    config['seed'] = seed
    validate_station_count(station_count, config['subnet'])
    if name == 'congested' and station_count < 5:
        raise ValueError('Congested AP needs at least 5 nodes for its background traffic')
    config['station_count'] = station_count
    if mobility_mode not in ('automatic', 'manual', 'variable'):
        raise ValueError('Movement must be automatic, manual or variable')
    if mobility_mode != 'automatic':
        config['mobility_mode'] = mobility_mode
    if ap_positions is not None:
        if not isinstance(ap_positions, dict):
            raise ValueError('Access point positions must be an object')
        for ap_id, xy in ap_positions.items():
            if not isinstance(xy, list) or len(xy) != 2:
                raise ValueError('Each access point position must contain x and y')
            validate_position(config, ap_id, *xy, access_point=True)
        if ap_positions:
            config['ap_positions'] = ap_positions
    if initial_positions is not None:
        if mobility_mode != 'manual' or not isinstance(initial_positions, dict):
            raise ValueError('Initial positions require manual movement and a node-to-position object')
        for node_id, xy in initial_positions.items():
            if not isinstance(xy, list) or len(xy) != 2:
                raise ValueError('Each initial position must contain x and y')
            validate_position(config, node_id, *xy, initial=True)
        config['initial_positions'] = initial_positions
    if ap_positions:
        for index in range(station_count):
            x, y, _ = coordinates(index, 0, config)
            validate_position(config, f'sta{index+1}', x, y, initial=True)
    settings(config.get('handover'))
    for key in ('duration_s', 'probe_interval_s', 'evaluation_seconds', 'traffic_mbps',
                'capacity_mbps', 'congested_link_mbps'):
        value = config.get(key)
        if type(value) not in (int, float) or not math.isfinite(value) or value <= 0:
            raise ValueError(f'{key} must be finite and positive')
    if config['probe_interval_s'] < .02:
        raise ValueError('Probe interval must be at least 0.02 seconds')
    return config
