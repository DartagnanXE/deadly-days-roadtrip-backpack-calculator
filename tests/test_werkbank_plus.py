"""Ohne Werkbank-Upgrade nur bis Lila (Epic); mit bestaetigtem Haken hoeher."""
import os
import tempfile
import unittest
from unittest import mock

from rechner import upgrade as UP


class WerkbankPlusTest(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.p = [mock.patch.object(UP, 'WERKBANK_FILE', os.path.join(self.d.name, 'w.json')),
                  mock.patch.object(UP, '_wb', None), mock.patch.object(UP, 'BASIS_MAX', 'Epic')]
        for p in self.p:
            p.start()

    def tearDown(self):
        for p in self.p:
            p.stop()
        self.d.cleanup()

    def test_basis_stops_at_epic(self):
        self.assertEqual(UP.next_rarity('LMG', 'Rare'), 'Epic')
        self.assertIsNone(UP.next_rarity('LMG', 'Epic'))
        b = {'items': [{'id': 'Socks', 'r': 'Epic', 'cells': ['A1']}, {'id': 'Socks', 'r': 'Epic', 'cells': ['B1']}],
             'stash': []}
        self.assertEqual(UP.plan(b)[1], [])                      # kein Versuch ueber Lila

    def test_plus_allows_super_and_persists(self):
        UP.set_plus(True)
        self.assertEqual(UP.next_rarity('LMG', 'Epic'), 'Super')
        UP._wb = None                                            # neu laden: gespeichert
        self.assertTrue(UP.plus())
        self.assertTrue(UP.werkbank_state()['plus'])

    def test_suggest_plus_after_live_super(self):
        UP.note_success('Super')
        self.assertTrue(UP.werkbank_state()['suggest_plus'])
