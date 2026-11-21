"""Module lifecycle regression tests; no kernel changes or emulator evidence."""
import subprocess
from unittest.mock import Mock

import pytest

from simulation import runtime


def host(loaded=True, **overrides):
    return {'root': True, 'CAP_NET_ADMIN': True, 'CAP_NET_RAW': True,
            'command:modprobe': True, 'service:ovs': True,
            'kernel:hwsim_loaded': loaded, **overrides}


def test_next_run_recovers_after_previous_network_unloads_module(monkeypatch):
    loaded = True

    def inspect():
        return host(loaded)

    def load(*args, **kwargs):
        nonlocal loaded
        loaded = True

    command = Mock(side_effect=load)
    monkeypatch.setattr(runtime, 'inspect', inspect)
    monkeypatch.setattr(runtime.subprocess, 'run', command)
    runtime.ensure_ready()
    command.assert_not_called()
    for _ in range(2):
        loaded = False  # Mininet-WiFi net.stop() removes hwsim.
        runtime.ensure_ready()
        assert loaded
    assert command.call_count == 2
    assert command.call_args.args[0] == ['modprobe', 'mac80211_hwsim', 'radios=0']


@pytest.mark.parametrize('missing', ['root', 'CAP_NET_ADMIN', 'CAP_NET_RAW', 'service:ovs'])
def test_failed_prerequisites_do_not_change_kernel(monkeypatch, missing):
    monkeypatch.setattr(runtime, 'inspect', lambda: host(False, **{missing: False}))
    command = Mock()
    monkeypatch.setattr(runtime.subprocess, 'run', command)
    with pytest.raises(RuntimeError, match=missing):
        runtime.ensure_ready()
    command.assert_not_called()


def test_module_load_failure_keeps_diagnostic(monkeypatch):
    monkeypatch.setattr(runtime, 'inspect', lambda: host(False))
    command = Mock(side_effect=subprocess.CalledProcessError(
        1, ['modprobe', 'mac80211_hwsim'], stderr='Module signature rejected'))
    monkeypatch.setattr(runtime.subprocess, 'run', command)
    with pytest.raises(RuntimeError, match='Module signature rejected'):
        runtime.ensure_ready()


def test_successful_command_must_actually_load_module(monkeypatch):
    monkeypatch.setattr(runtime, 'inspect', lambda: host(False))
    monkeypatch.setattr(runtime.subprocess, 'run', Mock())
    with pytest.raises(RuntimeError, match='kernel:hwsim_loaded'):
        runtime.ensure_ready()


def test_hwsim_timeout_can_be_recorded_as_a_run_failure(monkeypatch):
    monkeypatch.setattr(runtime, 'inspect', lambda: host(False))
    command = Mock(side_effect=subprocess.TimeoutExpired('modprobe', 30))
    monkeypatch.setattr(runtime.subprocess, 'run', command)
    with pytest.raises(RuntimeError, match='Timed out loading mac80211_hwsim'):
        runtime.ensure_ready()
