"""R19 Zahnrad (Gearwheel): markierte AUSLOESBARE Items loesen gemeinsam aus (Kettenreaktion, jedes einmal je Kette).
Rate je Item der Kette = Summe der eigenen Raten aller Mitglieder; Zahnraeder mit gemeinsamem Item verbinden ihre
Ketten. IncEval bleibt bitgleich zu model.evaluate."""
import os
import random
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from rechner import inceval as IE  # noqa: E402
from rechner import model as M  # noqa: E402
from rechner import optimizer as O  # noqa: E402
from rechner import server as S  # noqa: E402

GEAR = 'Gearwheel'
# Zahnrad (Drehung 0) auf B2-C3 markiert A1 und D4; zweites auf F5-G6 markiert E4 und H7
GEAR1 = {'id': GEAR, 'r': 'Epic', 'cells': ['B2', 'C2', 'B3', 'C3'], 'rot': 0}
GEAR2 = {'id': GEAR, 'r': 'Super', 'cells': ['F5', 'G5', 'F6', 'G6'], 'rot': 0}
GRENADE = {'id': 'Grenade', 'r': 'Rare', 'cells': ['A1']}
BOTTLE = {'id': 'GlassBottle', 'r': 'Rare', 'cells': ['D4', 'E4']}
MOLOTOV = {'id': 'Molotov', 'r': 'Epic', 'cells': ['G7', 'H7']}
PISTOL = {'id': 'Pistol', 'r': 'Rare', 'cells': ['A8', 'B8']}


def evaluate(items, wg=None):
    """(Score, Detail) fuer ein Board aus items; prueft nebenbei IncEval auf Bitgleichheit."""
    st = M.load_board({'grid': {'cols': 8, 'rows': 8}, 'items': list(items)})
    wg = wg or M.make_weights()
    sc, d = M.evaluate(st['insts'], st['place'], st['cellset'], detail=True, weights=wg)
    ie = IE.IncEval(st['insts'], st['cellset'], st['place'], wg)
    assert ie.score == sc, (ie.score, sc)
    return sc, d, st


def own_rate(item_id, rarity):
    return M.trigger_rate(M.Inst(0, item_id, rarity), M.new_buffs(), M.WEIGHTS)


def other_of(d, st, item_id):
    return d['other'].get(next(i.k for i in st['insts'] if i.id == item_id), 0.0)


class GearRuleTest(unittest.TestCase):
    def test_marks_are_diagonal_corners(self):
        inst = M.Inst(0, GEAR, 'Epic')
        self.assertEqual(sorted(inst.sel), [(-1, -1), (2, 2)])
        self.assertTrue(M.is_trig('Grenade') and not M.is_trig(GEAR) and not M.is_trig('TreasureChest'))

    def test_two_items_sum_rule(self):
        _, base, st0 = evaluate([GRENADE, BOTTLE, PISTOL])
        _, d, st = evaluate([GRENADE, BOTTLE, PISTOL, GEAR1])
        rg, rb = own_rate('Grenade', 'Rare'), own_rate('GlassBottle', 'Rare')
        self.assertAlmostEqual(rg, 1 / 3, places=6)
        self.assertAlmostEqual(rb, 1 / 2, places=6)
        self.assertAlmostEqual(other_of(d, st, 'Grenade') / other_of(base, st0, 'Grenade'), (rg + rb) / rg, places=9)
        self.assertAlmostEqual(other_of(d, st, 'GlassBottle') / other_of(base, st0, 'GlassBottle'), (rg + rb) / rb,
                               places=9)
        self.assertGreater(d['thrown'], base['thrown'])
        self.assertEqual(sorted(w for a, _t, w in d['links'] if w == M.CHAIN), [M.CHAIN] * 2)

    def test_three_items_over_two_gears(self):
        _, base, st0 = evaluate([GRENADE, BOTTLE, MOLOTOV, PISTOL])
        _, d, st = evaluate([GRENADE, BOTTLE, MOLOTOV, PISTOL, GEAR1, GEAR2])
        rates = {'Grenade': own_rate('Grenade', 'Rare'), 'GlassBottle': own_rate('GlassBottle', 'Rare'),
                 'Molotov': own_rate('Molotov', 'Epic')}
        total = sum(rates.values())
        for iid, r in rates.items():
            self.assertAlmostEqual(other_of(d, st, iid) / other_of(base, st0, iid), total / r, places=9, msg=iid)

    def test_one_gear_of_two_only_links_its_pair(self):
        _, d, st = evaluate([GRENADE, BOTTLE, MOLOTOV, PISTOL, GEAR2])     # nur Flasche + Molotow verbunden
        _, base, st0 = evaluate([GRENADE, BOTTLE, MOLOTOV, PISTOL])
        self.assertEqual(other_of(d, st, 'Grenade'), other_of(base, st0, 'Grenade'))
        self.assertGreater(other_of(d, st, 'Molotov'), other_of(base, st0, 'Molotov'))

    def test_gear_without_triggerables_is_worthless(self):
        s0, _, _ = evaluate([PISTOL])
        s1, d, _ = evaluate([PISTOL, GEAR1])
        self.assertEqual(s1, s0)
        self.assertEqual(d['chain'], {})
        s2, _, _ = evaluate([PISTOL, GRENADE])                        # nur ein ausloesbares Item: keine Kette
        s3, d3, _ = evaluate([PISTOL, GRENADE, GEAR1])
        self.assertEqual(s3, s2)
        self.assertEqual(d3['chain'], {})

    def test_non_triggerable_unaffected(self):
        chest = {'id': 'TreasureChest', 'r': 'Epic', 'cells': ['D4', 'E4', 'F4', 'D5', 'E5', 'F5']}
        wg = M.make_weights({'scrap': 300})
        s0, d0, st0 = evaluate([GRENADE, chest, PISTOL], wg)
        s1, d1, st1 = evaluate([GRENADE, chest, PISTOL, GEAR1], wg)
        k_chest = next(i.k for i in st1['insts'] if i.id == 'TreasureChest')
        self.assertEqual(s1, s0)
        self.assertEqual(d1['chest_crit'], d0['chest_crit'])
        self.assertEqual(d1['B'][k_chest]['chain'], 0)
        self.assertFalse([w for _a, t, w in d1['links'] if t == k_chest])

    def test_unvalued_trigger_source_and_scope(self):
        knife = {'id': 'ThrowingKnife', 'r': 'Rare', 'cells': ['D4', 'D5']}
        _, base, st0 = evaluate([GRENADE, knife, PISTOL])
        _, d, st = evaluate([GRENADE, knife, PISTOL, GEAR1])
        rg = own_rate('Grenade', 'Rare')
        self.assertAlmostEqual(own_rate('ThrowingKnife', 'Rare'), 1 / 1.2, places=6)
        self.assertAlmostEqual(other_of(d, st, 'Grenade') / other_of(base, st0, 'Grenade'),
                               (rg + 1 / 1.2) / rg, places=6)
        scope = {'id': 'Scope', 'r': 'Rare', 'cells': ['D4']}         # Fernrohr: Krit nur bei Ausloesung
        _, ds, sts = evaluate([GRENADE, scope, PISTOL, GEAR1])
        k_pistol = next(i.k for i in sts['insts'] if i.id == 'Pistol')
        self.assertGreater(ds['B'][k_pistol]['crit'], 0)
        _, dn, stn = evaluate([GRENADE, scope, PISTOL])
        self.assertEqual(dn['B'][next(i.k for i in stn['insts'] if i.id == 'Pistol')]['crit'], 0)

    def test_hover_and_lexicon_text(self):
        st = M.load_board({'grid': {'cols': 8, 'rows': 8}, 'items': [GRENADE, BOTTLE, PISTOL, GEAR1]})
        v = M.export_view(0, st, st['place'], st['place'])
        gear = next(i for i in v['items'] if i['id'] == GEAR)
        self.assertIn('Kette aus 2', gear['d'])
        self.assertIn('Rechner', M.gear_note(None))
        self.assertIn('keine Kette', M.gear_note(1))
        self.assertIn('diagonalen Eckfelder', S._lex_marks_note(GEAR))


class GearParityTest(unittest.TestCase):
    """IncEval bleibt bei Zufallszuegen mit mehreren Zahnraedern bitgleich zu model.evaluate."""
    EXTRA = [(GEAR, 'Epic'), (GEAR, 'Super'), (GEAR, 'Epic'), ('Grenade', 'Rare'), ('GlassBottle', 'Epic'),
             ('Molotov', 'Epic'), ('ThrowingKnife', 'Rare'), ('Scope', 'Rare'), ('Gem', 'Rare'),
             ('LightningShoes', 'Rare'), ('HeavyBoots', 'Rare'), ('RubberBand', 'Rare')]

    def run_moves(self, wg, n=1500):
        """Gibt die Zahl der Zuege mit wirksamer Kettenreaktion zurueck. Start: zwei verkettete Zahnraeder."""
        b = {'grid': {'cols': 10, 'rows': 8}, 'items': [GEAR1, GEAR2, GRENADE, BOTTLE, MOLOTOV, PISTOL],
             'stash': [{'id': i, 'r': r} for i, r in self.EXTRA]}
        st = M.load_board(b)
        insts, cs = st['insts'], st['cellset']
        place, rng = dict(M.resolve_ambiguous(insts, st['place'], cs, wg, ())), random.Random(19)
        ev = IE.IncEval(insts, cs, place, wg)
        byk, cl = {i.k: i for i in insts}, sorted(cs)
        movable = [i for i in insts if i.k not in st['fixed']]
        amps = [i for i in movable if i.sel]
        targets = [i for i in insts if i.known and O._is_target(i.id)]
        moves = chained = 0
        while moves < n:
            new = O._propose(insts, place, cs, cl, rng, movable, st['fixed'], byk, True, amps, targets)
            if new is None:
                continue
            moves += 1
            sc = ev.apply([(k, v) for k, v in new.items() if v != place[k]])
            self.assertEqual(sc, M.evaluate(insts, new, cs, weights=wg), f'Zug {moves}')
            chained += bool(ev.chain)
            if rng.random() < 0.5:
                ev.commit()
                place = new
            else:
                ev.undo()
        self.assertEqual(ev.state_key(), IE.IncEval(insts, cs, place, wg).state_key())
        return chained

    def test_single_player(self):
        self.assertGreater(self.run_moves(M.make_weights()), 150)   # gemessen 237 von 1500

    def test_coop_without_cross_synergy(self):
        wg = M.make_weights(coop={'split_col': 5, 'cross_synergy': False})
        self.assertGreater(self.run_moves(wg, n=800), 20)            # gemessen 41 von 800


if __name__ == '__main__':
    unittest.main()
