"""Abschaltregeln aus den Spieltexten (live 12.12.2026: Plan legte zwei Magnete nebeneinander, das Spiel graute
beide aus, F9 sperrte danach wegen „unbekannter“ grauer Items):
  Magnet      verliert seine Wirkung, wenn ein anderer Magnet ihn markiert
  Teslaspule  wird deaktiviert, wenn sie eine ungerade Anzahl Items markiert"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from rechner import inceval as IE  # noqa: E402
from rechner import model as M  # noqa: E402


def evaluate(items, cols=10, rows=10):
    st = M.load_board({'grid': {'cols': cols, 'rows': rows}, 'items': list(items)})
    sc, d = M.evaluate(st['insts'], st['place'], st['cellset'], detail=True, weights=M.make_weights())
    return sc, d, st


def ks(st, item_id):
    return {i.k for i in st['insts'] if i.id == item_id}


class MagnetTest(unittest.TestCase):
    def test_adjacent_magnets_switch_each_other_off(self):
        gun = {'id': 'Pistol', 'r': 'Rare', 'cells': ['G9', 'H9']}   # Bewertung ist multiplikativ: ohne Waffe 0
        sc_next, d, st = evaluate([{'id': 'Magnet', 'r': 'Epic', 'cells': ['A1']},
                                   {'id': 'Magnet', 'r': 'Epic', 'cells': ['B1']}, gun])
        self.assertEqual(set(d['dead']), ks(st, 'Magnet'))
        sc_apart, d2, _ = evaluate([{'id': 'Magnet', 'r': 'Epic', 'cells': ['A1']},
                                    {'id': 'Magnet', 'r': 'Epic', 'cells': ['C6']}, gun])   # auf keinem Strahl
        self.assertEqual(set(d2['dead']), set())
        self.assertGreater(sc_apart, sc_next)                  # Suche zieht sie auseinander

    def test_single_magnet_unaffected(self):
        _, d, _ = evaluate([{'id': 'Magnet', 'r': 'Epic', 'cells': ['A1']}])
        self.assertEqual(set(d['dead']), set())


class TeslaTest(unittest.TestCase):
    def _tesla(self):
        """Teslaspule mittig, dazu ihre markierten Felder (Drehung 0)."""
        st = M.load_board({'grid': {'cols': 10, 'rows': 10}, 'items': []})
        inst = M.load_board({'grid': {'cols': 10, 'rows': 10},
                             'items': [{'id': 'TeslaCoil', 'r': 'Rare', 'cells': self._cells()}]})['insts'][0]
        del st
        cells, marks = inst.orients[0]
        return [M.name((x + 3, y + 2)) for x, y in marks if 0 <= x + 3 < 10 and 0 <= y + 2 < 10]

    def _cells(self):
        cells = M.shape_for('TeslaCoil')
        return [M.name((x + 3, y + 2)) for x, y in cells]

    def _with_marked(self, n):
        free = self._tesla()
        items = [{'id': 'TeslaCoil', 'r': 'Rare', 'cells': self._cells(), 'rot': 0}]
        items += [{'id': 'Battery', 'r': 'Rare', 'cells': [c]} for c in free[:n]] if False else \
                 [{'id': 'Gem', 'r': 'Rare', 'cells': [c]} for c in free[:n]]
        return evaluate(items)

    def test_odd_count_deactivates(self):
        _, d, st = self._with_marked(1)
        self.assertEqual(set(d['dead']), ks(st, 'TeslaCoil'))

    def test_even_count_stays_active(self):
        _, d, _ = self._with_marked(2)
        self.assertEqual(set(d['dead']), set())


class IncEvalHandOverTest(unittest.TestCase):
    def test_boards_with_rule_go_to_full_model(self):
        st = M.load_board({'grid': {'cols': 6, 'rows': 6}, 'items': [{'id': 'Magnet', 'r': 'Epic', 'cells': ['A1']},
                                                                    {'id': 'Magnet', 'r': 'Epic', 'cells': ['B1']}]})
        ev, inc = IE.make_evaluator(st['insts'], st['cellset'], st['place'], M.make_weights())
        self.assertFalse(inc)


IMG = os.path.join(ROOT, 'tests', 'data', 'abgeschaltet', 'inventar.png')


@unittest.skipUnless(os.path.exists(IMG), 'Spielbild fehlt (tests/data/abgeschaltet/inventar.png)')
class GrayDetectTest(unittest.TestCase):
    """Live 12.12.: zwei Magnete und die Teslaspule ausgegraut -> „unbekannt“/„Dart Gewoehnlich“, F9 gesperrt."""

    @classmethod
    def setUpClass(cls):
        import numpy as np
        from PIL import Image

        from rechner import detect_items
        cls.res = detect_items.detect(np.asarray(Image.open(IMG).convert('RGB')))

    def test_disabled_items_recognized(self):
        dis = sorted((i['id'], tuple(i['cells'])) for i in self.res['items'] if i.get('disabled'))
        self.assertEqual(dis, [('Magnet', ('D11',)), ('Magnet', ('D12',)),
                               ('TeslaCoil', ('C6', 'A7', 'B7', 'C7', 'C8'))])

    def test_nothing_unknown_left(self):
        self.assertFalse([i for i in self.res['items'] if i['id'] == 'Unknown'])


class DisabledRarityTest(unittest.TestCase):
    def test_rarity_from_previous_state_and_rule_check(self):
        from rechner import server as S
        app = S.App(quick_s=0.3, deep_s=0.3, procs=1)
        try:
            prev = {'grid': {'cols': 6, 'rows': 6}, 'items': [{'id': 'Magnet', 'r': 'Super', 'cells': ['A1']},
                                                             {'id': 'Magnet', 'r': 'Epic', 'cells': ['A2']}]}
            app.board = prev
            new = [{'id': 'Magnet', 'r': 'Uncommon', 'cells': ['A1'], 'unsure': True, 'disabled': True},
                   {'id': 'Magnet', 'r': 'Uncommon', 'cells': ['A2'], 'unsure': True, 'disabled': True}]
            out = app._disabled_rarity(new, prev)
            self.assertEqual([(i['r'], i['unsure']) for i in out], [('Super', False), ('Epic', False)])
            self.assertIsNone(app.rule_note)                     # Modell erwartet die Abschaltung: keine Warnung
            lone = [{'id': 'Magnet', 'r': 'Epic', 'cells': ['A1'], 'unsure': True, 'disabled': True}]
            app._disabled_rarity(lone, {'items': [{'id': 'Magnet', 'r': 'Epic', 'cells': ['A1']}]})
            self.assertIn('kennt den Grund nicht', app.rule_note)   # Spiel schaltet ab, Modell nicht: Fruehwarnung
        finally:
            app.shutdown()


class DisabledDoubtTest(unittest.TestCase):
    def test_disabled_items_do_not_block_f9(self):
        from rechner import server as S
        items = [{'id': 'Magnet', 'r': 'Epic', 'cells': [c], 'unsure': True, 'disabled': True} for c in ('A1', 'A2', 'A3')]
        items.append({'id': 'RobotArm', 'r': 'Mythic', 'cells': ['B1'], 'unsure': True})
        self.assertIsNone(S.scan_doubt({'items': items, 'stash': []}))
        items += [{'id': 'Dart', 'r': 'Rare', 'cells': [c], 'unsure': True} for c in ('C1', 'C2')]
        self.assertIn('3 unsicher', S.scan_doubt({'items': items, 'stash': []}))   # echte Unsicherheit zaehlt weiter


class DeadTargetTest(unittest.TestCase):
    """Live 12.12.: Zahnrad markiert abgeschaltete Teslaspule -> KeyError in der Kettenreaktion (Absturz)."""

    def test_gear_marking_dead_tesla_does_not_crash(self):
        import random
        rng = random.Random(11)
        ids = ['Gearwheel', 'TeslaCoil', 'ThrowingKnife', 'Grenade', 'Gem', 'Pistol']   # Zahnrad braucht 2 Ausloesbare
        st = M.load_board({'grid': {'cols': 8, 'rows': 8}, 'items': [], 'stash': [{'id': i, 'r': 'Rare'} for i in ids]})
        insts, cs = st['insts'], st['cellset']
        gear = next(i.k for i in insts if i.id == 'Gearwheel')
        tesla = next(i.k for i in insts if i.id == 'TeslaCoil')
        found = 0
        for _ in range(20000):
            place, occ = {}, set()
            for inst in insts:
                o = rng.randrange(len(inst.orients))
                x, y = rng.randrange(8), rng.randrange(8)
                cells = {(cx + x, cy + y) for cx, cy in inst.orients[o][0]}
                ok = cells <= cs and not cells & occ
                place[inst.k] = (o, x, y) if ok else None
                occ |= cells if ok else set()
            if place[gear] is None or place[tesla] is None:
                continue
            marked, _ = M._marked(insts, place, M._occupancy(insts, place))
            trig = {t for t in marked[gear] if M.is_trig(insts[t].id)}
            if tesla in trig and len(trig) >= 2 and len(marked[tesla]) % 2 == 1:   # Zahnrad -> abgeschaltete Spule
                found += 1
                M.evaluate(insts, place, cs, detail=True, weights=M.make_weights())
                if found >= 5:
                    break
        self.assertGreaterEqual(found, 5)


class SurvivalItemsTest(unittest.TestCase):
    """Live 12.12.: Verdorbenes Herz (Speziell, 2x2, max. Leben x2) zaehlte 0 und kaeme nie aus dem Lager."""

    def test_heart_and_friends_count_as_utility(self):
        for iid in ('RottenHeart', 'Pizza', 'GhostSheet', 'ZombieBloodBag', 'Surfboard', 'LotteryTicket'):
            self.assertTrue(M.has_model_effect(iid), iid)
            self.assertTrue(M.is_utility(iid), iid)

    def test_heart_raises_score(self):
        gun = {'id': 'Pistol', 'r': 'Rare', 'cells': ['G9', 'H9']}
        with_heart, _, _ = evaluate([gun, {'id': 'RottenHeart', 'r': 'Special', 'cells': ['A1', 'B1', 'A2', 'B2']}])
        without, _, _ = evaluate([gun])
        self.assertGreater(with_heart, without)


class SheriffStarTest(unittest.TestCase):
    """Spielerhinweis 13.12.: Sheriffstern = 6 Nachladekugeln (ein Magazin Zusatzschaden je Nachladen) und Nachladedauer
    -0,5 % je Charakterlevel (Tooltip 181,5 %); Modell kannte nur fest -5 %."""

    def _gun(self, level_pct=None, star=True):
        items = [{'id': 'LMG', 'r': 'Rare', 'cells': ['C3', 'D3', 'E3', 'F3'], 'rot': 0}]
        if star:                                              # Stern markiert (+-2,+-1), (0,+-2): A2 -> C3
            items.append({'id': 'SherrifStar_Character', 'r': 'Character', 'cells': ['A2']})
        st = M.load_board({'grid': {'cols': 10, 'rows': 10}, 'items': items})
        wg = M.make_weights(None if level_pct is None else {'sheriff_reload': level_pct})
        _, d = M.evaluate(st['insts'], st['place'], st['cellset'], detail=True, weights=wg)
        k = next(i.k for i in st['insts'] if i.id == 'LMG')
        return d['equipped'][k][0], d

    def test_reload_bullets_add_a_magazine(self):
        base, _ = self._gun(star=False)
        with_star, d = self._gun(level_pct=0.0)
        self.assertIn('Nachladen + Nachladekugeln', [w for _, _, w in d['links']])
        self.assertAlmostEqual(with_star / base, 2.0, places=3)     # Nachladezeit unveraendert: genau doppelt

    def test_level_value_reduces_reload(self):
        low, d = self._gun(level_pct=0.05)
        self.assertIn('Nachladen + Nachladekugeln', [w for _, _, w in d['links']])
        high, _ = self._gun(level_pct=1.815)
        self.assertGreater(high, low)

    def test_tunable_offered(self):
        self.assertIn('sheriff_reload', M.TUNABLE)


class AlarmTest(unittest.TestCase):
    """Spielerhinweis 13.12.: Warnlampe (+1 % Schaden, +0,5 % Angriffstempo je Gefahrenlevel) zaehlte 0."""
    GUN = {'id': 'LMG', 'r': 'Rare', 'cells': ['C3', 'D3', 'E3', 'F3'], 'rot': 0}
    LAMP = {'id': 'Alarm', 'r': 'Special', 'cells': ['I8', 'J8', 'I9', 'J9']}     # weit weg: wirkt ohne Markierung

    def run_at(self, items, threat):
        st = M.load_board({'grid': {'cols': 10, 'rows': 10}, 'items': items})
        wg = M.make_weights({'threat': threat})
        s, d = M.evaluate(st['insts'], st['place'], st['cellset'], detail=True, weights=wg)
        ev, inc = IE.make_evaluator(st['insts'], st['cellset'], st['place'], wg)
        self.assertTrue(inc)                                  # schnelle Suche bleibt moeglich
        self.assertEqual(ev.score, s)
        return s, next(b for k, b in d['B'].items() if k == next(i.k for i in st['insts'] if i.id == 'LMG'))

    def test_bonus_follows_threat_level(self):
        self.assertTrue(M.has_model_effect('Alarm'))
        plain, _ = self.run_at([self.GUN], 200)
        self.assertEqual(self.run_at([self.GUN, self.LAMP], 0)[0], plain)
        low, _ = self.run_at([self.GUN, self.LAMP], 50)
        high, b = self.run_at([self.GUN, self.LAMP], 200)
        self.assertLess(plain, low)
        self.assertLess(low, high)
        self.assertAlmostEqual(b['dmg'], 2.0, places=5)       # 200 x 1 %
        self.assertAlmostEqual(b['aps'], 1.0, places=5)       # 200 x 0,5 %

    def test_lamp_with_wrong_shape_counts_nothing(self):
        bad = {'id': 'Alarm', 'r': 'Special', 'cells': ['I8', 'J8', 'I9']}        # Form passt nicht: „zaehlt 0“
        self.assertEqual(self.run_at([self.GUN, bad], 200)[0], self.run_at([self.GUN], 200)[0])

    def test_search_takes_lamp_out_of_stash(self):
        from rechner import optimizer as O
        board = {'grid': {'cols': 10, 'rows': 10}, 'cells_usable': [f'{c}{r}' for c in 'CDEFGH' for r in range(3, 8)],
                 'items': [self.GUN], 'stash': [{'id': 'Alarm', 'r': 'Special'}]}
        res = O.optimize(board, seconds=1.0, procs=1)
        self.assertIn('Alarm', [i['id'] for i in res['board']['items']])


if __name__ == '__main__':
    unittest.main()
