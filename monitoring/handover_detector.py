"""Track observed link changes, including disconnect/reconnect and probe bounds."""


class HandoverDetector:
    def __init__(self, resolution_ms=100):
        self.current = None
        self.last_connected = None
        self.resolution_ms = resolution_ms

    def observe(self, ap_id, timestamp, reason):
        if ap_id == self.current:
            return None
        old = self.current
        self.current = ap_id
        event = {'old_ap_id': old, 'new_ap_id': ap_id, 'timestamp': timestamp,
                 'reason': reason, 'interruption_ms': None,
                 'probe_resolution_ms': self.resolution_ms}
        if ap_id:
            self.last_connected = ap_id
        return event


def interruption_bound(replies, decision_at, resolved_at):
    """Last successful reply before request to first success after observed link.

    Conservative gap including normal probe spacing, not precise L2 outage.
    Return None for left/right censored gaps or disconnections without recovery.
    """
    before = [t for t, _, _ in replies if t <= decision_at]
    after = [t for t, _, _ in replies if t >= resolved_at]
    if not before or not after:
        return None
    return (min(after)-max(before))*1000
