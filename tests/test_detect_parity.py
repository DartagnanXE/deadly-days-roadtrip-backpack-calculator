"""Beschleunigte Erkennung (Runde 2, P1 + P2): gleiches Ergebnis wie der Stand davor.

Vergleicht rechner/ gegen den Snapshot tests/out/forschung/r2_alt/rechner_alt auf wenigen echten Bildern
(Floats exakt) und prueft die Bausteine Padded und BLAS-Faden-Deckel. Volle Paritaet auf allen Bildern:
tests/out/forschung/r2_detect_umsetzung_parity.py.
Aufruf (WSL, aus rechner/): python3 -m pytest -q tests/test_detect_parity.py
"""
import json
import os
import sys
import unittest

import numpy as np
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ALT_DIR = os.path.join(ROOT, 'tests', 'out', 'forschung', 'r2_alt')
sys.path.insert(0, ROOT)

from rechner import detect_items as DI  # noqa: E402
from rechner import lager_count as LC  # noqa: E402

AUTO = os.path.join(os.path.dirname(ROOT), 'analyse', 'auto')
IMAGES = ('ctl_a.png', 'ctl_s1_1.png')          # Rucksack + Lager mit Leiste (s1), Bild ohne Lagerspalte (a)
HAVE_DATA = os.path.isdir(os.path.join(ALT_DIR, 'rechner_alt')) and all(
    os.path.exists(os.path.join(AUTO, n)) for n in IMAGES)


def _plain(x):
    out = json.loads(json.dumps(x, default=lambda o: o.tolist() if hasattr(o, 'tolist') else str(o)))
    if isinstance(out, dict):
        out.pop('scrap_count', None)                  # r16: neues Zusatzfeld (Schrott oben rechts), nicht Teil der Paritaet
    return out


@unittest.skipUnless(HAVE_DATA, 'Snapshot oder Bilder aus analyse/auto fehlen')
class ParityTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, ALT_DIR)
        from rechner_alt import detect_items as alt
        from rechner_alt import lager_count as alt_lc
        alt_lc.DIGITS_FILE = LC.DIGITS_FILE
        cls.icons = os.path.abspath(DI.ICON_DIR)
        cls.imgs = {n: Image.open(os.path.join(AUTO, n)) for n in IMAGES}
        cls.old = {n: _plain(alt.detect(img, icon_dir=cls.icons)) for n, img in cls.imgs.items()}

    def test_same_result(self):
        for n, img in self.imgs.items():
            with self.subTest(bild=n):
                self.assertIsNotNone(self.old[n])
                self.assertEqual(_plain(DI.detect(img, icon_dir=self.icons)), self.old[n])

    def test_same_result_without_blas_cap(self):
        """Fallback ohne steuerbares OpenBLAS (einsum) liefert dasselbe Ergebnis."""
        orig = DI._openblas
        DI._openblas = lambda: None
        try:
            res = _plain(DI.detect(self.imgs['ctl_s1_1.png'], icon_dir=self.icons))
        finally:
            DI._openblas = orig
        self.assertEqual(res, self.old['ctl_s1_1.png'])

    def test_blas_threads_restored(self):
        lib = DI._openblas()
        if lib is None:
            self.skipTest('OpenBLAS von numpy nicht steuerbar')
        before = lib[0]()
        with DI._single_thread_product():
            self.assertEqual(lib[0](), 1)
            with DI._single_thread_product():
                self.assertEqual(lib[0](), 1)
            self.assertEqual(lib[0](), 1)
        self.assertEqual(lib[0](), before)


class PaddedTest(unittest.TestCase):
    def test_bitequal_to_ncc_at_incl_border_and_fallback(self):
        rng = np.random.default_rng(3)
        S = (rng.random((3 * DI.CELL, 4 * DI.CELL, 3)) * 255).astype(np.float32)
        _, temps = DI.load_templates()
        t = next(t for t in temps if t['w'] == 1 and t['h'] == 1)
        pad = DI.Padded(S)
        anchors = np.array([(c, r) for r in range(3) for c in range(4)], dtype=int)
        for offs in (None, np.tile(np.array([(-2, -2)]), (len(anchors), 1)),
                     np.tile(np.array([(2, 2)]), (len(anchors), 1))):
            with self.subTest(offs=None if offs is None else offs[0].tolist()):
                self.assertTrue(np.array_equal(pad.ncc(t, anchors, offs), DI._ncc_at(S, t, anchors, offs)))
        far = np.array([(9, 9)], dtype=int)                  # ausserhalb des Paddings -> Rueckfall auf _ncc_at
        self.assertTrue(np.array_equal(pad.ncc(t, far), DI._ncc_at(S, t, far)))


if __name__ == '__main__':
    unittest.main()
