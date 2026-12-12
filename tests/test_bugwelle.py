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
        res = {'grid': {'x0': 700, 'y0': 147, 'pitch': 66}, 'stash': [{}] * 8, 'lager_count': (28, 14)}
        with mock.patch('rechner.mouse.place') as place, mock.patch('rechner.mouse.hold') as hold, \
                mock.patch.object(SW.time, 'sleep'):
            self.assertTrue(sw._hidden_by_cursor(res))
        place.assert_called_once()
        x, _ = place.call_args[0]
        self.assertAlmostEqual(x, 700 - SW.DROP_LEFT * 66, delta=1)      # freies Holz im Lager, nicht im Rucksack
        hold.assert_called_once()
        ok = {**res, 'stash': [{}] * 28}
        self.assertFalse(sw._hidden_by_cursor(ok))                       # alles sichtbar: nichts tun


class UnsureMergeTest(unittest.TestCase):
    def test_unsure_bag_items_never_merged(self):
        board = {'items': [{'id': 'Magnet', 'r': 'Epic', 'cells': ['D12'], 'unsure': True, 'disabled': True},
                           {'id': 'Magnet', 'r': 'Epic', 'cells': ['F3']}], 'stash': []}
        _, merges = UP.plan(board)
        self.assertEqual(merges, [])
        board['items'][0]['unsure'] = False                             # Seltenheit bestaetigt: darf aufwerten
        _, merges = UP.plan(board)
        self.assertEqual(len(merges), 1)


if __name__ == '__main__':
    unittest.main()
