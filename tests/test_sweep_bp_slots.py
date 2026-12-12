"""F8-Lagerdurchlauf offline (live 12.12.2026, Spiel zeigt LAGER 15/5): eine 1x1-Erweiterung am Listenende, deren
Umriss das gelbe "!" darueber teilt, wird ueber ihre Faecher erkannt (detect_stash._bp_from_slots).

Bilder: tests/data/sweep_15_5/sweep_00..07.png; je Halt zwei Bilder, zusammengesetzt wird das zweite.
Rasten zwischen den Halten laut Log: 1, dann 16 je Schritt.
"""
import os
import sys
import unittest

from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from rechner import detect_grid  # noqa: E402
from rechner import detect_items as DI  # noqa: E402
from rechner import detect_stash as DS  # noqa: E402
from rechner import stash_merge as SM  # noqa: E402
from rechner import sweep as SW  # noqa: E402

DATA = os.path.join(ROOT, 'tests', 'data', 'sweep_15_5')
FILES = [os.path.join(DATA, f'sweep_{i:02d}.png') for i in range(8)]
SETTLED, NOTCHES, GAME_COUNT = [1, 3, 5, 7], [0, 1, 16, 16], 15


@unittest.skipUnless(all(os.path.exists(f) for f in FILES) and os.path.isdir(DI.ICON_DIR), 'Bilder/Symbole fehlen')
class SweepBackpackSlotsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        imgs = [Image.open(f).convert('RGB') for f in FILES]
        res = DI.detect(imgs[0])
        a0 = detect_grid.to_array(imgs[0])
        cls.pitch, panel = res['grid']['pitch'], detect_grid.stash_panel_right(a0)
        index, temps = DI.load_templates()
        cls.arrays = [detect_grid.to_array(im) for im in imgs]
        cls.svs = [DS.detect(a, cls.pitch, panel, index, temps) for a in cls.arrays]

    def test_all_15_items_gapless(self):
        st, state = SW.Stitcher(self.pitch), None
        for i, n in zip(SETTLED, NOTCHES):
            state = st.add(self.arrays[i], self.svs[i], n)
        ids = [e['id'] for e in state['items']]
        self.assertEqual(len(ids), GAME_COUNT, ids)
        self.assertTrue(SM.complete(state))
        self.assertEqual(ids.count('Backpack_3Slot_1x3'), 2)
        self.assertEqual(ids[-1], 'Backpack_1Slot_1x1')

    def test_cut_slot_group_is_not_taken(self):
        """Mitten in der Liste (Liste geht unten weiter) zaehlt eine Fachgruppe direkt am unteren Rand nicht."""
        k, unit = 1, 1.0
        slot = (54, 280, 73, 299)                          # ein Fach knapp ueber dem unteren Rand (h = 301)
        shapes = [('Backpack_1Slot_1x1', frozenset({(0, 0)}), 'Common')]
        sb = {'track': (0, 301), 'offset': 0}
        self.assertEqual(DS._bp_from_slots([slot], k, unit, 301, shapes, sb, (True, False)), [])
        self.assertEqual(len(DS._bp_from_slots([slot], k, unit, 301, shapes, sb, (True, True))), 1)


if __name__ == '__main__':
    unittest.main()
