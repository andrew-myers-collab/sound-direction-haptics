import math

_TW = {}


def hann(n):
    """Periodic Hann window of length n."""
    return [0.5 - 0.5 * math.cos(2.0 * math.pi * i / n) for i in range(n)]


def _twiddles(size):
    tw = _TW.get(size)
    if tw is None:
        half = size >> 1
        tw = ([math.cos(-2.0 * math.pi * k / size) for k in range(half)],
              [math.sin(-2.0 * math.pi * k / size) for k in range(half)])
        _TW[size] = tw
    return tw


def fft(x_re, x_im=None):
    """Radix-2 FFT. Return new (re, im) lists. Length must be a power of 2."""
    n = len(x_re)
    if n < 2 or n & (n - 1):
        raise ValueError("length must be a power of 2")
    re = [float(v) for v in x_re]
    im = [0.0] * n if x_im is None else [float(v) for v in x_im]
    j = 0
    for i in range(1, n):
        bit = n >> 1
        while j & bit:
            j ^= bit
            bit >>= 1
        j ^= bit
        if i < j:
            re[i], re[j] = re[j], re[i]
            im[i], im[j] = im[j], im[i]
    size = 2
    while size <= n:
        half = size >> 1
        wr, wi = _twiddles(size)
        for start in range(0, n, size):
            for k in range(half):
                a = start + k
                b = a + half
                tr = re[b] * wr[k] - im[b] * wi[k]
                ti = re[b] * wi[k] + im[b] * wr[k]
                re[b] = re[a] - tr
                im[b] = im[a] - ti
                re[a] += tr
                im[a] += ti
        size <<= 1
    return re, im
