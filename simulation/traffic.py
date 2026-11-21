"""Parse tool output without fabricating missing measurements."""
import json
import math
import re


def station_ipv4(station):
    interface = station.wintfs[0].name
    output, error, status = station.pexec(['ip', '-j', '-4', 'addr', 'show', 'dev', interface])
    if status:
        raise RuntimeError(f'Could not read IPv4 on {interface}: {error}')
    for link in json.loads(output):
        for address in link.get('addr_info', []):
            if address['family'] == 'inet' and not address.get('secondary'):
                return address['local']
    raise RuntimeError(f'No primary IPv4 address on {interface}')


def parse_ping(text):
    loss = re.search(r'([\d.]+)% packet loss', text)
    rtt = re.search(r'(?:rtt|round-trip).*?= ([\d.]+)/([\d.]+)/([\d.]+)/([\d.]+)', text)
    return {'packet_loss_pct': float(loss[1]) if loss else None,
            'latency_ms': float(rtt[2]) if rtt else None}


def parse_link(text):
    bssid = re.search(r'Connected to ([0-9a-fA-F:]{17})', text)
    signal = re.search(r'^\s*signal:\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+))\s+dBm\b',
                       text, re.MULTILINE)
    rssi = float(signal[1]) if signal else None
    # Keep unsupported emulator readings unavailable, rather than changing
    # their sign or inventing a replacement signal measurement.
    if rssi is not None and (not math.isfinite(rssi) or rssi > 0):
        rssi = None
    return {'bssid': bssid[1].lower() if bssid else None,
            'rssi_dbm': rssi}
