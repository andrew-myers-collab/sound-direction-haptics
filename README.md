> **WARNING:** This is a hobby aid. It is not a medical device, not a hearing aid, and not an alarm. It can
> give the wrong direction or no signal, and it cannot tell front from back. Do not use it to decide when it
> is safe to cross a road or move near vehicles or machines. Keep listed smoke and CO alarms.

# sound-direction-haptics

[![ci](https://github.com/andrew-myers-collab/sound-direction-haptics/actions/workflows/ci.yml/badge.svg)](https://github.com/andrew-myers-collab/sound-direction-haptics/actions/workflows/ci.yml)

## Problem
A person with hearing loss on one side, or in both ears, often cannot tell where a sound comes from.
`sounddir` uses two microphones to estimate the direction of a sound from the time difference of arrival
(TDOA) and pulses a left or right vibration motor. Python code does the signal processing and is tested on
synthetic sound. A small MicroPython program runs the same core on a microcontroller. Standard library only.

## How it works
1. **TDOA.** A sound from the right reaches the right microphone first. The left channel is later by a
   lag of `l` samples.
2. **Events.** Per 32 ms frame (hop 16 ms, Hann window) the level is measured. A floor follows the
   quiet level. A frame 15 dB over the floor is an event frame. Runs of 0.05 s or more form an event.
3. **GCC-PHAT.** For each event frame the cross spectrum `G[k] = X_L[k] conj(X_R[k])` is kept for bins
   in 300 to 4000 Hz that are within 30 dB of the strongest bin. Each bin is scaled to unit length. The
   score `R[l]` is the mean of `Re(G/|G| e^(j 2 pi k l / N))` over those bins for lags up to
   `ceil(d / c x 32000) + 1`. A pure delay gives `R = 1.0` at that lag.
4. **Angle.** The peak lag is refined by a parabola. `angle = asin(c x (l / 32000) / d)` with
   `c = 331.3 + 0.606 T` m/s, spacing `d`, and 0 deg straight ahead, positive to the right.
5. **Sector.** The median angle of the accepted frames gives LEFT (<= -15 deg), CENTER, or RIGHT (>= 15 deg).

## Quick start
```
python -m unittest discover -s tests -t .
python -m sounddir demo
python -m sounddir generate samples-wav
python -m sounddir locate samples-wav/burst_r30.wav samples-wav/two_sources.wav --cues
```
Input is a 32 kHz, 16-bit, stereo WAV (left channel first). Options: `--spacing-m` (0.05 to 0.30,
default 0.15), `--temp-c` (default 20), `--cal FILE`, `--cues`, `--format text|json`, `-o OUT`.
Exit codes: `locate` 0 no event, 1 any event, 2 usage, WAV or calibration file error.

## Calibrate
Record a clap or burst from straight ahead, then measure the channel offset:
```
python -m sounddir calibrate c0.wav -o cal.json
python -m sounddir locate room.wav --cal cal.json
```
`cal.json` holds three numbers: `offset_samples`, `conf`, `spacing_m`. If `--spacing-m` is not given,
`locate` uses the spacing from the calibration file. Rule `CAL001` refuses a recording with fewer
than 3 accepted frames or an offset over 4 samples (exit 1, no file).

## Sample output
Real output of `python -m sounddir locate ... --cues` (`samples/locate_output.txt`):
```
two_sources.wav: LEFT -45.0 deg at 0.48 s (conf 1.00)
  cue 0.53 s left motor 3 x 120 ms duty 1.00
two_sources.wav: RIGHT +45.0 deg at 1.98 s (conf 1.00)
  cue 2.03 s right motor 3 x 120 ms duty 1.00
diffuse.wav: UNKNOWN at 0.98 s (DIR002)
quiet.wav: no event
```
`t` is the start of the first event frame. The cue time is that start plus 48 ms.

## Rules
| ID | Rule |
|---|---|
| EVT001 | Event: frames 15 dB over the floor, run of 0.05 s or more, gaps up to 0.1 s joined |
| DIR002 | Frame rejected: peak `R` under 0.3 (no common source, diffuse noise), or no usable bins |
| DIR003 | Frame rejected: `abs(sin)` over 1.05 (impossible delay: wrong spacing or swapped wires) |
| DIR005 | Frame rejected: another local maximum, 3+ lags away, at 0.8 x the peak or more (aliasing) |
| HAP001 | Cue: LEFT or RIGHT = that motor, 3 x 120 ms on / 120 ms off. CENTER = both, 2 x 250 ms. UNKNOWN = none |
| HAP002 | No new cue within 1 s of the last cue start. Each motor on at most 50 % of any 2 s window |
| CAL001 | Calibration refused: fewer than 3 accepted frames, or offset over 4 samples |
| PRV001 | No audio stored or sent. No network imports anywhere (checked by an AST test) |

An event with fewer than 3 accepted frames is UNKNOWN. Its code is the most common frame rejection
(ties: DIR002, DIR003, DIR005). If no frame was rejected, the code is `EVT001` (event too short).
Duty = 0.4 + 0.6 x clamp((peak level - floor - 15) / 25, 0, 1).

## Synthetic results
`python -m sounddir demo` writes 15 WAV files to `demo-out/`, calibrates, locates and compares.
Result of the last run (`samples/demo_output.txt`):
```
calibration: offset 2.0 samples (conf 1.00)
burst_l60.wav    LEFT -60.0  expected LEFT -60 +/-5  OK
burst_l30.wav    LEFT -30.0  expected LEFT -30 +/-5  OK
burst_c0.wav     CENTER +0.0  expected CENTER +0 +/-5  OK
burst_r30.wav    RIGHT +30.0  expected RIGHT +30 +/-5  OK
burst_r60.wav    RIGHT +60.0  expected RIGHT +60 +/-5  OK
clap_r45.wav     RIGHT +45.0  expected RIGHT +45 +/-6  OK
voice_l20.wav    LEFT -20.0  expected LEFT -20 +/-6  OK
noisy_r30.wav    RIGHT +30.1  expected RIGHT +30 +/-10  OK
echo_l40.wav     LEFT -40.0  expected LEFT -40 +/-10  OK
diffuse.wav      UNKNOWN DIR002  expected UNKNOWN DIR002  OK
tone3k_r30.wav   UNKNOWN DIR005  expected UNKNOWN DIR005  OK
two_sources.wav  LEFT -45.0, RIGHT +45.0  expected LEFT -45 +/-10, RIGHT +45 +/-10  OK
quiet.wav        no event  expected no event  OK
r30_off.wav      RIGHT +30.0  expected RIGHT +30 +/-5  OK
14 file(s): 14 OK, 0 mismatch
```
These results come from clean synthetic sound with exact delays, so they are the best case. Constants
were not tuned to pass. The 3 kHz tone is refused on purpose: with 0.15 m spacing the delay repeats
every 10.7 samples, so the direction has more than one answer (`DIR005`).
Levels are RMS dBFS. Noise is -60 dBFS per channel unless noted; sources are -20 dBFS.

## Privacy
The firmware keeps no audio. It reads a block, measures it, and drops it. The only file it writes is
`cal.json`. The Python tools write audio only when you run `generate`, and only synthetic sound.
No code imports `socket`, `network`, `bluetooth`, `urequests`, `urllib` or `http`.

## Firmware and wiring
`firmware/main.py` is for MicroPython 1.22+ on an ESP32-S3 or RP2040. Copy it with the core files
(`__init__.py`, `config.py`, `fft.py`, `gcc.py`, `events.py`, `direction.py`, `haptics.py`) in a
`sounddir/` folder. It has not run on hardware.
- Power: a USB power bank only.
- Microphones: two I2S MEMS microphones on one bus. Tie the L/R select pin of one low and the other high.
  The code reads `machine.I2S(mode=I2S.RX, bits=32, format=I2S.STEREO, rate=32000)` and keeps the top 16 bits.
- Motors: two 3 V coin motors. Each motor connects through a logic-level MOSFET, with a flyback diode
  across the motor. A GPIO drives the MOSFET gate with `machine.PWM` at 1 kHz.
- Button: one button to ground. Hold it for 3 s, then clap once straight ahead. The board saves `cal.json`.
- Speed: the code prints `OVERRUN` when one hop takes more than 16 ms. It uses `ulab.numpy.fft` when the
  firmware build has `ulab`, and the pure Python FFT if not. The pure Python FFT is slow and will likely overrun.
- The cue fires once 3 accepted frames exist, not at the end of the event.

## Human verification status
Not done. A person must do these before the repository becomes public.
- [ ] Bench: speaker at 1.5 m at -60, -30, 0, +30, +60 deg, 20 claps each. Record sector hits.
- [ ] Measure the real microphone spacing and channel offset. Check calibration in two rooms.
- [ ] Reverberant room and outdoors with wind. Count wrong-sector cues per 100 sounds.
- [ ] Firmware: no `OVERRUN` in 1 h with ulab. Note the speed without ulab.
- [ ] Motors felt as distinct left and right. Motor vibration does not trigger events. 4 h wear, no hot parts.

## Limits
- Front and back cannot be told apart. Two microphones give one lag, so a sound behind you reads as
  its mirror in front.
- One source at a time. Two sounds at once give one blended answer or no answer.
- Reverberant rooms add echoes and can move the lag. Echo in the sample set is only one weak reflection.
- Motor noise can reach the microphones. Keep the motors away from them.
- No elevation, no distance, no sound type, no alarm detection.
- Sample data has exact delays and white noise. Real microphones add gain and phase differences.
- Design choices where the source text was open: the calibration offset is a lag of +2 samples (left
  channel later); a "voice" harmonic is 3 dB below the one before it; sibling imports inside the core
  files are allowed, the core imports only `math` from outside the package.

## All data is synthetic
All sound files come from `sounddir generate` (seed 7). No recording of a real person, place or device is used.

## License
MIT. Copyright (c) 2026 Andrew Myers. See `LICENSE`.

## References
1. Knapp and Carter, IEEE Trans. ASSP 24(4):320-327, 1976, doi 10.1109/TASSP.1976.1162830: GCC-PHAT.
2. HyperPhysics (Georgia State Univ.): speed of sound in dry air, c = 331.3 + 0.606 T.
3. Aalto Univ., Introduction to Speech Processing, TDoA and DoA chapter: angle = asin(c tau / d).
4. ISO 9241-910:2011, framework for tactile and haptic interaction: terms used here.
5. MicroPython `machine.I2S` documentation: RX, STEREO, 32 bits, left channel first.
