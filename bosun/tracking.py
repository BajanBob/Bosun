"""Target tracking for received signals: Doppler motion, trends, guard zones.

Marine Doppler radars colour moving contacts, track them automatically, keep a
trail behind each one and raise an alarm when something enters a guard zone.
This module does the receiver equivalent for radio signals:

* Doppler: a transmitter that moves relative to you (a satellite, an aircraft,
  a moving vessel) drifts in frequency. Bosun measures the drift of every
  tracked signal. When the signal's true (transmit) frequency is known, the
  offset from it gives direction (above = approaching, below = moving away),
  radial speed, and for a steady pass the time to closest approach.
* Strength trend: getting stronger or weaker, in dB per minute.
* Guard zones: frequency ranges that raise an alarm when a new signal appears.
* Safety watch: international distress and safety channels are always
  watched and highlighted.

Nothing here transmits; it only reads what the receiver already hears.
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass, field

import numpy as np

C = 299_792_458.0

# Global distress and safety frequencies (ITU Radio Regulations, ICAO, GMDSS,
# Cospas-Sarsat). (centre Hz, half-width Hz, name)
SAFETY_CHANNELS: list[tuple[float, float, str]] = [
    (2.182e6, 3e3, "MF distress voice 2182 kHz"),
    (2.1875e6, 1e3, "MF DSC distress 2187.5 kHz"),
    (4.125e6, 3e3, "HF distress voice 4125 kHz"),
    (6.215e6, 3e3, "HF distress voice 6215 kHz"),
    (8.291e6, 3e3, "HF distress voice 8291 kHz"),
    (12.290e6, 3e3, "HF distress voice 12290 kHz"),
    (16.420e6, 3e3, "HF distress voice 16420 kHz"),
    (121.5e6, 12e3, "Aviation emergency 121.5 MHz"),
    (123.1e6, 8e3, "Search and rescue 123.1 MHz"),
    (156.3e6, 8e3, "Marine Ch 6 (search and rescue)"),
    (156.525e6, 8e3, "Marine Ch 70 (DSC distress)"),
    (156.8e6, 8e3, "Marine Ch 16 (distress and calling)"),
    (161.975e6, 8e3, "AIS 1 (incl. AIS-SART / MOB)"),
    (162.025e6, 8e3, "AIS 2 (incl. AIS-SART / MOB)"),
    (243.0e6, 12e3, "Military emergency 243 MHz"),
    (406.04e6, 65e3, "Cospas-Sarsat 406 MHz beacons (EPIRB/PLB/ELT)"),
]

# Transmitters whose true frequency is known, so Doppler gives direction.
# Users can add their own with set_true_frequency().
KNOWN_TRANSMITTERS: list[tuple[float, str]] = [
    (145.800e6, "ISS voice / SSTV downlink"),
    (145.825e6, "ISS APRS digipeater"),
]

# Fastest plausible relative speed (low-earth orbit), used as the window for
# matching a drifting signal to its true frequency.
MAX_RADIAL_MS = 8_000.0


def safety_channel(hz: float, bandwidth_hz: float = 0.0) -> str | None:
    for centre, half, name in SAFETY_CHANNELS:
        if abs(hz - centre) <= half + bandwidth_hz / 2:
            return name
    return None


def known_transmitter(hz: float, extra: dict[float, str] | None = None
                      ) -> tuple[float, str] | None:
    tol = hz * MAX_RADIAL_MS / C * 1.2 + 500
    pool = list(KNOWN_TRANSMITTERS) + list((extra or {}).items())
    best = min(pool, key=lambda kv: abs(kv[0] - hz), default=None)
    if best is not None and abs(best[0] - hz) <= tol:
        return best
    return None


@dataclass
class Motion:
    """What Bosun has worked out about one signal's movement."""
    drift_hz_s: float = 0.0          # rate of frequency change
    moving: bool = False             # drift is real, not measurement noise
    shift_hz: float | None = None    # offset from the true frequency, if known
    radial_ms: float | None = None   # + = approaching, - = moving away
    closest_in_s: float | None = None
    trend_db_min: float = 0.0
    state: str = "steady"            # steady | moving | approaching | receding | passing
    safety: str | None = None
    reference: str | None = None     # name of the known transmitter used

    def describe(self) -> str:
        if self.state == "approaching":
            text = f"approaching {abs(self.radial_ms or 0) * 3.6:,.0f} km/h"
            if self.closest_in_s is not None and self.closest_in_s < 3600:
                text += f", closest in {_dur(self.closest_in_s)}"
            return text
        if self.state == "receding":
            return f"moving away {abs(self.radial_ms or 0) * 3.6:,.0f} km/h"
        if self.state == "passing":
            return "at closest approach"
        if self.state == "moving":
            return f"drifting {self.drift_hz_s:+.1f} Hz/s (moving)"
        return "steady"

    def describe_trend(self) -> str:
        if abs(self.trend_db_min) < 1.0:
            return "steady level"
        word = "stronger" if self.trend_db_min > 0 else "weaker"
        return f"{word} {self.trend_db_min:+.0f} dB/min"


def _dur(s: float) -> str:
    return f"{s:.0f} s" if s < 90 else f"{s / 60:.0f} min"


def fit_pass(t: np.ndarray, shift: np.ndarray) -> tuple[float, float, float, float] | None:
    """Fit a straight-line fly-by, shift(t) = -A*u/sqrt(1+u^2), u = (t-tca)/T.

    Returns (tca, A, T, rms) with tca in the same time base as t, or None.
    Works for satellites, aircraft and vessels passing at constant speed.
    """
    if len(t) < 10 or t[-1] - t[0] < 8:
        return None
    if len(t) > 400:  # thin long histories; the curve is smooth
        idx = np.linspace(0, len(t) - 1, 400).astype(int)
        t, shift = t[idx], shift[idx]
    best = None
    span = float(t[-1] - t[0])
    for T in np.geomspace(3.0, 900.0, 36):
        tcas = np.linspace(t[0] - 2 * T, t[-1] + 4 * T, 240)
        u = (t[None, :] - tcas[:, None]) / T
        g = -u / np.sqrt(1 + u * u)
        gg = np.sum(g * g, axis=1)
        a = np.sum(g * shift[None, :], axis=1) / np.maximum(gg, 1e-12)
        err = np.sum((shift[None, :] - a[:, None] * g) ** 2, axis=1)
        k = int(np.argmin(err))
        if a[k] > 0 and (best is None or err[k] < best[0]):
            best = (float(err[k]), float(tcas[k]), float(a[k]), float(T))
    if best is None:
        return None
    err, tca, amp, T = best
    rms = math.sqrt(err / len(t))
    # Only trust a fit that explains the data and is not a wild extrapolation.
    if rms > max(0.25 * amp, 60.0) or tca - t[-1] > 6 * max(span, T):
        return None
    return tca, amp, T, rms


def analyse(history, *, true_hz: float | None = None, reference: str | None = None,
            window_s: float = 20.0, now: float | None = None) -> Motion:
    """history: sequence of (time_s, centre_hz, snr_db), oldest first."""
    pts = [h for h in history if (now or history[-1][0]) - h[0] <= window_s] \
        if len(history) else []
    m = Motion()
    if len(pts) < 8:
        return m
    t = np.array([p[0] for p in pts], dtype=np.float64)
    f = np.array([p[1] for p in pts], dtype=np.float64)
    s = np.array([p[2] for p in pts], dtype=np.float64)
    t -= t[0]
    dur = float(t[-1])
    if dur < 3.0:
        return m
    a = np.vstack([t, np.ones_like(t)]).T
    (slope, icpt), *_ = np.linalg.lstsq(a, f - f.mean(), rcond=None)
    resid = (f - f.mean()) - (slope * t + icpt)
    sd = float(np.sqrt(np.sum(resid ** 2) / max(len(t) - 2, 1)))
    se = sd / math.sqrt(float(np.sum((t - t.mean()) ** 2)) or 1.0)
    m.drift_hz_s = float(slope)
    m.moving = (abs(slope) > 4 * se and abs(slope) * dur > max(50.0, 2 * sd))
    m.trend_db_min = float(np.polyfit(t, s, 1)[0] * 60.0)

    last_hz = float(slope * t[-1] + icpt + f.mean())
    if true_hz:
        m.reference = reference
        m.shift_hz = last_hz - true_hz
        m.radial_ms = C * m.shift_hz / true_hz
        noise = max(3 * sd, 30.0)
        if abs(m.shift_hz) <= noise:
            m.state = "passing" if m.moving else "steady"
        elif m.shift_hz > 0:
            m.state = "approaching"
            if m.moving and slope < 0:
                m.closest_in_s = m.shift_hz / -slope
                # Better: fit the whole pass seen so far (Doppler curves bend).
                full_t = np.array([p[0] for p in history], dtype=np.float64)
                full_f = np.array([p[1] for p in history], dtype=np.float64) - true_hz
                fit = fit_pass(full_t, full_f)
                if fit is not None and fit[0] > full_t[-1]:
                    m.closest_in_s = fit[0] - full_t[-1]
        else:
            m.state = "receding"
    elif m.moving:
        m.state = "moving"
    return m


@dataclass
class GuardZone:
    lo_hz: float
    hi_hz: float
    name: str = ""
    min_snr_db: float = 0.0

    def contains(self, hz: float) -> bool:
        return self.lo_hz <= hz <= self.hi_hz

    def label(self) -> str:
        return self.name or f"{self.lo_hz / 1e6:.4f}-{self.hi_hz / 1e6:.4f} MHz"


@dataclass
class Alert:
    signal_id: int
    hz: float
    reason: str
    at: float = field(default_factory=time.time)

    def text(self) -> str:
        return f"Target {self.signal_id} at {self.hz / 1e6:.5f} MHz: {self.reason}"


class Watch:
    """Guard zones and the safety watch. check() returns new alerts once each."""

    def __init__(self) -> None:
        self.zones: list[GuardZone] = []
        self.safety = True
        self._alerted: set[tuple[int, str]] = set()

    def add_zone(self, lo_hz: float, hi_hz: float, name: str = "") -> GuardZone:
        lo, hi = sorted((lo_hz, hi_hz))
        z = GuardZone(lo, hi, name)
        self.zones.append(z)
        return z

    def clear(self) -> None:
        self.zones.clear()
        self._alerted.clear()

    def check(self, signals) -> list[Alert]:
        out = []
        for sig in signals:
            if not getattr(sig, "active", True):
                continue
            sid = getattr(sig, "id", 0)
            reasons = []
            if self.safety:
                name = safety_channel(sig.center_hz, sig.bandwidth_hz)
                if name:
                    reasons.append(f"signal on {name}")
            for z in self.zones:
                if z.contains(sig.center_hz) and sig.last_snr_db >= z.min_snr_db:
                    reasons.append(f"entered guard zone {z.label()}")
            for r in reasons:
                if (sid, r) not in self._alerted:
                    self._alerted.add((sid, r))
                    out.append(Alert(sid, sig.center_hz, r))
        return out


# Display colours (RGB) for each state; red in, green out, as on marine radar.
COLOURS = {
    "approaching": (255, 82, 82),
    "passing": (255, 82, 82),
    "receding": (72, 214, 120),
    "moving": (255, 150, 50),
    "steady": (255, 196, 61),
    "safety": (255, 64, 200),
}


def colour_for(motion: Motion | None) -> tuple[int, int, int]:
    if motion is None:
        return COLOURS["steady"]
    if motion.safety:
        return COLOURS["safety"]
    return COLOURS.get(motion.state, COLOURS["steady"])
