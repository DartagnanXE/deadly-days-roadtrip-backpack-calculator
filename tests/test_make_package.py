"""Weitergabe-ZIP (werkzeuge/make_package.py): ohne persoenliche Daten, mit Anleitung, reproduzierbar.

Alles im Temp-Ordner mit einer Attrappe des Programmordners; die echte Exe wird weder gebaut noch gelesen."""
import ast
import hashlib
import importlib.util
import json
import os
import tempfile
import unittest
import zipfile
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(ROOT, 'werkzeuge')


def _load(name):
    spec = importlib.util.spec_from_file_location(name, os.path.join(TOOLS, name + '.py'))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


MP = _load('make_package')
VERSION = '1.2.3'
DIGITS = {'1:01110|11111': '0', '1:00011|11111': '1', '_pending': {'1:11111|00001': '7'}}
SCRAP = {'1:01110|10000': '3', '_pending': {}}
PERSONAL = ['daten/nie_verkaufen.json', 'daten/werkbank.json', 'daten/anbau_verboten.json',
            'daten/einstellungen.json', 'daten/zielwaffen.json', 'daten/items_aus.json',
            'daten/builds/20261211_033332.json', 'logs/rechner.log', 'logs/webview/EBWebView/Local State',
            'analyse/auto/sweep_00.png', 'daten/ziffern.json.tmp', 'daten/spielort.json']
GAME = ['daten/spiel/items.json', 'daten/spiel/icons/AK47.png', 'daten/spiel/quelle.json',
        'daten/items.json', 'daten/icons/AK47.png', 'daten/data.json']      # Spieldaten: nie im Paket
PUBLIC = ['RucksackRechner.exe', 'python313.dll', 'daten/economy.json', 'rechner/bin/ooz.dll',
          'rechner/web/plan.html', 'numpy/core.pyd']


def _write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'wb') as f:
        f.write(data if isinstance(data, bytes) else data.encode('utf-8'))


class Fixture(unittest.TestCase):
    """Attrappe: Programmordner mit oeffentlichen und persoenlichen Dateien, Quellen fuer Version und Texte."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = self._tmp.name
        self.app = os.path.join(self.tmp, 'dist', 'RucksackRechner')
        self.out = os.path.join(self.tmp, 'out')
        os.makedirs(self.out)
        for rel in PUBLIC + PERSONAL + GAME:
            _write(os.path.join(self.app, rel), f'Inhalt {rel}')
        _write(os.path.join(self.app, 'daten', 'ziffern.json'), json.dumps(DIGITS, indent=1, sort_keys=True))
        _write(os.path.join(self.app, 'daten', 'schrott_ziffern.json'), json.dumps(SCRAP, indent=1, sort_keys=True))
        self.src = {
            'liesmich': os.path.join(self.tmp, 'LIESMICH.txt'),
            'changelog': os.path.join(self.tmp, 'CHANGELOG.md'),
            'init': os.path.join(self.tmp, '__init__.py'),
            'version_info': os.path.join(self.tmp, 'version_info.txt'),
        }
        _write(self.src['liesmich'], 'RUCKSACK-RECHNER für Deadly Days\nZeile zwei mit Umlauten: äöüß\n')
        _write(self.src['changelog'], f'# Changelog\n\n## {VERSION} – 05.06.2026\n- neu\n\n## 1.2.2 – 01.06.2026\n')
        _write(self.src['init'], f"__version__ = '{VERSION}'   # Kommentar\n")
        _write(self.src['version_info'], "filevers=(1, 2, 3, 0), prodvers=(1, 2, 3, 0)\n"
               f"StringStruct('FileVersion', '{VERSION}'),\nStringStruct('ProductVersion', '{VERSION}')\n")

    def tearDown(self):
        self._tmp.cleanup()

    def build(self, out=None, **kw):
        return MP.build_package(self.app, out or self.out, **self.src, **kw)


class Inhalt(Fixture):
    def test_ohne_persoenliche_daten_mit_texten_in_der_wurzel(self):
        path, lines = self.build()
        self.assertEqual(os.path.basename(path), f'RucksackRechner_{VERSION}.zip')
        with zipfile.ZipFile(path) as zf:
            names = set(zf.namelist())
        for rel in PERSONAL:
            self.assertNotIn('RucksackRechner/' + rel, names)
        self.assertFalse([n for n in names if '/logs/' in n or '/analyse/' in n or '/builds/' in n])
        for rel in PUBLIC + ['daten/ziffern.json', 'daten/schrott_ziffern.json']:
            self.assertIn('RucksackRechner/' + rel, names)
        self.assertEqual({n for n in names if '/' not in n},
                         {'LIESMICH.txt', 'CHANGELOG.md', 'DRITTANBIETER.txt', 'LIZENZ.txt'})
        for rel in GAME:
            self.assertNotIn('RucksackRechner/' + rel, names)
        self.assertFalse([n for n in names if n.lower().endswith('.png')])
        self.assertIn('Quelltext/rechner/spielort.py', names)
        self.assertIn('Quelltext/ooz/COPYING', names)
        self.assertIn('Quelltext/starter/apply.py', names)         # make_patch.py importiert starter
        self.assertFalse([n for n in names if n.startswith('Quelltext/') and ('/tests/' in n or n.endswith('.json'))])
        text = '\n'.join(lines)
        self.assertIn('logs/', text)
        self.assertIn('daten/einstellungen.json', text)
        self.assertIn('OK', lines[-1])

    def test_gelernte_zeichen_ohne_pending(self):
        path, lines = self.build()
        with zipfile.ZipFile(path) as zf:
            digits = json.loads(zf.read('RucksackRechner/daten/ziffern.json'))
            scrap = json.loads(zf.read('RucksackRechner/daten/schrott_ziffern.json'))
        self.assertEqual(digits, {k: v for k, v in DIGITS.items() if k != '_pending'})
        self.assertEqual(scrap, {'1:01110|10000': '3'})
        self.assertIn('daten/ziffern.json: 1 unbestaetigte Zeichen entfernt', lines)

    def test_texte_utf8_mit_bom_und_crlf(self):
        path, _ = self.build()
        with zipfile.ZipFile(path) as zf:
            raw = zf.read('LIESMICH.txt')
            log = zf.read('CHANGELOG.md')
        self.assertTrue(raw.startswith(b'\xef\xbb\xbf') and log.startswith(b'\xef\xbb\xbf'))
        self.assertEqual(raw.count(b'\r\n'), raw.count(b'\n'))
        self.assertIn('äöüß', raw.decode('utf-8-sig'))

    def test_reproduzierbar_unabhaengig_von_dateizeiten(self):
        first, _ = self.build()
        for cur, _dirs, files in os.walk(self.app):
            for name in files:
                os.utime(os.path.join(cur, name), (1_000_000_000, 1_000_000_000))
        other = os.path.join(self.tmp, 'out2')
        os.makedirs(other)
        second, _ = self.build(out=other)

        def digest(p):
            with open(p, 'rb') as f:
                return hashlib.sha256(f.read()).hexdigest()

        self.assertEqual(digest(first), digest(second))
        with zipfile.ZipFile(first) as zf:
            infos = zf.infolist()
        self.assertEqual({i.date_time for i in infos}, {(2026, 6, 5, 0, 0, 0)})
        self.assertEqual([i.filename for i in infos], sorted(i.filename for i in infos))


class Abbruch(Fixture):
    def test_pruefung_erkennt_verbotene_pfade(self):
        base = {'LIESMICH.txt': b'', 'CHANGELOG.md': b'', 'DRITTANBIETER.txt': b'', 'LIZENZ.txt': b'',
                'RucksackRechner/RucksackRechner.exe': ''}
        self.assertEqual(MP.check_entries(base), [])
        for rel in PERSONAL + GAME + ['Logs/rechner.log', 'daten/Einstellungen.json', 'analyse']:
            with self.subTest(rel=rel):
                problems = MP.check_entries({**base, 'RucksackRechner/' + rel: ''})
                self.assertTrue(any('verboten' in p for p in problems), problems)
        self.assertTrue(MP.check_entries({**base, 'RucksackRechner/daten/ziffern.json': b'{"_pending": {}}'}))
        self.assertTrue(MP.check_entries({**base, 'fremd.txt': b''}))
        self.assertTrue(MP.check_entries({'CHANGELOG.md': b'', 'RucksackRechner/RucksackRechner.exe': ''}))

    def test_bricht_ab_wenn_verbotener_pfad_durchrutscht(self):
        real = MP.collect

        def leaky(app_dir):
            entries, skipped = real(app_dir)
            entries['RucksackRechner/logs/rechner.log'] = os.path.join(app_dir, 'logs', 'rechner.log')
            return entries, skipped

        with mock.patch.object(MP, 'collect', leaky):
            with self.assertRaisesRegex(MP.PackageError, 'verboten'):
                self.build()
        self.assertEqual(os.listdir(self.out), [])

    def test_fertiges_zip_wird_nachgeprueft(self):
        with mock.patch.object(MP, 'verify_zip', return_value=['verboten (persoenlich): x']):
            with self.assertRaisesRegex(MP.PackageError, 'Fertiges ZIP'):
                self.build()
        self.assertEqual(os.listdir(self.out), [])

    def test_ohne_exe(self):
        os.remove(os.path.join(self.app, 'RucksackRechner.exe'))
        with self.assertRaisesRegex(MP.PackageError, 'RucksackRechner.exe fehlt'):
            self.build()

    def test_vorhandenes_zip_nur_mit_force(self):
        path, _ = self.build()
        with self.assertRaisesRegex(MP.PackageError, 'gibt es schon'):
            self.build()
        self.assertEqual(self.build(force=True)[0], path)

    def test_versionen_muessen_passen(self):
        _write(self.src['version_info'], "filevers=(1, 2, 2, 0), prodvers=(1, 2, 3, 0)\n")
        with self.assertRaisesRegex(MP.PackageError, 'passt nicht'):
            self.build()

    def test_changelog_braucht_eintrag(self):
        _write(self.src['changelog'], '# Changelog\n\n## 1.2.2 – 01.06.2026\n')
        with self.assertRaisesRegex(MP.PackageError, 'kein Eintrag'):
            self.build()
        self.assertEqual(os.listdir(self.out), [])


class Projekt(unittest.TestCase):
    """Echte Projektdateien: Versionen stimmen ueberein, Listen in Spec, build_exe und make_package passen."""

    def test_version_ueberall_gleich_und_im_changelog(self):
        version = MP.read_version()
        MP.check_version_info(MP.VERSION_INFO, version)
        self.assertEqual(len(MP.changelog_date(MP.CHANGELOG, version)), 6)

    def test_spec_writable_passt(self):
        with open(os.path.join(TOOLS, 'RucksackRechner.spec'), encoding='utf-8') as f:
            tree = ast.parse(f.read())
        writable = next(ast.literal_eval(n.value) for n in tree.body if isinstance(n, ast.Assign)
                        and getattr(n.targets[0], 'id', '') == 'WRITABLE')
        self.assertEqual(writable, set(MP.PERSONAL_FILES) | {'builds'})

    def test_build_exe_keep_passt(self):
        keep = {p.replace(os.sep, '/') for p in _load('build_exe').KEEP}
        want = {'daten/' + n for n in MP.PERSONAL_FILES} | set(MP.PERSONAL_DIRS)
        self.assertEqual(keep, want)

    def test_liesmich_mit_bom(self):
        with open(MP.LIESMICH, 'rb') as f:
            raw = f.read()
        self.assertTrue(raw.startswith(b'\xef\xbb\xbf'))
        text = raw.decode('utf-8-sig')
        for need in ('F8', 'F9', 'F10', 'Bestätigen', 'musketier.net', 'Pixelsplit', '1920×1080'):
            self.assertIn(need, text)


if __name__ == '__main__':
    unittest.main()
