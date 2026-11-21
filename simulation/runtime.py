"""Privileged preparation shared by real emulator entry points."""
import subprocess

from simulation.preflight import inspect


def ensure_ready():
    checks = inspect()
    # Mininet-WiFi unloads hwsim during net.stop(). Restore it between runs,
    # but only after all other requirements (including privileges) pass.
    if not checks['kernel:hwsim_loaded'] and all(
            value for key, value in checks.items() if key != 'kernel:hwsim_loaded'):
        try:
            # radios=0: Mininet-WiFi creates its own radios; default ones would be stray wlan0/wlan1.
            subprocess.run(['modprobe', 'mac80211_hwsim', 'radios=0'], check=True,
                           capture_output=True, text=True, timeout=30)
        except subprocess.CalledProcessError as exc:
            raise RuntimeError('Could not load mac80211_hwsim: '+
                               (exc.stderr or str(exc)).strip()) from exc
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError('Timed out loading mac80211_hwsim') from exc
        checks = inspect()
    missing = [key for key, value in checks.items() if not value]
    if missing:
        raise RuntimeError('Emulator prerequisites missing: '+', '.join(missing))
