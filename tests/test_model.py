"""Bewertungsmodell: Messwerte am bekannten Feld, Board-Format, Gewichte, Export fuer die Seite."""
import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from rechner import model as M  # noqa: E402

BOARD_PATH = os.path.join(os.path.dirname(ROOT), 'analyse', 'board_referenz.json')
BEST_PATH = os.path.join(ROOT, 'prototyp', 'daten', 'best_A_balP.json')
# 13.12.2026: Sheriffstern-Nachladekugeln (ein Magazin je Nachladen) eingefuehrt; vorher 2581559 / 21289215. Gegenprobe
# ohne Nachladekugeln ergibt exakt die alten Werte (geprueft beim Umstellen).
CURRENT_SCORE = 2750029
BEST_SCORE = 21303800
# Die Messwerte beruhen auf einem aelteren Stand der Referenz. Inzwischen steht in board_referenz.json
# Rollerskates auf E5/E6 als 'Uncommon' (vorher 'Rare'); fuer den Vergleich wird der alte Stand wiederhergestellt.
REFERENCE_RARITY = {('Rollerblades', ('E5', 'E6')): 'Rare'}


def load_json(path):
    with open(path, encoding='utf-8') as f:
        return json.load(f)


def reference_board():
    board = load_json(BOARD_PATH)
    items = [{**it, 'r': REFERENCE_RARITY.get((it['id'], tuple(sorted(it['cells']))), it['r'])} for it in board['items']]
    return {**board, 'items': items}


@unittest.skipUnless(os.path.exists(BOARD_PATH), 'analyse/board_referenz.json fehlt')
class KnownBoardTest(unittest.TestCase):
    """Feste Punktzahlen der Schadensrechnung (Nutzen-Bonus w_util aus)."""
    @classmethod
    def setUpClass(cls):
        cls._w = {k: M.WEIGHTS[k] for k in ('w_util', 'w_armor', 'w_heal', 'sheriff_reload')}
        M.WEIGHTS.update(w_util=0.0, w_armor=0.0, w_heal=0.0, sheriff_reload=0.05)   # Referenz: Sheriff Level 10
        M.PROTOTYPE_COMPAT = True                    # Prototyp kannte die 27 Markierungsformen nicht
        cls.board = reference_board()
        cls.st = M.load_board(cls.board)
        cls.ref = M.resolve_ambiguous(cls.st['insts'], cls.st['place'], cls.st['cellset'])

    @classmethod
    def tearDownClass(cls):
        M.WEIGHTS.update(cls._w)
        M.PROTOTYPE_COMPAT = False

    def test_board_loads_all_items(self):
        field = [i for i in self.st['insts'] if getattr(i, 'si', None) is None]
        self.assertEqual(len(field), 61)
        self.assertEqual(len(self.st['stash_ks']), len(self.board['stash']))
        self.assertTrue(all(self.st['place'][k] is None for k in self.st['stash_ks']))
        self.assertEqual(self.st['fixed'], set())
        self.assertEqual(self.st['warnings'], [])

    def test_current_score_matches_prototype(self):
        self.assertEqual(round(M.evaluate(self.st['insts'], self.ref, self.st['cellset'])), CURRENT_SCORE)

    @unittest.skipUnless(os.path.exists(BEST_PATH), 'Bestwert-Datei des Prototyps fehlt')
    def test_best_layout_matches_prototype(self):
        best = load_json(BEST_PATH)
        place = {int(k): (tuple(v) if v else None) for k, v in best['place'].items()}
        # Prototyp-Bestwert hat eine Waffe mehr als Haende; laut Spiel ungueltig -> genau ein Faktor OVER_HANDS
        self.assertEqual(round(M.evaluate(self.st['insts'], place, self.st['cellset'])), round(BEST_SCORE * M.OVER_HANDS))

    def test_place_to_board_roundtrip(self):
        out = M.place_to_board(self.board, self.st['insts'], self.ref)
        self.assertIsNot(out, self.board)
        st2 = M.load_board(out)
        self.assertEqual(round(M.evaluate(st2['insts'], M.resolve_ambiguous(st2['insts'], st2['place'], st2['cellset']), st2['cellset'])),
                         CURRENT_SCORE)

    def test_export_view_shape(self):
        v = M.export_view('jetzt', self.st, self.ref, self.ref, weights=M.make_weights(), board=self.board)
        self.assertEqual(v['score'], CURRENT_SCORE)
        self.assertEqual(len(v['items']), 61)
        self.assertEqual(v['moves'], 0)
        for key in ('wsum', 'thrown', 'speed', 'hands', 'weapons', 'others', 'links', 'stash'):
            self.assertIn(key, v)
        it = v['items'][0]
        for key in ('k', 'id', 'n', 'r', 'c', 'm', 'rot', 'rr', 'unsure', 'unknown'):
            self.assertIn(key, it)
        json.dumps(v)  # muss serialisierbar sein


class BoardFormatTest(unittest.TestCase):
    def test_missing_items_rejected(self):
        with self.assertRaises(ValueError):
            M.load_board({'grid': {'cols': 3, 'rows': 3}})

    def test_overlap_rejected(self):
        b = {'items': [{'id': 'Dart', 'r': 'Common', 'cells': ['A1']}, {'id': 'Dart', 'r': 'Common', 'cells': ['A1']}]}
        with self.assertRaises(ValueError):
            M.load_board(b)

    def test_item_outside_field_rejected(self):
        b = {'outside': ['A1'], 'items': [{'id': 'Dart', 'r': 'Common', 'cells': ['A1']}]}
        with self.assertRaises(ValueError):
            M.load_board(b)

    def test_bad_cell_name_rejected(self):
        with self.assertRaises(ValueError):
            M.load_board({'items': [{'id': 'Dart', 'r': 'Common', 'cells': ['1A']}]})

    def test_unknown_item_stays_fixed_and_counts_zero(self):
        b = {'items': [{'id': 'GibtEsNicht', 'r': 'Common', 'cells': ['C3', 'D3']}]}
        st = M.load_board(b)
        self.assertEqual(st['fixed'], {0})
        self.assertEqual(len(st['warnings']), 1)
        self.assertEqual(M.evaluate(st['insts'], st['place'], st['cellset']), 0)

    def test_cells_usable_defines_field(self):
        b = {'grid': {'cols': 5, 'rows': 5}, 'cells_usable': ['A1', 'B1'], 'items': [{'id': 'Dart', 'r': 'Common', 'cells': ['C1']}]}
        st = M.load_board(b)
        self.assertEqual(st['cellset'], {(0, 0), (1, 0), (2, 0)})


class WeightsTest(unittest.TestCase):
    def test_defaults(self):
        self.assertEqual(M.make_weights(), M.WEIGHTS)
        self.assertIsNot(M.make_weights(), M.WEIGHTS)

    def test_override_and_validation(self):
        self.assertEqual(M.make_weights({'w_speed': 1})['w_speed'], 1.0)
        for bad in ({'w_speed': 5}, {'w_speed': 'x'}, {'w_speed': True}, {'pierce_per': 0.2}):
            with self.assertRaises(ValueError):
                M.make_weights(bad)

    def test_catalog_has_names(self):
        cat = M.catalog()
        self.assertGreater(len(cat), 50)
        self.assertTrue(all(c['id'] and c['n'] and c['lad'] for c in cat))


if __name__ == '__main__':
    unittest.main()


class UtilityTest(unittest.TestCase):
    """Heilung/Ruestung/Schuhe zaehlen ohne Schaden: je Item Faktor (1 + w_util)."""

    def test_health_kit_counts_when_placed(self):   # Heilung: eigenes Gewicht w_heal
        board = {'grid': {'cols': 6, 'rows': 4}, 'items': [
            {'id': 'Shotgun', 'r': 'Rare', 'cells': ['A1', 'B1']},
            {'id': 'HealthKit', 'r': 'Rare', 'cells': ['D1', 'E1', 'D2', 'E2']}]}
        st = M.load_board(board)
        with_kit = M.evaluate(st['insts'], st['place'], st['cellset'])
        without = M.evaluate(st['insts'], {**st['place'], 1: None}, st['cellset'])
        self.assertAlmostEqual(with_kit / without, 1 + M.WEIGHTS['w_heal'])
        off = M.make_weights({'w_heal': 0.0})
        self.assertAlmostEqual(M.evaluate(st['insts'], st['place'], st['cellset'], weights=off),
                               M.evaluate(st['insts'], {**st['place'], 1: None}, st['cellset'], weights=off))

    def test_classification(self):
        for i in ('TrooperHelmet', 'Socks', 'PizzaSlice', 'Magnet'):
            self.assertTrue(M.is_utility(i), i)
        for i in ('LMG', 'Dice', 'SherrifStar_Character', 'Backpack_4Slot_2x2', 'HealthKit', 'BodyArmor',
                  'HeavyBoots', 'ShieldGenerator'):        # eigene Gewichte (w_heal, w_armor)
            self.assertFalse(M.is_utility(i), i)


class ArmorTest(unittest.TestCase):
    """Panzerung laut Spieldaten; Schildgenerator nur mit markierten Panzer-Items; Tempo -3 % je Panzerung."""

    def _ev(self, items, **w):
        st = M.load_board({'grid': {'cols': 8, 'rows': 6}, 'items': items})
        return M.evaluate(st['insts'], st['place'], st['cellset'], detail=True, weights=M.make_weights(w))[1]

    GUN = {'id': 'Shotgun', 'r': 'Rare', 'cells': ['A6', 'B6']}

    def test_armor_values_and_speed(self):
        d = self._ev([self.GUN, {'id': 'BodyArmor', 'r': 'Epic', 'cells': ['A1', 'B1', 'A2', 'B2']}])
        self.assertEqual(d['armor'], 4.0)
        self.assertAlmostEqual(d['speed'], -0.12, places=3)

    def test_generator_needs_marked_armor(self):
        armor = {'id': 'BodyArmor', 'r': 'Rare', 'cells': ['A1', 'B1', 'A2', 'B2']}
        near = self._ev([self.GUN, armor, {'id': 'ShieldGenerator', 'r': 'Super', 'cells': ['C1', 'D1', 'C2', 'D2']}])
        far = self._ev([self.GUN, armor, {'id': 'ShieldGenerator', 'r': 'Super', 'cells': ['G1', 'H1', 'G2', 'H2']}])
        self.assertGreater(near['protect'], near['armor'])           # repariert: Schutz > Panzerung
        self.assertEqual(far['protect'], far['armor'])              # nicht markiert: keine Reparatur

    def test_weight_prefers_armor(self):
        items = [self.GUN, {'id': 'BodyArmor', 'r': 'Super', 'cells': ['A1', 'B1', 'A2', 'B2']}]
        st = M.load_board({'grid': {'cols': 8, 'rows': 6}, 'items': items})
        on = M.evaluate(st['insts'], st['place'], st['cellset'], weights=M.make_weights({'w_armor': 1.0}))
        off = M.evaluate(st['insts'], {**st['place'], 1: None}, st['cellset'], weights=M.make_weights({'w_armor': 1.0}))
        self.assertGreater(on, off)


class MarksFromDataTest(unittest.TestCase):
    """27 Markierungsformen fehlten in selectors.json (u. a. Laserpointer): jetzt aus den Item-Daten."""

    def test_laserpointer_gives_crit(self):
        st = M.load_board({'grid': {'cols': 8, 'rows': 6}, 'items': [
            {'id': 'Shotgun', 'r': 'Rare', 'cells': ['C3', 'D3']},
            {'id': 'Laserpointer', 'r': 'Rare', 'cells': ['A3', 'B3']}]})
        lp = next(i for i in st['insts'] if i.id == 'Laserpointer')
        self.assertTrue(lp.sel)
        best = max(M.evaluate(st['insts'], {**st['place'], lp.k: (o, x, y)}, st['cellset'])
                   for o in range(len(lp.orients)) for x in range(8) for y in range(6)
                   if all((cx + x, cy + y) in st['cellset'] and (cx + x, cy + y) not in {(2, 2), (3, 2)}
                          for cx, cy in lp.orients[o][0]))
        alone = M.evaluate(st['insts'], {**st['place'], lp.k: None}, st['cellset'])
        self.assertGreater(best, alone * 1.05)


class HandsRuleTest(unittest.TestCase):
    def test_extra_weapon_without_hands_is_invalid(self):
        """Live: dritte Zweihandwaffe ohne freie Haende -> Spiel nimmt sie nicht an -> Anordnung ungueltig."""
        board = {'grid': {'cols': 8, 'rows': 6}, 'items': [
            {'id': 'Shotgun', 'r': 'Rare', 'cells': ['A1', 'B1']},
            {'id': 'Shotgun', 'r': 'Rare', 'cells': ['A3', 'B3']}]}
        st = M.load_board(board)
        both = M.evaluate(st['insts'], st['place'], st['cellset'])
        one = M.evaluate(st['insts'], {**st['place'], 1: None}, st['cellset'])
        self.assertLess(both, one)
