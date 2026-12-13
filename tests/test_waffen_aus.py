"""Items abwaehlen: abgewaehlte Waffen/Schuhe/Items und Verstaerker nur fuer die abgeschaltete
Waffenart werden nie eingeplant und immer verkauft; Zielwaffen haben Vorrang, nie verkaufen schuetzt weiter."""
import http.client
import json
import logging
import os
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from rechner import model as M  # noqa: E402
from rechner import server as S  # noqa: E402
from rechner import upgrade as UP  # noqa: E402

S.LOG.setLevel(logging.CRITICAL)
SMG_BAG = dict(k=0, id='SMG', r='Epic', c=[[0, 0], [1, 0], [0, 1], [1, 1]], rr=0, rot=0)


def view(items, stash, score=100):
    return dict(score=score, items=items, stash=stash, weapons=[], exp_placed=[])


def sold(plan):
    return sorted(i for i, _ in plan['sell'] + plan['sell_after'])


def wait_for(fn, timeout=30.0):
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout:
        v = fn()
        if v:
            return v
        time.sleep(0.1)
    return None


class IsBannedTest(unittest.TestCase):
    def test_excluded_items_are_banned(self):
        board = {'excluded': ['Pistol', 'FireShoes']}
        self.assertTrue(M.is_banned('Pistol', board))
        self.assertTrue(M.is_banned('FireShoes', board))              # auch Nicht-Waffen (Schuhe)
        self.assertFalse(M.is_banned('Revolver', board))
        self.assertFalse(M.is_banned('Pistol', {}))
        self.assertFalse(M.is_banned('Pistol', None))

    def test_buff_for_switched_off_class_is_banned(self):
        self.assertTrue(M.is_banned('BoxingGlove', {'only': 'fern'}))  # nur Nahkampf-Verstaerker
        self.assertFalse(M.is_banned('BoxingGlove', {'only': 'nah'}))
        self.assertFalse(M.is_banned('BoxingGlove', {'only': None}))
        self.assertFalse(M.is_banned('Laserpointer', {'only': 'fern'}))  # verstaerkt beide Arten
        self.assertTrue(M.is_banned('Katana', {'only': 'fern'}))         # bisheriges Verhalten bleibt

    def test_server_aliases_point_to_model(self):
        self.assertIs(S.is_buff, M.is_buff)
        self.assertIs(S.buff_class, M.buff_class)
        self.assertEqual(S.buff_class('BoxingGlove'), 'nah')

    def test_load_board_drops_excluded(self):
        board = {'grid': {'cols': 6, 'rows': 4}, 'excluded': ['FireShoes'],
                 'items': [{'id': 'FireShoes', 'r': 'Rare', 'cells': ['A1', 'B1']}],
                 'stash': [{'id': 'FireShoes', 'r': 'Common'}, {'id': 'Socks', 'r': 'Common'}]}
        st = M.load_board(board)
        self.assertEqual(st['banned'], {0})                            # Rucksack: raus
        self.assertEqual([st['insts'][k].id for k in st['stash_ks']], ['Socks'])   # Lager: kein Kandidat

    def test_upgrade_skips_excluded(self):
        board = {'grid': {'cols': 6, 'rows': 4}, 'items': [], 'excluded': ['Pistol'],
                 'stash': [{'id': 'Pistol', 'r': 'Common'}, {'id': 'Pistol', 'r': 'Common'}]}
        self.assertEqual(UP.plan(board)[1], [])
        self.assertEqual(len(UP.plan({**board, 'excluded': []})[1]), 1)


class BuildPlanTest(unittest.TestCase):
    def test_excluded_weapon_sold_with_free_room(self):
        stash = [dict(k=1, id='Pistol', r='Rare'), dict(k=2, id='Revolver', r='Uncommon')]
        V = view([SMG_BAG], stash)
        plan = S.make_build_plan(V, V, set(), set(), 6, None, None, only='fern', excluded={'Pistol'})
        self.assertEqual(sold(plan), ['Pistol'])                       # Lager hat Platz, trotzdem raus

    def test_melee_buff_sold_with_free_room_in_ranged_mode(self):
        stash = [dict(k=1, id='BoxingGlove', r='Rare'), dict(k=2, id='Laserpointer', r='Common')]
        V = view([SMG_BAG], stash)
        self.assertEqual(sold(S.make_build_plan(V, V, set(), set(), 6, None, None, only='fern')), ['BoxingGlove'])
        self.assertEqual(sold(S.make_build_plan(V, V, set(), set(), 6, None, None, only=None)), [])

    def test_excluded_shoe_sold(self):
        stash = [dict(k=1, id='FireShoes', r='Rare'), dict(k=2, id='Socks', r='Common')]
        V = view([SMG_BAG], stash)
        self.assertEqual(sold(S.make_build_plan(V, V, set(), set(), 6, None, None, excluded={'FireShoes'})),
                         ['FireShoes'])

    def test_never_sell_and_target_protect(self):
        stash = [dict(k=1, id='Pistol', r='Rare'), dict(k=2, id='BoxingGlove', r='Rare'),
                 dict(k=3, id='FireShoes', r='Rare')]
        V = view([SMG_BAG], stash)
        plan = S.make_build_plan(V, V, {'BoxingGlove', 'FireShoes'}, set(), 6, None, None, only='fern',
                                 targets={'Pistol'}, excluded={'Pistol', 'FireShoes'})
        self.assertEqual(sold(plan), [])

    def test_excluded_in_bag_forces_rebuild(self):
        J = view([dict(SMG_BAG, id='Pistol')], [], score=100)
        V = view([], [dict(k=0, id='Pistol', r='Epic', from_bag=True)], score=100)
        plan = S.make_build_plan(J, V, set(), set(), 6, None, None, excluded={'Pistol'})
        self.assertEqual([i for i, _ in plan['sell_after']], ['Pistol'])   # lohnt sich trotz gleichem Wert


class AppTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.patch = mock.patch.multiple(S, EXCLUDED_FILE=os.path.join(self.tmp.name, 'items_aus.json'),
                                         PREFS_FILE=os.path.join(self.tmp.name, 'einstellungen.json'))
        self.patch.start()
        self.apps = []

    def tearDown(self):
        for a in self.apps:
            a.shutdown()
        self.patch.stop()
        self.tmp.cleanup()

    def app(self):
        a = S.App(quick_s=0.5, deep_s=0.5, procs=1)
        self.apps.append(a)
        return a

    def test_default_without_file(self):
        a = self.app()
        self.assertEqual(a.excluded, {'Pistol', 'Revolver', 'DesertEagle'})   # Pistolen standardmaessig aus
        self.assertFalse(any(M.is_foot(i) for i in a.excluded))               # Schuhe nicht standardmaessig
        for i in sorted(S.DEFAULT_EXCLUDED):
            a.set_excluded(i, False)
        self.assertEqual(self.app().excluded, set())                  # gespeicherte leere Liste bleibt leer

    def test_persist_over_restart(self):
        a = self.app()
        a.set_excluded('Revolver', False)
        a.set_excluded('FireShoes', True)
        b = self.app()
        self.assertEqual(b.excluded, {'Pistol', 'DesertEagle', 'FireShoes'})
        self.assertEqual(b.state()['excluded'], ['DesertEagle', 'FireShoes', 'Pistol'])
        b.set_excluded('Pistol', False)
        self.assertEqual(self.app().excluded, {'DesertEagle', 'FireShoes'})

    def test_validation(self):
        a = self.app()
        for bad in ('Backpack_1Slot_1x1', 'SherrifStar_Character', 'PowerUp_WarDrum', 'gibtsnicht', None, 5):
            with self.assertRaises(ValueError, msg=bad):
                a.set_excluded(bad, True)
        with self.assertRaises(ValueError):
            a.set_excluded('Pistol', 'ja')
        self.assertFalse(os.path.exists(S.EXCLUDED_FILE))
        self.assertEqual(a.excluded, set(S.DEFAULT_EXCLUDED))

    def test_default_pistols_only_dropped_when_hands_are_full(self):
        """Live 13.12.2026: F9 verkaufte einem Anfaenger die seltene Pistole, obwohl noch eine Hand frei war."""
        def board(*weapons):
            return {'grid': {'cols': 8, 'rows': 4}, 'items': [{'id': 'Pistol', 'r': 'Rare', 'cells': ['A1', 'B1']}],
                    'stash': [{'id': w, 'r': 'Common', 'list_y': 10 + 80 * n} for n, w in enumerate(weapons)]}
        a = self.app()
        for weapons, dropped in (((), False), (('UZI',), False), (('Revolver',), False), (('AK47',), True), (('UZI', 'UZI'), True)):
            self.assertEqual('Pistol' in a._excluded_now(board(*weapons)), dropped, weapons)
        self.assertIn('Pistol', a.state()['excluded_soft'])           # Oberflaeche: „Automatisch“
        a.set_board(board('UZI'))
        self.assertNotIn('Pistol', a.board['excluded'])
        a.set_item_state('Pistol', 'sell')                            # selbst gewaehlt: gilt immer, auch nach Neustart
        self.assertIn('Pistol', a.board['excluded'])
        b = self.app()
        self.assertIn('Pistol', b._excluded_now(board()))
        self.assertNotIn('Pistol', b.state()['excluded_soft'])
        b.set_item_state('Pistol', 'auto')
        self.assertNotIn('Pistol', b._excluded_now(board('AK47')))

    def test_board_and_plan_respect_exclusion_target_wins(self):
        a = self.app()
        a.targets = frozenset({'Revolver'})
        a.set_excluded('Revolver', True)
        a.set_excluded('FireShoes', True)
        a.set_board({'grid': {'cols': 4, 'rows': 2}, 'items': [{'id': 'FireShoes', 'r': 'Rare', 'cells': ['A1', 'B1']}],
                     'stash': [{'id': 'Revolver', 'r': 'Rare', 'list_y': 10}, {'id': 'LMG', 'r': 'Rare', 'list_y': 90}]})
        expect = ['DesertEagle', 'FireShoes', 'Pistol']               # Standard + Schuh; Revolver ist Zielwaffe
        self.assertEqual(a.board['excluded'], expect)                 # Zielwaffe nie ausgeschlossen
        self.assertEqual(a.board_up['excluded'], expect)
        self.assertTrue(wait_for(lambda: a.state()['views'] and a.state()['views'].get('optimal')))
        opt = a.state()['views']['optimal']
        self.assertNotIn('FireShoes', [i['id'] for i in opt['items']])  # nicht eingeplant
        self.assertIn('FireShoes', [i for i, _ in a.build_plan()['sell_after']])


class RouteTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.patch = mock.patch.multiple(S, EXCLUDED_FILE=os.path.join(cls.tmp.name, 'items_aus.json'),
                                         PREFS_FILE=os.path.join(cls.tmp.name, 'einstellungen.json'))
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

    def test_route(self):
        base = sorted(S.DEFAULT_EXCLUDED)
        code, st = self.post('/excluded', {'id': 'Socks', 'on': True})
        self.assertEqual((code, st['excluded']), (200, sorted(base + ['Socks'])))
        self.assertEqual(self.post('/excluded', {'id': 'Backpack_1Slot_1x1', 'on': True})[0], 400)
        self.assertEqual(self.post('/excluded', {'id': 'Socks', 'on': 1})[0], 400)
        self.assertEqual(self.post('/excluded', {'on': True})[0], 400)
        code, st = self.post('/excluded', {'id': 'Socks', 'on': False})
        self.assertEqual((code, st['excluded']), (200, base))
        with open(S.EXCLUDED_FILE, encoding='utf-8') as f:
            self.assertEqual(json.load(f), base)


if __name__ == '__main__':
    unittest.main()
