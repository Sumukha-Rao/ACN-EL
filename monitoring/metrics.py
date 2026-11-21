"""Parse timestamped Linux iputils ping replies (test fixtures are external)."""
from collections import deque
import math
import re
from statistics import mean
import threading

REPLY = re.compile(r'\[(\d+\.\d+)\].*icmp_seq=(\d+).*time[=<]([\d.]+)\s*ms')


class ProbeWindow:
    def __init__(self, capacity=10000):
        self.replies = deque(maxlen=capacity)
        self.lock = threading.Lock()
        self.last_seq = 0

    def feed(self, line):
        match = REPLY.search(line)
        if match:
            timestamp, seq, rtt = float(match[1]), int(match[2]), float(match[3])
            with self.lock:
                if seq > self.last_seq:  # ignore duplicate/out-of-order replies
                    self.replies.append((timestamp, seq, rtt))
                    self.last_seq = seq

    def snapshot(self, since, until):
        with self.lock:
            return [r for r in self.replies if since < r[0] <= until]

    def metrics(self, since, until):
        rows = self.snapshot(since, until)
        return {'latency_ms': mean(r[2] for r in rows) if rows else None,
                # Receive gaps alone cannot count trailing lost requests. Ping
                # aggregate packet loss is collected from the final summary.
                'packet_loss_pct': None, 'jitter_ms': None, 'throughput_mbps': None,
                'probe_replies': len(rows), 'rtts_ms': [r[2] for r in rows]}


def receiver_summary(report):
    if 'error' in report:
        raise ValueError(f'iperf3: {report["error"]}')
    end = report.get('server_output_json', report).get('end', {})
    # iperf3 versions differ: prefer receiver endpoint, then UDP sum.
    received = end.get('sum_received') or end.get('sum')
    if not received or received.get('sender') is True:
        received = next((s.get('udp') for s in end.get('streams', [])
                         if s.get('udp', {}).get('sender') is False), None)
    if not received or received.get('bits_per_second') is None:
        raise ValueError('iperf3 receiver summary missing')
    return received


def receiver_result(report):
    received = receiver_summary(report)
    result = {'throughput_mbps': received['bits_per_second']/1e6,
              'jitter_ms': received.get('jitter_ms'), 'packet_loss_pct': received.get('lost_percent')}
    for key,value in result.items():
        if value is not None and (not math.isfinite(value) or value < 0 or (key=='packet_loss_pct' and value>100)):
            raise ValueError(f'Invalid receiver metric: {key}')
    return result
