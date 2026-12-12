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


class RippedEyeTest(unittest.TestCase):
    """Ausgerissenes Auge: markierte Waffen 100 % Krit, -75 % Reichweite (Spieldaten FD_RippedEye_*)."""

    def test_eye_counts(self):
        self.assertTrue(M.has_model_effect('RippedEye'))
        st = M.load_board({'grid': {'cols': 8, 'rows': 8}, 'items': [PISTOL]})
        inst = next(i for i in st['insts'] if i.id == 'Pistol')
        eye, b = M.Inst(9, 'RippedEye', 'Special'), M.new_buffs()
        self.assertEqual(M._apply_link(eye, inst, b, M.new_buffs(), {}, M.WEIGHTS), 'Krit 100 %')
        self.assertAlmostEqual(b['crit'], 1.0)
        self.assertAlmostEqual(b['scope'], -0.75)

    def test_unmodelled_items_known(self):
        self.assertFalse(M.has_model_effect('PlasmaHand'))   # Radar zaehlt seit 12.12. als Nutzen
        self.assertTrue(M.has_model_effect('LMG') and M.has_model_effect('HealthKit'))


class MustIncEvalTest(unittest.TestCase):
    def test_inceval_matches_with_must(self):
        items = [{**PISTOL, 'must': True}, GRENADE | {'cells': ['E5']}]
        st = M.load_board({'grid': {'cols': 8, 'rows': 8}, 'items': items})
        wg = M.make_weights()
        ie = IE.IncEval(st['insts'], st['cellset'], st['place'], wg)
        k = k_of(st, 'Pistol')
        sc = ie.apply([(k, None)])
        self.assertEqual(sc, M.evaluate(st['insts'], {**st['place'], k: None}, st['cellset'], weights=wg))
        ie.undo()
        self.assertEqual(ie.score, M.evaluate(st['insts'], st['place'], st['cellset'], weights=wg))


class CritRangeTest(unittest.TestCase):
    def _mult(self, **kw):
        b = M.new_buffs()
        b.update(kw)
        return M._mult(b, M.WEIGHTS)

    def test_crit_over_100_keeps_counting(self):
        cm = M.WEIGHTS['crit_mult']
        self.assertAlmostEqual(self._mult(crit=1.0), cm)
        self.assertAlmostEqual(self._mult(crit=1.5), 1 + 1.5 * (cm - 1))

    def test_less_range_costs_no_damage(self):
        self.assertEqual(self._mult(scope=-0.75), self._mult())
        self.assertGreater(self._mult(scope=0.2), self._mult())


class MustSellTest(unittest.TestCase):
    def test_must_ids_cover_stash_choice(self):
        from rechner import server as S
        board = {'items': [{'id': 'LMG', 'r': 'Epic', 'cells': ['A1']}],
                 'stash': [{'id': 'HealthKit', 'r': 'Epic'}, {'id': 'Grenade', 'r': 'Rare'}]}
        self.assertEqual(S.must_ids(board, {'HealthKit': True}), {'HealthKit'})

    def test_skipped_copy_does_not_take_the_mark(self):
        from rechner import server as S
        board = {'items': [], 'stash': [{'id': 'HealthKit', 'r': 'Epic', 'skip': True}, {'id': 'HealthKit', 'r': 'Rare'}]}
        out = S.with_must(board, {'HealthKit': True})
        self.assertEqual([e.get('must') for e in out['stash']], [None, True])
