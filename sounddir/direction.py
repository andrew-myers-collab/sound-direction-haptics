import math

from . import config
from .events import find_events, frame_levels
from .fft import fft, hann
from .gcc import (ambiguous, gcc_phat, lag_to_angle, lag_window, peak_lag,
                  speed_of_sound)

_WIN = {}
_ORDER = ("DIR002", "DIR003", "DIR005")


def median(vals):
    s = sorted(vals)
    n = len(s)
    if n == 0:
        raise ValueError("empty list")
    if n % 2:
        return s[n // 2]
    return 0.5 * (s[n // 2 - 1] + s[n // 2])


def sector(angle):
    """LEFT, CENTER or RIGHT from an angle in degrees."""
    if angle <= -config.SECTOR_DEG:
        return "LEFT"
    if angle >= config.SECTOR_DEG:
        return "RIGHT"
    return "CENTER"


def _window(n):
    w = _WIN.get(n)
    if w is None:
        w = hann(n)
        _WIN[n] = w
    return w


def analyze_frame(fl, fr, lmax, c, spacing_m, offset=0.0, fft_fn=None):
    """Analyze one frame. Return a dict: ok, code, r, lag, angle.

    fft_fn(list) -> (re, im) lets the firmware use a faster FFT.
    """
    fft_fn = fft_fn or fft
    w = _window(len(fl))
    lre, lim = fft_fn([a * b for a, b in zip(fl, w)])
    rre, rim = fft_fn([a * b for a, b in zip(fr, w)])
    r, count = gcc_phat(lre, lim, rre, rim, lmax)
    res = {"ok": False, "code": None, "r": 0.0, "lag": None, "angle": None}
    if count == 0:
        res["code"] = "DIR002"
        return res
    lag, i0, r0 = peak_lag(r, lmax)
    res["r"] = r0
    res["lag"] = lag
    if r0 < config.CONF_MIN:
        res["code"] = "DIR002"
        return res
    angle, s = lag_to_angle(lag - offset, c, spacing_m)
    res["angle"] = angle
    if abs(s) > config.CLAMP_TOL:
        res["code"] = "DIR003"
        return res
    if ambiguous(r, i0):
        res["code"] = "DIR005"
        return res
    res["ok"] = True
    return res


def classify_event(results):
    """Return (sector, angle, conf, code) from per-frame results."""
    good = [x for x in results if x["ok"]]
    if len(good) >= config.MIN_FRAMES:
        angle = median([x["angle"] for x in good])
        return sector(angle), angle, median([x["r"] for x in good]), None
    conf = median([x["r"] for x in results]) if results else 0.0
    counts = {}
    for x in results:
        if not x["ok"]:
            counts[x["code"]] = counts.get(x["code"], 0) + 1
    code = "EVT001"
    best = 0
    for name in _ORDER:
        if counts.get(name, 0) > best:
            best = counts[name]
            code = name
    return "UNKNOWN", None, conf, code


def locate_events(left, right, spacing_m, temp_c=20.0, offset=0.0):
    """Find events and the direction of each. Return a list of dicts."""
    c = speed_of_sound(temp_c)
    lmax = lag_window(spacing_m, temp_c)
    levels = frame_levels(left, right)
    out = []
    for ev in find_events(levels):
        results = []
        for i in ev["frames"]:
            a = i * config.HOP
            b = a + config.FRAME_N
            results.append(analyze_frame(left[a:b], right[a:b], lmax, c,
                                         spacing_m, offset))
        sec, angle, conf, code = classify_event(results)
        out.append({"t_s": ev["start"] * config.HOP / config.FS,
                    "sector": sec, "angle_deg": angle, "conf": conf,
                    "code": code, "frames": len(ev["frames"]),
                    "peak_db": ev["peak_db"], "floor_db": ev["floor_db"],
                    "results": results})
    return out


def cal_from_results(results):
    """CAL001: return (offset, conf) or None when the frames are unusable."""
    good = [x for x in results if x["ok"]]
    if len(good) < config.MIN_FRAMES:
        return None
    offset = median([x["lag"] for x in good])
    if abs(offset) > 4:
        return None
    return offset, median([x["r"] for x in good])


def calibrate(left, right, spacing_m, temp_c=20.0):
    """Measure the lag offset of a 0 degree source. None means CAL001."""
    events = locate_events(left, right, spacing_m, temp_c, 0.0)
    if not events:
        return None
    big = max(events, key=lambda e: (e["frames"], e["peak_db"]))
    got = cal_from_results(big["results"])
    if got is None:
        return None
    return {"offset_samples": got[0], "conf": got[1], "spacing_m": spacing_m}
