"""Die Leere (Void): markierte Waffen und Wurf-Items +x je freier Hand und +y je leerem Rucksackfeld
(Super: 40 % und 5 %, Spieldaten FD_Void_*). Live 12.12.2026: ohne Wirkung im Modell, F9 legte sie ins Lager."""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from rechner import inceval as IE  # noqa: E402
from rechner import model as M  # noqa: E402

VOID = {'id': 'Void', 'r': 'Super', 'cells': ['A1', 'B1', 'A2', 'B2'], 'rot': 0}   # markiert A3 und B3
PISTOL = {'id': 'Pistol', 'r': 'Rare', 'cells': ['A3', 'B3']}
GRENADE = {'id': 'Grenade', 'r': 'Rare', 'cells': ['B3']}


def evaluate(items):
    st = M.load_board({'grid': {'cols': 8, 'rows': 8}, 'items': list(items)})
    sc, d = M.evaluate(st['insts'], st['place'], st['cellset'], detail=True, weights=M.make_weights())
    return sc, d, st


def k_of(st, item_id):
    return next(i.k for i in st['insts'] if i.id == item_id)


class VoidTest(unittest.TestCase):
    def test_game_values(self):
        self.assertAlmostEqual(M.val('FD_Void_DamageForEmptyHands', 'Super'), 0.4, places=6)
        self.assertAlmostEqual(M.val('FD_Void_DamageForEmptySlots', 'Super'), 0.05, places=6)

    def test_weapon_bonus_per_free_hand_and_empty_cell(self):
        _, base, st0 = evaluate([PISTOL])
        _, d, st = evaluate([PISTOL, VOID])
        hands = M.weapon_base('Pistol', 'Rare')['hands']
        free, empty = 2 - hands, 64 - 4 - 2
        self.assertEqual(d['void'], (free, empty))
        ratio = d['equipped'][k_of(st, 'Pistol')][0] / base['equipped'][k_of(st0, 'Pistol')][0]
        self.assertAlmostEqual(ratio, 1 + 0.4 * free + 0.05 * empty, places=5)
        self.assertIn((k_of(st, 'Void'), k_of(st, 'Pistol'), 'Leere'), d['links'])

    def test_thrown_bonus(self):
        _, base, st0 = evaluate([GRENADE])
        _, d, st = evaluate([GRENADE, VOID])
        ratio = d['other'][k_of(st, 'Grenade')] / base['other'][k_of(st0, 'Grenade')]
        self.assertAlmostEqual(ratio, 1 + 0.4 * 2 + 0.05 * (64 - 4 - 1), places=5)

    def test_void_counts_in_score(self):
        self.assertGreater(evaluate([PISTOL, VOID])[0], 2 * evaluate([PISTOL])[0])

    def test_unmarked_void_does_nothing(self):
        far = {**PISTOL, 'cells': ['F7', 'G7']}
        _, d, _ = evaluate([far, VOID])
        self.assertIsNone(d['void'])

    def test_optimizer_uses_full_evaluation(self):
        st = M.load_board({'grid': {'cols': 8, 'rows': 8}, 'items': [PISTOL, VOID]})
        ev, inc = IE.make_evaluator(st['insts'], st['cellset'], st['place'], M.make_weights())
        self.assertFalse(inc)
        self.assertEqual(ev.score, M.evaluate(st['insts'], st['place'], st['cellset'], weights=M.make_weights()))


class MustTest(unittest.TestCase):
    def test_missing_must_item_is_heavily_penalised(self):
        st = M.load_board({'grid': {'cols': 8, 'rows': 8}, 'items': [{**PISTOL, 'must': True}, VOID]})
        wg = M.make_weights()
        full = M.evaluate(st['insts'], st['place'], st['cellset'], weights=wg)
        out = {**st['place'], k_of(st, 'Pistol'): None}
        self.assertLess(M.evaluate(st['insts'], out, st['cellset'], weights=wg), full * 0.01)

    def test_free_hands_never_overstated(self):
        two = {'id': 'LMG', 'r': 'Epic', 'cells': ['A3', 'B3']}
        st = M.load_board({'grid': {'cols': 8, 'rows': 8}, 'items': [two, PISTOL | {'cells': ['E5', 'F5']}, VOID]})
        _, d = M.evaluate(st['insts'], st['place'], st['cellset'], detail=True, weights=M.make_weights())
        used, avail = d['hands']
        self.assertLessEqual(d['void'][0], max(0, avail - used))
