"""Uran (Seltenheit Speziell, 1x1): das grosse Symbol verdeckt fast den ganzen Kachelhintergrund. Live 12.12.: beide
Uran-Felder galten als „kein Feld“ (Innenbereich nur 11 % Kachelfarbe), das Item fehlte ohne Warnung."""
import os
import sys
import unittest

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

IMG = os.path.join(ROOT, 'tests', 'data', 'uran', 'inventar.png')


@unittest.skipUnless(os.path.exists(IMG), 'Spielbild fehlt (tests/data/uran/inventar.png)')
class UranTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PIL import Image

        from rechner import detect_items
        cls.res = detect_items.detect(np.asarray(Image.open(IMG).convert('RGB')))

    def test_uran_cells_are_bag_cells(self):
        self.assertNotIn('L5', self.res['outside'])
        self.assertNotIn('L7', self.res['outside'])

    def test_both_uran_found(self):
        uran = [i for i in self.res['items'] if i['id'] == 'Uranium']
        self.assertEqual(sorted(c for i in uran for c in i['cells']), ['L5', 'L7'])
        self.assertTrue(all(i['r'] == 'Special' for i in uran))

    def test_real_outside_cells_stay_outside(self):
        self.assertIn('A1', self.res['outside'])
        self.assertIn('J4', self.res['outside'])


if __name__ == '__main__':
    unittest.main()
