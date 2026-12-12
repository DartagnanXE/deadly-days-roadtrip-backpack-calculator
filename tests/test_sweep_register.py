"""F8-Lagerdurchlauf offline: Versatz je Bildpaar aus dem Bildinhalt statt aus der Bildlaufleiste.

Bilder: echter Durchlauf live 11.12.2026 (Spiel zeigt LAGER 40/8), tests/data/sweep_40_8/sweep_00..17.png.
sweep_00/01 = erster Halt beim Hochscrollen, danach je Halt zwei Bilder (das zweite gibt _settled zurueck);
Rasten zwischen den Halten: 1, dann 21 je Schritt (Leiste schaetzte 24 px je Raste, gemessen 32).
"""
import os
import sys
import time
import unittest

import numpy as np
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from rechner import detect_grid  # noqa: E402
from rechner import detect_items as DI  # noqa: E402
from rechner import detect_stash as DS  # noqa: E402
from rechner import stash_merge as SM  # noqa: E402
from rechner import sweep as SW  # noqa: E402

DATA = os.path.join(ROOT, 'tests', 'data', 'sweep_40_8')
FILES = [os.path.join(DATA, f'sweep_{i:02d}.png') for i in range(18)]
SETTLED = list(range(3, 18, 2))                  # was der Durchlauf zusammensetzt
NOTCHES = [0, 1, 21, 21, 21, 21, 21, 21]         # Rasten vor jedem dieser Bilder (Log 11.12.2026)
GAME_COUNT = 40


def have_frames():
    return all(os.path.exists(f) for f in FILES)


@unittest.skipUnless(have_frames(), 'Durchlauf-Bilder fehlen')
class SweepRegisterTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        imgs = [Image.open(f).convert('RGB') for f in FILES]
        res = DI.detect(imgs[0])                     # wie Sweep.run: Feld, Raster-Pitch und Lagerspalte
        a0 = detect_grid.to_array(imgs[0])
        cls.pitch, panel = res['grid']['pitch'], detect_grid.stash_panel_right(a0)
        index, temps = DI.load_templates()
        cls.arrays = [detect_grid.to_array(im) for im in imgs]
        cls.svs = [DS.detect(a, cls.pitch, panel, index, temps) for a in cls.arrays]

    def stitch(self, frames, notches):
        st = SW.Stitcher(self.pitch)
        state = None
        for i, n in zip(frames, notches):
            state = st.add(self.arrays[i], self.svs[i], n)
        return st, state

    def feat(self, i):
        return DS.list_features(self.arrays[i], self.svs[i]['scroll'], self.pitch)

    def test_one_pass_gives_all_40_items_gapless(self):
        st, state = self.stitch(SETTLED, NOTCHES)
        self.assertEqual(len(state['items']), GAME_COUNT)
        self.assertTrue(SM.complete(state))
        self.assertEqual(len(state['seen']), 1)
        self.assertTrue(st.measured)
        self.assertAlmostEqual(state['total'], st.offset + 905, delta=1)   # unten: Listenlaenge gemessen
        ys = [e['list_y'] for e in state['items']]
        self.assertTrue(all(b - a >= 0.9 * self.pitch for a, b in zip(ys, ys[1:])))   # keine Doppelten

    def test_every_frame_incl_duplicates_same_result(self):
        frames = list(range(2, 18))
        notches = [0 if i % 2 else n for i, n in zip(frames, [0, 0, 1, 0] + [21, 0] * 6)]
        _, state = self.stitch(frames, notches)
        _, ref = self.stitch(SETTLED, NOTCHES)
        self.assertEqual([(e['id'], e['list_y']) for e in state['items']],
                         [(e['id'], e['list_y']) for e in ref['items']])

    def test_shift_measured_not_from_scrollbar(self):
        one = DS.list_shift(self.feat(3), self.feat(5), 24.0, self.pitch)       # Leiste: 24 px
        self.assertEqual(one, 32.0)
        many = DS.list_shift(self.feat(5), self.feat(7), 609.0, self.pitch)     # Leiste: 609 px
        self.assertTrue(670 <= many <= 674, many)
        same = DS.list_shift(self.feat(4), self.feat(5), 0.0, self.pitch)       # stehendes Bild
        self.assertEqual(same, 0.0)

    def test_step_follows_measured_notch(self):
        st, _ = self.stitch(SETTLED, NOTCHES)
        self.assertAlmostEqual(st.per_notch, 32.0, delta=0.5)
        step = SW._step(self.svs[17], self.pitch, st.per_notch)
        overlap = 905 - step * 32.0 * 1.07                   # auch bei 7 % groesserer Raste
        self.assertGreaterEqual(overlap, SM.MIN_OVERLAP * self.pitch)

    def test_no_overlap_falls_back_to_scrollbar(self):
        est = self.svs[13]['scroll']['offset'] - self.svs[3]['scroll']['offset']
        self.assertIsNone(DS.list_shift(self.feat(3), self.feat(13), est, self.pitch))
        st, state = self.stitch([3, 13], [0, 84])
        self.assertFalse(st.measured)
        self.assertFalse(SM.complete(state))

    def test_old_scrollbar_merge_failed_here(self):
        """Beleg der Ursache: nur mit dem Leisten-Versatz faengt das Zusammensetzen neu an (live: 9 Items)."""
        state = None
        for i in SETTLED:
            state = SM.merge(state, {'stash': self.svs[i]['items'], 'stash_view': SW._view(self.svs[i], self.pitch)})
        self.assertLess(len(state['items']), GAME_COUNT)
        self.assertFalse(SM.complete(state))

    def test_register_time_per_pair(self):
        times = []
        for i in SETTLED[1:]:
            fa = self.feat(i - 2)                                # Merkmale des Vorbilds liegen live schon vor
            est = self.svs[i]['scroll']['offset'] - self.svs[i - 2]['scroll']['offset']
            t = time.perf_counter()
            DS.list_shift(fa, self.feat(i), est, self.pitch)
            times.append(time.perf_counter() - t)
        self.assertLess(float(np.median(times)), 0.15)           # Ziel < 50 ms; Rechner unter Last grosszuegig


class StitchedMergeTest(unittest.TestCase):
    V = {'offset': 0.0, 'height': 900, 'thumb': 400, 'pitch': 66.0}

    def scan(self, off, items, **kw):
        return {'stash': [{'id': i, 'r': 'Rare', 'list_y': y, 'h': 1} for i, y in items],
                'stash_view': {**self.V, 'offset': off, **kw}}

    def test_measured_offset_is_not_shifted(self):
        first = self.scan(0, [('A', 100), ('B', 500), ('C', 700)])
        second = [('B', 540), ('C', 740), ('D', 1250)]               # 40 px neben den bekannten Items
        old = SM.merge(SM.merge(None, first), self.scan(400, second))
        self.assertEqual(next(e['list_y'] for e in old['items'] if e['id'] == 'D'), 1210)   # Leiste: ausgerichtet
        new = SM.merge(SM.merge(None, {**first, 'stash_view': {**first['stash_view'], 'measured': True}}),
                       self.scan(400, second, measured=True))
        self.assertEqual(next(e['list_y'] for e in new['items'] if e['id'] == 'D'), 1250)   # gemessen: gilt
        self.assertEqual(new['scale'], 1.0)

    def test_end_sets_total(self):
        st = SM.merge(None, self.scan(0, [('A', 100)], measured=True))
        st = SM.merge(st, self.scan(600, [('B', 700), ('C', 1400)], measured=True, end=True))
        self.assertEqual(st['total'], 1500)
        self.assertTrue(SM.complete(st))


if __name__ == '__main__':
    unittest.main()
