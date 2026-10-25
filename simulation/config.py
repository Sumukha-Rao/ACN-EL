"""Validate deterministic Phase 1 topology parameters before privileged work."""
import ipaddress
import json
import math


def load(path):
    with open(path) as stream:
        config = json.load(stream)
    for key in ('spacing_m', 'range_m', 'speed_mps', 'sample_seconds', 'propagation_exponent'):
        value = config[key]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
            raise ValueError(f'{key} must be finite and positive')
    if config['ap_count'] not in (2, 3) or config['station_count'] not in (1, 5):
        raise ValueError('Supported smoke topologies: 2/3 APs and 1/5 stations')
    if config['range_m'] * 2 <= config['spacing_m']:
        raise ValueError('AP coverage must overlap')
    if config['sample_seconds'] < 1:
        raise ValueError('sample_seconds must be at least 1 for ping sampling')
    if not isinstance(config['seed'], int):
        raise ValueError('seed must be an integer')
    subnet = ipaddress.ip_network(config['subnet'])
    if subnet.version != 4 or subnet.num_addresses < 16:
        raise ValueError('Use an IPv4 subnet with at least 16 addresses')
    return config


def position(elapsed, config):
    """Move STA1 along a straight line; other stations remain stationary."""
    return min(config['spacing_m'] * (config['ap_count'] - 1),
               max(0, elapsed) * config['speed_mps'])
