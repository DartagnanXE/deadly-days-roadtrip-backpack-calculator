"""Bugwelle 12.12.2026 23:08-23:14 (live): Item hing am Zeiger -> Lagerleiste verdeckt -> F8 las 8 von 28 und meldete
„lueckenlos“ -> Plan verkaufte die ausgegraute Teslaspule; „Bestaetigen“ in der Pruefkarte traf das falsche Item
(Erste-Hilfe-Kasten wurde zum Magneten); Aufwertung mit geratener Seltenheit scheiterte dreimal."""
import os
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from rechner import server as S  # noqa: E402
from rechner import sweep as SW  # noqa: E402
from rechner import upgrade as UP  # noqa: E402


class ShapeFitsTest(unittest.TestCase):
    def test_exact_shape_required(self):
        self.assertTrue(S.shape_fits('Magnet', ['D12']))
        self.assertFalse(S.shape_fits('Magnet', ['E11', 'F11', 'E12', 'F12']))   # der falsche „Magnet“
        self.assertTrue(S.shape_fits('HealthKit', ['E11', 'F11', 'E12', 'F12']))
        self.assertTrue(S.shape_fits('Unknown', ['A1']))                          # unbekannt: nicht pruefbar

    def test_wrong_correction_refused(self):
        app = S.App(quick_s=0.3, deep_s=0.3, procs=1)
        try:
            board = {'items': [{'id': 'Magnet', 'r': 'Epic', 'cells': ['E11', 'F11', 'E12', 'F12'],
                                'corrected_from': 'HealthKit'}]}
            with self.assertRaisesRegex(ValueError, 'andere Form'):
                app._remember_corrections(board)
            self.assertEqual(app.corrections, {})
        finally:
            app.shutdown()


class StashGapTest(unittest.TestCase):
    def test_big_gap_blocks_build(self):
        info = dict(count=9, game_count=26, scrolling=True, complete=True)
        self.assertEqual(S.hidden_stash(info), 17)
        self.assertGreater(S.hidden_stash(info), S.STASH_MISS_MAX)

    def test_sweep_without_bar_but_hidden_items_drops_and_aborts(self):
        sw = SW.Sweep.__new__(SW.Sweep)
        sw.to_screen = lambda x, y: (x, y)
        sw.stopped, sw.game_hwnd = (lambda: False), (lambda: 1)
        res = {'grid': {'x0': 700, 'y0': 147, 'pitch': 66}, 'stash': [{}] * 8, 'lager_count': (28, 14)}
        with mock.patch('rechner.mouse.place') as place, mock.patch('rechner.mouse.hold') as hold, \
                mock.patch.object(SW.time, 'sleep'), mock.patch.object(SW, '_u32', create=True) as u32:
            u32.GetForegroundWindow.return_value = 1
            self.assertTrue(sw._hidden_by_cursor(res))
        place.assert_called_once()
        x, _ = place.call_args[0]
        self.assertAlmostEqual(x, 700 - SW.DROP_LEFT * 66, delta=1)      # freies Holz im Lager, nicht im Rucksack
        hold.assert_called_once()
        ok = {**res, 'stash': [{}] * 28}
        self.assertFalse(sw._hidden_by_cursor(ok))                       # alles sichtbar: nichts tun
        sw.stopped = lambda: True
        with self.assertRaises(SW.Aborted):                              # F10: nie mehr klicken
            sw._hidden_by_cursor(res)

    def test_stop_or_focus_loss_while_moving_prevents_click(self):
        res = {'grid': {'x0': 700, 'y0': 147, 'pitch': 66}, 'stash': [{}] * 8, 'lager_count': (28, 14)}
        for stops, fronts in (([False, True], [1, 1]), ([False, False], [1, 2])):   # vor / nach der Mausbewegung
            sw = SW.Sweep.__new__(SW.Sweep)
            sw.to_screen, sw.game_hwnd = (lambda x, y: (x, y)), (lambda: 1)
            sw.stopped = mock.Mock(side_effect=stops)
            with mock.patch('rechner.mouse.place'), mock.patch('rechner.mouse.hold') as hold, \
                    mock.patch.object(SW.time, 'sleep'), mock.patch.object(SW, '_u32', create=True) as u32:
                u32.GetForegroundWindow.side_effect = fronts
                with self.assertRaises(SW.Aborted):
                    sw._hidden_by_cursor(res)
            hold.assert_not_called()


class UnsureMergeTest(unittest.TestCase):
    def test_unsure_bag_items_never_merged(self):
        board = {'items': [{'id': 'Magnet', 'r': 'Epic', 'cells': ['D12'], 'unsure': True, 'disabled': True},
                           {'id': 'Magnet', 'r': 'Epic', 'cells': ['F3']}], 'stash': []}
        _, merges = UP.plan(board)
        self.assertEqual(merges, [])
        board['items'][0]['unsure'] = False                             # Seltenheit bestaetigt: darf aufwerten
        _, merges = UP.plan(board)
        self.assertEqual(len(merges), 1)


class ZweitmeinungRunde5Test(unittest.TestCase):
    """GPT-Zweitmeinung 12.12. 23:32 zum Bugwellen-Commit."""

    def setUp(self):
        self.app = S.App(quick_s=0.3, deep_s=0.3, procs=1)

    def tearDown(self):
        self.app.shutdown()

    def test_build_plan_blocks_big_gap(self):
        self.app.views = {'optimal': {'items': [], 'stash': []}, 'jetzt': {'items': [], 'stash': []}}
        self.app.board = {'items': [], 'stash': [],
                          'stash_info': dict(count=9, game_count=26, scrolling=True, complete=True)}
        with self.assertRaisesRegex(ValueError, 'nicht vollständig gelesen'):
            self.app.build_plan()

    def test_corrections_all_or_nothing(self):
        board = {'items': [{'id': 'Gem', 'r': 'Epic', 'cells': ['A1'], 'corrected_from': 'Dart'},
                           {'id': 'Magnet', 'r': 'Epic', 'cells': ['B1', 'C1', 'B2', 'C2'], 'corrected_from': 'HealthKit'}]}
        with self.assertRaises(ValueError):
            self.app._remember_corrections(board)
        self.assertEqual(self.app.corrections, {})                    # auch die gueltige erste nicht

    def test_turning_grey_in_place_updates_board(self):
        base = {'grid': {'cols': 6, 'rows': 6}, 'cells_usable': ['A1', 'B1'],
                'items': [{'id': 'Magnet', 'r': 'Epic', 'cells': ['A1'], 'rot': 0}], 'stash': []}
        self.app.apply_detection(base)
        grey = {**base, 'items': [{'id': 'Magnet', 'r': 'Epic', 'cells': ['A1'], 'rot': 0, 'disabled': True,
                                   'unsure': True}]}
        self.app.apply_detection(grey)
        self.assertTrue(self.app.board['items'][0].get('disabled'))   # Verkaufsschutz greift

    def test_failed_sweep_invalidates_fresh_state(self):
        self.app.last_sweep = 123.0
        fake = mock.Mock()
        fake.Aborted = SW.Aborted
        fake.Sweep.return_value.run.side_effect = SW.Aborted('Lager nicht lesbar')
        with mock.patch.dict(sys.modules, {'rechner.sweep': fake, 'rechner.autocap': mock.Mock()}):
            self.app.sweep_scan()
        self.assertIsNone(self.app.last_sweep)


class SweepRunGapTest(unittest.TestCase):
    """Sweep.run: keine Leiste + Luecke -> ablegen und neu lesen; bleibt die Luecke (oder fehlt die Zahl): Abbruch."""

    def _sweep(self, second):
        sw = SW.Sweep.__new__(SW.Sweep)
        sw.to_screen = lambda x, y: (x, y)
        sw.stopped = lambda: False
        sw.game_hwnd = lambda: 1
        first = {'grid': {'x0': 700, 'y0': 147, 'pitch': 66}, 'stash': [{}] * 8, 'lager_count': (28, 14), 'items': []}
        shots = iter([first, second])
        sw.capture = lambda: (object(), 'ok')
        return sw, shots

    def _run(self, second):
        sw, shots = self._sweep(second)
        with mock.patch.object(SW, '_ON_WINDOWS', True), mock.patch.object(SW, '_u32', create=True) as u32, \
                mock.patch.object(SW.DI, 'detect', side_effect=lambda img: next(shots)), \
                mock.patch('rechner.mouse.place'), mock.patch('rechner.mouse.hold'), mock.patch.object(SW.time, 'sleep'):
            u32.GetForegroundWindow.return_value = 1
            return sw.run()

    def test_gap_stays_aborts(self):
        with self.assertRaisesRegex(SW.Aborted, 'nicht lesbar'):
            self._run({'grid': {'x0': 700, 'y0': 147, 'pitch': 66}, 'stash': [{}] * 8, 'lager_count': (28, 14)})

    def test_missing_count_after_drop_aborts(self):
        with self.assertRaisesRegex(SW.Aborted, 'nicht lesbar'):
            self._run({'grid': {'x0': 700, 'y0': 147, 'pitch': 66}, 'stash': [{}] * 8})

    def test_recovered_after_drop(self):
        ok = {'grid': {'x0': 700, 'y0': 147, 'pitch': 66}, 'stash': [{}] * 14, 'lager_count': (14, 14), 'items': []}
        res, _ = self._run(ok)
        self.assertEqual(len(res['stash']), 14)


if __name__ == '__main__':
    unittest.main()
