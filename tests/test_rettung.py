"""Rettungsmodus (rettung.py), verdeckter Lagerkopf und Zuweisen ueber mehrere Felder. Anlass live 13.12.2026 16:35."""
import os
import unittest
from unittest import mock

import numpy as np

from rechner import anpassung as N
from rechner import detect_grid as DG
from rechner import rettung as Q
from rechner import server as S
from test_anpassung import DATA, FULL, as_app, landmark, shot

RIGHT = {('Snake', ('F6', 'F7', 'G6')), ('Lighter', ('H7',)), ('Scope', ('I7',)), ('Dart', ('E8',)),
         ('AK47', ('G8', 'H8', 'I8'))}


class ScoreTest(unittest.TestCase):
    G = {'empty': ['A1', 'A2']}

    def test_poor_and_order(self):
        sure = [{'id': 'AK47', 'cells': ['A1', 'B1', 'C1'], 'conf': .9}]
        split = [{'id': 'Dart', 'cells': ['A1'], 'conf': .5, 'unsure': True}, {'id': 'Unknown', 'cells': ['B1'], 'conf': 0}]
        self.assertFalse(Q.poor(sure))
        self.assertTrue(Q.poor(split) and Q.poor(None))
        self.assertFalse(Q.poor([{'id': 'Magnet', 'cells': ['A1'], 'unsure': True, 'disabled': True}] * 4))   # graue Items
        self.assertGreater(Q.score(self.G, sure), Q.score(self.G, split))
        self.assertGreater(Q.score(self.G, split), Q.score(None, None))


class PartlyHiddenHeadTest(unittest.TestCase):
    def test_overlay_over_part_of_the_head(self):
        a = landmark()
        a[10:120, 15:110] = (40, 40, 45)
        n = N.Anpassung()
        n.measure(a, FULL)
        self.assertTrue(n.found)
        self.assertFalse(N.partly_visible(landmark(), (0, 0, 1862, 1048)))       # 3 % falsche Groesse
        self.assertFalse(N.partly_visible(np.zeros((1080, 1920, 3), np.uint8), FULL))


@unittest.skipUnless(os.path.exists(os.path.join(DATA, 'kollege_treppe', 'inventar.png')), 'Spielbild fehlt')
class RescueTest(unittest.TestCase):
    def setUp(self):
        Q._failed.clear()

    def test_rescue_alone_finds_the_bag(self):
        from rechner import detect_items as D
        with mock.patch.object(DG, '_fixed_grid', lambda a, f: None):            # nur der Rettungsmodus
            res = D.detect(as_app(shot('kollege_treppe')))
        self.assertEqual({(i['id'], tuple(sorted(i['cells']))) for i in res['items']}, RIGHT)
        self.assertEqual(len(res['cells_usable']), 18)

    def test_shifted_interface(self):
        from rechner import detect_items as D
        a = shot('kollege_treppe').copy()
        bag = a[560:1000, 1180:1720].copy()
        a[560:1000, 1180:1720] = a[300:340, 700:740].mean(axis=(0, 1))
        a[560 + 20:1000 + 20, 1180 - 44:1720 - 44] = bag                          # Rucksack an ungewohnter Stelle
        res = D.detect(as_app(a))
        self.assertEqual(sorted(i['id'] for i in res['items']), sorted(i for i, _ in RIGHT))

    def test_good_results_are_never_touched_and_failures_not_repeated(self):
        from rechner import detect_items as D
        with mock.patch.object(Q, 'improve', side_effect=AssertionError('darf nicht laufen')):
            D.detect(as_app(shot('kollege_1440')))
        g = {'grid': {'x0': 1, 'y0': 2, 'pitch': 66}, 'empty': []}
        bad = [{'id': 'Unknown', 'cells': ['A1'], 'conf': 0, 'unsure': True}]
        a = np.zeros((1080, 1920, 3), np.float32)
        self.assertEqual(Q.improve(a, 400, g, bad, lambda q: bad), (g, bad))
        with mock.patch.object(Q, 'corners', side_effect=AssertionError('schon versucht')):
            self.assertEqual(Q.improve(a, 400, g, bad, lambda q: bad), (g, bad))


class NoBlindFixTest(unittest.TestCase):
    """Der Rettungsmodus darf ein unbekanntes Item nie dadurch „loesen“, dass er es uebersieht."""
    def grid(self, x0, occupied, empty=()):
        return {'grid': {'x0': x0, 'y0': 147.0, 'pitch': 66.0}, 'occupied': list(occupied), 'empty': list(empty)}

    def test_covers(self):
        old = self.grid(701.0, ['C3', 'D3', 'E3'])
        self.assertTrue(Q.covers(old, self.grid(703.0, ['C3', 'D3', 'E3', 'A1'])))
        self.assertTrue(Q.covers(old, self.grid(701.0 + 30, ['C3', 'D3', 'E3'])))
        self.assertFalse(Q.covers(old, self.grid(701.0, [], ['C3', 'D3', 'E3'])))
        self.assertFalse(Q.covers(old, self.grid(701.0, ['C3'], ['D3', 'E3'])))
        self.assertTrue(Q.covers(None, self.grid(701.0, [])))
        many = [f'{c}{r}' for c in 'ABCDE' for r in (1, 2, 3, 4)]            # 2 von 20 fehlen: nur ohne unbekanntes Item erlaubt
        less = self.grid(701.0, [n for n in many if n not in ('E3', 'E4')])
        self.assertTrue(Q.covers(self.grid(701.0, many), less))
        self.assertFalse(Q.covers(self.grid(701.0, many), less, {'E3', 'E4'}))

    def test_grid_that_loses_the_unknown_item_is_refused(self):
        Q._failed.clear()
        empty = [f'{c}{r}' for c in 'ABCDE' for r in (5, 6, 7)]
        old = self.grid(701.0, ['C3', 'D3', 'E3'], empty)
        bad = [{'id': 'Unknown', 'cells': ['C3', 'D3', 'E3'], 'conf': 0, 'unsure': True}]
        a = np.zeros((1080, 1920, 3), np.float32)
        with mock.patch.object(Q, 'corners', lambda *x: ([(5.0, 5.0, 66.0)], (0, 0, 9, 9))), \
                mock.patch.object(DG, '_bag_cells', lambda *x: (set(range(15)), {})), \
                mock.patch.object(DG, 'grid_result', lambda *x: self.grid(705.0, [], empty)):
            self.assertIs(Q.improve(a, 400, old, bad, lambda g: [])[1], bad)

    def test_without_grid_other_pictures_are_tried_again(self):
        Q._failed.clear()
        tried = []
        with mock.patch.object(Q, 'corners', lambda *x: (tried.append(1), ([], None))[1]):
            for value in (0, 0, 200):
                Q.improve(np.full((1080, 1920, 3), value, np.float32), 400, None, None, lambda g: [])
        self.assertEqual(len(tried), 2)


class AssignTest(unittest.TestCase):
    def board(self):
        def it(i, c, r='Uncommon', unsure=True):
            return {'id': i, 'r': r, 'cells': c, 'conf': .5, 'unsure': unsure}
        return {'grid': {'cols': 14, 'rows': 12}, 'cells_usable': ['G8', 'H8', 'I8', 'H7', 'I7'],
                'items': [it('Lighter', ['H7'], unsure=False), it('Dart', ['I7'], 'Rare'), it('Dart', ['G8']),
                          it('Unknown', ['H8']), it('Gem', ['I8'])]}

    def test_bigger_item_takes_unsure_neighbours(self):
        self.assertEqual(S.place_over('AK47', ['H8'], 'Uncommon', self.board()), ((6, 7), (7, 7), (8, 7)))
        for item, cells in (('Snake', ['H8']), ('AK47', ['H7']), ('AK47', ['A1'])):
            with self.assertRaises(ValueError, msg=item):
                S.place_over(item, cells, 'Uncommon', self.board())

    def test_chosen_rarity_counts_for_neighbours(self):
        b = self.board()
        b['items'][2]['r'] = b['items'][4]['r'] = 'Rare'           # nur das angeklickte Feld falsch eingefaerbt
        self.assertEqual(S.place_over('AK47', ['H8'], 'Rare', b), ((6, 7), (7, 7), (8, 7)))
        with self.assertRaises(ValueError):
            S.place_over([], ['H8'], 'Rare', b)

    def test_outdated_card_is_refused(self):
        app = S.App(quick_s=0.3, deep_s=0.3, procs=1)
        try:
            b = self.board()
            b['items'][3] = {'id': 'Lighter', 'r': 'Uncommon', 'cells': ['H8'], 'conf': .9, 'unsure': False}
            app.set_board(b, source='scan')
            with self.assertRaisesRegex(ValueError, 'inzwischen'):
                app.assign_item(['H8'], 'AK47', 'Uncommon', 'Unknown')     # Karte zeigte noch „Unknown“
            with self.assertRaisesRegex(ValueError, 'inzwischen'):
                app.set_board(self.board(), base={})
            self.assertIn('Lighter', {i['id'] for i in app.board['items'] if i['cells'] == ['H8']})
        finally:
            app.shutdown()

    def test_merged_unknown_is_not_silently_relabelled(self):
        app = S.App(quick_s=0.3, deep_s=0.3, procs=1)
        try:
            app.set_board(self.board(), source='scan')
            app.assign_item(['H8'], 'AK47', 'Uncommon', 'Unknown')
            again = self.board()
            again['items'] = again['items'][:2] + [{'id': 'Unknown', 'r': 'Uncommon', 'cells': ['G8', 'H8', 'I8'], 'conf': 0,
                                                    'unsure': True}]
            app.set_board(again, source='scan')                            # anderes Erkennungsbild: wieder nachfragen
            self.assertIn('Unknown', {i['id'] for i in app.board['items']})
        finally:
            app.shutdown()

    def test_assignment_survives_rescan(self):
        app = S.App(quick_s=0.3, deep_s=0.3, procs=1)
        try:
            app.set_board(self.board(), source='scan')
            app.assign_item(['H8'], 'AK47', 'Uncommon')

            def got():
                return {(i['id'], tuple(sorted(i['cells']))) for i in app.board['items']}
            want = {('Lighter', ('H7',)), ('Dart', ('I7',)), ('AK47', ('G8', 'H8', 'I8'))}
            self.assertEqual(got(), want)
            self.assertIsNone(S.scan_doubt(app.board))                             # F9 wieder frei
            app.set_board(self.board(), source='scan')                             # F9 scannt neu: gleich falsch erkannt
            self.assertEqual(got(), want)
            changed = self.board()
            changed['items'][2] = {'id': 'Grenade', 'r': 'Common', 'cells': ['G8'], 'conf': .9, 'unsure': False}
            app.set_board(changed, source='scan')                                  # dort liegt jetzt etwas anderes
            self.assertNotIn('AK47', {i['id'] for i in app.board['items']})
            with self.assertRaises(ValueError):
                app.assign_item('H8', 'AK47', 'Uncommon')
        finally:
            app.shutdown()


if __name__ == '__main__':
    unittest.main()
