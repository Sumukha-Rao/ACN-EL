"""Synthetic parser/config unit tests; these are NOT emulator evidence."""
import json
from pathlib import Path
import pytest
from simulation.config import load, position
from simulation.traffic import parse_link, parse_ping

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize('name,aps,stations', [('basic', 2, 1), ('expanded', 3, 5)])
def test_topology_configuration(name, aps, stations):
    config = load(ROOT / f'configs/{name}.json')
    assert (config['ap_count'], config['station_count']) == (aps, stations)
    assert position(-1, config) == 0
    assert position(5, config) == 10
    assert position(1000, config) == config['spacing_m'] * (aps-1)


@pytest.mark.parametrize('field,value', [('speed_mps', 0), ('range_m', 10), ('sample_seconds', .1), ('spacing_m', float('nan'))])
def test_invalid_config(tmp_path, field, value):
    config = load(ROOT / 'configs/basic.json')
    config[field] = value
    file = tmp_path / 'bad.json'
    file.write_text(json.dumps(config))
    with pytest.raises(ValueError):
        load(file)


def test_ping_success():
    assert parse_ping('1 packets transmitted, 1 received, 0% packet loss\nrtt min/avg/max/mdev = 2.0/3.0/4.0/1.0 ms') == {
        'packet_loss_pct': 0, 'latency_ms': 3}


def test_ping_loss_and_missing():
    assert parse_ping('1 packets transmitted, 0 received, 100% packet loss') == {
        'packet_loss_pct': 100, 'latency_ms': None}
    assert parse_ping('ping: operation not permitted') == {'packet_loss_pct': None, 'latency_ms': None}


def test_actual_link_vs_disconnection():
    assert parse_link('Connected to 02:00:00:00:00:01 (on sta1-wlan0)\n signal: -55 dBm') == {
        'bssid': '02:00:00:00:00:01', 'rssi_dbm': -55}
    assert parse_link('Not connected.') == {'bssid': None, 'rssi_dbm': None}
