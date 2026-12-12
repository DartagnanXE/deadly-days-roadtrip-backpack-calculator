"""Live 11.12.2026: Aufwerten zweier Waffen im Lager scheiterte (keine freie Hand) und F9 wiederholte es dreimal.
Jetzt: fehlgeschlagenes Aufwerten wird weggelassen (board['no_merge']), der Rest des Plans laeuft."""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from rechner import upgrade as UP  # noqa: E402


class NoMergeTest(unittest.TestCase):
    def test_skipped_merge_is_not_planned(self):
        b = {'grid': {'cols': 6, 'rows': 4}, 'items': [],
             'stash': [{'id': 'Pistol', 'r': 'Common'}, {'id': 'Pistol', 'r': 'Common'},
                       {'id': 'Grenade', 'r': 'Common'}, {'id': 'Grenade', 'r': 'Common'}]}
        self.assertEqual(sorted(m['id'] for m in UP.plan(b)[1]), ['Grenade', 'Pistol'])
        b2 = {**b, 'no_merge': [['Pistol', 'Common']]}
        self.assertEqual([m['id'] for m in UP.plan(b2)[1]], ['Grenade'])


if __name__ == '__main__':
    unittest.main()
