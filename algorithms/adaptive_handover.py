"""Per-station adaptive policy. Cooldown starts on observed association only."""
from algorithms.scoring import score, settings


class AdaptiveHandover:
    def __init__(self, config=None):
        self.config = settings(config)
        self.pending = None
        self.count = 0
        self.last_handover = float('-inf')

    def confirmed(self, ap_id, now):
        self.last_handover = now
        self.pending, self.count = None, 0

    def decide(self, candidates, current, now):
        suitable = [c for c in candidates if c.get('rssi') is not None and c['rssi'] >= self.config['minimum_rssi']]
        if not suitable:
            self.pending, self.count = None, 0
            return None, 'No adequate signal; reset persistence'
        best = max(suitable, key=lambda c: (score(c, self.config), c['ap_id'] == current, c['ap_id']))
        present = next((c for c in candidates if c['ap_id'] == current), None)
        advantage = score(best, self.config) - (score(present, self.config) if present else 0)
        if best['ap_id'] == current or (present is not None and advantage <= self.config['margin']):
            self.pending, self.count = None, 0
            return None, f'Hold: score advantage {advantage:.2f} does not exceed margin'
        if self.pending == best['ap_id']:
            self.count += 1
        else:
            self.pending, self.count = best['ap_id'], 1
        if now-self.last_handover < self.config['cooldown_s']:
            return None, 'Hold: cooldown'
        if self.count < self.config['consecutive']:
            return None, f'Hold: preferable for {self.count} intervals'
        return best['ap_id'], f'Adaptive: advantage={advantage:.2f}, consecutive={self.count}; candidate estimates logged'
