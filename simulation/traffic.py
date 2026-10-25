"""Parse tool output without fabricating missing measurements."""
import re


def parse_ping(text):
    loss = re.search(r'([\d.]+)% packet loss', text)
    rtt = re.search(r'(?:rtt|round-trip).*?= ([\d.]+)/([\d.]+)/([\d.]+)/([\d.]+)', text)
    return {'packet_loss_pct': float(loss[1]) if loss else None,
            'latency_ms': float(rtt[2]) if rtt else None}


def parse_link(text):
    bssid = re.search(r'Connected to ([0-9a-fA-F:]{17})', text)
    signal = re.search(r'signal:\s*(-?[\d.]+) dBm', text)
    return {'bssid': bssid[1].lower() if bssid else None,
            'rssi_dbm': float(signal[1]) if signal else None}
