import argparse
import json
import os
import sys

from . import config, haptics, synth
from .direction import calibrate, locate_events
from .wavio import WavError, read_wav


def _spacing(text):
    try:
        v = float(text)
    except ValueError:
        raise argparse.ArgumentTypeError("not a number: %s" % text)
    if not config.SPACING_MIN <= v <= config.SPACING_MAX:
        raise argparse.ArgumentTypeError(
            "spacing must be %.2f to %.2f m" % (config.SPACING_MIN, config.SPACING_MAX))
    return v


def _parser():
    p = argparse.ArgumentParser(prog="sounddir", description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    loc = sub.add_parser("locate", help="find the direction of sounds in WAV files")
    loc.add_argument("wav", nargs="+")
    loc.add_argument("--spacing-m", type=_spacing, default=None)
    loc.add_argument("--temp-c", type=float, default=20.0)
    loc.add_argument("--cal")
    loc.add_argument("--cues", action="store_true")
    loc.add_argument("--format", choices=("text", "json"), default="text")
    loc.add_argument("-o", "--out")
    cal = sub.add_parser("calibrate", help="measure the channel offset")
    cal.add_argument("wav")
    cal.add_argument("-o", "--out", required=True)
    cal.add_argument("--spacing-m", type=_spacing, default=config.SPACING_DEFAULT)
    cal.add_argument("--temp-c", type=float, default=20.0)
    gen = sub.add_parser("generate", help="write the synthetic sample files")
    gen.add_argument("dir")
    gen.add_argument("--seed", type=int, default=7)
    sub.add_parser("demo", help="generate, calibrate, locate and compare")
    return p


def _clean(ev):
    return {"t_s": round(ev["t_s"], 3), "sector": ev["sector"],
            "angle_deg": None if ev["angle_deg"] is None else round(ev["angle_deg"], 2),
            "conf": round(ev["conf"], 3), "code": ev["code"], "frames": ev["frames"]}


def _event_line(name, ev):
    if ev["sector"] == "UNKNOWN":
        return "%s: UNKNOWN at %.2f s (%s)" % (name, ev["t_s"], ev["code"])
    return "%s: %s %+.1f deg at %.2f s (conf %.2f)" % (
        name, ev["sector"], ev["angle_deg"], ev["t_s"], ev["conf"])


def _cue_line(cue):
    who = "both motors" if cue["motor"] == "both" else cue["motor"] + " motor"
    return "  cue %.2f s %s %d x %d ms duty %.2f" % (
        cue["t_s"], who, cue["count"], cue["on_ms"], cue["duty"])


def _load_cal(path):
    try:
        with open(path) as fh:
            d = json.load(fh)
        return float(d["offset_samples"]), float(d["spacing_m"])
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise WavError("calibration file %s: %s" % (path, exc))


def cmd_locate(a):
    offset, cal_spacing = 0.0, None
    try:
        if a.cal:
            offset, cal_spacing = _load_cal(a.cal)
        spacing = a.spacing_m or cal_spacing or config.SPACING_DEFAULT
        files = []
        for path in a.wav:
            left, right = read_wav(path)
            files.append((os.path.basename(path),
                          locate_events(left, right, spacing, a.temp_c, offset)))
    except WavError as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 2
    lines, jfiles, found = [], [], False
    for name, events in files:
        cues = haptics.schedule(events)[0] if a.cues else []
        entry = {"file": name, "events": [_clean(e) for e in events]}
        if a.cues:
            entry["cues"] = [{k: (round(v, 3) if isinstance(v, float) else v)
                              for k, v in c.items()} for c in cues]
        jfiles.append(entry)
        if not events:
            lines.append("%s: no event" % name)
        for ev in events:
            found = True
            lines.append(_event_line(name, ev))
            for cue in cues:
                if abs(cue["t_s"] - haptics.cue_time(ev["t_s"])) < 1e-9:
                    lines.append(_cue_line(cue))
    text = (json.dumps({"files": jfiles}, indent=1) if a.format == "json"
            else "\n".join(lines))
    if a.out:
        with open(a.out, "w", newline="\n") as fh:
            fh.write(text + "\n")
    else:
        print(text)
    return 1 if found else 0


def cmd_calibrate(a):
    try:
        left, right = read_wav(a.wav)
    except WavError as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 2
    cal = calibrate(left, right, a.spacing_m, a.temp_c)
    if cal is None:
        print("CAL001: no clear 0 degree sound found; no file written", file=sys.stderr)
        return 1
    out = {"offset_samples": round(cal["offset_samples"], 2),
           "conf": round(cal["conf"], 2), "spacing_m": a.spacing_m}
    with open(a.out, "w", newline="\n") as fh:
        json.dump(out, fh)
        fh.write("\n")
    print("offset %.2f samples (conf %.2f)" % (out["offset_samples"], out["conf"]))
    return 0


def cmd_generate(a):
    names = synth.generate(a.dir, a.seed)
    print("wrote %d WAV files and expected.json to %s" % (len(names), a.dir))
    return 0


def _fmt(ev, key_angle):
    if ev["sector"] == "UNKNOWN":
        return "UNKNOWN %s" % ev["code"]
    return "%s %+.1f" % (ev["sector"], ev[key_angle]) if ev[key_angle] is not None \
        else ev["sector"]


def _fmt_exp(ev):
    if ev["sector"] == "UNKNOWN":
        return "UNKNOWN %s" % ev["code"]
    return "%s %+d +/-%d" % (ev["sector"], ev["angle"], ev["tol"])


def _match(exp, got):
    if len(exp) != len(got):
        return False
    for e, g in zip(exp, got):
        if e["sector"] != g["sector"]:
            return False
        if e["sector"] == "UNKNOWN":
            if e["code"] != g["code"]:
                return False
        elif abs(g["angle_deg"] - e["angle"]) > e["tol"]:
            return False
    return True


def cmd_demo(_a):
    out = "demo-out"
    synth.generate(out)
    left, right = read_wav(os.path.join(out, "cal_c0.wav"))
    cal = calibrate(left, right, synth.SPACING, synth.TEMP_C)
    if cal is None:
        print("calibration: CAL001 refused")
        return 1
    print("calibration: offset %.1f samples (conf %.2f)" % (cal["offset_samples"], cal["conf"]))
    ok = bad = 0
    for name, exp in synth.EXPECTED.items():
        left, right = read_wav(os.path.join(out, name))
        off = cal["offset_samples"] if exp["cal"] else 0.0
        got = locate_events(left, right, synth.SPACING, synth.TEMP_C, off)
        good = _match(exp["events"], got)
        ok += good
        bad += not good
        gtxt = ", ".join(_fmt(g, "angle_deg") for g in got) or "no event"
        etxt = ", ".join(_fmt_exp(e) for e in exp["events"]) or "no event"
        print("%-16s %s  expected %s  %s" % (name, gtxt, etxt, "OK" if good else "MISMATCH"))
    print("%d file(s): %d OK, %d mismatch" % (ok + bad, ok, bad))
    return 0 if bad == 0 else 1


def main(argv=None):
    a = _parser().parse_args(argv)
    return {"locate": cmd_locate, "calibrate": cmd_calibrate,
            "generate": cmd_generate, "demo": cmd_demo}[a.cmd](a)
