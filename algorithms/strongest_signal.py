"""Equivalent SSF: maximum current propagation-model RSSI among in-range APs."""
from algorithms.scoring import settings


class StrongestSignal:
    def __init__(self, config=None):
        self.config = settings(config)

    def decide(self, candidates, current, now):
        suitable = [c for c in candidates if c.get('rssi') is not None and c['rssi'] >= self.config['minimum_rssi']]
        if not suitable:
            return None, 'No suitable candidate; retain link until actual disconnect'
        best = max(suitable, key=lambda c: (c['rssi'], c['ap_id'] == current, c['ap_id']))
        return (None, 'Current AP has strongest signal') if best['ap_id'] == current else (best['ap_id'], 'SSF: strongest suitable modeled RSSI')

    def confirmed(self, ap_id, now):
        pass
