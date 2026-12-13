"""„Problem melden“ (bericht.py, POST /report): eine Datei, vollstaendig, ohne Skripte, ohne Benutzernamen."""
import html
import http.client
import json
import os
import re
import tempfile
import threading
import unittest
from unittest import mock

from PIL import Image

from rechner import autocap as A
from rechner import bericht as BR
from rechner import server as S


class TextTest(unittest.TestCase):
    def test_names_removed(self):
        with mock.patch.dict(os.environ, {'USERNAME': 'mmuster', 'COMPUTERNAME': 'PC-WOHNZIMMER'}):
            for text in (r'C:\Users\Max Muster\Desktop\x.exe', json.dumps({'p': r'C:\Users\Max Muster\x'}),
                         'c:/users/Max Muster/x', 'angemeldet als mmuster an PC-Wohnzimmer'):
                got = BR.scrub(text)
                self.assertNotRegex(got, '(?i)muster|wohnzimmer', text)
        self.assertEqual(BR.scrub('F9 Ergebnis: fertig, 7 Aktionen'), 'F9 Ergebnis: fertig, 7 Aktionen')

    def test_name_like_a_json_word(self):
        with mock.patch.dict(os.environ, {'USERNAME': 'true'}):
            t = BR.render(dict(version='1', time='jetzt', comment='true', state={'on': True}))
        d = json.loads(re.search(r'id="daten">(.*?)</script>', t, re.S).group(1))
        self.assertEqual((d['state'], d['comment']), ({'on': True}, 'NUTZER'))

    def test_findings_name_the_cause(self):
        d = dict(diag={'rows': [{'ok': False, 'label': 'Lagerkopf nicht lesbar', 'detail': 'x'}, {'ok': True, 'label': 'gut'}]},
                 state={'doubt': 'F9 gesperrt: …', 'board': {'items': [{'id': 'Unknown', 'cells': ['H8'], 'unsure': True}]}},
                 runs=['F9-Lauf 1\nErgebnis: fehler, 0 Aktionen'], log='1 INFO a\n2 ERROR b kaputt')
        heads = [h for h, _ in BR.findings(d)]
        self.assertEqual(heads[0], 'Lagerkopf nicht lesbar')
        for part in ('gesperrt', 'unbekannte', 'nicht fertig', 'Protokoll'):
            self.assertTrue(any(part in h for h in heads), (part, heads))
        self.assertEqual(BR.findings(dict(runs=['F9-Lauf\nErgebnis: fertig, 7 Aktionen'])), [])

    def test_page_has_no_active_content(self):
        evil = '<script>alert(1)</script><img src=x onerror=alert(2)>'
        t = BR.render(dict(version='1', time='jetzt', comment=evil, page='<p>"Seite"</p>' + evil, page_size=[900, 500],
                           log='ERROR ' + evil, runs=[evil], state={'status': evil}, tech={evil: evil},
                           image=Image.new('RGB', (320, 180)), raw=Image.new('RGB', (64, 36)),
                           detect={'grid': {'x0': 1, 'y0': 1, 'pitch': 20}, 'cells_usable': ['A1'],
                                   'items': [{'id': evil, 'cells': ['A1'], 'conf': .5}]}))
        self.assertEqual(re.findall(r'<script[^>]*>', t), ['<script type="application/json" id="daten">'])
        self.assertNotIn('<img src=x', t)
        self.assertIn("default-src 'none'", t)
        self.assertIn('sandbox=""', t)
        self.assertEqual(html.unescape(re.search(r'srcdoc="([^"]*)"', t).group(1)), '<p>"Seite"</p>' + evil)
        self.assertEqual(json.loads(re.search(r'id="daten">(.*?)</script>', t, re.S).group(1))['comment'], evil)
        self.assertEqual(re.findall(r'(?:src|href)="(?!data:|#)[^"]*"', t), [])

    def test_shots_keep_the_newest(self):
        s = BR.Aufnahmen()
        with mock.patch.object(BR.time, 'time', side_effect=[0, 1, 5, 10, 15, 20, 25, 30, 35, 40, 45]):
            for n in range(11):
                s.note(n, 'ok')
        self.assertEqual([i for _, i, _ in s.all()], [3, 4, 5, 6, 7, 8, 9, 10])


class RouteTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        for name, val in (('REPORT_DIR', os.path.join(self.tmp.name, 'berichte')),
                          ('RUNLOG_FILE', os.path.join(self.tmp.name, 'letzte_laeufe.txt')),
                          ('PREFS_FILE', os.path.join(self.tmp.name, 'prefs.json'))):
            p = mock.patch.object(S, name, val)
            p.start()
            self.addCleanup(p.stop)
        self.app = S.App(quick_s=0.3, deep_s=0.3, procs=1)
        self.addCleanup(self.app.shutdown)
        self.srv = S.make_server(self.app, port=0)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)

    def call(self, method, path, body=None):
        port = self.srv.server_address[1]
        c = http.client.HTTPConnection('127.0.0.1', port, timeout=20)
        c.request(method, path, None if body is None else json.dumps(body), {'Content-Type': 'application/json'})
        r = c.getresponse()
        data = r.read()
        c.close()
        return r.status, data

    def test_report_without_game(self):
        self.assertEqual(self.call('GET', '/report')[0], 404)
        code, data = self.call('POST', '/report', {'comment': 'Klappt nicht', 'page': '<p>Ansicht</p>', 'size': [1280, 800]})
        self.assertEqual(code, 200, data)
        d = json.loads(data)
        files = os.listdir(os.path.join(self.tmp.name, 'berichte'))
        self.assertEqual(files, [d['file']])
        self.assertIn('Keine Aufnahme des Spiels', d['why'])
        code, page = self.call('GET', '/report')
        self.assertEqual(code, 200)
        self.assertIn('Klappt nicht', page.decode('utf-8'))

    def test_broken_detection_still_gives_a_report(self):
        img = Image.new('RGB', (1920, 1080))
        with mock.patch.object(A, 'capture_for_report', lambda: (img, 'ok', img, True)), \
                mock.patch('rechner.detect_items.detect', side_effect=RuntimeError('kaputt')):
            code, data = self.call('POST', '/report', {'comment': ''})
        self.assertEqual(code, 200, data)
        self.assertIn('kaputt', self.call('GET', '/report')[1].decode('utf-8'))

    def test_screen_pictures_stay_out(self):
        img = Image.new('RGB', (1920, 1080))
        with mock.patch.object(A, 'capture_for_report', lambda: (img, 'ok', img, False)), \
                mock.patch.dict(A._STATE, {'screen': True}), \
                mock.patch('rechner.detect_items.detect', return_value=None):
            code, data = self.call('POST', '/report', {'comment': '', 'page': '<p>Ansicht</p>'})
        self.assertEqual(code, 200, data)
        page = self.call('GET', '/report')[1].decode('utf-8')
        self.assertIn('Ohne Bilder', page)
        self.assertNotIn('data:image', page)
        self.assertNotIn('srcdoc', page)

    def test_folder_not_writable(self):
        with mock.patch.object(BR, 'save', side_effect=PermissionError(13, 'Zugriff verweigert')):
            code, data = self.call('POST', '/report', {'comment': ''})
        self.assertEqual(code, 400)
        self.assertIn('Zugriff verweigert', json.loads(data)['error'])

    def test_bad_input(self):
        for bad in ({'comment': 5}, {'comment': 'x' * (BR.COMMENT_MAX + 1)}):
            self.assertEqual(self.call('POST', '/report', bad)[0], 400)
        self.assertEqual(self.call('POST', '/report', {'page': 7, 'size': 'x'})[0], 200)


if __name__ == '__main__':
    unittest.main()
