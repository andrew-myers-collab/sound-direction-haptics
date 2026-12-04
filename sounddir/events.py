import math

from . import config


def frame_count(n_samples):
    if n_samples < config.FRAME_N:
        return 0
    return (n_samples - config.FRAME_N) // config.HOP + 1


def frame_level(left, right):
    """Level in dB of one frame (both channels). A full-scale sine reads 0 dB."""
    n = len(left)
    ss = 0.0
    for v in left:
        ss += v * v
    for v in right:
        ss += v * v
    return 10.0 * math.log10(ss / (2.0 * n) + 1e-12) + 3.01


def frame_levels(left, right):
    out = []
    for i in range(frame_count(len(left))):
        a = i * config.HOP
        b = a + config.FRAME_N
        out.append(frame_level(left[a:b], right[a:b]))
    return out


def step_floor(floor, level):
    """One floor step. Return (new floor, is_event_frame)."""
    if level >= floor + config.EVENT_DB:
        return floor, True
    if level < floor:
        return level, False
    return floor + config.FLOOR_RISE * (level - floor), False


def find_events(levels):
    """EVT001: find events. Return a list of dicts.

    Keys: start (frame index), frames (event frame indexes),
    peak_db, floor_db (floor at the start frame).
    """
    gap_max = int(config.GAP_S * config.FS / config.HOP)
    floor = None
    floors = []
    hits = []
    for i, lv in enumerate(levels):
        if floor is None:
            floor = lv
        floors.append(floor)
        floor, hit = step_floor(floor, lv)
        if hit:
            hits.append(i)
    runs = []
    for i in hits:
        if runs and i - runs[-1][-1] - 1 <= gap_max:
            runs[-1].append(i)
        else:
            runs.append([i])
    events = []
    for run in runs:
        dur = ((run[-1] - run[0]) * config.HOP + config.FRAME_N) / config.FS
        if dur < config.MIN_EVENT_S:
            continue
        events.append({"start": run[0], "frames": run,
                       "peak_db": max(levels[i] for i in run),
                       "floor_db": floors[run[0]]})
    return events
