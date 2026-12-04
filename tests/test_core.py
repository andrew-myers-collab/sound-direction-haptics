import math
import os
import random
import tempfile
import unittest
import wave

from sounddir import config, haptics, synth
from sounddir.direction import (analyze_frame, calibrate, classify_event,
                                locate_events, median, sector)
from sounddir.events import find_events, frame_level, step_floor
from sounddir.fft import fft, hann
from sounddir.gcc import (gcc_phat, lag_to_angle, lag_window, parabolic,
                          peak_lag, speed_of_sound)
from sounddir.wavio import WavError, read_wav, write_wav
from tests import common

N = config.FRAME_N
SP = synth.SPACING


def tearDownModule():
    common.cleanup()


def _res(ok=True, code=None, r=0.9, angle=10.0, lag=1.0):
    return {"ok": ok, "code": code, "r": r, "lag": lag, "angle": angle}


def _unit_spectra(delay_of_k, mag_of_k=None):
    """Spectra whose cross phase for bin k equals a delay of delay_of_k(k)."""
    lre, lim, rre, rim = [0.0] * N, [0.0] * N, [0.0] * N, [0.0] * N
    for k in range(N // 2 + 1):
        m = 1.0 if mag_of_k is None else mag_of_k(k)
        ph = -2.0 * math.pi * k * delay_of_k(k) / N
        lre[k], lim[k] = m * math.cos(ph), m * math.sin(ph)
        rre[k] = 1.0
    return lre, lim, rre, rim


class FftAndEvents(unittest.TestCase):
    def test_fft_equals_direct_dft(self):
        rng = random.Random(1)
        x = [rng.uniform(-1, 1) for _ in range(32)]
        re, im = fft(x)
        for k in range(32):
            dr = sum(x[t] * math.cos(2 * math.pi * k * t / 32) for t in range(32))
            di = -sum(x[t] * math.sin(2 * math.pi * k * t / 32) for t in range(32))
            self.assertAlmostEqual(re[k], dr, places=9)
            self.assertAlmostEqual(im[k], di, places=9)

    def test_hann_window(self):
        w = hann(N)
        self.assertEqual(len(w), N)
        self.assertAlmostEqual(w[0], 0.0)
        self.assertAlmostEqual(w[N // 2], 1.0)
        self.assertAlmostEqual(sum(w), N / 2)
        self.assertAlmostEqual(w[100], w[N - 100])

    def test_floor_rules(self):
        self.assertEqual(step_floor(-50.0, -55.0), (-55.0, False))
        fl, hit = step_floor(-50.0, -40.0)
        self.assertFalse(hit)
        self.assertAlmostEqual(fl, -50.0 + 0.01 * 10.0)
        self.assertEqual(step_floor(-50.0, -35.0), (-50.0, True))  # event: no update
        lv = [-60.0, -60.0] + [-30.0] * 3 + [-60.0] * 3
        ev = find_events(lv)
        self.assertEqual(ev[0]["floor_db"], -60.0)  # floor started at frame 0

    def test_evt001_bridge_and_minimum(self):
        def run(idx, total=60):
            lv = [-60.0] * total
            for i in idx:
                lv[i] = -30.0
            return find_events(lv)
        self.assertEqual(len(run([10, 11, 12, 19])), 1)       # gap of 6 frames: bridged
        self.assertEqual(len(run([10, 11, 12, 20, 21, 22])), 2)  # gap of 7 frames: split
        self.assertEqual(len(run([10, 11])), 0)               # 0.048 s: too short
        self.assertEqual(len(run([10, 11, 12])), 1)
        self.assertEqual(run([10, 11, 12, 19])[0]["frames"], [10, 11, 12, 19])

    def test_full_scale_sine_level(self):
        x = [math.sin(2 * math.pi * 1000 * i / config.FS) for i in range(N)]
        self.assertAlmostEqual(frame_level(x, x), 0.0, delta=0.05)

    def test_wav_reader_rejects_bad_format(self):
        d = tempfile.mkdtemp()
        try:
            for name, ch, rate in (("mono.wav", 1, 32000), ("cd.wav", 2, 44100)):
                p = os.path.join(d, name)
                with wave.open(p, "wb") as w:
                    w.setnchannels(ch)
                    w.setsampwidth(2)
                    w.setframerate(rate)
                    w.writeframes(b"\0\0" * ch * 100)
                with self.assertRaises(WavError):
                    read_wav(p)
            p = os.path.join(d, "ok.wav")
            write_wav(p, [0.5, -0.5, 0.25], [0.0, 0.1, -0.1])
            left, right = read_wav(p)
            self.assertAlmostEqual(left[0], 0.5, places=3)
            self.assertAlmostEqual(right[2], -0.1, places=3)
        finally:
            for f in os.listdir(d):
                os.remove(os.path.join(d, f))
            os.rmdir(d)


class GccAndAngle(unittest.TestCase):
    def test_integer_delay_gives_unit_peak(self):
        rng = random.Random(2)
        v = [rng.gauss(0, 1) for _ in range(N)]
        shifted = [v[(t - 5) % N] for t in range(N)]  # left later by 5
        lre, lim = fft(shifted)
        rre, rim = fft(v)
        r, k = gcc_phat(lre, lim, rre, rim, 15)
        self.assertGreater(k, 0)
        self.assertAlmostEqual(r[5 + 15], 1.0, places=9)
        self.assertEqual(max(range(len(r)), key=lambda i: r[i]), 20)

    def test_fractional_delay_within_015(self):
        rng = random.Random(3)
        x = [rng.gauss(0, 1) for _ in range(4096)]
        late = synth.delay(x, 2.4)[:4096]
        lre, lim, rre, rim = common.spectra(late, x, 2000)
        r, _ = gcc_phat(lre, lim, rre, rim, 15)
        lag, _, _ = peak_lag(r, 15)
        self.assertAlmostEqual(lag, 2.4, delta=0.15)

    def test_parabolic_formula(self):
        self.assertAlmostEqual(parabolic(0.5, 1.0, 0.8), 0.5 * (0.5 - 0.8) / (0.5 - 2.0 + 0.8))
        self.assertAlmostEqual(parabolic(0.6, 1.0, 0.6), 0.0)
        self.assertEqual(parabolic(1.0, 1.0, 1.0), 0.0)
        lag, i0, val = peak_lag([0.1, 0.5, 1.0, 0.8, 0.1], 2)
        self.assertEqual(i0, 2)
        self.assertAlmostEqual(lag, 0.5 * (0.5 - 0.8) / (0.5 - 2.0 + 0.8))

    def test_edge_peak_not_refined(self):
        lag, i0, _ = peak_lag([0.9, 0.5, 0.2, 0.1, 0.0], 2)
        self.assertEqual((lag, i0), (-2.0, 0))
        lag, i0, _ = peak_lag([0.0, 0.1, 0.2, 0.5, 0.9], 2)
        self.assertEqual((lag, i0), (2.0, 4))

    def test_lag_window(self):
        self.assertEqual(lag_window(0.15), 15)
        self.assertEqual(lag_window(0.05), 6)

    def test_speed_of_sound(self):
        self.assertAlmostEqual(speed_of_sound(0), 331.3)
        self.assertAlmostEqual(speed_of_sound(20), 343.42)

    def test_right_source_gives_positive_angle(self):
        left, right = common.files()["burst_r30.wav"]
        c = speed_of_sound(20)
        res = analyze_frame(left[33000:33000 + N], right[33000:33000 + N], 15, c, SP)
        self.assertTrue(res["ok"])
        self.assertGreater(res["lag"], 0)
        self.assertGreater(res["angle"], 0)

    def test_left_source_gives_negative_angle(self):
        left, right = common.files()["burst_l30.wav"]
        res = analyze_frame(left[33000:33000 + N], right[33000:33000 + N], 15,
                            speed_of_sound(20), SP)
        self.assertLess(res["angle"], 0)

    def test_asin_clamp(self):
        angle, s = lag_to_angle(40.0, speed_of_sound(20), SP)
        self.assertEqual(angle, 90.0)
        self.assertGreater(s, 1.0)
        self.assertEqual(lag_to_angle(-40.0, speed_of_sound(20), SP)[0], -90.0)
        self.assertAlmostEqual(lag_to_angle(0.0, speed_of_sound(20), SP)[0], 0.0)

    def test_band_mask(self):
        # Bins below 300 Hz carry another delay. Only the band may count.
        spec = _unit_spectra(lambda k: 3.0 if 10 <= k <= 128 else -7.0)
        r, k = gcc_phat(*spec, 15)
        self.assertEqual(k, 119)  # bins 10..128 (312.5 Hz to 4000 Hz)
        self.assertAlmostEqual(r[3 + 15], 1.0, places=9)

    def test_magnitude_mask(self):
        weak = set(range(40, 60))
        spec = _unit_spectra(lambda k: -6.0 if k in weak else 3.0,
                             lambda k: 1e-4 if k in weak else 1.0)
        r, k = gcc_phat(*spec, 15)
        self.assertEqual(k, 119 - 20)
        self.assertAlmostEqual(r[3 + 15], 1.0, places=9)

    def test_no_used_bins_gives_dir002(self):
        z = [0.0] * N
        self.assertEqual(gcc_phat(z, z, z, z, 15), ([], 0))
        res = analyze_frame(z, z, 15, speed_of_sound(20), SP)
        self.assertFalse(res["ok"])
        self.assertEqual(res["code"], "DIR002")


class RejectionsAndEvents(unittest.TestCase):
    def test_dir002_on_uncorrelated_noise(self):
        rng = random.Random(5)
        for _ in range(20):
            fl = [rng.gauss(0, 0.1) for _ in range(N)]
            fr = [rng.gauss(0, 0.1) for _ in range(N)]
            res = analyze_frame(fl, fr, 15, speed_of_sound(20), SP)
            self.assertEqual(res["code"], "DIR002")
            self.assertLess(res["r"], config.CONF_MIN)

    def test_dir003_with_spacing_too_small(self):
        left, right = common.files()["burst_r30.wav"]
        ev = locate_events(left, right, 0.05)[0]
        self.assertEqual((ev["sector"], ev["code"]), ("UNKNOWN", "DIR003"))

    def test_dir005_on_3khz_tone(self):
        left, right = common.files()["tone3k_r30.wav"]
        ev = locate_events(left, right, SP)[0]
        self.assertEqual((ev["sector"], ev["code"]), ("UNKNOWN", "DIR005"))
        self.assertIsNone(ev["angle_deg"])

    def test_median_angle_and_conf(self):
        res = [_res(angle=a, r=r) for a, r in
               ((10.0, 0.9), (12.0, 0.8), (50.0, 0.7), (11.0, 0.95), (13.0, 0.6))]
        sec, angle, conf, code = classify_event(res)
        self.assertEqual((sec, angle, conf, code), ("CENTER", 12.0, 0.8, None))
        self.assertEqual(median([1.0, 2.0, 3.0, 4.0]), 2.5)

    def test_min_frames(self):
        two = [_res(), _res(), _res(ok=False, code="DIR002", angle=None)]
        self.assertEqual(classify_event(two)[0], "UNKNOWN")
        three = [_res(), _res(), _res()]
        self.assertEqual(classify_event(three)[0], "CENTER")
        self.assertEqual(classify_event([_res(), _res()])[3], "EVT001")

    def test_unknown_code_tie_order(self):
        def bad(code):
            return _res(ok=False, code=code, angle=None)
        self.assertEqual(classify_event([bad("DIR005"), bad("DIR003"), bad("DIR002")])[3], "DIR002")
        self.assertEqual(classify_event([bad("DIR005"), bad("DIR003")])[3], "DIR003")
        self.assertEqual(classify_event([bad("DIR005"), bad("DIR005"), bad("DIR003")])[3], "DIR005")

    def test_sector_edges(self):
        self.assertEqual(sector(-15.0), "LEFT")
        self.assertEqual(sector(-14.99), "CENTER")
        self.assertEqual(sector(14.99), "CENTER")
        self.assertEqual(sector(15.0), "RIGHT")
        self.assertEqual(sector(0.0), "CENTER")

    def test_two_events_separate(self):
        left, right = common.files()["two_sources.wav"]
        evs = locate_events(left, right, SP)
        self.assertEqual([e["sector"] for e in evs], ["LEFT", "RIGHT"])
        self.assertLess(evs[0]["t_s"], 1.0)
        self.assertGreater(evs[1]["t_s"], 1.5)


class HapticsAndCal(unittest.TestCase):
    def _ev(self, sec, t=1.0, peak=-20.0, floor=-60.0):
        return {"t_s": t, "sector": sec, "peak_db": peak, "floor_db": floor}

    def test_hap001_patterns(self):
        left = haptics.make_cue(self._ev("LEFT"))
        self.assertEqual((left["motor"], left["count"], left["on_ms"], left["off_ms"]),
                         ("left", 3, 120, 120))
        right = haptics.make_cue(self._ev("RIGHT"))
        self.assertEqual((right["motor"], right["count"]), ("right", 3))
        mid = haptics.make_cue(self._ev("CENTER"))
        self.assertEqual((mid["motor"], mid["count"], mid["on_ms"], mid["off_ms"]),
                         ("both", 2, 250, 250))
        self.assertIsNone(haptics.make_cue(self._ev("UNKNOWN")))
        self.assertAlmostEqual(left["t_s"], 1.0 + 3 * 512 / 32000)
        self.assertEqual(len(haptics.intervals(left)), 3)
        self.assertEqual(len(haptics.intervals(mid)), 4)
        self.assertAlmostEqual(haptics.intervals(left)[1][1] - haptics.intervals(left)[0][1], 0.24)

    def test_duty_bounds(self):
        self.assertAlmostEqual(haptics.duty(-45.0, -60.0), 0.4)   # exactly EVENT_DB above
        self.assertAlmostEqual(haptics.duty(-20.0, -60.0), 1.0)   # 40 dB above
        self.assertAlmostEqual(haptics.duty(0.0, -60.0), 1.0)     # clamped
        self.assertAlmostEqual(haptics.duty(-60.0, -60.0), 0.4)   # clamped
        self.assertAlmostEqual(haptics.duty(-32.5, -60.0), 0.7)

    def test_hap002_holdoff(self):
        evs = [self._ev("LEFT", 1.0), self._ev("RIGHT", 1.5), self._ev("LEFT", 2.1)]
        cues, dropped = haptics.schedule(evs)
        self.assertEqual(len(cues), 2)
        self.assertEqual([c["sector"] for c in cues], ["LEFT", "LEFT"])
        self.assertEqual(dropped[0]["code"], "HAP002")

    def test_hap002_motor_window(self):
        lim = haptics.Limiter(holdoff_s=0.0)
        cues = [haptics.make_cue(self._ev("CENTER", t)) for t in (-0.048, 0.752, 1.552)]
        self.assertTrue(lim.allow(cues[0]))
        self.assertTrue(lim.allow(cues[1]))   # 1.0 s on in 2 s: exactly 50 %
        self.assertFalse(lim.allow(cues[2]))  # would pass 50 %

    def test_cal001_accepts_cal_file(self):
        left, right = common.files()["cal_c0.wav"]
        cal = calibrate(left, right, SP)
        self.assertIsNotNone(cal)
        self.assertAlmostEqual(cal["offset_samples"], 2.0, delta=0.2)
        self.assertGreater(cal["conf"], 0.5)

    def test_cal001_refuses_diffuse(self):
        left, right = common.files()["diffuse.wav"]
        self.assertIsNone(calibrate(left, right, SP))
        left, right = common.files()["quiet.wav"]
        self.assertIsNone(calibrate(left, right, SP))
        left, right = common.files()["burst_r60.wav"]  # lag of 12 samples
        self.assertIsNone(calibrate(left, right, SP))
