import pytest
from algorithms.scoring import quality, score, settings
from algorithms.adaptive_handover import AdaptiveHandover
from algorithms.strongest_signal import StrongestSignal


def candidate(ap, rssi, bandwidth=10, latency=None, loss=None):
    return dict(ap_id=ap,rssi=rssi,bandwidth_mbps=bandwidth,latency_ms=latency,packet_loss_pct=loss)


def test_normalization_and_direction():
    assert quality(-100,-90,-30)==0
    assert quality(-20,-90,-30)==100
    assert quality(None,0,20)==50
    cfg=settings()
    good=candidate('ap1',-30,20,0,0)
    bad=candidate('ap2',-90,0,100,20)
    assert score(good,cfg)==100
    assert score(bad,cfg)==0
    assert score(candidate('ap1',-60,10,1,0),cfg)>score(candidate('ap1',-60,10,80,15),cfg)


@pytest.mark.parametrize('config',[{'weights':{'signal':.8}}, {'consecutive':0}, {'consecutive':1.5}, {'cooldown_s':-1}])
def test_bad_settings(config):
    with pytest.raises(ValueError): settings(config)


def test_ssf_signal_and_stable_tie():
    policy=StrongestSignal()
    assert policy.decide([candidate('ap1',-60),candidate('ap2',-40)],'ap1',0)[0]=='ap2'
    assert policy.decide([candidate('ap1',-40),candidate('ap2',-40)],'ap1',0)[0] is None
    assert policy.decide([candidate('ap1',-95)],None,0)[0] is None


def test_adaptive_persistence_resets_on_candidate_change():
    policy=AdaptiveHandover()
    rows=[candidate('ap1',-75,1),candidate('ap2',-35,20)]
    assert policy.decide(rows,'ap1',1)[0] is None
    assert policy.decide(rows,'ap1',2)[0] is None
    assert policy.decide(rows,'ap1',3)[0]=='ap2'
    policy.decide([candidate('ap1',-30,20)],'ap1',4)
    assert policy.decide(rows,'ap1',5)[0] is None


def test_cooldown_only_after_confirmation_and_margin_strict():
    policy=AdaptiveHandover({'consecutive':1})
    rows=[candidate('ap1',-75,1),candidate('ap2',-35,20)]
    assert policy.decide(rows,'ap1',0)[0]=='ap2'
    policy.confirmed('ap2',0)
    assert policy.decide(rows,'ap1',4)[0] is None
    assert policy.decide(rows,'ap1',5)[0]=='ap2'
    strict=AdaptiveHandover({'consecutive':1,'margin':100})
    assert strict.decide(rows,'ap1',6)[0] is None


def test_missing_rssi_and_disconnected_recovery():
    policy=AdaptiveHandover({'consecutive':1})
    assert policy.decide([candidate('ap1',None)],None,0)[0] is None
    assert policy.decide([candidate('ap1',-40)],None,1)[0]=='ap1'
