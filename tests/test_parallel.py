"""Fast gleichzeitige Klicks: Neuberechnung, „Neu beginnen“ und „Nur planen“ duerfen sich nicht in die Quere kommen."""
import os
import tempfile
import threading
import unittest
from unittest import mock

from rechner import server as S

BOARD = {'grid': {'cols': 4, 'rows': 2}, 'items': [{'id': 'FireShoes', 'r': 'Rare', 'cells': ['A1', 'B1']}], 'stash': []}
OTHER = {'grid': {'cols': 5, 'rows': 2}, 'items': [], 'stash': []}


class ParallelTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        patch = mock.patch.object(S, 'PREFS_FILE', os.path.join(tmp.name, 'einstellungen.json'))
        patch.start()
        self.addCleanup(patch.stop)
        self.app = S.App(quick_s=.05, deep_s=.05)
        self.addCleanup(self.finish)

    def finish(self):
        self.app.reset()
        if self.app.thread is not None:
            self.app.thread.join(20)

    def between(self, action):
        """action laeuft genau zwischen „Rucksack uebernommen“ und „Rucksack gesetzt“."""
        real, done = self.app._with_coop, []

        def hook(board):
            if not done:
                done.append(1)
                action()
            return real(board)
        return mock.patch.object(self.app, '_with_coop', side_effect=hook)

    def test_reset_is_not_undone(self):
        self.app.set_board(BOARD)
        with self.between(self.app.reset):
            self.app.set_threat(60)
        self.assertIsNone(self.app.board)
        self.assertEqual(self.app.threat_level, 60)

    def test_newer_scan_wins(self):
        self.app.set_board(BOARD)
        with self.between(lambda: self.app.set_board(OTHER, source='scan')):
            self.app.set_threat(60)
        self.assertEqual(self.app.board['grid']['cols'], 5)

    def test_refused_assignment_is_not_kept(self):
        self.app.set_board({**BOARD, 'items': [{'id': 'Unknown', 'r': 'Rare', 'cells': ['A1', 'B1'], 'unsure': True}]})
        with self.between(lambda: self.app.set_board(OTHER, source='scan')), self.assertRaises(S.StaleBoard):
            self.app.assign_item(['A1', 'B1'], 'FireShoes', 'Rare')
        self.assertEqual(self.app.assigned, [])

    def test_job_is_started_before_the_next_can_wait_for_it(self):
        self.app.set_board(BOARD)
        seen, real = [], threading.Thread.start

        def start(thread):
            if thread.name.startswith('rechnung-'):
                seen.append(self.app.lock.locked())
            return real(thread)
        with mock.patch.object(threading.Thread, 'start', start):
            self.app.set_threat(70)
        self.assertEqual(seen, [True])
        self.app.thread.join(20)
        self.assertFalse(self.app.thread.is_alive())
        self.assertFalse(self.app.progress['busy'])

    def test_many_clicks_end_in_a_result(self):
        self.app.set_board(BOARD)
        clicks = [threading.Thread(target=self.app.set_threat, args=(n,)) for n in range(50, 62)]
        for c in clicks:
            c.start()
        for c in clicks:
            c.join(20)
        self.app.thread.join(20)
        self.assertFalse(self.app.progress['busy'])
        self.assertEqual(self.app.weights['threat'], self.app.threat_level)

    def test_plan_only_file_matches_session(self):
        real, inside, go = S._update_prefs, threading.Event(), threading.Event()

        def slow(changes):
            if changes == {'plan_only': False}:
                inside.set()
                go.wait(1)
            real(changes)
        with mock.patch.object(S, '_update_prefs', slow):
            first = threading.Thread(target=self.app.set_plan_only, args=(False,))
            first.start()
            inside.wait(5)
            second = threading.Thread(target=self.app.set_plan_only, args=(True,))
            second.start()
            second.join(.3)
            go.set()
            first.join(5)
            second.join(5)
        self.assertIs(self.app.plan_only, True)
        self.assertIs(S._load_prefs()['plan_only'], True)


if __name__ == '__main__':
    unittest.main()
