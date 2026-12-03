import numpy as np

from bosun import tracking
from bosun.cognitive import CognitiveReceiver
from bosun.dsp import Detection


def _hist(f0, rate, n=60, dt=0.2, snr=20.0, snr_rate=0.0, jitter=40.0, seed=1):
    rng = np.random.default_rng(seed)
    return [(i * dt, f0 + rate * i * dt + rng.normal(0, jitter), snr + snr_rate * i * dt)
            for i in range(n)]


def test_steady_signal_is_steady():
    m = tracking.analyse(_hist(146.52e6, 0.0))
    assert not m.moving and m.state == "steady"


def test_drift_detected_and_direction_from_true_frequency():
    # 2 kHz above the true frequency, falling 40 Hz/s: an approaching satellite.
    m = tracking.analyse(_hist(145.802e6, -40.0), true_hz=145.800e6, reference="ISS")
    assert m.moving and abs(m.drift_hz_s + 40) < 5
    assert m.state == "approaching"
    assert m.radial_ms > 0 and abs(m.radial_ms - m.shift_hz / 145.8e6 * tracking.C) < 1 and 1400 < m.shift_hz < 1650
    assert 30 < m.closest_in_s < 70
    m = tracking.analyse(_hist(145.798e6, -40.0), true_hz=145.800e6)
    assert m.state == "receding"


def test_unknown_drift_is_moving():
    m = tracking.analyse(_hist(433.5e6, 25.0))
    assert m.state == "moving"


def test_strength_trend():
    m = tracking.analyse(_hist(146.52e6, 0.0, snr_rate=0.1))
    assert 4 < m.trend_db_min < 8


def test_safety_channels_and_known():
    assert "Ch 16" in tracking.safety_channel(156.8e6)
    assert "406" in tracking.safety_channel(406.037e6)
    assert tracking.safety_channel(146.52e6) is None
    assert tracking.known_transmitter(145.8023e6)[1].startswith("ISS")
    assert tracking.known_transmitter(146.0e6) is None


def test_guard_zone_alerts_once():
    w = tracking.Watch()
    w.add_zone(162.0e6, 156.0e6, "marine")

    class S:
        id, center_hz, bandwidth_hz, last_snr_db, active = 7, 156.65e6, 12e3, 15, True
    assert len(w.check([S])) == 1
    assert w.check([S]) == []
    S.center_hz = 156.8e6
    S.id = 8
    reasons = [a.reason for a in w.check([S])]
    assert any("Ch 16" in r for r in reasons) and any("guard zone" in r for r in reasons)


def test_cognitive_tracks_ids_and_motion(monkeypatch):
    import bosun.cognitive as cog_mod
    clock = [1000.0]
    monkeypatch.setattr(cog_mod.time, "time", lambda: clock[0])
    rx = CognitiveReceiver()
    for i in range(80):
        clock[0] += 0.25
        hz = 145.8025e6 - 40 * i * 0.25
        rx._track([Detection(hz, 3e3, -60, 20, "carrier", "")])
        rx.frames += 1
    assert len(rx.signals) == 1
    sig = rx.signals[0]
    assert sig.id > 0 and len(sig.history) == 80
    assert sig.motion is not None and sig.motion.moving


def test_pass_fit_predicts_closest_approach():
    t = np.arange(0, 20, 0.2)
    tca, amp, T = 45.0, 3300.0, 15.0
    u = (t - tca) / T
    shift = -amp * u / np.sqrt(1 + u * u) + np.random.default_rng(0).normal(0, 30, len(t))
    fit = tracking.fit_pass(t, shift)
    assert fit is not None and abs(fit[0] - tca) < 10
    hist = [(ti, 145.8e6 + si, 20.0) for ti, si in zip(t, shift, strict=True)]
    m = tracking.analyse(hist, true_hz=145.8e6)
    assert m.state == "approaching" and 10 < m.closest_in_s < 40


def test_pass_fit_tightens_later_in_pass():
    t = np.arange(0, 35, 0.2)
    u = (t - 45.0) / 15.0
    shift = -3300 * u / np.sqrt(1 + u * u) + np.random.default_rng(1).normal(0, 30, len(t))
    fit = tracking.fit_pass(t, shift)
    assert fit is not None and abs(fit[0] - 45.0) < 3
