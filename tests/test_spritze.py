"""Spritze/Lebensraub (Runde 12): Must-have auf die staerkste Waffe, Gewicht w_lifesteal, IncEval bitgleich."""
import json
import os
import random
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from rechner import inceval as IE  # noqa: E402
from rechner import model as M  # noqa: E402
from rechner import optimizer as O  # noqa: E402

# Messer (Rare, ca. 248 DPS) ist staerker als Pistole (Rare, 87,5 DPS); beide einhaendig, beide ausgeruestet.
KNIFE, PISTOL = ['B3', 'C3'], ['E3', 'F3']
SYRINGE_ON_KNIFE, SYRINGE_ON_PISTOL = ['B1', 'B2'], ['E1', 'E2']     # Markierung direkt unter der Spritze


def board(syringe_cells=None, extra=()):
    items = [{'id': 'Knife', 'r': 'Rare', 'cells': KNIFE}, {'id': 'Pistol', 'r': 'Rare', 'cells': PISTOL}]
    if syringe_cells:
        items.append({'id': 'Syringe', 'r': 'Special', 'cells': syringe_cells})
    return {'grid': {'cols': 7, 'rows': 5}, 'items': items + list(extra)}


def score(b, weights=None, detail=False):
    st = M.load_board(b)
    return M.evaluate(st['insts'], st['place'], st['cellset'], detail=detail, weights=weights)


class LifestealTest(unittest.TestCase):
    def test_link_and_classification(self):
        s, d = score(board(SYRINGE_ON_KNIFE), detail=True)
        self.assertIn((2, 0, 'Lebensraub'), d['links'])
        self.assertFalse(M.is_utility('Syringe'))
        self.assertEqual(M.TUNABLE['w_lifesteal'], (0.0, 2.0))
        self.assertGreater(M.WEIGHTS['w_lifesteal'], 0)

    def test_strongest_weapon_beats_weaker(self):
        wg = M.make_weights(None)
        base = score(board(), wg)
        strong = score(board(SYRINGE_ON_KNIFE), wg)
        weak = score(board(SYRINGE_ON_PISTOL), wg)
        self.assertGreater(strong, weak)
        self.assertGreater(weak, base)
        self.assertAlmostEqual(strong / base, 1 + wg['w_lifesteal'])
        self.assertAlmostEqual(weak / base, 1 + M.LIFESTEAL_WEAK * wg['w_lifesteal'])

    def test_weight_zero_has_no_effect(self):
        off = M.make_weights({'w_lifesteal': 0.0})
        base = score(board(), off)
        self.assertEqual(score(board(SYRINGE_ON_KNIFE), off), base)
        self.assertEqual(score(board(SYRINGE_ON_PISTOL), off), base)

    def test_without_target_no_effect(self):
        wg = M.make_weights({'w_lifesteal': 2.0})
        self.assertEqual(score(board(['G1', 'G2']), wg), score(board(), wg))     # markiert eine leere Zelle

    def test_thrown_item_counts_as_weak(self):
        wg = M.make_weights(None)
        grenade = {'id': 'Grenade', 'r': 'Rare', 'cells': ['A5']}
        base = score(board(extra=[grenade]), wg)
        hit = score(board(['A3', 'A4'], extra=[grenade]), wg)
        self.assertAlmostEqual(hit / base, 1 + M.LIFESTEAL_WEAK * wg['w_lifesteal'])

    def test_unequipped_weapon_gets_nothing(self):
        wg = M.make_weights(None)
        spare = {'id': 'Revolver', 'r': 'Rare', 'cells': ['A5', 'B5']}         # staerker als die Pistole: verdraengt sie
        base = score(board(extra=[spare]), wg)
        _, d = score(board(SYRINGE_ON_PISTOL, extra=[spare]), wg, detail=True)
        self.assertEqual(d['equipped'][1][0], 0.0)                           # Pistole nicht ausgeruestet
        self.assertIn((2, 1, 'Lebensraub'), d['links'])      # Spritze (k=2) markiert die Pistole
        self.assertEqual(d['lifesteal'], 1.0)
        self.assertEqual(score(board(SYRINGE_ON_PISTOL, extra=[spare]), wg), base)

    def test_bad_weight_rejected(self):
        with self.assertRaises(ValueError):
            M.make_weights({'w_lifesteal': 2.5})


class LifestealIncEvalTest(unittest.TestCase):
    """IncEval bitgleich zu model.evaluate an echten Suchzuegen mit Spritze (Einzelspieler und Koop)."""

    ZOO = [('Syringe', 'Special'), ('Grenade', 'Rare'), ('Revolver', 'Rare'), ('Scope', 'Rare'),
           ('Dumbell', 'Rare'), ('RobotArm', 'Rare'), ('Molotov', 'Rare'), ('Yoyo', 'Epic')]

    def board(self, coop=None):
        with open(os.path.join(ROOT, 'tests', 'data', 'bench_ctl_t0.json'), encoding='utf-8') as f:
            b = json.load(f)
        b = {**b, 'stash': list(b.get('stash') or []) + [{'id': i, 'r': r} for i, r in self.ZOO]}
        return {**b, 'coop': coop} if coop else b

    def run_moves(self, b, overrides, seed, n=1000):
        st = M.load_board(b)
        insts, cs = st['insts'], st['cellset']
        wg = M.make_weights(overrides, coop=M.coop_config(b))
        place, rng = dict(st['place']), random.Random(seed)
        ev = IE.IncEval(insts, cs, place, wg)
        byk, cl = {i.k: i for i in insts}, sorted(cs)
        movable = [i for i in insts if i.k not in st['fixed']]
        amps = [i for i in movable if i.sel]
        targets = [i for i in insts if i.known and O._is_target(i.id)]
        moves = hits = 0
        while moves < n:
            new = O._propose(insts, place, cs, cl, rng, movable, st['fixed'], byk, True, amps, targets)
            if new is None:
                continue
            moves += 1
            sc = ev.apply([(k, v) for k, v in new.items() if v != place[k]])
            ref, d = M.evaluate(insts, new, cs, detail=True, weights=wg)
            self.assertEqual(sc, ref, f'Zug {moves}')
            hits += d['lifesteal'] != 1.0
            if rng.random() < 0.4:
                ev.commit()
                place = new
            else:
                ev.undo()
        self.assertEqual(ev.state_key(), IE.IncEval(insts, cs, place, wg).state_key())
        return hits

    def test_single_player(self):
        self.assertGreater(self.run_moves(self.board(), None, 4), 20)          # Lebensraub kommt wirklich vor

    def test_single_player_max_weight(self):
        self.assertGreater(self.run_moves(self.board(), {'w_lifesteal': 2.0}, 6), 5)   # Abdeckung: Faelle kommen vor

    def test_coop(self):
        for cross in (True, False):
            self.assertGreater(self.run_moves(self.board({'split_col': 7, 'cross_synergy': cross}), None, 6), 0)


if __name__ == '__main__':
    unittest.main()
