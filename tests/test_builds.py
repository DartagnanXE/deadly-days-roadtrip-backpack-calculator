"""Top-Builds: speichern, auflisten, Vorher/Nachher, eigenstaendiger Export."""
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from rechner import builds as BL  # noqa: E402


def view(score, wsum):
    return dict(score=score, wsum=wsum, thrown=10, speed=25, hands=[2, 2], moves=0,
                items=[dict(id='LMG', n='LMG', r='Super', c=[[0, 0], [1, 0]], rr=0, d='x')],
                weapons=[dict(id='LMG', n='LMG', r='Super', dps=wsum, hands=2, buffs=[])], stash=[])


class BuildsTest(unittest.TestCase):
    def setUp(self):
        self.old = BL.BUILD_DIR
        BL.BUILD_DIR = tempfile.mkdtemp()

    def tearDown(self):
        BL.BUILD_DIR = self.old

    def test_save_list_export(self):
        r = BL.save('Mein <b>Build</b>', dict(jetzt=view(100, 50), optimal=view(300, 200)), dict(cells=[[0, 0], [1, 0], [0, 1]]))
        got = BL.get(r['id'])
        self.assertEqual(got['deltas']['wsum'], dict(before=50, after=200, factor=4.0))
        self.assertEqual([b['id'] for b in BL.listing()], [r['id']])
        page = BL.export_html(r['id'])
        self.assertIn('&lt;b&gt;Build', page)                       # Name escaped
        self.assertNotIn('http://', page.replace('http://www.w3.org/2000/svg', ''))   # nichts von aussen
        self.assertIn('×4.00', page)

    def test_bad_ids_and_empty(self):
        for bad in ('../x', '20261211_010203/../../a', ''):
            with self.assertRaises(ValueError):
                BL.get(bad)
        with self.assertRaises(ValueError):
            BL.save('x', {}, None)
