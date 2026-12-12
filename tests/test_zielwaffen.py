"""Zielwaffen sammeln (0.9.6): Speicherung, Route, nie verkaufen, Lagerplatz zuerst, immer zusammenfuehren,
Schrott-Budget-Vorrang, Warnung bei uebervollem Lager."""
import http.client
import json
import logging
import os
import sys
import tempfile
import threading
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from rechner import budget as BU  # noqa: E402
from rechner import model as M  # noqa: E402
from rechner import server as S  # noqa: E402
from rechner import upgrade as UP  # noqa: E402

S.LOG.setLevel(logging.CRITICAL)
ECON = {'mult': {'Common': 1.0, 'Uncommon': 1.5, 'Rare': 2.0, 'Epic': 3.0}, 'repair_base': 12, 'sell_base': 8,
        'sell_intact': 1.5}


def stash(*entries):
    return [dict(id=i, r=r, k=n, y=10 * n) for n, (i, r) in enumerate(entries)]


def views(st, gain=True):
    """Minimale Jetzt-/Optimal-Ansicht; gain=True: Plan lohnt sich (Umbau), sonst nur Lager-Ueberlauf."""
    J = dict(items=[], stash=st, weapons=[], score=100.0)
    V = dict(items=[], stash=st, weapons=[], score=200.0 if gain else 100.0)
    return J, V


def sold(plan):
    return [i for i, _ in plan['sell'] + plan['sell_after']]


class SellAndStashTest(unittest.TestCase):
    def test_target_never_sold_even_when_weapon_type_excluded(self):
        st = stash(('AK47', 'Uncommon'), ('Revolver', 'Uncommon'), ('Knife', 'Common'))
        for gain in (True, False):
            plan = S.make_build_plan(*views(st, gain), set(), set(), 0, None, None, only='nah', targets={'AK47'})
            self.assertNotIn('AK47', sold(plan))          # ausgeschlossene Art (fern), aber Zielwaffe
            self.assertIn('Revolver', sold(plan))         # ausgeschlossene Art ohne Schutz: verkauft wie bisher

    def test_targets_get_stash_room_first(self):
        st = stash(('Dice', 'Epic'), ('Pistol', 'Common'), ('Magnet', 'Legendary'), ('Pistol', 'Common'))
        for gain in (True, False):
            plan = S.make_build_plan(*views(st, gain), set(), set(), 2, None, None, targets={'Pistol'})
            self.assertEqual(sorted(sold(plan)), ['Dice', 'Magnet'])   # seltener, aber kein Ziel: zuerst verkauft
            plan = S.make_build_plan(*views(st, gain), set(), set(), 3, None, None, targets={'Pistol'})
            self.assertEqual(sold(plan), ['Dice'])                    # Rest nach Seltenheit wie bisher

    def test_without_targets_behaviour_unchanged(self):
        st = stash(('Dice', 'Epic'), ('Pistol', 'Common'), ('Magnet', 'Legendary'))
        plan = S.make_build_plan(*views(st), set(), set(), 2, None, None)
        self.assertEqual(sold(plan), ['Pistol'])

    def test_warning_only_when_targets_alone_overfill(self):
        st = stash(('Pistol', 'Common'), ('Pistol', 'Uncommon'), ('UZI', 'Common'), ('Dice', 'Rare'))
        self.assertIsNone(S.target_warning(st, {'Pistol', 'UZI'}, 3))
        warn = S.target_warning(st, {'Pistol', 'UZI'}, 2)
        self.assertIn('Zielwaffen', warn)
        self.assertIn('3', warn)
        plan = S.make_build_plan(*views(st), set(), set(), 2, None, None, targets={'Pistol', 'UZI'})
        self.assertEqual(sold(plan), ['Dice'])                        # nichts davon still verkauft


class MergeTest(unittest.TestCase):
    def test_tmp_merge_of_target_kept_even_if_result_would_be_sold(self):
        res = UP.next_rarity('AK47', 'Uncommon')
        self.assertIsNotNone(res)
        mg = dict(op='merge', id='AK47', r='Uncommon', src={'where': 'lager'}, dst={'where': 'tmp'}, repair=[])
        merges, sell = S.useful_merges([mg], [('AK47', res)], None)
        self.assertEqual(merges, [])                                  # ohne Ziel: Teile verkaufen
        merges, sell = S.useful_merges([mg], [('AK47', res)], None, {'AK47'})
        self.assertEqual(merges, [mg])
        self.assertEqual(sell, [('AK47', res)])

    def test_banned_target_is_merged_other_banned_not(self):
        board = {'grid': {'cols': 6, 'rows': 4}, 'items': [], 'only': 'nah',
                 'stash': [{'id': 'AK47', 'r': 'Uncommon'}, {'id': 'AK47', 'r': 'Uncommon'},
                           {'id': 'Revolver', 'r': 'Uncommon'}, {'id': 'Revolver', 'r': 'Uncommon'}]}
        self.assertEqual(UP.plan(board)[1], [])                       # bisher: ausgeschlossene Art nie aufwerten
        merges = UP.plan(S.merge_board(board, {'AK47'}))[1]
        self.assertEqual([m['id'] for m in merges], ['AK47'])
        self.assertIs(S.merge_board(board, set()), board)                 # ohne Ziele: Board unveraendert
        free = {**board, 'only': None}
        self.assertIs(S.merge_board(free, {'AK47'}), free)                # nichts ausgeschlossen: unveraendert
        self.assertIs(S.merge_board({'items': 'x'}, {'AK47'})['items'], 'x')   # kaputtes Format: Fehler kommt spaeter


class BudgetProtectTest(unittest.TestCase):
    def setUp(self):
        self.board = {'grid': {'cols': 6, 'rows': 4}, 'items': [{'id': 'Shotgun', 'r': 'Rare', 'cells': ['A1', 'B1']}],
                      'stash': [{'id': 'Dice', 'r': 'Rare', 'new': True}, {'id': 'Grenade', 'r': 'Common', 'new': True},
                                {'id': 'Magazines', 'r': 'Rare', 'new': True}]}
        self.st = M.load_board(self.board)
        self.place = dict(self.st['place'])
        free = iter([(2, 0), (0, 2), (4, 2)])
        for i in self.st['insts']:
            if getattr(i, 'si', None) is not None:
                x, y = next(free)
                o = next(o for o in range(len(i.orients)) if all((cx + x, cy + y) in self.st['cellset'] for cx, cy in i.orients[o][0]))
                self.place[i.k] = (o, x, y)

    def skips(self, protect=frozenset()):
        return BU.choose_skips(self.st['insts'], self.place, self.st['cellset'], None, self.board['stash'], ECON,
                               scrap=30, gain=0, protect=protect)

    def test_protected_items_are_skipped_last(self):
        base = self.skips()
        self.assertTrue(base)
        prot = self.skips({self.board['stash'][base[0]]['id']})
        self.assertTrue(prot)
        self.assertNotIn(base[0], prot)                                  # geschuetzt: nicht als Erstes im Lager gelassen

    def test_protected_skip_brings_no_sell_gain(self):
        ids = {e['id'] for e in self.board['stash']}
        self.assertGreaterEqual(len(self.skips(ids)), len(self.skips()))   # ohne Erloes: mindestens so viele


class StorageAndRouteTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.patch = mock.patch.object(S, 'TARGETS_FILE', os.path.join(cls.tmp.name, 'ziel.json'))
        cls.patch.start()
        cls.app = S.App(quick_s=0.5, deep_s=0.5, procs=1)
        cls.srv = S.make_server(cls.app, port=0)
        cls.port = cls.srv.server_address[1]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        cls.app.shutdown()
        cls.patch.stop()
        cls.tmp.cleanup()

    def post(self, path, body):
        c = http.client.HTTPConnection('127.0.0.1', self.port, timeout=10)
        c.request('POST', path, json.dumps(body), {'Content-Type': 'application/json', 'Host': f'127.0.0.1:{self.port}'})
        r = c.getresponse()
        data = json.loads(r.read())
        c.close()
        return r.status, data

    def test_persist_and_validate(self):
        self.app.set_targets('Katana', True)
        self.assertEqual(S._load_targets(), set(S.DEFAULT_TARGETS) | {'Katana'})   # Standard: MP, Maschinenpistole, LMG
        self.assertIn('Katana', self.app.state()['targets'])
        self.app.set_targets('Katana', False)
        self.assertEqual(S._load_targets(), set(S.DEFAULT_TARGETS))
        for bad in ('Dice', '../../etc', None, 5):                     # Dice ist keine Waffe
            with self.assertRaises(ValueError):
                self.app.set_targets(bad, True)
        with self.assertRaises(ValueError):
            self.app.set_targets('Katana', 'ja')

    def test_route(self):
        code, st = self.post('/targets', {'id': 'Pistol', 'on': True})
        self.assertEqual(code, 200)
        self.assertEqual(st['targets'], sorted(set(S.DEFAULT_TARGETS) | {'Pistol'}))
        self.assertIn('target_warning', st)
        self.assertEqual(self.post('/targets', {'id': 'Magnet', 'on': True})[0], 400)
        code, st = self.post('/targets', {'id': 'Pistol', 'on': False})
        self.assertEqual((code, st['targets']), (200, sorted(S.DEFAULT_TARGETS)))
        with open(S.TARGETS_FILE, encoding='utf-8') as f:
            self.assertEqual(json.load(f), sorted(S.DEFAULT_TARGETS))

    def test_state_warns_when_targets_overfill(self):
        self.app.set_lager_cap(1)
        self.app.set_targets('UZI', True)
        try:
            self.app.set_board({'grid': {'cols': 4, 'rows': 2}, 'items': [],
                                'stash': [{'id': 'UZI', 'r': 'Common', 'list_y': 10}, {'id': 'UZI', 'r': 'Rare', 'list_y': 20}]})
            self.assertIn('Zielwaffen', self.app.state()['target_warning'])
        finally:
            self.app.set_targets('UZI', False)
            self.app.reset()


if __name__ == '__main__':
    unittest.main()
