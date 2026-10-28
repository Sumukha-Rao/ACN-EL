"""Kernel-observed association, station coordinates and actual ping reply windows."""
from backend.database import utcnow
from simulation.traffic import parse_link


def collect(adapter, node_id, elapsed, since, until):
    link = adapter.observe(node_id)
    parsed = parse_link(link['iw_raw'])
    probe = adapter.probes[node_id].metrics(since, until)
    return {'node_id': node_id, 'ap_id': adapter.bssids.get(parsed['bssid']),
            'timestamp': utcnow(), 'elapsed_s': elapsed,
            'x_position': link['position'][0], 'y_position': link['position'][1],
            'rssi': parsed['rssi_dbm'],
            **{k: probe[k] for k in ('latency_ms','packet_loss_pct','jitter_ms','throughput_mbps')},
            'raw': {**link, 'ip_address': link['ip_address'], 'probe_replies': probe['probe_replies'],
                    'rtts_ms': probe['rtts_ms'], 'source': 'iw + ping -D',
                    'window_start_epoch': since, 'window_end_epoch': until}}
