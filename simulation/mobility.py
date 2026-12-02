"""Seeded, clock-driven trajectories shared by both policies."""
import math
import random


def coordinates(node_index, elapsed, config):
    last = config['spacing_m'] * (config['ap_count']-1)
    if config.get('mobility_mode') == 'manual':
        xy = config.get('initial_positions', {}).get(f'sta{node_index+1}')
        if xy is None and config['scenario'] == 'congested' and node_index == 4:
            return config['spacing_m'], 2, 0
        return (*xy, 0) if xy is not None else (min(last, (node_index % 5)*config['spacing_m']/2),
                                               (node_index // 5)*8 + node_index % 5, 0)
    if config.get('mobility_mode') == 'variable':
        count = config['station_count']
        phase = random.Random(config['seed'] + node_index).uniform(0, math.tau)
        # Integrate speed so the route is independent of the sampling interval.
        # Individual ripples stay below half the gap between adjacent base speeds.
        base = 0.5 + (node_index + 0.5) / count
        omega = 0.4 + 0.02 * node_index
        common = 0.25 * (1 - math.cos(0.5 * elapsed)) / 0.5
        ripple = 0.2 / count * (math.cos(phase) - math.cos(omega * elapsed + phase)) / omega
        start = (node_index % 5) * config['spacing_m'] / 2
        distance = start + config['speed_mps'] * (base * elapsed + common + ripple)
        return last - abs(distance % (2 * last) - last), node_index, 0
    if config['scenario'] == 'congested' and node_index == 4:
        return config['spacing_m'], 2, 0
    if config['scenario'] == 'overlap':
        return config['spacing_m']/2 + 4*math.sin(elapsed*.8), node_index, 0
    if config['scenario'] != 'multiple' and node_index > 0:
        return min(last, node_index*config['spacing_m']/2), node_index, 0
    phase = random.Random(config['seed']+node_index).uniform(0, 2) if node_index else 0
    distance = max(0, elapsed-2)*config['speed_mps'] + phase
    # Triangle wave traverses APs and returns without teleporting.
    x = last-abs(distance % (2*last)-last)
    return x, node_index, 0
