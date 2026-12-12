"""Skalier-Modus (autocap.Transform): Umrechnung Spielbild <-> 1920x1080-Referenz und Mausziele zurueck.

Aufruf (WSL, aus rechner/): python3 -m pytest -q tests/test_scale.py
Volle Erkennungs-Paritaet auf allen Bildern: tests/out/forschung/r5_scale_parity.py.
"""
import glob
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

import numpy as np
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from rechner import autocap as AC  # noqa: E402
from rechner import server as S  # noqa: E402

AUTO = os.path.join(os.path.dirname(ROOT), 'analyse', 'auto')
IMAGES = sorted(glob.glob(os.path.join(AUTO, '*.png')))


class TransformTest(unittest.TestCase):
    def test_off_is_identity_like_before(self):
        """Modus aus: genau die alte Rechnung int(ox + x), auch bei anderer Aufloesung."""
        for w, h in ((1920, 1080), (2560, 1440), (1280, 720)):
            t = AC.Transform(w, h, 100, 50, 'aus')
            self.assertFalse(t.active)
            self.assertEqual(t.scale, (1.0, 1.0))
            self.assertEqual(t.to_screen(10.7, 20.2), (110, 70))

    def test_auto_reference_size_is_identity(self):
        t = AC.Transform(1920, 1080, 7, 9, 'auto')
        self.assertFalse(t.active)
        self.assertEqual(t.to_screen(342.6, 500), (349, 509))

    def test_back_projection_16_9(self):
        """Referenzpunkt -> Bildschirm mit s = Breite/1920 plus Fensterursprung."""
        cases = {(2560, 1440): 4 / 3, (3840, 2160): 2.0, (1280, 720): 2 / 3, (1600, 900): 5 / 6}
        for (w, h), s in cases.items():
            t = AC.Transform(w, h, 30, 40, 'auto')
            self.assertTrue(t.active)
            self.assertAlmostEqual(t.scale[0], s)
            self.assertAlmostEqual(t.scale[1], s)
            self.assertEqual(t.to_screen(0, 0), (30, 40))
            self.assertEqual(t.to_screen(1920, 1080), (30 + w, 40 + h))
            self.assertEqual(t.to_screen(960, 540), (30 + w // 2, 40 + h // 2))
            self.assertEqual(t.to_screen(300, 150), (round(30 + 300 * s), round(40 + 150 * s)))

    def test_1366x768_nearly_16_9(self):
        """1366x768 ist 683:384 (fast 16:9): ganzer Bereich, beide Achsen einzeln skaliert."""
        t = AC.Transform(1366, 768, 0, 0, 'auto')
        self.assertEqual(t.crop, (0, 0, 1366, 768))
        self.assertEqual(t.to_screen(1920, 1080), (1366, 768))

    def test_crop_16_10_and_21_9(self):
        self.assertEqual(AC.crop_16_9(1920, 1200), (0, 60, 1920, 1080))
        self.assertEqual(AC.crop_16_9(2560, 1600), (0, 80, 2560, 1440))
        self.assertEqual(AC.crop_16_9(3440, 1440), (440, 0, 2560, 1440))
        self.assertEqual(AC.crop_16_9(2560, 1080), (320, 0, 1920, 1080))
        t = AC.Transform(3440, 1440, 10, 0, 'auto')
        self.assertEqual(t.to_screen(0, 0), (450, 0))
        self.assertEqual(t.to_screen(1920, 1080), (10 + 440 + 2560, 1440))
        t = AC.Transform(1920, 1200, 0, 0, 'auto')            # 16:10 mit 1920 Breite: nur Zuschnitt, Faktor 1
        self.assertTrue(t.active)
        self.assertEqual(t.to_screen(5, 5), (5, 65))

    def test_to_ref_maps_marker_to_back_projected_point(self):
        """Ein Punkt im Spielbild landet im Referenzbild dort, wo to_screen ihn zurueckrechnet (Rundtrip)."""
        for w, h in ((2560, 1440), (3840, 2160), (1600, 900), (1280, 720), (3440, 1440), (1920, 1200)):
            t = AC.Transform(w, h, 0, 0, 'auto')
            ref = (700, 400)
            sx, sy = t.to_screen(*ref)
            shot = np.zeros((h, w, 3), np.uint8)
            r = 12
            shot[sy - r:sy + r, sx - r:sx + r] = 255
            img = np.asarray(t.to_ref(Image.fromarray(shot)).convert('L'), np.float32)
            self.assertEqual(img.shape, (1080, 1920))
            ys, xs = np.nonzero(img > 127)
            self.assertLessEqual(abs(xs.mean() - ref[0]), 1.0, (w, h))
            self.assertLessEqual(abs(ys.mean() - ref[1]), 1.0, (w, h))

    def test_to_ref_rejects_wrong_size(self):
        t = AC.Transform(2560, 1440, mode='auto')
        with self.assertRaises(ValueError):
            t.to_ref(Image.new('RGB', (1920, 1080)))

    def test_bars(self):
        arr = np.full((1200, 1920, 3), 90, np.uint8)
        crop = AC.crop_16_9(1920, 1200)
        self.assertFalse(AC.bars(arr, crop))
        arr[:60] = 0
        arr[1140:] = 0
        self.assertTrue(AC.bars(arr, crop))
        self.assertIsNone(AC.bars(np.zeros((1080, 1920, 3), np.uint8), AC.crop_16_9(1920, 1080)))

    def test_scale_info_hint_and_warning(self):
        self.assertEqual(AC.scale_info((1920, 1080), 'aus')['hint'], '')
        off = AC.scale_info((2560, 1440), 'aus')
        self.assertIn('2560×1440', off['hint'])
        self.assertIn('Skalier-Modus einschalten', off['hint'])
        on = AC.scale_info((2560, 1440), 'auto')
        self.assertEqual((on['hint'], on['warning'], on['tested'], on['factor']), ('', '', True, 1.3333))
        wide = AC.scale_info((3440, 1440), 'auto', has_bars=False)
        self.assertFalse(wide['tested'])
        self.assertIn('ungetestet', wide['warning'])
        self.assertEqual(wide['aspect'], '21:9')
        self.assertEqual(AC.scale_info((1920, 1200), 'auto')['aspect'], '16:10')

    def test_set_scale_mode_validates(self):
        with self.assertRaises(ValueError):
            AC.set_scale_mode('an')


@unittest.skipUnless(len(IMAGES) >= 150, 'Bilder aus analyse/auto fehlen')
class OffParityTest(unittest.TestCase):
    def test_reference_images_unchanged(self):
        """1920x1080: in beiden Modi bekommt die Erkennung exakt dasselbe Bild-Objekt (Paritaet auf allen Bildern)."""
        for p in IMAGES:
            with Image.open(p) as img:
                for mode in ('aus', 'auto'):
                    t = AC.Transform(img.width, img.height, 0, 0, mode)
                    self.assertIs(t.to_ref(img), img, (p, mode))


class ServerScaleTest(unittest.TestCase):
    def test_mode_persisted_and_in_state(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(S, 'PREFS_FILE', os.path.join(d, 'e.json')):
            app = S.App()
            try:
                self.assertEqual(app.state()['scale']['mode'], 'auto')       # Standard: umrechnen
                with self.assertRaises(ValueError):
                    app.set_scale_mode('an')
                app.set_scale_mode('aus')
                app.set_scale_mode('auto')
                self.assertEqual(AC.scale_mode(), 'auto')
                with open(os.path.join(d, 'e.json'), encoding='utf-8') as f:
                    self.assertEqual(json.load(f)['scale_mode'], 'auto')
                again = S.App()                                              # Neustart: Modus wieder da
                self.assertEqual(again.state()['scale']['mode'], 'auto')
                again.shutdown()
                app.set_scale_mode('aus')
            finally:
                AC.set_scale_mode('aus')
                app.shutdown()

    def test_broken_prefs_fall_back_to_default(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(S, 'PREFS_FILE', os.path.join(d, 'e.json')):
            with open(os.path.join(d, 'e.json'), 'w', encoding='utf-8') as f:
                f.write('{"scale_mode": "zoom"}')
            app = S.App()
            try:
                self.assertEqual(app.scale_mode, 'auto')
            finally:
                app.shutdown()


if __name__ == '__main__':
    unittest.main()
