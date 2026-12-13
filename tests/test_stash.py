"""Lager-Spalte (echte Bildschirmfotos Lager 23/5), Zusammensetzen beim Scrollen, Auto-Modus, Schwaerzen."""
import os
import sys
import tempfile
import unittest

import numpy as np
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from rechner import auto as A  # noqa: E402
from rechner import autocap as C  # noqa: E402
from rechner import detect_items as D  # noqa: E402
from rechner import stash_merge as SM  # noqa: E402

ANALYSE = os.path.join(os.path.dirname(ROOT), 'analyse')
SHOTS = ['lager_23_oben.png', 'lager_23_mitte.png', 'lager_23_ende.png']
# Von Hand an den Bildern abgelesen (Reihenfolge von oben nach unten, ganz sichtbare Kacheln)
WANT = ['AK47', 'Dart', 'Machete', 'Firework', 'SMG', 'Pistol', 'BalloonPump', 'Shotgun',
        'Machete', 'Pistol', 'Firework', 'Firework', 'GlassBottle', 'Pistol', 'Rifle', 'Grenade',
        'Backpack_2Slot_1x2', 'Revolver', 'SawedOffShotgun', 'Rollerblades', 'BalloonPump', 'Rifle']


def have_shots():
    return all(os.path.exists(os.path.join(ANALYSE, f)) for f in SHOTS)


@unittest.skipUnless(have_shots(), 'Bildschirmfotos fehlen')
class RealStashTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.res = [D.detect(Image.open(os.path.join(ANALYSE, f))) for f in SHOTS]

    def test_bag_is_small_irregular_field(self):
        r = self.res[0]
        self.assertEqual(len(r['cells_usable']), 15)
        self.assertEqual(sorted(i['id'] for i in r['items']),
                         ['Coffee', 'Dice', 'Revolver', 'RubberBall', 'SherrifStar_Character'])

    def test_all_sure_and_rarity_from_tile(self):
        for r in self.res:
            for e in r['stash']:
                self.assertFalse(e['unsure'], e)
        pistols = [e for r in self.res for e in r['stash'] if e['id'] == 'Pistol']
        self.assertTrue(pistols and all(e['r'] == 'Common' for e in pistols))

    def test_merge_three_scroll_positions(self):
        st = None
        for r in self.res:
            st = SM.merge(st, r)
        self.assertEqual([e['id'] for e in st['items']], WANT)
        self.assertFalse(SM.complete(st))          # 3er-Erweiterung lag auf keinem Bild ganz sichtbar

    def test_overlap_positions_agree(self):
        mid = {e['id'] + str(round(e['list_y'] / 30)) for e in self.res[1]['stash']}
        end = {e['id'] + str(round(e['list_y'] / 30)) for e in self.res[2]['stash']}
        self.assertGreaterEqual(len(mid & end), 5)


class MergeTest(unittest.TestCase):
    V = {'offset': 0.0, 'height': 900, 'thumb': 400, 'pitch': 66.0}

    def scan(self, offset, items, thumb=400):
        return {'stash': [{'id': i, 'r': 'Rare', 'list_y': y, 'h': 1} for i, y in items],
                'stash_view': {**self.V, 'offset': offset, 'thumb': thumb}}

    def test_scroll_overlap_joins(self):
        st = SM.merge(None, self.scan(0, [('A', 10), ('B', 600)]))
        st = SM.merge(st, self.scan(500, [('B', 600), ('C', 1300)]))
        self.assertEqual([e['id'] for e in st['items']], ['A', 'B', 'C'])
        self.assertEqual(len(st['seen']), 1)

    def test_reordered_list_starts_over(self):
        st = SM.merge(None, self.scan(0, [('A', 10), ('B', 600)]))
        st = SM.merge(st, self.scan(0, [('B', 10), ('A', 600)]))
        self.assertEqual([e['id'] for e in st['items']], ['B', 'A'])
        st = SM.merge(st, self.scan(0, [('B', 10)], thumb=420))      # Liste kuerzer: neu
        self.assertEqual([e['id'] for e in st['items']], ['B'])

    def test_scan_without_scrollbar_does_not_break_merge(self):
        no_bar = {'stash': [{'id': 'A', 'r': 'Rare'}]}                 # z. B. Maus auf der Leiste
        st = SM.merge(None, no_bar)
        st = SM.merge(st, self.scan(0, [('A', 10), ('B', 600)]))       # frueher KeyError list_y
        self.assertEqual([e['id'] for e in st['items']], ['A', 'B'])
        st2 = SM.merge(st, no_bar)                                     # Leiste wieder weg: Lager bleibt
        self.assertEqual([e['id'] for e in st2['items']], ['A', 'B'])

    def test_without_scrollbar_everything_visible(self):
        st = SM.merge(None, {'stash': [{'id': 'A', 'r': 'Rare'}]})
        self.assertTrue(SM.complete(st))


class AutoTest(unittest.TestCase):
    def img(self, color):
        return Image.new('RGB', (480, 270), color)

    def inventory(self):
        a = np.zeros((270, 480, 3), np.uint8)
        a[:] = (17, 18, 55)
        a[:, :100] = A.WOOD.astype(np.uint8)
        a[100:150, 200:300] = A.BAG.astype(np.uint8)
        return Image.fromarray(a)

    def test_step_sequence(self):
        seen, status = [], []
        frames = iter([(None, 'Spiel nicht gefunden'), (self.img((17, 18, 55)), 'ok'),
                       (self.inventory(), 'ok'), (self.inventory(), 'ok')])
        sc = A.AutoScanner(lambda: next(frames), lambda img: {'items': []}, lambda r: seen.append(r) or True,
                           status.append, save=False)
        self.assertEqual(sc.step(), 'kein Bild')
        self.assertEqual(sc.step(), 'kein Inventar')
        self.assertEqual(sc.step(), 'neu')
        self.assertEqual(sc.step(), 'gleich')               # unveraendert: keine Erkennung
        self.assertEqual(len(seen), 1)

    def test_save_rolling_keeps_newest(self):
        with tempfile.TemporaryDirectory() as d:
            for i in range(5):
                Image.new('RGB', (4, 4)).save(os.path.join(d, f'scan_2026010{i}_000000.png'))
            A.save_rolling(Image.new('RGB', (4, 4)), d, keep=3)
            files = sorted(os.listdir(d))
            self.assertEqual(len(files), 3)
            self.assertNotIn('scan_20260100_000000.png', files)


class LagerCountTest(unittest.TestCase):
    """Kopfzeile "LAGER n/p" ablesen; unbekannte Zeichen (z. B. Mauszeiger) -> None statt raten."""

    def arr(self, name):
        return np.asarray(Image.open(os.path.join(ANALYSE, name)).convert('RGB')).astype(np.float32)

    @unittest.skipUnless(have_shots(), 'Bildschirmfotos fehlen')
    def test_read_known_headers(self):
        from rechner import lager_count as L
        self.assertEqual(L.read(self.arr('lager_23_ende.png')), (23, 5))
        self.assertEqual(L.read(self.arr('spielfeld.png')), (11, 11))
        self.assertIsNone(L.read(self.arr('lager_23_mitte.png')))      # Mauszeiger auf der "2"

    @unittest.skipUnless(have_shots(), 'Bildschirmfotos fehlen')
    def test_learn_only_consistent(self):
        from unittest import mock
        from rechner import lager_count as L
        a = self.arr('lager_23_ende.png')
        keys = L.glyphs(a)
        with tempfile.TemporaryDirectory() as d, mock.patch.object(L, 'DIGITS_FILE', os.path.join(d, 'z.json')):
            import json
            with open(L.DIGITS_FILE, 'w') as f:
                json.dump({keys[2]: '/'}, f)                       # nur der Schraegstrich bekannt
            self.assertEqual(L.learn(a, 23, 5), 0)                 # erste Sichtung: nur vorgemerkt
            self.assertIsNone(L.read(a))
            self.assertEqual(L.learn(a, 23, 5), 3)                 # zweite Bestaetigung: uebernommen
            self.assertEqual(L.read(a), (23, 5))
            self.assertEqual(L.learn(a, 24, 5), 0)                 # Widerspruch: nichts lernen
            self.assertEqual(L.read(a), (23, 5))

    @unittest.skipUnless(have_shots(), 'Bildschirmfotos fehlen')
    def test_one_wrong_count_does_not_poison(self):
        # live 11.12.2026: ein Durchlauf mit falscher Anzahl lehrte "4"=5; jetzt bleibt es bei einer Vormerkung
        from unittest import mock
        from rechner import lager_count as L
        a = self.arr('lager_23_ende.png')
        keys = L.glyphs(a)
        with tempfile.TemporaryDirectory() as d, mock.patch.object(L, 'DIGITS_FILE', os.path.join(d, 'z.json')):
            import json
            with open(L.DIGITS_FILE, 'w') as f:
                json.dump({keys[2]: '/'}, f)
            self.assertEqual(L.learn(a, 24, 5), 0)                 # falsche Anzahl einmal: nur vorgemerkt
            self.assertEqual(L.learn(a, 23, 5), 2)                 # 2 und 5 bestaetigt, "3" neu vorgemerkt (nicht 4)
            self.assertIsNone(L.read(a))
            self.assertEqual(L.learn(a, 23, 5), 1)
            self.assertEqual(L.read(a), (23, 5))

    def test_digit_table_has_correct_shapes(self):
        # Pixel-Schrift: die Formen von 4 und 7 sind eindeutig (live Kopf "LAGER 40/7" Zeichen fuer Zeichen geprueft)
        from rechner import lager_count as L
        t = L._load()
        self.assertEqual(t['1:00010|00010|00110|11010|11111|11111|00010'], '4')
        self.assertEqual(t['1:11111|11111|00001|00011|00010|00100|00100'], '7')
        learned = {k: v for k, v in t.items() if not k.startswith('_') and k not in L.SCALED}
        self.assertEqual(len(learned), len(set(learned.values())))   # jede gelernte Ziffer nur einmal
        for k, v in L.SCALED.items():                            # feste 1440p-Formen: nie naeher an einem anderen Zeichen
            near = {}
            for x, ch in learned.items():
                d = sum(p != q for p, q in zip(k, x))
                near[ch] = min(d, near.get(ch, 99))
            others = min(d for ch, d in near.items() if ch != v)
            self.assertGreater(others, near.get(v, 0), (k, v))


class BlackoutTest(unittest.TestCase):
    def test_covered_area_is_black(self):
        img = np.full((100, 200, 3), 200, np.uint8)
        frac = C.blackout(img, (1000, 0, 1200, 100), [(1150, 0, 1300, 50)])   # ragt rechts hinaus
        self.assertTrue((img[:50, 150:] == 0).all())
        self.assertTrue((img[50:, :] == 200).all())
        self.assertAlmostEqual(frac, 50 * 50 / (100 * 200))


if __name__ == '__main__':
    unittest.main()


class VagueDuplicateTest(unittest.TestCase):
    """Live 11.12.2026: Overlay verdeckt ein Item -> 'UZI unsicher' und 'Unknown' an derselben Stelle (29 statt 28)."""

    def test_two_vague_same_spot_keep_better(self):
        from rechner import stash_merge as SM
        view = {'offset': 0, 'height': 900, 'pitch': 66.0, 'thumb': 300}
        scan = {'stash_view': view, 'stash': [
            {'id': 'UZI', 'r': 'Common', 'unsure': True, 'conf': 0.855, 'list_y': 223, 'h': 2},
            {'id': 'Unknown', 'r': 'Special', 'unsure': True, 'conf': 0.0, 'list_y': 226, 'h': 2},
            {'id': 'Knife', 'r': 'Common', 'conf': 0.96, 'list_y': 154, 'h': 1}]}
        st = SM.merge(None, scan)
        self.assertEqual(sorted(e['id'] for e in st['items']), ['Knife', 'UZI'])
