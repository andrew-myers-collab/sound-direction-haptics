import sys
import wave
from array import array

from . import config


class WavError(Exception):
    pass


def read_wav(path):
    """Read a 32 kHz 16-bit stereo WAV. Return (left, right) float lists."""
    try:
        with wave.open(path, "rb") as w:
            ch, width, rate = w.getnchannels(), w.getsampwidth(), w.getframerate()
            if ch != 2:
                raise WavError("%s: need 2 channels, found %d" % (path, ch))
            if width != 2:
                raise WavError("%s: need 16-bit PCM" % path)
            if rate != config.FS:
                raise WavError("%s: need %d Hz, found %d Hz" % (path, config.FS, rate))
            raw = w.readframes(w.getnframes())
    except (wave.Error, EOFError, OSError) as exc:
        raise WavError("%s: %s" % (path, exc))
    data = array("h")
    data.frombytes(raw[:len(raw) // 4 * 4])
    if sys.byteorder == "big":
        data.byteswap()
    left = [v / 32768.0 for v in data[0::2]]
    right = [v / 32768.0 for v in data[1::2]]
    return left, right


def write_wav(path, left, right):
    data = array("h", [0]) * (2 * len(left))
    for i in range(len(left)):
        data[2 * i] = _q(left[i])
        data[2 * i + 1] = _q(right[i])
    if sys.byteorder == "big":
        data.byteswap()
    with wave.open(path, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(config.FS)
        w.writeframes(data.tobytes())


def _q(x):
    return int(round(max(-1.0, min(1.0, x)) * 32767))
