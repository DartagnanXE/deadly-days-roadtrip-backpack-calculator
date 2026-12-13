"""Andere Helligkeit und Aufloesung (live 13.12.2026, Kollege mit 2560x1440 und dunkler eingestelltem Spiel)."""
import os
import unittest

import numpy as np
from PIL import Image

from rechner import autocap as A
from rechner import farbe as C
from rechner import lager_count as LC

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data')


def shot(name):
    return np.asarray(Image.open(os.path.join(DATA, name, 'inventar.png')).convert('RGB'))


def as_app(arr):
    """Aufnahme genau wie autocap.capture weiterverarbeiten."""
    h, w = arr.shape[:2]
    t = A.Transform(w, h, mode='auto')
    return t.to_ref(Image.fromarray(C.Ausgleich().apply(arr, A.crop_16_9(w, h))))


def synth(gamma=1.0):
    """Lagerkopf aus den vier Referenzfarben, mit Gamma verfaelscht."""
    a = np.zeros((1080, 1920, 3), np.uint8)
    for i, col in enumerate(C.HEAD_COLORS):
        a[:, i * 95:(i + 1) * 95] = col
    return C.lut(gamma)[a]


class EstimateTest(unittest.TestCase):
    def test_reference_is_untouched(self):
        a = synth()
        self.assertEqual(C.estimate(a), 1.0)
        self.assertIs(C.Ausgleich().apply(a, (0, 0, 1920, 1080)), a)

    def test_darker_and_brighter_game(self):
        for g in (1 / 0.912, 1.3, 0.8):
            est = C.estimate(synth(g))
            self.assertIsNotNone(est, g)
            self.assertLessEqual(np.abs(C.lut(est)[synth(g)].astype(int) - synth().astype(int)).max(), 3)

    def test_other_screens_keep_last_value(self):
        c = C.Ausgleich()
        c.apply(synth(1 / 0.912), (0, 0, 1920, 1080))
        g = c.gamma
        rnd = np.random.default_rng(1).integers(0, 255, (1080, 1920, 3), dtype=np.uint8)
        self.assertIsNone(C.estimate(rnd))
        c.apply(rnd, (0, 0, 1920, 1080))
        self.assertEqual(c.gamma, g)
        c.apply(synth(), (0, 0, 1920, 1080))               # Helligkeit wieder zurueckgestellt
        self.assertEqual(c.gamma, 1.0)


class CharTest(unittest.TestCase):
    def test_ambiguous_digit_stays_unknown(self):
        t = {'1:0000': '0', '1:0011': '8', '1:1111': '/'}
        self.assertEqual(LC._char('1:0000', t), '0')
        self.assertIsNone(LC._char('1:0001', t))


@unittest.skipUnless(os.path.exists(os.path.join(DATA, 'kollege_1440', 'inventar.png')), 'Spielbild fehlt')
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
        self.assertEqual(tuple(res['lager_count']), (17, 6))
        self.assertEqual(res['scrap_count'], 239)

    def test_known_images_unchanged_and_readable_when_darker(self):
        for name in ('uran', 'abgeschaltet', 'rucksack_dicht'):
            a = shot(name)
            self.assertEqual(C.estimate(a), 1.0, name)
            for g in (1 / 0.912, 0.9):
                self.assertTrue(LC.header_ok(np.asarray(as_app(C.lut(g)[a]), dtype=np.float32)), (name, g))


if __name__ == '__main__':
    unittest.main()
