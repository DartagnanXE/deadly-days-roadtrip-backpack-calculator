"""Erkennung: echter Screenshot als Referenz, synthetische Felder, Bild ohne Inventar.

Aufruf (WSL, aus rechner/): python3 -m unittest discover -s tests -p test_detect.py -v
"""
import json
import os
import sys
import unittest

import numpy as np
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from rechner import detect_grid, detect_items  # noqa: E402
import synth  # noqa: E402

ANALYSE = os.path.join(os.path.dirname(ROOT), 'analyse')
SHOT_PATH = os.path.join(ANALYSE, 'spielfeld.png')
BOARD_PATH = os.path.join(ANALYSE, 'board_referenz.json')
SYNTH_SEED = 1
SYNTH_MIN_SHARE = 0.95


def load_json(path):
    with open(path, encoding='utf-8') as f:
        return json.load(f)


def by_cells(items):
    return {tuple(sorted(e['cells'])): e for e in items}


def score(result, truth):
    """(richtig, gesamt, sicher-falsche): richtig = gleiche Zellen, gleiches Item, gleiche Seltenheit.
    Sicher-falsch = erkanntes Item, das zu keinem Wahrheits-Item passt, aber nicht als unsicher markiert ist."""
    want = {k: (e['id'], e['r']) for k, e in by_cells(truth['items']).items()}
    got = by_cells(result['items'])
    ok = sum(1 for k, v in want.items() if k in got and (got[k]['id'], got[k]['r']) == v)
    wrong_sure = [e for k, e in got.items() if want.get(k) != (e['id'], e['r']) and not e['unsure']]
    return ok, len(want), wrong_sure


@unittest.skipUnless(os.path.exists(SHOT_PATH) and os.path.exists(BOARD_PATH), 'Screenshot/Referenz fehlt')
class RealScreenshotTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.board = load_json(BOARD_PATH)
        cls.res = detect_items.detect(Image.open(SHOT_PATH))

    def test_grid(self):
        g = self.res['grid']
        self.assertEqual((g['cols'], g['rows']), (14, 12))
        self.assertAlmostEqual(g['pitch'], 66.0, delta=0.15)
        self.assertAlmostEqual(g['x0'], 659.0, delta=1.0)
        self.assertAlmostEqual(g['y0'], 115.0, delta=1.0)

    def test_outside_and_free(self):
        self.assertEqual(self.res['outside'], self.board['outside'])
        used = sum(len(e['cells']) for e in self.res['items'])
        self.assertEqual(len(self.res['cells_usable']) - used, 29)

    def test_items_exact(self):
        ok, total, wrong_sure = score(self.res, self.board)
        self.assertEqual(total, 61)
        self.assertEqual(ok, 61)
        self.assertEqual(len(self.res['items']), 61)
        self.assertEqual(wrong_sure, [])
        self.assertEqual([e for e in self.res['items'] if e['unsure']], [])

    def test_rarity_is_tile_color(self):
        got = by_cells(self.res['items'])
        belt, skates = got[('A2', 'B2')], got[('E5', 'E6')]
        self.assertEqual((belt['id'], belt['r']), ('UtilityBelt', 'Rare'))
        self.assertEqual((skates['id'], skates['r']), ('Rollerblades', 'Uncommon'))
        self.assertIn('rarity_note', belt)
        self.assertIn('rarity_note', skates)

    def test_stash_visible_items(self):
        """Lager 11/11, davon 9 ganz sichtbar; Rifle angeschnitten (Bildlauf), 11. Item nicht im Bild."""
        got = [(e['id'], e['r']) for e in self.res['stash']]
        want = [(e['id'], e['r']) for e in self.board['stash']][:9]
        self.assertEqual(got, want)
        self.assertIn('stash_note', self.res)


class SyntheticTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.runs = []
        for i, (name, pitch, cols, rows, blur) in enumerate(synth.CASES):
            img, truth = synth.make_board(SYNTH_SEED + i, pitch, cols, rows, blur)
            cls.runs.append((name, truth, detect_items.detect(img, strict=False)))  # synthetisch: ohne Lagerschild

    def test_grid_found(self):
        for name, truth, res in self.runs:
            with self.subTest(name):
                self.assertIsNotNone(res)
                self.assertEqual(res['outside'], truth['outside'])
                self.assertEqual(res['cells_usable'], truth['cells_usable'])
                self.assertAlmostEqual(res['grid']['pitch'], truth['grid']['pitch'], delta=0.5)

    def test_share_correct(self):
        ok = total = 0
        for _, truth, res in self.runs:
            o, t, _ = score(res, truth)
            ok, total = ok + o, total + t
        self.assertGreaterEqual(ok / total, SYNTH_MIN_SHARE, f'{ok}/{total}')

    def test_wrong_only_unsure(self):
        for name, truth, res in self.runs:
            with self.subTest(name):
                self.assertEqual(score(res, truth)[2], [])

    def test_stash(self):
        for name, truth, res in self.runs:
            with self.subTest(name):
                self.assertEqual([(e['id'], e['r']) for e in res['stash']],
                                 [(e['id'], e['r']) for e in truth['stash']])


class NoInventoryTest(unittest.TestCase):
    def check_none(self, img):
        self.assertIsNone(detect_grid.detect(img))
        self.assertIsNone(detect_items.detect(img, strict=False))  # synthetisch: ohne Lagerschild

    def test_uniform_images(self):
        for color in ((0, 0, 0), (98, 69, 59), (102, 167, 196), (255, 255, 255)):
            with self.subTest(color):
                self.check_none(Image.new('RGB', (1920, 1080), color))

    def test_noise(self):
        rng = np.random.default_rng(3)
        self.check_none(Image.fromarray(rng.integers(0, 256, (540, 960, 3), dtype=np.uint8)))

    def test_tiny_image(self):
        self.check_none(Image.new('RGB', (40, 30), (98, 69, 59)))


if __name__ == '__main__':
    unittest.main()
