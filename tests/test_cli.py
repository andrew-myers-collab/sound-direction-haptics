import ast
import contextlib
import io
import json
import os
import re
import tempfile
import unittest

from sounddir import cli, synth
from sounddir.direction import locate_events
from sounddir.wavio import read_wav
from tests import common

ROOT = common.root()
CORE = ("fft.py", "gcc.py", "events.py", "direction.py", "haptics.py", "config.py")


def tearDownModule():
    common.cleanup()


def run(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = cli.main(list(argv))
        except SystemExit as exc:
            code = exc.code
    return code, out.getvalue(), err.getvalue()


def sp(name):
    return os.path.join(common.sample_dir(), name)


def imports_of(path):
    with open(path, encoding="utf-8") as fh:
        tree = ast.parse(fh.read())
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found += [(a.name, 0) for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            found.append((node.module or "", node.level))
    return found


def read_text(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


class Samples(unittest.TestCase):
    def test_expected_table_for_14_files(self):
        self.assertEqual(len(synth.EXPECTED), 14)
        for name, exp in synth.EXPECTED.items():
            left, right = read_wav(sp(name))
            off = 0.0
            if exp["cal"]:
                off = 2.0
            got = locate_events(left, right, synth.SPACING, synth.TEMP_C, off)
            self.assertTrue(cli._match(exp["events"], got), name)

    def test_committed_expected_json_matches(self):
        with open(sp("expected.json")) as fh:
            made = json.load(fh)
        with open(os.path.join(ROOT, "samples", "expected.json")) as fh:
            kept = json.load(fh)
        self.assertEqual(made, kept)

    def test_same_seed_same_files(self):
        a, b = synth.build(7), synth.build(7)
        self.assertEqual(a["burst_r30.wav"], b["burst_r30.wav"])
        self.assertNotEqual(a["burst_r30.wav"], synth.build(8)["burst_r30.wav"])
        self.assertEqual(sorted(a), sorted(list(synth.EXPECTED) + ["cal_c0.wav"]))


class Cli(unittest.TestCase):
    def test_locate_exit_codes(self):
        self.assertEqual(run("locate", sp("quiet.wav"))[0], 0)
        self.assertEqual(run("locate", sp("burst_r30.wav"))[0], 1)
        self.assertEqual(run("locate", sp("missing.wav"))[0], 2)
        self.assertEqual(run("locate", sp("expected.json"))[0], 2)
        self.assertEqual(run("locate", sp("burst_r30.wav"), "--spacing-m", "0.5")[0], 2)
        self.assertEqual(run("locate", sp("burst_r30.wav"), "--cal", sp("nope.json"))[0], 2)

    def test_calibrate_exit_codes(self):
        d = tempfile.mkdtemp()
        out = os.path.join(d, "cal.json")
        try:
            self.assertEqual(run("calibrate", sp("cal_c0.wav"), "-o", out)[0], 0)
            self.assertEqual(run("calibrate", sp("diffuse.wav"), "-o", out + "2")[0], 1)
            self.assertFalse(os.path.exists(out + "2"))
            self.assertEqual(run("calibrate", sp("none.wav"), "-o", out)[0], 2)
        finally:
            for f in os.listdir(d):
                os.remove(os.path.join(d, f))
            os.rmdir(d)

    def test_text_format(self):
        code, out, _ = run("locate", sp("burst_r30.wav"), sp("diffuse.wav"), sp("quiet.wav"))
        self.assertEqual(code, 1)
        lines = out.splitlines()
        self.assertTrue(re.fullmatch(
            r"burst_r30\.wav: RIGHT \+\d+\.\d deg at \d\.\d\d s \(conf \d\.\d\d\)", lines[0]), lines[0])
        self.assertTrue(re.fullmatch(r"diffuse\.wav: UNKNOWN at \d\.\d\d s \(DIR002\)", lines[1]))
        self.assertEqual(lines[2], "quiet.wav: no event")

    def test_json_keys(self):
        _, out, _ = run("locate", sp("two_sources.wav"), sp("diffuse.wav"), "--format", "json")
        data = json.loads(out)
        self.assertEqual(list(data), ["files"])
        self.assertEqual(data["files"][0]["file"], "two_sources.wav")
        for f in data["files"]:
            for ev in f["events"]:
                self.assertEqual(sorted(ev), sorted(["t_s", "sector", "angle_deg", "conf", "code", "frames"]))
        self.assertIsNone(data["files"][1]["events"][0]["angle_deg"])
        self.assertEqual(data["files"][1]["events"][0]["code"], "DIR002")

    def test_cal_round_trip(self):
        d = tempfile.mkdtemp()
        cal, res = os.path.join(d, "cal.json"), os.path.join(d, "out.json")
        try:
            run("calibrate", sp("cal_c0.wav"), "-o", cal)
            with open(cal) as fh:
                data = json.load(fh)
            self.assertEqual(sorted(data), ["conf", "offset_samples", "spacing_m"])
            self.assertAlmostEqual(data["offset_samples"], 2.0, delta=0.2)
            run("locate", sp("r30_off.wav"), "--cal", cal, "--format", "json", "-o", res)
            with open(res) as fh:
                ev = json.load(fh)["files"][0]["events"][0]
            self.assertEqual(ev["sector"], "RIGHT")
            self.assertAlmostEqual(ev["angle_deg"], 30.0, delta=5.0)
            # without the offset the angle is wrong
            _, out, _ = run("locate", sp("r30_off.wav"), "--format", "json")
            self.assertGreater(json.loads(out)["files"][0]["events"][0]["angle_deg"], 36.0)
        finally:
            for f in os.listdir(d):
                os.remove(os.path.join(d, f))
            os.rmdir(d)

    def test_cues_lines(self):
        _, out, _ = run("locate", sp("two_sources.wav"), sp("diffuse.wav"), "--cues")
        cues = [x for x in out.splitlines() if x.startswith("  cue ")]
        self.assertEqual(len(cues), 2)  # diffuse.wav (UNKNOWN) gives no cue
        self.assertTrue(re.fullmatch(r"  cue \d\.\d\d s left motor 3 x 120 ms duty \d\.\d\d", cues[0]), cues[0])
        self.assertIn("right motor 3 x 120 ms", cues[1])
        _, plain, _ = run("locate", sp("two_sources.wav"))
        self.assertNotIn("  cue ", plain)

    def test_generate_command(self):
        d = tempfile.mkdtemp()
        try:
            code, out, _ = run("generate", os.path.join(d, "g"), "--seed", "3")
            self.assertEqual(code, 0)
            self.assertEqual(len(os.listdir(os.path.join(d, "g"))), 16)
        finally:
            import shutil
            shutil.rmtree(d, ignore_errors=True)


class Portability(unittest.TestCase):
    def test_core_imports_only_math(self):
        pkg = os.path.join(ROOT, "sounddir")
        for name in CORE:
            for mod, level in imports_of(os.path.join(pkg, name)):
                if level:  # sibling core module
                    ok = (mod or "").split(".")[0] in ("", "config", "fft", "gcc", "events")
                    self.assertTrue(ok, (name, mod))
                else:
                    self.assertEqual(mod, "math", (name, mod))

    def test_prv001_no_network_imports(self):
        banned = {"socket", "network", "bluetooth", "urequests", "urllib", "http"}
        count = 0
        for base, _, names in os.walk(ROOT):
            if ".git" in base or "demo-out" in base:
                continue
            for n in names:
                if n.endswith(".py"):
                    count += 1
                    for mod, _lvl in imports_of(os.path.join(base, n)):
                        self.assertNotIn(mod.split(".")[0], banned, os.path.join(base, n))
        self.assertGreater(count, 10)

    def test_readme_warning_and_no_claims(self):
        text = read_text(os.path.join(ROOT, "README.md"))
        warning = ("> **WARNING:** This is a hobby aid. It is not a medical device, not a hearing aid, "
                   "and not an alarm. It can\n> give the wrong direction or no signal, and it cannot "
                   "tell front from back. Do not use it to decide when it\n> is safe to cross a road "
                   "or move near vehicles or machines. Keep listed smoke and CO alarms.")
        flat = lambda s: re.sub(r"\s+", " ", s.replace("> ", " "))
        self.assertTrue(flat(text).startswith(flat(warning)))
        rest = flat(text)[len(flat(warning)):].lower()
        for phrase in ("hearing aid", "medical", "certified", "compliant", "approved",
                       "guaranteed", "never misses"):
            self.assertNotIn(phrase, rest)

    def test_no_mains_in_docs_or_firmware(self):
        for rel in ("README.md", os.path.join("firmware", "main.py")):
            self.assertIsNone(re.search(r"\bmains\b", read_text(os.path.join(ROOT, rel)), re.I), rel)

    def test_firmware_uses_core_and_saves_no_audio(self):
        text = read_text(os.path.join(ROOT, "firmware", "main.py"))
        for needle in ("analyze_frame", "classify_event", "OVERRUN", "cal.json"):
            self.assertIn(needle, text)
        self.assertNotRegex(text, r"open\([^)]*\.(wav|raw|pcm)")
