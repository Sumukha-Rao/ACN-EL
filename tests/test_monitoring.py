import pytest
from monitoring.handover_detector import HandoverDetector, interruption_bound
from monitoring.metrics import ProbeWindow, receiver_result


def test_observed_disconnect_reconnect_and_duplicates():
    detector=HandoverDetector()
    assert detector.observe('ap1','time','initial')['old_ap_id'] is None
    assert detector.observe('ap1','time','same') is None
    assert detector.observe(None,'time','lost')['new_ap_id'] is None
    assert detector.observe('ap2','time','restored')['new_ap_id']=='ap2'


def test_interruption_bound_and_censoring():
    replies=[(1,1,1),(1.1,2,1),(1.6,3,1)]
    assert interruption_bound(replies,1.2,1.5)==pytest.approx(500)
    assert interruption_bound(replies,.5,1.5) is None
    assert interruption_bound(replies,1.2,2) is None


def test_real_ping_format_window_and_duplicates():
    window=ProbeWindow()
    window.feed('[1000.100] 64 bytes from 10.0.0.1: icmp_seq=1 ttl=64 time=1.5 ms')
    window.feed('[1000.200] 64 bytes from 10.0.0.1: icmp_seq=2 ttl=64 time=2.5 ms')
    window.feed('[1000.210] 64 bytes from 10.0.0.1: icmp_seq=2 ttl=64 time=2.5 ms (DUP!)')
    window.feed('[1000.300] no answer yet for icmp_seq=3')
    result=window.metrics(1000,1001)
    assert result['latency_ms']==2
    assert result['probe_replies']==2
    assert result['packet_loss_pct'] is None
    assert window.metrics(1001,1002)['latency_ms'] is None


def test_iperf_receiver_and_failure():
    assert receiver_result({'end':{'sum_received':{'bits_per_second':1000000,'jitter_ms':.3,'lost_percent':2}}})=={
        'throughput_mbps':1,'jitter_ms':.3,'packet_loss_pct':2}
    with pytest.raises(ValueError): receiver_result({'error':'connection refused'})
    with pytest.raises(ValueError): receiver_result({'end':{'sum':{'bits_per_second':1000000,'sender':True}}})
