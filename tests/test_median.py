"""The listener's drums-versus-held-notes split with the quicker median (a sorting network), against np.median as
it was worked out before: the results must be exactly the same."""
import unittest
from collections import deque

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view

from lightdesk.sensing import Separator, SlidingMedian, median_network, median_of


class OldSeparator:
    """sensing.Separator up to 18 Oct 2026."""

    def __init__(self, time_frames: int = 9, freq_bins: int = 17):
        self.history: deque = deque(maxlen=time_frames)
        self.k = freq_bins

    def __call__(self, spec):
        self.history.append(spec)
        harmonic = np.median(np.asarray(self.history), axis=0)
        half = self.k // 2
        padded = np.pad(spec, half, mode="edge")
        percussive = np.median(sliding_window_view(padded, self.k), axis=1)
        p2, h2 = percussive ** 2, harmonic ** 2
        mask = p2 / (p2 + h2 + 1e-12)
        power = spec ** 2
        return power * mask, power * (1.0 - mask)


class Median(unittest.TestCase):
    def test_network_is_np_median(self):
        rng = np.random.default_rng(1)
        for n in (1, 3, 5, 7, 9, 11, 15, 17, 21, 25):
            steps = median_network(n)
            for k in range(100):
                # Ties (whole numbers), zeros, and ordinary values.
                m = rng.integers(0, 4, (n, 64)).astype(float) if k % 3 == 0 else rng.standard_normal((n, 64))
                np.testing.assert_array_equal(median_of(list(m), steps), np.median(m, axis=0), err_msg=str(n))

    def test_sliding_median_is_np_median(self):
        """Every window of k neighbours at once, sharing the sorting between neighbouring windows."""
        rng = np.random.default_rng(3)
        for k in (3, 5, 9, 17, 33):
            med = SlidingMedian(k)
            for t in range(150):
                n = int(rng.integers(1, 400))
                x = rng.integers(0, 4, n).astype(float) if t % 2 else rng.standard_normal(n)
                padded = np.pad(x, k // 2, mode="edge")
                np.testing.assert_array_equal(med(padded, n), np.median(sliding_window_view(padded, k), axis=1),
                                              err_msg=f"k {k}, n {n}")

    def test_separator_same_as_before(self):
        rng = np.random.default_rng(2)
        old, new = OldSeparator(), Separator()
        freqs = np.fft.rfftfreq(4096, 1 / 48000)
        for f in range(400):
            # Spectra like music: a falling slope, a few held peaks, a hit now and then, and the odd silent frame.
            spec = 1 / (1 + freqs / 200) * rng.uniform(0.5, 1.5, len(freqs))
            spec[[100, 200, 300]] += 5
            if f % 8 == 0:
                spec += rng.uniform(0, 2)
            if f % 50 == 7:
                spec[:] = 0
            a, b = old(spec), new(spec)
            np.testing.assert_array_equal(a[0], b[0])
            np.testing.assert_array_equal(a[1], b[1])


if __name__ == "__main__":
    unittest.main()
