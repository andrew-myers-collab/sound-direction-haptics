"""Shared test helpers. Scenes build once per run."""
import os
import shutil
import tempfile

from sounddir import config, synth
from sounddir.fft import fft, hann

_FILES = None
_DIR = None


def files():
    global _FILES
    if _FILES is None:
        _FILES = synth.build(7)
    return _FILES


def sample_dir():
    """Directory with the generated sample files."""
    global _DIR
    if _DIR is None:
        _DIR = tempfile.mkdtemp(prefix="sounddir-test-")
        synth.generate(_DIR, 7)
    return _DIR


def cleanup():
    if _DIR:
        shutil.rmtree(_DIR, ignore_errors=True)


def spectra(left, right, start=0, window=True):
    """FFT both channels of one frame. Return (lre, lim, rre, rim)."""
    n = config.FRAME_N
    w = hann(n) if window else [1.0] * n
    fl = [a * b for a, b in zip(left[start:start + n], w)]
    fr = [a * b for a, b in zip(right[start:start + n], w)]
    lre, lim = fft(fl)
    rre, rim = fft(fr)
    return lre, lim, rre, rim


def root():
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
