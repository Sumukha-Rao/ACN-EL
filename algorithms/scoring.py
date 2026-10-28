"""Normalize known values; missing metrics receive an explicit neutral prior."""
import math

DEFAULTS = {'weights': {'signal': .40, 'bandwidth': .25, 'latency': .20, 'loss': .15},
            'rssi_min': -90, 'rssi_max': -30, 'bandwidth_max_mbps': 20,
            'latency_max_ms': 100, 'loss_max_pct': 20, 'minimum_rssi': -80,
            'margin': 10, 'consecutive': 3, 'cooldown_s': 5}


def settings(overrides=None):
    config = {**DEFAULTS, **(overrides or {})}
    config['weights'] = {**DEFAULTS['weights'], **config['weights']}
    for name,value in config.items():
        if name != 'weights' and (type(value) not in (int,float) or not math.isfinite(value)):
            raise ValueError(f'{name} must be finite and numeric')
    if any(not isinstance(v, (int, float)) or not math.isfinite(v) or v < 0 for v in config['weights'].values()):
        raise ValueError('Weights must be finite and nonnegative')
    if set(config['weights']) != set(DEFAULTS['weights']) or not math.isclose(sum(config['weights'].values()), 1):
        raise ValueError('Weights must sum to one')
    for name in ('bandwidth_max_mbps','latency_max_ms','loss_max_pct','consecutive'):
        if not math.isfinite(config[name]) or config[name] <= 0:
            raise ValueError(f'{name} must be positive')
    if config['rssi_max'] <= config['rssi_min'] or config['margin'] < 0 or config['cooldown_s'] < 0:
        raise ValueError('Invalid scoring thresholds')
    if type(config['consecutive']) is not int:
        raise ValueError('consecutive must be an integer')
    return config


def quality(value, low, high, reverse=False):
    if value is None:
        return 50.0
    if not math.isfinite(value):
        raise ValueError('Metric must be finite')
    score = min(100, max(0, 100 * (value-low)/(high-low)))
    return 100-score if reverse else score


def score(candidate, config):
    parts = {'signal': quality(candidate.get('rssi'), config['rssi_min'], config['rssi_max']),
             'bandwidth': quality(candidate.get('bandwidth_mbps'), 0, config['bandwidth_max_mbps']),
             'latency': quality(candidate.get('latency_ms'), 0, config['latency_max_ms'], True),
             'loss': quality(candidate.get('packet_loss_pct'), 0, config['loss_max_pct'], True)}
    return sum(parts[k]*config['weights'][k] for k in parts)
