from . import config

# sector -> (motor, pulses, on ms, off ms)
PATTERNS = {"LEFT": ("left", 3, 120, 120),
            "RIGHT": ("right", 3, 120, 120),
            "CENTER": ("both", 2, 250, 250)}


def duty(peak_db, floor_db):
    """PWM duty from 0.4 to 1.0 by how far the sound is above the event level."""
    x = (peak_db - floor_db - config.EVENT_DB) / 25.0
    return 0.4 + 0.6 * max(0.0, min(1.0, x))


def cue_time(start_s):
    return start_s + config.MIN_FRAMES * config.HOP / config.FS


def make_cue(event):
    """HAP001: return a cue dict for an event dict, or None for UNKNOWN."""
    pat = PATTERNS.get(event["sector"])
    if pat is None:
        return None
    return {"t_s": cue_time(event["t_s"]), "sector": event["sector"],
            "motor": pat[0], "count": pat[1], "on_ms": pat[2],
            "off_ms": pat[3], "duty": duty(event["peak_db"], event["floor_db"])}


def intervals(cue):
    """On-intervals as (motor, start s, end s). 'both' gives two motors."""
    motors = ("left", "right") if cue["motor"] == "both" else (cue["motor"],)
    out = []
    for m in motors:
        for p in range(cue["count"]):
            a = cue["t_s"] + p * (cue["on_ms"] + cue["off_ms"]) / 1000.0
            out.append((m, a, a + cue["on_ms"] / 1000.0))
    return out


class Limiter:
    """HAP002: hold-off between cues, and a cap on motor on-time."""

    def __init__(self, holdoff_s=config.HOLDOFF_S, window_s=2.0, max_frac=0.5):
        self.holdoff_s = holdoff_s
        self.window_s = window_s
        self.max_frac = max_frac
        self.last = None
        self.on = []

    def _worst(self, motor, items):
        spans = [(a, b) for (m, a, b) in items if m == motor]
        starts = [a for a, _ in spans] + [b - self.window_s for _, b in spans]
        worst = 0.0
        for w0 in starts:
            w1 = w0 + self.window_s
            tot = sum(max(0.0, min(b, w1) - max(a, w0)) for a, b in spans)
            worst = max(worst, tot)
        return worst

    def allow(self, cue):
        """Return True and record the cue, or False when HAP002 blocks it."""
        if self.last is not None and cue["t_s"] - self.last < self.holdoff_s:
            return False
        new = intervals(cue)
        keep = [x for x in self.on if x[2] > cue["t_s"] - 2 * self.window_s]
        cap = self.max_frac * self.window_s + 1e-9
        for motor in ("left", "right"):
            if self._worst(motor, keep + new) > cap:
                return False
        self.on = keep + new
        self.last = cue["t_s"]
        return True


def schedule(events, limiter=None):
    """Return (cues, dropped) for a list of event dicts in time order."""
    limiter = limiter or Limiter()
    cues = []
    dropped = []
    for ev in events:
        cue = make_cue(ev)
        if cue is None:
            continue
        if limiter.allow(cue):
            cues.append(cue)
        else:
            dropped.append(dict(cue, code="HAP002"))
    return cues, dropped
