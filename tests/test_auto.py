"""Auto-Modus: Aenderungs-Tor auf dem Vorschaubild (240x135)."""
import os
import sys
import unittest

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from rechner import auto as A  # noqa: E402


class ChangedTest(unittest.TestCase):
    def setUp(self):
        rng = np.random.default_rng(1)
        self.base = rng.uniform(40, 120, (135, 240, 3)).astype(np.float32)

    def test_same_image_is_unchanged(self):
        self.assertFalse(A.changed(self.base, self.base.copy()))
        self.assertTrue(A.changed(None, self.base))

    def test_small_local_change_is_seen(self):
        # gedrehtes 1x1-Item: ~8x8 px im Vorschaubild, im Bildmittel weit unter DIFF_MIN
        cur = self.base.copy()
        cur[60:68, 100:108] += 60
        self.assertLess(float(np.abs(cur - self.base).mean()), A.DIFF_MIN)
        self.assertTrue(A.changed(self.base, cur))

    def test_tiny_noise_is_ignored(self):
        cur = self.base + 1.0                                   # leichtes Flackern ueberall
        self.assertFalse(A.changed(self.base, cur))


if __name__ == '__main__':
    unittest.main()
