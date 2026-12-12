"""Spielsuche (rechner/spielort.py) und Startprüfung der Spieldaten (rechner/spielstart.py), ohne echtes Spiel."""
import json
import os
import sys
import tempfile
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
from rechner import spielort as O  # noqa: E402
from rechner import spielstart as ST  # noqa: E402


def make_game(root):
    paks = os.path.join(root, O.PAK_REL)
    os.makedirs(paks, exist_ok=True)
    open(os.path.join(root, O.MARKER), 'wb').close()
    exe_dir = os.path.join(root, 'DDSurvivors', 'Binaries', 'Win64')
    os.makedirs(exe_dir, exist_ok=True)
    return os.path.join(exe_dir, 'DDSurvivors-Win64-Shipping.exe')


def make_dataset(game_dir, fp=None):
    os.makedirs(os.path.join(game_dir, 'icons'), exist_ok=True)
    for n in ST.REQUIRED:
        with open(os.path.join(game_dir, n), 'w', encoding='utf-8') as f:
            f.write('[]')
    if fp is not None:
        with open(os.path.join(game_dir, ST.SOURCE_FILE), 'w', encoding='utf-8') as f:
            json.dump(fp, f)


class ParseTest(unittest.TestCase):
    def test_library_paths_from_vdf(self):
        vdf = '"libraryfolders"\n{\n "0"\n {\n  "path"\t\t"C:\\\\Program Files (x86)\\\\Steam"\n }\n' \
              ' "1"\n {\n  "path"\t\t"D:\\\\SteamLibrary"\n  "apps" { "3026450" "123" }\n }\n}\n'
        self.assertEqual(O.parse_library_paths(vdf), ['C:\\Program Files (x86)\\Steam', 'D:\\SteamLibrary'])

    def test_installdir_from_acf(self):
        self.assertEqual(O.parse_installdir('"AppState"\n{\n "appid" "3026450"\n "installdir" "Deadly Days Roadtrip"\n}'),
                         'Deadly Days Roadtrip')
        self.assertIsNone(O.parse_installdir('{}'))


class LocateTest(unittest.TestCase):
    def test_root_from_running_exe(self):
        with tempfile.TemporaryDirectory() as d:
            root = os.path.join(d, 'Deadly Days Roadtrip')
            exe = make_game(root)
            self.assertEqual(O.root_from_exe(exe), root)
            self.assertIsNone(O.root_from_exe(os.path.join(d, 'anders', 'x.exe')))

    def test_game_in_library_uses_manifest_name(self):
        with tempfile.TemporaryDirectory() as lib:
            apps = os.path.join(lib, 'steamapps')
            make_game(os.path.join(apps, 'common', 'DDR Umbenannt'))
            with open(os.path.join(apps, f'appmanifest_{O.APP_ID}.acf'), 'w', encoding='utf-8') as f:
                f.write('"installdir" "DDR Umbenannt"')
            self.assertEqual(O.game_in_library(lib), os.path.join(apps, 'common', 'DDR Umbenannt'))

    def test_saved_path_only_if_still_valid(self):
        with tempfile.TemporaryDirectory() as d:
            root = os.path.join(d, 'g')
            make_game(root)
            pf = os.path.join(d, 'spielort.json')
            O.save(pf, root, 'Steam')
            self.assertEqual(O.load_saved(pf), root)
            os.remove(os.path.join(root, O.MARKER))
            self.assertIsNone(O.load_saved(pf))

    def test_find_order_prefers_running_game(self):
        with mock.patch.object(O, 'from_process', return_value='P'), mock.patch.object(O, 'from_steam', return_value='S'):
            self.assertEqual(O.find(None), ('P', 'laufendes Spiel'))
        with mock.patch.object(O, 'from_process', return_value=None), mock.patch.object(O, 'from_steam', return_value=None), \
                mock.patch.object(O, 'from_drives', return_value=None):
            self.assertEqual(O.find(None), (None, 'nicht gefunden'))


class EnsureTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.data = self.tmp.name
        self.game_dir = os.path.join(self.data, 'spiel')
        self.root = os.path.join(self.data, 'Spiel')
        make_game(self.root)
        self.calls = []
        fake = types.SimpleNamespace(fingerprint=lambda r: {'utoc': 1},
                                     extract=lambda r, out, progress=None: (self.calls.append(out), make_dataset(out, {'utoc': 1}), {})[2])
        self.fake = fake
        self.patches = [mock.patch.dict(sys.modules, {'rechner.spieldaten.extract': fake}),
                        mock.patch.object(O, 'find', return_value=(self.root, 'Steam'))]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def test_first_start_extracts_and_remembers_game(self):
        res = ST.ensure(self.data, self.game_dir, ask=False)
        self.assertEqual((res.ok, res.action), (True, 'ausgelesen'))
        self.assertEqual(self.calls, [self.game_dir])
        self.assertEqual(O.load_saved(os.path.join(self.data, 'spielort.json')), self.root)

    def test_unchanged_game_is_not_read_again(self):
        make_dataset(self.game_dir, {'utoc': 1})
        res = ST.ensure(self.data, self.game_dir, ask=False)
        self.assertEqual((res.ok, res.action, self.calls), (True, 'aktuell', []))

    def test_game_update_triggers_new_extract(self):
        make_dataset(self.game_dir, {'utoc': 0})
        self.assertEqual(ST.ensure(self.data, self.game_dir, ask=False).action, 'ausgelesen')

    def test_failed_extract_keeps_old_data(self):
        make_dataset(self.game_dir, {'utoc': 0})
        def boom(*a, **k):
            raise RuntimeError('kaputt')
        self.fake.extract = boom
        res = ST.ensure(self.data, self.game_dir, ask=False)
        self.assertEqual((res.ok, res.action), (True, 'alt behalten'))

    def test_no_game_and_no_data_cannot_start(self):
        with mock.patch.object(O, 'find', return_value=(None, 'nicht gefunden')):
            res = ST.ensure(self.data, self.game_dir, ask=False)
        self.assertFalse(res.ok)
        self.assertIn('Steam', ST.fail_text(res))


if __name__ == '__main__':
    unittest.main()
