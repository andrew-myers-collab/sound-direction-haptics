import math

from . import config

_TAB = {}


def speed_of_sound(temp_c):
    """Speed of sound in dry air, m/s."""
    return 331.3 + 0.606 * temp_c


def lag_window(spacing_m, temp_c=20.0, fs=config.FS):
    """Largest lag (samples) the search covers."""
    return int(math.ceil(spacing_m / speed_of_sound(temp_c) * fs)) + 1


def _trig(n):
    t = _TAB.get(n)
    if t is None:
        t = ([math.cos(2.0 * math.pi * i / n) for i in range(n)],
             [math.sin(2.0 * math.pi * i / n) for i in range(n)])
        _TAB[n] = t
    return t


def gcc_phat(xl_re, xl_im, xr_re, xr_im, lmax, fs=config.FS,
             band_lo=config.BAND_LO, band_hi=config.BAND_HI,
             mask_db=config.MASK_DB):
    """GCC-PHAT for lags -lmax..lmax. Return (R, K).

    R[i] belongs to lag i - lmax. K is the count of used bins.
    A positive lag means the left channel is later.
    """
    n = len(xl_re)
    bins = []
    peak = 0.0
    for k in range(n // 2 + 1):
        f = k * fs / n
        if f < band_lo or f > band_hi:
            continue
        gr = xl_re[k] * xr_re[k] + xl_im[k] * xr_im[k]
        gi = xl_im[k] * xr_re[k] - xl_re[k] * xr_im[k]
        mag = math.sqrt(gr * gr + gi * gi)
        bins.append((k, gr, gi, mag))
        if mag > peak:
            peak = mag
    if peak <= 0.0:
        return [], 0
    limit = peak * 10.0 ** (-mask_db / 10.0)
    used = [(k, gr / mag, gi / mag) for (k, gr, gi, mag) in bins
            if mag >= limit and mag > 0.0]
    count = len(used)
    if count == 0:
        return [], 0
    cs, sn = _trig(n)
    out = []
    for lag in range(-lmax, lmax + 1):
        acc = 0.0
        for (k, ur, ui) in used:
            idx = (k * lag) % n
            acc += ur * cs[idx] - ui * sn[idx]
        out.append(acc / count)
    return out, count


def parabolic(rm, r0, rp):
    """Peak offset (samples) from three R values around the maximum."""
    den = rm - 2.0 * r0 + rp
    if den == 0.0:
        return 0.0
    return 0.5 * (rm - rp) / den


def peak_lag(r, lmax):
    """Return (lag, index, value). Refine the lag unless at the window edge."""
    i0 = 0
    for i in range(1, len(r)):
        if r[i] > r[i0]:
            i0 = i
    lag = float(i0 - lmax)
    if 0 < i0 < len(r) - 1:
        lag += parabolic(r[i0 - 1], r[i0], r[i0 + 1])
    return lag, i0, r[i0]


def ambiguous(r, i0, ratio=config.AMBIG_RATIO):
    """True if another local maximum, 3+ lags away, is close to the peak."""
    top = r[i0] * ratio
    last = len(r) - 1
    for i in range(len(r)):
        if abs(i - i0) < 3 or r[i] < top:
            continue
        left_ok = i == 0 or r[i] > r[i - 1]
        right_ok = i == last or r[i] >= r[i + 1]
        if left_ok and right_ok:
            return True
    return False


def lag_to_angle(lag, c, spacing_m, fs=config.FS):
    """Return (angle in degrees, unclamped sin value)."""
    s = c * (lag / fs) / spacing_m
    s_cl = max(-1.0, min(1.0, s))
    return math.degrees(math.asin(s_cl)), s
