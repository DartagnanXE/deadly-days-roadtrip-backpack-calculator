"""Koop-Erkennung: GIF-Einzelbilder der Steam-Seite und synthetisches 14x12-Feld mit Koop-Umriss.
Ein echtes 1920x1080-Koop-Bild fehlt noch (NEEDS_REVIEW)."""
import os
import sys
import unittest

import numpy as np
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from rechner import detect_grid as G  # noqa: E402
import synth  # noqa: E402

BILDER = os.path.join(HERE, 'out', 'forschung', 'r6_koop_bilder')
SHOT = os.path.join(os.path.dirname(os.path.dirname(HERE)), 'analyse', 'spielfeld.png')
BLUE, GREEN = (83, 147, 181), (85, 187, 102)


def coop_overlay(img, truth, split=7):
    """Koop-Umriss auf ein synthetisches Feld zeichnen: waagrechte Linien blau | gruen, senkrechte an der Grenze."""
    a = np.asarray(img).copy()
    g = truth['grid']
    p, x0, y0 = g['pitch'], g['x0'], g['y0']
    sx = int(round(x0 + split * p))
    ly = int(round(y0 - 0.3 * p))
    xl, xr, yb = int(round(x0 - 0.3 * p)), int(round(x0 + g['cols'] * p + 0.3 * p)), int(round(y0 + g['rows'] * p))
    a[ly:ly + 4, xl:sx - 3] = BLUE
    a[ly:ly + 4, sx + 3:xr] = GREEN
    a[ly:yb, sx - 4:sx - 1] = BLUE
    a[ly:yb, sx + 1:sx + 4] = GREEN
    return Image.fromarray(a), sx


class DetectCoopTest(unittest.TestCase):
    @unittest.skipUnless(os.path.isdir(BILDER), 'Koop-Bilder fehlen')
    def test_gif_frames(self):
        co = G.detect_coop(Image.open(os.path.join(BILDER, 'koop_steam_f102.png')))
        self.assertIsNotNone(co)
        self.assertAlmostEqual(co['split_x'], 410, delta=6)     # sichtbare Grenze x 404-414
        self.assertIsNone(G.detect_coop(Image.open(os.path.join(BILDER, 'kampf_steam_f45.png'))))

    @unittest.skipUnless(os.path.exists(SHOT), 'Referenz-Screenshot fehlt')
    def test_single_player_screenshot_is_not_coop(self):
        self.assertIsNone(G.detect_coop(Image.open(SHOT)))

    def test_synthetic_coop_field(self):
        img, truth = synth.make_board(3, 66.0, 14, 12, blur=True)
        plain = G.detect(img)
        coop_img, sx = coop_overlay(img, truth)
        co = G.detect_coop(coop_img)
        self.assertIsNotNone(co)
        self.assertAlmostEqual(co['split_x'], sx, delta=4)
        res = G.detect(coop_img, coop=True)
        self.assertIsNotNone(res)
        for key in ('cols', 'rows'):                                 # Raster scheitert nicht am Umriss
            self.assertEqual(res['grid'][key], plain['grid'][key])
        for key in ('x0', 'y0'):
            self.assertAlmostEqual(res['grid'][key], truth['grid'][key], delta=2)
        self.assertAlmostEqual(res['grid']['pitch'], truth['grid']['pitch'], delta=0.5)   # wie test_detect
        self.assertEqual(sorted(res['cells_usable']), sorted(plain['cells_usable']))
        self.assertEqual(res['occupied'], plain['occupied'])
        self.assertEqual(G.coop_split(res), {'split_col': 7 - round((res['grid']['x0'] - truth['grid']['x0']) / 66.0)})
        self.assertNotIn('coop', plain)

    def test_synthetic_coop_items_unchanged(self):
        from rechner import detect_items as DI
        img, truth = synth.make_board(4, 66.0, 14, 12, blur=True)
        plain = DI.detect(img, strict=False)
        res = DI.detect(coop_overlay(img, truth)[0], strict=False, coop=True)
        key = lambda r: sorted((e['id'], e['r'], tuple(e['cells'])) for e in r['items'])  # noqa: E731
        self.assertEqual(key(res), key(plain))
        self.assertEqual(res['cells_usable'], truth['cells_usable'])
        self.assertIn('coop', res)
        self.assertNotIn('coop', plain)


class CoopSwitchOffTest(unittest.TestCase):
    """Koop ist experimentell und standardmaessig aus: dann keine Koop-Suche im Scan (Rechenzeit, Fehlalarme)."""

    def test_switch_off_never_calls_detect_coop(self):
        import tempfile
        from unittest import mock
        from rechner import detect_items as DI
        from rechner import server as S
        img, truth = synth.make_board(4, 66.0, 14, 12, blur=True)
        coop_img = coop_overlay(img, truth)[0]
        with tempfile.TemporaryDirectory() as d, mock.patch.object(S, 'PREFS_FILE', os.path.join(d, 'e.json')):
            app = S.App(quick_s=0.5, deep_s=0.5, procs=1)            # ohne gespeicherte Einstellung: Koop aus
            try:
                self.assertEqual(app.coop_mode, 'aus')
                with mock.patch.object(G, 'detect_coop', wraps=G.detect_coop) as spy:
                    res = DI.detect(coop_img, strict=False)
                    G.detect(coop_img)
                    self.assertEqual(spy.call_count, 0)
                    self.assertNotIn('coop', res)                        # Koop-Bild, aber Schalter aus
                    app.set_coop(mode='auto')                            # Schalter an: Suche laeuft
                    self.assertIn('coop', DI.detect(coop_img, strict=False))
                    self.assertEqual(spy.call_count, 1)
                    app.set_coop(mode='aus')
                    DI.detect(coop_img, strict=False)
                    self.assertEqual(spy.call_count, 1)
            finally:
                app.shutdown()
                G.set_coop_detect(False)

    @unittest.skipUnless(os.path.isdir(BILDER), 'Koop-Bilder fehlen')
    def test_gif_without_flag_has_no_coop(self):
        from rechner import detect_items as DI
        img = Image.open(os.path.join(BILDER, 'koop_steam_f102.png'))
        self.assertIsNotNone(G.detect_coop(img))                        # das Bild IST eine Koop-Ansicht
        for res in (G.detect(img), DI.detect(img, strict=False)):
            self.assertTrue(res is None or 'coop' not in res)
