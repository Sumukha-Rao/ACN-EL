"""Validate deterministic Phase 1 topology parameters before privileged work."""
import ipaddress
import json
import math

MAX_STATIONS = 20
STATION_HEIGHT_M = 1.0


def validate_station_count(count, subnet):
    if type(count) is not int or not 1 <= count <= MAX_STATIONS:
        raise ValueError(f'Mobile nodes must be an integer from 1 to {MAX_STATIONS}')
    if ipaddress.ip_network(subnet).num_addresses < count + 3:
        raise ValueError('Subnet has too few addresses for the mobile nodes and server')


def movement_bounds(config):
    radius = config['range_m']
    return (-radius, config['spacing_m'] * (config['ap_count'] - 1) + radius,
            -radius, radius)


def access_point_positions(config):
    layout = config.get('ap_positions', {})
    return {f'ap{i+1}': layout.get(f'ap{i+1}', (i * config['spacing_m'], 0))
            for i in range(config['ap_count'])}


def validate_position(config, node_id, x, y, initial=False, access_point=False):
    if access_point:
        if node_id not in access_point_positions(config):
            raise ValueError('Unknown access point in this experiment')
    elif node_id not in {f'sta{i+1}' for i in range(config['station_count'])}:
        raise ValueError('Unknown mobile node in this experiment')
    if any(type(v) not in (int, float) or (type(v) is float and not math.isfinite(v)) for v in (x, y)):
        raise ValueError('Position coordinates must be finite numbers')
    left, right, bottom, top = movement_bounds(config)
    if not left <= x <= right or not bottom <= y <= top:
        raise ValueError('Position is outside the topology map')
    if initial and all(math.hypot(x - ax, y - ay, STATION_HEIGHT_M) > config['range_m']
                       for ax, ay in access_point_positions(config).values()):
        raise ValueError(f'{node_id} must start within AP coverage')


def load(path):
    with open(path) as stream:
        config = json.load(stream)
    for key in ('spacing_m', 'range_m', 'speed_mps', 'sample_seconds', 'propagation_exponent'):
        value = config[key]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
            raise ValueError(f'{key} must be finite and positive')
    if type(config['ap_count']) is not int or config['ap_count'] not in (2, 3):
        raise ValueError('Supported topologies have 2 or 3 APs')
    validate_station_count(config['station_count'], config['subnet'])
    if config['range_m'] * 2 <= config['spacing_m']:
        raise ValueError('AP coverage must overlap')
    if config['sample_seconds'] < 1:
        raise ValueError('sample_seconds must be at least 1 for ping sampling')
    if type(config['seed']) is not int:
        raise ValueError('seed must be an integer')
    subnet = ipaddress.ip_network(config['subnet'])
    if subnet.version != 4 or subnet.num_addresses < 16:
        raise ValueError('Use an IPv4 subnet with at least 16 addresses')
    return config


def position(elapsed, config):
    """Move STA1 along a straight line; other stations remain stationary."""
    return min(config['spacing_m'] * (config['ap_count'] - 1),
               max(0, elapsed) * config['speed_mps'])
