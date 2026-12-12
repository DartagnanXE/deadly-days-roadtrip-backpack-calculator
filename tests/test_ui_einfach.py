"""Oberflaeche „Einfach“: Meine Items (/item_state), Erststart (/setup, first_run), Klartext in plan.html."""
import http.client
import json
import logging
import os
import re
import sys
import tempfile
import threading
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from rechner import server as S  # noqa: E402
from rechner import upgrade as UP  # noqa: E402

S.LOG.setLevel(logging.CRITICAL)
HTML = os.path.join(ROOT, 'rechner', 'web', 'plan.html')


class TempData(unittest.TestCase):
    """Alle Einstellungs- und Listen-Dateien in einen Temp-Ordner; nie die echten Daten schreiben."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = lambda n: os.path.join(self.tmp.name, n)
        self.patches = [mock.patch.object(S, 'PREFS_FILE', self.path('prefs.json')),
                        mock.patch.object(S, 'EXCLUDED_FILE', self.path('aus.json')),
                        mock.patch.object(S, 'TARGETS_FILE', self.path('ziel.json')),
                        mock.patch.object(S, 'NEVER_FILE', self.path('nie.json')),
                        mock.patch.object(UP, 'WERKBANK_FILE', self.path('werkbank.json')),
                        mock.patch.object(UP, '_wb', None)]
        for p in self.patches:
            p.start()
        self.apps = []

    def tearDown(self):
        for a in self.apps:
            a.shutdown()
        for p in reversed(self.patches):
            p.stop()
        self.tmp.cleanup()

    def app(self):
        a = S.App(quick_s=0.3, deep_s=0.3, procs=1)
        self.apps.append(a)
        return a

    def prefs(self):
        with open(S.PREFS_FILE, encoding='utf-8') as f:
            return json.load(f)


class FirstRunTest(TempData):
    def test_fresh_install_is_first_run_with_plan_only(self):
        a = self.app()
        self.assertTrue(a.first_run)
        self.assertTrue(a.plan_only)
        self.assertTrue(a.state()['first_run'])

    def test_existing_prefs_unchanged(self):
        with open(S.PREFS_FILE, 'w', encoding='utf-8') as f:
            json.dump({'weapon_mode': 'alle'}, f)
        a = self.app()
        self.assertFalse(a.first_run)
        self.assertFalse(a.plan_only)
        self.assertFalse(a.state()['first_run'])

    def test_other_setting_before_setup_keeps_plan_only(self):
        """Risiko aus der Übergabe: Neuling ändert vor „Los“ eine Einstellung -> „Nur Anleitung“ bleibt gespeichert."""
        self.app().set_weapon_mode('nah')
        self.assertEqual(self.prefs(), {'plan_only': True, 'weapon_mode': 'nah'})
        b = self.app()
        self.assertTrue(b.plan_only)
        self.assertFalse(b.first_run)

    def test_explicit_auto_mode_is_not_overwritten(self):
        a = self.app()
        a.set_plan_only(False)
        a.set_weapon_mode('fern')
        self.assertIs(self.prefs()['plan_only'], False)
        self.assertFalse(self.app().plan_only)

    def test_existing_file_gets_no_plan_only(self):
        with open(S.PREFS_FILE, 'w', encoding='utf-8') as f:
            json.dump({}, f)
        self.app().set_weapon_mode('nah')
        self.assertNotIn('plan_only', self.prefs())

    def test_finish_setup_validates_then_saves(self):
        a = self.app()
        for bad in ({'weapon_mode': 'beide', 'plan_only': True, 'plus': False},
                    {'weapon_mode': 'fern', 'plan_only': 'ja', 'plus': False},
                    {'weapon_mode': 'fern', 'plan_only': True, 'plus': 1}, ['fern']):
            with self.assertRaises(ValueError):
                a.finish_setup(bad)
        self.assertTrue(a.first_run)
        self.assertFalse(os.path.exists(S.PREFS_FILE))
        a.finish_setup({'weapon_mode': 'nah', 'plan_only': False, 'plus': True})
        self.assertFalse(a.first_run)
        self.assertFalse(a.plan_only)
        self.assertEqual(self.prefs()['weapon_mode'], 'nah')
        self.assertTrue(UP._wb_load()['plus'])


class ItemStateTest(TempData):
    def lists(self, a):
        return ('SMG' in a.excluded, 'SMG' in a.targets, 'SMG' in a.never_sell)

    def test_states_are_exclusive(self):
        a = self.app()
        for state, want in (('sell', (True, False, False)), ('collect', (False, True, False)),
                            ('keep', (False, False, True)), ('auto', (False, False, False))):
            a.set_item_state('SMG', state)
            self.assertEqual(self.lists(a), want, state)

    def test_lists_saved(self):
        a = self.app()
        a.set_item_state('Magnet', 'keep')
        a.set_item_state('SMG', 'sell')
        with open(S.NEVER_FILE, encoding='utf-8') as f:
            self.assertIn('Magnet', json.load(f))
        with open(S.EXCLUDED_FILE, encoding='utf-8') as f:
            self.assertIn('SMG', json.load(f))
        with open(S.TARGETS_FILE, encoding='utf-8') as f:
            self.assertNotIn('SMG', json.load(f))

    def test_validation(self):
        a = self.app()
        with self.assertRaisesRegex(ValueError, 'Waffen'):
            a.set_item_state('Magnet', 'collect')
        with self.assertRaises(ValueError):
            a.set_item_state('Backpack_4Slot_2x2', 'sell')
        with self.assertRaises(ValueError):
            a.set_item_state('SMG', 'weg')
        with self.assertRaises(ValueError):
            a.set_item_state('GibtEsNicht', 'auto')


class RouteTest(TempData):
    def setUp(self):
        super().setUp()
        self.a = self.app()
        self.srv = S.make_server(self.a, port=0)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        super().tearDown()

    def post(self, path, body):
        port = self.srv.server_address[1]
        conn = http.client.HTTPConnection('127.0.0.1', port, timeout=30)
        conn.request('POST', path, body=json.dumps(body).encode(),
                     headers={'Content-Type': 'application/json', 'Host': f'127.0.0.1:{port}'})
        r = conn.getresponse()
        data = json.loads(r.read())
        conn.close()
        return r.status, data

    def test_setup_route(self):
        code, _ = self.post('/setup', {'weapon_mode': 'fern', 'plan_only': 'x', 'plus': False})
        self.assertEqual(code, 400)
        self.assertTrue(self.a.first_run)
        code, st = self.post('/setup', {'weapon_mode': 'fern', 'plan_only': True, 'plus': False})
        self.assertEqual(code, 200)
        self.assertFalse(st['first_run'])
        self.assertTrue(st['plan_only'])
        self.assertEqual(st['weapon_mode'], 'fern')

    def test_item_state_route(self):
        code, st = self.post('/item_state', {'id': 'SMG', 'state': 'keep'})
        self.assertEqual(code, 200)
        self.assertIn('SMG', st['never_sell'])
        self.assertNotIn('SMG', st['targets'])
        self.assertEqual(self.post('/item_state', {'id': 'Magnet', 'state': 'collect'})[0], 400)


class HtmlTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(HTML, encoding='utf-8') as f:
            cls.h = f.read()

    def test_new_parts_present(self):
        for needle in ('id="expert"', 'id="setup"', 'data-st=', "post('/item_state'", "post('/setup'",
                       'id="pfirst"', 'id="scaleBan"', 'id="tipline"', 'class="howto"'):
            self.assertIn(needle, self.h, needle)

    def test_duplicates_removed(self):
        for gone in ('all2', 'wbMax2', 'neverAdd', 'tSearch', 'tPick', 'benchLimit', 'drawPlanBar', 'goToList',
                     "data-run=\"list\"", "post('/excluded'", "post('/never'", "post('/targets'"):
            self.assertNotIn(gone, self.h, gone)

    def test_terms(self):
        self.assertIn('>Automatisch umbauen</button>', self.h)
        self.assertIn('>Nur Anleitung</button>', self.h)
        self.assertIn("'Anleitung zeigen <kbd>F9</kbd>'", self.h)
        for old in ('>Nur planen<', 'Plan zeigen', 'Nur planen ·', '>F9 zeigt Anleitung<'):
            self.assertNotIn(old, self.h, old)

    def test_front_settings_count(self):
        """E1: vorne höchstens 5 – F9-Modus in der Leiste plus Spielstil, Waffen, Werkbank, Meine Items im Fach."""
        front = re.search(r'function setFront\(\) \{(.*?)\n\}', self.h, re.S).group(1)
        self.assertEqual(re.findall(r'(set[A-Z]\w*)\(\)', front), ['setStyle', 'setWeapons', 'setPlus'])
        self.assertIn("setFront() + setItems() + setExpert()", self.h)
        expert = re.search(r'function setExpert\(\) \{(.*?)\n\}', self.h, re.S).group(1)
        for part in ('setSliders', 'setBenchMax', 'setLager', 'setBuild', 'setCoop', 'setReset'):
            self.assertIn(part, expert)
        self.assertRegex(self.h, r"store\.get\('dd-expert-open', '0'\)")   # standardmäßig eingeklappt


if __name__ == '__main__':
    unittest.main()
