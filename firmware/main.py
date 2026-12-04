# MicroPython 1.22+ firmware (ESP32-S3 or RP2040). Not tested on hardware.
# Copy to the board: main.py and the sounddir/ files
# __init__.py, config.py, fft.py, gcc.py, events.py, direction.py, haptics.py.
# Power: USB power bank only. The code writes no audio. It saves cal.json only.
import json
import time
from array import array

from machine import I2S, PWM, Pin

from sounddir import config, haptics
from sounddir.direction import analyze_frame, cal_from_results, classify_event
from sounddir.events import frame_level, step_floor
from sounddir.gcc import lag_window, speed_of_sound

try:
    from ulab import numpy as np  # fast FFT when the build has ulab
except ImportError:
    np = None

# Edit the pins for your board.
PIN_SCK, PIN_WS, PIN_SD = 4, 5, 6      # I2S clock, word select, data
PIN_LEFT_MOTOR, PIN_RIGHT_MOTOR = 10, 11  # gate of each logic-level MOSFET
PIN_BUTTON = 12                        # to ground, internal pull-up
SPACING_M = 0.15
TEMP_C = 20.0
HOP_MS = config.HOP * 1000 // config.FS  # 16 ms
GAP_FRAMES = int(config.GAP_S * config.FS / config.HOP)
CAL_FILE = "cal.json"


def ulab_fft(x):
    re, im = np.fft.fft(np.array(x))
    return re, im


def load_cal():
    try:
        with open(CAL_FILE) as fh:
            return float(json.load(fh)["offset_samples"])
    except (OSError, ValueError, KeyError):
        return 0.0


def save_cal(offset, conf):
    with open(CAL_FILE, "w") as fh:
        json.dump({"offset_samples": offset, "conf": conf, "spacing_m": SPACING_M}, fh)


def main():
    fft_fn = ulab_fft if np else None
    offset = load_cal()
    c = speed_of_sound(TEMP_C)
    lmax = lag_window(SPACING_M, TEMP_C)
    mics = I2S(0, sck=Pin(PIN_SCK), ws=Pin(PIN_WS), sd=Pin(PIN_SD), mode=I2S.RX,
               bits=32, format=I2S.STEREO, rate=config.FS, ibuf=8192)
    motors = {"left": PWM(Pin(PIN_LEFT_MOTOR), freq=1000, duty_u16=0),
              "right": PWM(Pin(PIN_RIGHT_MOTOR), freq=1000, duty_u16=0)}
    button = Pin(PIN_BUTTON, Pin.IN, Pin.PULL_UP)
    limiter = haptics.Limiter()
    buf = array("i", [0] * (2 * config.HOP))
    prev_l = [0.0] * config.HOP
    prev_r = [0.0] * config.HOP
    t0 = time.ticks_ms()
    floor = None
    results, gap, cued, start_floor, peak = [], 0, False, 0.0, -120.0
    on = []                 # (motor, start s, end s, duty)
    held_since = None
    cal_mode, cal_until = False, 0.0
    while True:
        mics.readinto(buf)  # one hop; blocks until the data arrives
        t_us = time.ticks_us()
        now = time.ticks_diff(time.ticks_ms(), t0) / 1000.0
        # Keep the top 16 bits of each 32-bit sample.
        cur_l = [(buf[2 * i] >> 16) / 32768.0 for i in range(config.HOP)]
        cur_r = [(buf[2 * i + 1] >> 16) / 32768.0 for i in range(config.HOP)]
        fl, fr = prev_l + cur_l, prev_r + cur_r
        prev_l, prev_r = cur_l, cur_r
        level = frame_level(fl, fr)
        if floor is None:
            floor = level
        at_floor = floor
        floor, hit = step_floor(floor, level)
        if hit:
            if not results:
                start_floor, peak = at_floor, level
            peak = max(peak, level)
            gap = 0
            results.append(analyze_frame(fl, fr, lmax, c, SPACING_M,
                                         0.0 if cal_mode else offset, fft_fn))
            good = sum(1 for x in results if x["ok"])
            if not cued and not cal_mode and good >= config.MIN_FRAMES:
                cued = True
                sec, angle, conf, code = classify_event(results)
                cue = haptics.make_cue({"t_s": now, "sector": sec,
                                        "peak_db": peak, "floor_db": start_floor})
                if cue is not None:
                    cue["t_s"] = now
                    if limiter.allow(cue):
                        d = cue["duty"]
                        on += [(m, a, b, d) for (m, a, b) in haptics.intervals(cue)]
        elif results:
            gap += 1
            if gap > GAP_FRAMES:
                if cal_mode:
                    got = cal_from_results(results)
                    if got:
                        save_cal(got[0], got[1])
                        offset = got[0]
                        on += [(m, now, now + 0.3, 1.0) for m in ("left", "right")]
                    cal_mode = False
                results, gap, cued = [], 0, False
        # Button held for 3 s: the next sound is a clap straight ahead.
        if button.value() == 0:
            if held_since is None:
                held_since = now
            elif now - held_since >= 3.0 and not cal_mode:
                cal_mode, cal_until = True, now + 10.0
        else:
            held_since = None
        if cal_mode and now > cal_until:
            cal_mode, results, gap, cued = False, [], 0, False
        on = [x for x in on if x[2] > now]
        for name, pwm in motors.items():
            duty = 0.0
            for (m, a, b, d) in on:
                if m == name and a <= now < b:
                    duty = d
            pwm.duty_u16(int(duty * 65535))
        if time.ticks_diff(time.ticks_us(), t_us) > HOP_MS * 1000:
            print("OVERRUN")


main()
