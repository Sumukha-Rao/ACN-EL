"""Kernel-observed association, station coordinates and actual ping reply windows."""
from datetime import datetime, timezone
import time
from simulation.traffic import parse_link


def collect(adapter, node_id, elapsed, since, until, clock=time):
    link = adapter.observe(node_id)
    timestamp = datetime.fromtimestamp(clock.time(), timezone.utc).isoformat()
    parsed = parse_link(link['iw_raw'])
    probe = adapter.probes[node_id].metrics(since, until)
    raw = {**link, 'ip_address': link['ip_address'], 'probe_replies': probe['probe_replies'],
           'rtts_ms': probe['rtts_ms'], 'source': 'iw + ip addr + ping -D',
           'window_start_epoch': since, 'window_end_epoch': until}
    if parsed['rssi_dbm'] is None:
        raw['rssi_unavailable_reason'] = 'No finite signal value <= 0 dBm in iw output'
    return {'node_id': node_id, 'ap_id': adapter.bssids.get(parsed['bssid']),
            'timestamp': timestamp, 'elapsed_s': elapsed,
            'x_position': link['position'][0], 'y_position': link['position'][1],
            'rssi': parsed['rssi_dbm'],
            **{k: probe[k] for k in ('latency_ms','packet_loss_pct','jitter_ms','throughput_mbps')},
            'raw': raw}
