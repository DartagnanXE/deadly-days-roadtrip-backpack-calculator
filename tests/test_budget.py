"""Schrott-Budget: kaputte Lager-Items mit geringstem Wert je Reparatur bleiben im Lager (live 11.12.2026)."""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from rechner import budget as BU  # noqa: E402
from rechner import model as M  # noqa: E402

ECON = {'mult': {'Common': 1.0, 'Uncommon': 1.5, 'Rare': 2.0, 'Epic': 3.0}, 'repair_base': 12, 'sell_base': 8,
        'sell_intact': 1.5}


class BudgetTest(unittest.TestCase):
    def setUp(self):
        self.board = {'grid': {'cols': 6, 'rows': 4}, 'items': [{'id': 'Shotgun', 'r': 'Rare', 'cells': ['A1', 'B1']}],
                      'stash': [{'id': 'Dice', 'r': 'Rare', 'new': True}, {'id': 'Grenade', 'r': 'Common', 'new': True},
                                {'id': 'Magazines', 'r': 'Rare', 'new': True}]}
        self.st = M.load_board(self.board)
        self.place = dict(self.st['place'])
        free = iter([(2, 0), (0, 2), (4, 2)])
        for i in self.st['insts']:
            if getattr(i, 'si', None) is not None:
                x, y = next(free)
                o = next(o for o in range(len(i.orients)) if all((cx + x, cy + y) in self.st['cellset'] for cx, cy in i.orients[o][0]))
                self.place[i.k] = (o, x, y)

    def test_enough_scrap_no_skips(self):
        self.assertEqual(BU.choose_skips(self.st['insts'], self.place, self.st['cellset'], None,
                                         self.board['stash'], ECON, scrap=200, gain=0), [])

    def test_too_little_scrap_skips_until_affordable(self):
        skips = BU.choose_skips(self.st['insts'], self.place, self.st['cellset'], None, self.board['stash'], ECON,
                                scrap=30, gain=0)
        self.assertTrue(skips)
        kept = [e for n, e in enumerate(self.board['stash']) if n not in skips]
        self.assertLessEqual(sum(BU.repair_cost(e['r'], ECON) for e in kept),
                             30 + sum(BU.sell_value(self.board['stash'][n]['r'], ECON, True) for n in skips))

    def test_merge_repairs_count(self):
        # Reparaturen fuers Aufwerten zaehlen mit (live: 36 von 72); ohne sie reichte das Budget scheinbar
        free = BU.choose_skips(self.st['insts'], self.place, self.st['cellset'], None, self.board['stash'], ECON,
                               scrap=70, gain=0)
        tight = BU.choose_skips(self.st['insts'], self.place, self.st['cellset'], None, self.board['stash'], ECON,
                                scrap=70, gain=0, extra=36)
        self.assertEqual(free, [])
        self.assertTrue(tight)

    def test_skip_flag_keeps_item_out_of_search(self):
        b2 = BU.apply_skips(self.board, [0])
        st2 = M.load_board(b2)
        self.assertEqual(len(st2['stash_ks']), 2)
        self.assertNotIn('skip', self.board['stash'][0])                # Eingabe unveraendert


if __name__ == '__main__':
    unittest.main()
