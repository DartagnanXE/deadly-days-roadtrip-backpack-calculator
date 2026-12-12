"""Gebuendelte Vorauswahl: numerischer Gegenfall. Fast konstanter Ausschnitt mit
echter Dart-Vorlage: float32-Momente loeschten aus und kippten die Drehung (alt Rotation 3, neu 0)."""
import os
import sys
import unittest

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
OLD = os.path.join(ROOT, 'tests', 'out', 'forschung', 'r2_alt')


@unittest.skipUnless(os.path.isdir(OLD), 'Alt-Snapshot fehlt')
class DartCancellationTest(unittest.TestCase):
    def test_same_choice_as_original(self):
        sys.path.insert(0, OLD)
        from rechner_alt import detect_items as old
        from rechner import detect_items as new
        index, templates = new.load_templates()
        t = templates[227]
        self.assertEqual(t['id'], 'Dart')
        ys, xs = t['ys'], t['xs']
        raster = np.full((44, 44, 3), 33, np.float32)
        pixels = np.full((len(xs), 3), 255, np.float32)
        pixels.ravel()[[122, 107, 95, 116, 106]] = 254
        raster[ys, xs] = pixels
        original = set(zip(ys, xs))
        edge = [i for i, (y, x) in enumerate(zip(ys, xs)) if (y - 1, x + 1) not in original]
        values = t['vals'][edge]
        raster[ys[edge] - 1, xs[edge] + 1] = np.rint(255 + np.minimum(values, 0) * 255 / max(1e-8, -values.min()))
        pick = [d.select(d.match_candidates(raster, {(0, 0)}, index, templates))[0] for d in (old, new)]
        self.assertEqual((pick[0]['id'], pick[0]['k']), (pick[1]['id'], pick[1]['k']))
