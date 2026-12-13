"""Selbstanpassung an Groesse, Lage und Farben (anpassung.py). Anlass live 13.12.2026: Kollege mit 2560x1440 und dunkler
eingestelltem Spiel -> „Lagerkopf nicht lesbar“, 0 Items."""
import os
import unittest
from collections import Counter

import numpy as np
from PIL import Image, ImageEnhance

from rechner import anpassung as N
from rechner import autocap as A
from rechner import lager_count as LC

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data')
FULL = (0, 0, 1920, 1080)


def gamma(a, g):
    return np.round(255 * (np.arange(256) / 255) ** g).astype(np.uint8)[a]


def mul(a, *m):
    return np.clip(a * np.array(m), 0, 255).astype(np.uint8)


def pil(a, kind, f):
    return np.asarray(getattr(ImageEnhance, kind)(Image.fromarray(a)).enhance(f))


CASES = {
    'dunkler': lambda a: gamma(a, 1.1), 'heller': lambda a: gamma(a, 0.75), '60 % Helligkeit': lambda a: mul(a, .6, .6, .6),
    'Farbstich warm': lambda a: mul(a, 1, .8, .5), 'Farbstich kalt': lambda a: mul(a, .85, .95, 1.05),
    'Saettigung 150': lambda a: pil(a, 'Color', 1.5), 'Saettigung 60': lambda a: pil(a, 'Color', .6),
    'Kontrast 130': lambda a: pil(a, 'Contrast', 1.3), 'Kontrast 75': lambda a: pil(a, 'Contrast', .75),
    'TV-Bereich 16-235': lambda a: (16 + a * (219 / 255)).astype(np.uint8),
    'alles zusammen': lambda a: pil(mul(gamma(a, 1.15), 1, .93, .85), 'Contrast', 1.1),
}


def landmark(w=1920, h=1080, box=None):
    """Kuenstliches Bild nur aus der Landmarke (um jeden Messpunkt ein Fleck seiner Farbe), auf box gezeichnet."""
    ref = np.random.default_rng(1).integers(0, 255, (1080, 1920, 3), dtype=np.uint8)
    for (x, y), g in zip(N.XY.astype(int), N.GROUP):
        ref[max(0, y - 2):y + 3, max(0, x - 2):x + 3] = N.PALETTE[g]
    for (x, y), g in zip(N._EXY.astype(int), N._EG):
        ref[y, x] = N.PALETTE[g]
    x, y, bw, bh = box or FULL
    a = np.zeros((h, w, 3), np.uint8)
    a[y:y + bh, x:x + bw] = np.asarray(Image.fromarray(ref).resize((bw, bh), Image.Resampling.NEAREST))
    return a


class LocateTest(unittest.TestCase):
    def test_finds_size_and_position(self):
        for w, h, box in ((1920, 1080, FULL), (2560, 1440, (0, 0, 2560, 1440)), (3840, 2160, (0, 0, 3840, 2160)),
                          (3440, 1440, (440, 0, 2560, 1440)), (3440, 1440, (0, 0, 2560, 1440)),
                          (1920, 1200, (0, 60, 1920, 1080)), (2560, 1440, (0, 0, 1920, 1080))):
            got = N.locate(landmark(w, h, box), [])
            self.assertIsNotNone(got, (w, h, box))
            self.assertLessEqual(max(abs(p - q) for p, q in zip(got, box)), 10, (w, h, box, got))

    def test_no_landmark(self):
        rnd = np.random.default_rng(2).integers(0, 255, (1080, 1920, 3), dtype=np.uint8)
        self.assertIsNone(N.locate(rnd, []))
        self.assertIsNone(N.locate(np.zeros((1080, 1920, 3), np.uint8), []))

    def test_keeps_last_state_when_head_is_covered(self):
        n = N.Anpassung()
        a = gamma(landmark(), 1.1)
        _, m = n.measure(a, FULL)
        self.assertEqual(m.name, 'gamma')
        self.assertIs(n.measure(np.zeros_like(a), FULL)[1], m)
        self.assertFalse(n.found)
        self.assertEqual(n.measure(landmark(), FULL)[1].name, 'gleich')     # Helligkeit zurueckgestellt


class ColorTest(unittest.TestCase):
    def test_reference_image_untouched(self):
        a = landmark()
        box, m = N.Anpassung().measure(a, FULL)
        self.assertEqual(box, FULL)
        self.assertIs(m.apply(a), a)

    def test_every_case_returns_to_reference(self):
        for name, f in CASES.items():
            obs = f(N.PALETTE.astype(np.uint8)[None])[0].astype(float)
            m = N.fit(obs)
            self.assertIsNotNone(m, name)
            self.assertLessEqual(np.abs(m.map(obs) - N.PALETTE).max(), 4, name)

    def test_reward_screen_stays_detectable(self):
        path = os.path.join(DATA, 'phase', 'belohnung.png')
        if not os.path.exists(path):
            self.skipTest('Spielbild fehlt')
        from rechner.phase import live_phase
        a = np.asarray(Image.open(path).convert('RGB'))
        self.assertTrue(live_phase(Image.fromarray(a)))
        self.assertTrue(live_phase(as_app(a)))                   # Holz verdeckt: Farben nicht verbiegen
        for case, f in CASES.items():                            # auch bei anderen Farben gesperrt
            self.assertTrue(live_phase(as_app(f(a))), case)

    def test_unrelated_colors_refused(self):
        self.assertIsNone(N.fit(np.random.default_rng(3).uniform(0, 255, N.PALETTE.shape)))


class RunTest(unittest.TestCase):
    """F9-Lauf: einmal frisch messen, dann fest; nie auf ein abgedunkeltes oder ungeprueftes Bild klicken."""

    def start(self, arr, before=None):
        n, box = N.Anpassung(), A.crop_16_9(arr.shape[1], arr.shape[0])
        if before is not None:
            n.measure(before, FULL)
        n.begin_run()
        n.measure(arr, box)
        return n

    def test_dialog_open_before_f9_stops(self):
        a = landmark()
        for k in (.9, .8, .7, .6):
            for before in (None, a, mul(a, k, k, k)):             # auch wenn der Auto-Modus das Dunkle schon kannte
                self.assertEqual(self.start(mul(a, k, k, k), before).reason, N.VEILED, k)
        self.assertIsNone(N.fit(N.PALETTE * 0.4))
        self.assertEqual(self.start(mul(a, .4, .4, .4)).reason, N.VEILED)     # so dunkel, dass kein Farbmodell passt

    def test_parallel_capture_does_not_lift_the_stop(self):
        n = N.Anpassung()
        n.begin_run()
        dark = n.measure_run(mul(landmark(), .7, .7, .7), FULL)
        n.measure(landmark(), FULL)                               # Diagnose nimmt gleichzeitig ein normales Bild auf
        self.assertEqual(dark[2], N.VEILED)

    def test_dark_or_bright_game_may_run(self):
        a = landmark()
        for g in (1.1, 1.3, .9, .75, 1.0):
            n = self.start(gamma(a, g), mul(a, .7, .7, .7))       # alter Stand war abgedunkelt: frisch gemessen
            self.assertEqual(n.reason, '', g)
            self.assertLessEqual(np.abs(n.model.map(N.group_colors(gamma(a, g), FULL)) - N.PALETTE).max(), 3, g)

    def test_dialog_during_run_is_not_compensated(self):
        n = self.start(landmark())
        self.assertEqual(n.measure(mul(landmark(), .7, .7, .7), FULL)[1].name, 'gleich')
        n.end_run()
        self.assertNotEqual(n.measure(mul(landmark(), .7, .7, .7), FULL)[1].name, 'gleich')

    def test_resize_during_run_stops(self):
        n = self.start(landmark())
        n.measure(landmark(2560, 1440, (0, 0, 2560, 1440)), (0, 0, 2560, 1440))
        self.assertEqual(n.reason, N.RESIZED)
        with self.assertRaises(OSError):
            n.current_box((2560, 1440))
        self.assertEqual(n.current_box((1920, 1080)), FULL)

    def test_new_size_drops_old_calibration(self):
        n = N.Anpassung()
        n.measure(gamma(landmark(), 1.1), FULL)
        n.measure(np.zeros((1440, 2560, 3), np.uint8), (0, 0, 2560, 1440))
        self.assertEqual((n.model.name, n.box), ('gleich', None))

    def test_small_ui_in_full_window_stops(self):
        self.assertIn('Nur Anleitung', self.start(landmark(1920, 1080, (0, 0, 1536, 864))).reason)


class RobustnessTest(unittest.TestCase):
    def test_cropped_window_is_not_accepted(self):
        self.assertIsNone(N.locate(landmark()[:900, :1600], [FULL]))   # Ausschnitt ragte aus dem Fenster

    def test_missing_channel_and_single_bright_point(self):
        obs = N.PALETTE.copy()
        obs[:, 2] = 0
        self.assertIsNone(N.fit(obs))
        a = np.zeros((1080, 1920, 3), np.uint8)
        x, y = N._HXY[0].astype(int)
        a[y, x] = 255
        self.assertEqual(N.spread(a, FULL), 1.0)

    def test_overdriven_signal_color_is_pulled_back(self):
        m = N.Farbmodell('kanal', 1.0, N._matrix([1.4, 1, 1], [0, 0, 0]), (((255., 120., 120.), (-16., 0., 0.)),))
        self.assertLessEqual(abs(m.map(np.array([[228., 120., 120.]]))[0, 0] - 239), 1)


class AutomaticGuardTest(unittest.TestCase):
    def test_automatic_only_on_checked_layouts(self):
        from rechner.anpassung import untested_screen
        for ok in ((1920, 1080), (2560, 1440), (3840, 2160), None):
            self.assertEqual(untested_screen(ok), '', ok)
        for bad in ((1600, 900), (1280, 720), (3440, 1440), (2560, 1600)):
            self.assertIn('Nur Anleitung', untested_screen(bad), bad)


class MouseTest(unittest.TestCase):
    def test_measured_box_maps_back_to_screen(self):
        t = A.Transform(3440, 1440, 100, 50, 'auto', (0, 0, 2560, 1440))    # 21:9, Oberflaeche links verankert
        self.assertEqual(t.to_screen(960, 540), (100 + 1280, 50 + 720))
        ref = A.Transform(1920, 1080, 7, 9, 'auto', FULL)
        self.assertFalse(ref.active)
        self.assertEqual(ref.to_screen(10.7, 20.2), (17, 29))


def shot(name):
    return np.asarray(Image.open(os.path.join(DATA, name, 'inventar.png')).convert('RGB'))


def as_app(arr):
    """Aufnahme genau wie autocap.capture weiterverarbeiten."""
    h, w = arr.shape[:2]
    box, m = N.Anpassung().measure(arr, A.crop_16_9(w, h))
    return A.Transform(w, h, mode='auto', box=box).to_ref(Image.fromarray(m.apply(arr)))


def content(res):
    return (Counter((i['id'], i['r'], tuple(sorted(i['cells']))) for i in res['items']),
            Counter((e['id'], e['r']) for e in res['stash']))


@unittest.skipUnless(os.path.exists(os.path.join(DATA, 'kollege_1440', 'inventar.png')), 'Spielbilder fehlen')
class RealImageTest(unittest.TestCase):
    def test_colleague_1440(self):
        from rechner import detect_items as D
        res = D.detect(as_app(shot('kollege_1440')))
        self.assertIsNotNone(res)
        self.assertEqual(sorted(i['id'] for i in res['items']),
                         ['BalloonPump', 'Firework', 'Grenade', 'LightningShoes', 'SMG'])
        self.assertFalse([i for i in res['items'] + res['stash'] if i.get('unsure')])
        self.assertEqual([e['id'] for e in res['stash']], ['SMG', 'BalloonPump', 'Rifle', 'Rat', 'Backpack_1Slot_1x1',
                                                           'Grenade', 'BalloonPump', 'WalkingShoes'])
        self.assertEqual((tuple(res['lager_count']), res['scrap_count']), ((17, 6), 239))
        n = N.Anpassung()
        n.begin_run()
        n.measure(shot('kollege_1440'), (0, 0, 2560, 1440))
        self.assertEqual(n.reason, '')                             # F9 darf bei ihm automatisch umbauen

    def test_reference_images_bit_identical(self):
        for name in ('uran', 'abgeschaltet', 'rucksack_dicht'):
            a = shot(name)
            self.assertTrue((np.asarray(as_app(a)) == a).all(), name)

    def test_colors_and_sizes_on_both_players_images(self):
        from rechner import detect_items as D
        for name in ('uran', 'kollege_1440'):
            a = shot(name)
            bag, stash = content(D.detect(as_app(a)))
            for case, f in CASES.items():
                res = D.detect(as_app(f(a)))
                self.assertIsNotNone(res, (name, case))
                b, s = content(res)
                self.assertEqual(b, bag, (name, case))
                self.assertGreaterEqual(sum((s & stash).values()), sum(stash.values()) - 1, (name, case))
        a = shot('uran')
        ref = D.detect(Image.fromarray(a))
        for w, h in ((1280, 720), (1600, 900), (2560, 1440), (3840, 2160)):
            res = D.detect(as_app(gamma(np.asarray(Image.fromarray(a).resize((w, h), Image.Resampling.NEAREST)), 1.1)))
            self.assertIsNotNone(res, (w, h))
            self.assertEqual(content(res)[0], content(ref)[0], (w, h))
            self.assertIn(res['lager_count'], (None, ref['lager_count']), (w, h))      # nie falsch gelesen
            self.assertIn(res['scrap_count'], (None, ref['scrap_count']), (w, h))

    def test_shop_header_without_counter_is_not_inventory(self):
        a = shot('uran').copy()
        a[34:75, 200:284] = (55, 55, 70)                                                # nur das Wort LAGER
        self.assertFalse(LC.header_ok(a.astype(np.float32)))
        self.assertTrue(LC.counter_like(shot('uran').astype(np.float32)))


class GridTest(unittest.TestCase):
    def test_fixed_grid_only_checked_when_measurement_differs(self):
        from rechner import detect_grid as DG
        a = np.zeros((1080, 1920, 3), np.float32)
        self.assertIsNone(DG._fixed_grid(a, DG._to_corner(701.0 + 3 * 66, 147.0 + 5 * 66, 66.0)))
        self.assertIsNone(DG._fixed_grid(a, DG._to_corner(702.0, 147.9, 65.86)))          # echte Bilder: Messung gilt
        x, y, p = DG._fixed_grid(a, DG._to_corner(1099.66, 549.83, 65.726))               # live: 6 px zu tief
        self.assertEqual((round((701 - x) / p, 3) % 1, round((147 - y) / p, 3) % 1, p), (0, 0, 66.0))

    @unittest.skipUnless(os.path.exists(os.path.join(DATA, 'kollege_treppe', 'inventar.png')), 'Spielbild fehlt')
    def test_small_stair_shaped_bag(self):
        """Live 13.12.2026 16:35: 5 statt 18 Felder, Gewehr in Einzelteilen, „Unknown“ auf H8 (nachgezeichnete Szene)."""
        from rechner import detect_items as D
        res = D.detect(as_app(shot('kollege_treppe')))
        self.assertEqual(len(res['cells_usable']), 18)
        self.assertEqual({(i['id'], tuple(sorted(i['cells']))) for i in res['items']},
                         {('Snake', ('F6', 'F7', 'G6')), ('Lighter', ('H7',)), ('Scope', ('I7',)), ('Dart', ('E8',)),
                          ('AK47', ('G8', 'H8', 'I8'))})


class CharTest(unittest.TestCase):
    def test_ambiguous_digit_stays_unknown(self):
        t = {'1:0000': '0', '1:0011': '8', '1:1111': '/'}
        self.assertEqual(LC._char('1:0000', t), '0')
        self.assertIsNone(LC._char('1:0001', t))


if __name__ == '__main__':
    unittest.main()
