"""Synthetic test scenes. All levels are RMS values in dBFS."""
import json
import math
import os
import random
from operator import mul

from . import config
from .gcc import speed_of_sound
from .wavio import write_wav

SPACING = 0.15
TEMP_C = 20.0
SECONDS = 3.0
NOISE_DB = -60.0
SRC_DB = -20.0
CAL_OFFSET = 2  # whole samples, left channel later (lag +2)
TAPS = 31       # half length of the 63-tap delay filter


def _amp(db):
    return 10.0 ** (db / 20.0)


def noise(rng, n, db):
    a = _amp(db)
    return [rng.gauss(0.0, a) for _ in range(n)]


def delay(x, d):
    """Delay x by d samples (d >= 0, may be fractional). 63-tap Hann sinc."""
    i = int(math.floor(d))
    f = d - i
    coef = []
    for m in range(-TAPS, TAPS + 1):
        t = m - f
        s = 1.0 if t == 0.0 else math.sin(math.pi * t) / (math.pi * t)
        coef.append(s * 0.5 * (1.0 + math.cos(math.pi * m / (TAPS + 1))))
    rev = coef[::-1]  # rev[t] holds the tap for x[n - i - TAPS + t]
    pad = 64
    xp = [0.0] * pad + list(x) + [0.0] * (pad + i + 1)
    out_len = len(x) + i + TAPS + 1
    out = []
    for n in range(out_len):
        a = pad + n - i - TAPS
        out.append(sum(map(mul, xp[a:a + 2 * TAPS + 1], rev)))
    return out


def _add(buf, seg, start):
    for j, v in enumerate(seg):
        if start + j < len(buf):
            buf[start + j] += v


def scene(rng, sources, noise_db=NOISE_DB, extra=0, seconds=SECONDS):
    """Mix sources into two noisy channels.

    sources: (signal, start s, angle deg, gain). extra: left delay, samples.
    """
    n = int(seconds * config.FS)
    left = noise(rng, n, noise_db)
    right = noise(rng, n, noise_db)
    c = speed_of_sound(TEMP_C)
    for sig, start, angle, gain in sources:
        lag = SPACING * math.sin(math.radians(angle)) / c * config.FS
        dl = max(lag, 0.0) + extra
        dr = max(-lag, 0.0)
        s0 = int(round(start * config.FS))
        _add(left, [gain * v for v in delay(sig, dl)], s0)
        _add(right, [gain * v for v in delay(sig, dr)], s0)
    return left, right


def burst(rng, seconds=0.3, db=SRC_DB):
    return noise(rng, int(seconds * config.FS), db)


def clap(rng, db=SRC_DB):
    n = int(0.5 * config.FS)
    a = _amp(db)
    return [rng.gauss(0.0, a) * math.exp(-i / config.FS / 0.08) for i in range(n)]


def voice(rng, f0=150.0, harmonics=20, step_db=-3.0, db=SRC_DB):
    """Harmonic tone. Each harmonic is 3 dB below the one before it."""
    n = config.FS
    parts = [(f0 * h, _amp(step_db * (h - 1)), rng.uniform(0.0, 2.0 * math.pi))
             for h in range(1, harmonics + 1)]
    x = [sum(a * math.sin(2.0 * math.pi * f * i / config.FS + p)
             for f, a, p in parts) for i in range(n)]
    rms = math.sqrt(sum(v * v for v in x) / n)
    return [v * _amp(db) / rms for v in x]


def tone(freq, db=SRC_DB):
    a = _amp(db) * math.sqrt(2.0)
    return [a * math.sin(2.0 * math.pi * freq * i / config.FS)
            for i in range(config.FS)]


def _ev(sector, angle=None, tol=None, code=None):
    return {"sector": sector, "angle": angle, "tol": tol, "code": code}


EXPECTED = {
    "burst_l60.wav": {"events": [_ev("LEFT", -60, 5)], "cal": False},
    "burst_l30.wav": {"events": [_ev("LEFT", -30, 5)], "cal": False},
    "burst_c0.wav": {"events": [_ev("CENTER", 0, 5)], "cal": False},
    "burst_r30.wav": {"events": [_ev("RIGHT", 30, 5)], "cal": False},
    "burst_r60.wav": {"events": [_ev("RIGHT", 60, 5)], "cal": False},
    "clap_r45.wav": {"events": [_ev("RIGHT", 45, 6)], "cal": False},
    "voice_l20.wav": {"events": [_ev("LEFT", -20, 6)], "cal": False},
    "noisy_r30.wav": {"events": [_ev("RIGHT", 30, 10)], "cal": False},
    "echo_l40.wav": {"events": [_ev("LEFT", -40, 10)], "cal": False},
    "diffuse.wav": {"events": [_ev("UNKNOWN", code="DIR002")], "cal": False},
    "tone3k_r30.wav": {"events": [_ev("UNKNOWN", code="DIR005")], "cal": False},
    "two_sources.wav": {"events": [_ev("LEFT", -45, 10), _ev("RIGHT", 45, 10)],
                        "cal": False},
    "quiet.wav": {"events": [], "cal": False},
    "r30_off.wav": {"events": [_ev("RIGHT", 30, 5)], "cal": True},
}


def build(seed=7):
    """Return {file name: (left, right)} for every sample file."""
    rng = random.Random(seed)
    out = {}
    for name, ang in (("burst_l60", -60), ("burst_l30", -30), ("burst_c0", 0),
                      ("burst_r30", 30), ("burst_r60", 60)):
        out[name + ".wav"] = scene(rng, [(burst(rng), 1.0, ang, 1.0)])
    out["clap_r45.wav"] = scene(rng, [(clap(rng), 1.0, 45, 1.0)])
    out["voice_l20.wav"] = scene(rng, [(voice(rng), 1.0, -20, 1.0)])
    out["noisy_r30.wav"] = scene(rng, [(burst(rng), 1.0, 30, 1.0)], -40.0)
    b = burst(rng)
    out["echo_l40.wav"] = scene(rng, [(b, 1.0, -40, 1.0),
                                      (b, 1.02, 50, _amp(-12.0))])
    left = noise(rng, int(SECONDS * config.FS), NOISE_DB)
    right = noise(rng, int(SECONDS * config.FS), NOISE_DB)
    s0 = config.FS
    _add(left, burst(rng, 0.5), s0)
    _add(right, burst(rng, 0.5), s0)
    out["diffuse.wav"] = (left, right)
    out["tone3k_r30.wav"] = scene(rng, [(tone(3000.0), 1.0, 30, 1.0)])
    out["two_sources.wav"] = scene(rng, [(burst(rng), 0.5, -45, 1.0),
                                         (burst(rng), 2.0, 45, 1.0)])
    out["quiet.wav"] = scene(rng, [])
    out["cal_c0.wav"] = scene(rng, [(burst(rng), 1.0, 0, 1.0)], extra=CAL_OFFSET)
    out["r30_off.wav"] = scene(rng, [(burst(rng), 1.0, 30, 1.0)], extra=CAL_OFFSET)
    return out


def generate(directory, seed=7):
    """Write the WAV files and expected.json. Return the file names."""
    os.makedirs(directory, exist_ok=True)
    files = build(seed)
    for name, (left, right) in files.items():
        write_wav(os.path.join(directory, name), left, right)
    with open(os.path.join(directory, "expected.json"), "w", newline="\n") as fh:
        json.dump(EXPECTED, fh, indent=1)
        fh.write("\n")
    return sorted(files)
