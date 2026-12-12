"""Item-Lexikon (GET /lexicon): alle Items mit Bild, Form, Art und Stufen samt Effekttext aus den Spieldaten."""
import json
import logging
import os
import re
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from rechner import model as M  # noqa: E402
from rechner import server as S  # noqa: E402

S.LOG.setLevel(logging.CRITICAL)
WEB = os.path.join(ROOT, 'rechner', 'web', 'plan.html')


class LexiconData(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lex = S.lexicon()
        cls.by = {e['id']: e for e in cls.lex['items']}

    def test_all_items_with_icon(self):
        self.assertEqual(set(self.by), set(M.ITEMS))
        for iid, e in self.by.items():
            self.assertEqual(e['icon'], f'/icons/{iid}.png')
            self.assertTrue(os.path.isfile(os.path.join(S.ICON_DIR, iid + '.png')), f'Bild fehlt: {iid}')
            self.assertTrue(e['has_icon'], iid)

    def test_shape_and_size(self):
        for iid, e in self.by.items():
            self.assertEqual(e['cells'], [list(c) for c in M.ITEMS[iid]['cells']], iid)
            self.assertEqual(e['size'], [max(c[0] for c in e['cells']) + 1, max(c[1] for c in e['cells']) + 1])
        self.assertEqual(self.by['RobotArm']['size'], [3, 2])
        self.assertIsNotNone(self.by['TommyGun']['plan_cells'])         # Rechner plant 3x2 mit 5 Feldern
        self.assertIsNone(self.by['TreasureChest']['plan_cells'])       # Schatzkiste: volles 3x2

    def test_ladder_with_effect_text(self):
        for iid, e in self.by.items():
            lad = M.DATA[iid]['lad']
            self.assertEqual([r['r'] for r in e['ladder']], lad, iid)
            for r in e['ladder']:
                self.assertEqual(r['d'], M.desc_at(iid, r['r']))
                self.assertEqual(r['marks'], [list(p) for p in M.selector_for(iid, r['r'])])
        with_text = [iid for iid, e in self.by.items() if all(r['d'] for r in e['ladder'])]
        self.assertEqual(set(self.by) - set(with_text), {k for k in M.ITEMS if k.startswith('Backpack_')})
        drill = [r['d'] for r in self.by['Drill']['ladder']]
        self.assertIn('1 Gegner', drill[0])
        self.assertIn('8 Gegner', drill[-1])                            # Stufenwert, nicht der ganze Platzhalter

    def test_marks_differ_per_rung(self):
        marks = [r['marks'] for r in self.by['Drill']['ladder']]
        self.assertEqual(len({json.dumps(m) for m in marks}), len(marks))
        self.assertIn('dynamisch', self.by['Magnet']['marks_note'])
        self.assertIn('Zeilen und Spalten', self.by['TreasureChest']['marks_note'])

    def test_weapon_stats_per_rung(self):
        smg = self.by['SMG']
        self.assertEqual([dict(r['stats'])['Schaden'] for r in smg['ladder']], ['10', '20', '35', '60'])
        self.assertEqual(smg['hands'], 2.0)
        self.assertTrue(smg['weapon'])
        self.assertEqual(smg['kinds'][0], 'fern')

    def test_kinds_and_status(self):
        kinds = self.lex['kinds']
        for e in self.by.values():
            self.assertTrue(e['kinds'])
            self.assertTrue(set(e['kinds']) <= set(kinds))
        self.assertEqual(self.by['RobotArm']['kinds'], ['hand'])
        self.assertTrue(self.by['RobotArm']['prio'])
        self.assertEqual(self.by['Grenade']['kinds'][0], 'thrown')
        self.assertEqual(self.by['Drill']['kinds'], ['buff'])
        self.assertIn('shoe', self.by['Socks']['kinds'])
        self.assertFalse(self.by['Backpack_4Slot_2x2']['excludable'])
        self.assertTrue(self.by['Drill']['excludable'])

    def test_prices_from_economy(self):
        econ = json.load(open(S.ECON_FILE, encoding='utf-8'))
        sv = econ['sell_value']
        r = self.by['SMG']['ladder'][0]
        self.assertEqual((r['sell'], r['sell_broken'], r['repair']),
                         (sv['intact']['Uncommon'], sv['broken_or_bag']['Uncommon'], econ['repair_cost']['Uncommon']))
        bag = self.by['Backpack_4Slot_2x2']['ladder'][0]
        self.assertEqual(bag['sell'], sv['broken_or_bag'][bag['r']])
        self.assertIsNone(bag['repair'])
        common = self.by['Grenade']['ladder'][0]                        # NEEDS_REVIEW in economy.json -> null
        self.assertEqual(common['r'], 'Common')
        self.assertIsNone(common['sell'])

    def test_sorted_by_name(self):
        names = [e['n'].lower() for e in self.lex['items']]
        self.assertEqual(names, sorted(names))


class LexiconRoute(unittest.TestCase):
    def test_route_serves_json(self):
        import http.client
        import tempfile
        import threading
        tmp = tempfile.mkdtemp()
        files = {k: os.path.join(tmp, k + '.json') for k in ('EXCLUDED_FILE', 'TARGETS_FILE', 'PREFS_FILE', 'NEVER_FILE')}
        with mock.patch.multiple(S, **files):
            app = S.App(quick_s=0.5, deep_s=0.5, procs=1)
            srv = S.make_server(app, port=0)
            th = threading.Thread(target=srv.serve_forever, daemon=True)
            th.start()
            try:
                port = srv.server_address[1]
                c = http.client.HTTPConnection('127.0.0.1', port, timeout=30)
                c.request('GET', '/lexicon')
                res = c.getresponse()
                body = json.loads(res.read())
                self.assertEqual(res.status, 200)
                self.assertEqual(len(body['items']), len(M.ITEMS))
                e = next(x for x in body['items'] if x['id'] == 'Drill')
                c.request('GET', e['icon'])
                img = c.getresponse()
                self.assertEqual(img.status, 200)
                self.assertTrue(img.read().startswith(b'\x89PNG'))
            finally:
                srv.shutdown()
                app.shutdown()


class LexiconPage(unittest.TestCase):
    def test_page_uses_lexicon(self):
        html = open(WEB, encoding='utf-8').read()
        for needle in ("fetch('/lexicon')", 'id="lexDlg"', 'lexSearch', 'data-lex='):
            self.assertTrue(needle in html, needle)
        self.assertFalse(re.search(r'(src|href)="https?://', html), 'keine Netzwerk-Ressourcen')


if __name__ == '__main__':
    unittest.main()
