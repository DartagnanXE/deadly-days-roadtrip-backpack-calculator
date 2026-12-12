"""Schatzkiste: Erkennung im Lager (volles 3x2), Krit-Schaden je Schrott, Aufheben durch eine andere Kiste,
Schrott-Bestand vom Bildschirm (scrap_count) und Uebernahme beim Scan."""
import json
import os
import random
import sys
import tempfile
import unittest
from unittest import mock

import numpy as np
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from rechner import detect_items as D  # noqa: E402
from rechner import inceval as IE  # noqa: E402
from rechner import model as M  # noqa: E402
from rechner import optimizer as O  # noqa: E402
from rechner import scrap_count as SC  # noqa: E402
from rechner import server as S  # noqa: E402

DATA = os.path.join(ROOT, 'tests', 'data')
KISTEN = os.path.join(DATA, 'sweep_kisten')
LANG = os.path.join(DATA, 'sweep_40_8')
AUTO = os.path.join(os.path.dirname(ROOT), 'analyse', 'auto')
CHEST = 'TreasureChest'
# Schrott-Wert je Bild, von Hand im Bild abgelesen (11.12.2026)
LABELS = {'ctl_a': 97, 'ctl_bp_1': 244, 'ctl_cal_1': 169, 'ctl_chk_1': 99, 'ctl_done2_1': 4, 'ctl_drag_1': 87,
          'ctl_ende2_1': 1138, 'ctl_ende_1': 168, 'ctl_exp_1': 62, 'ctl_fertig_1': 18, 'ctl_fin_1': 196,
          'ctl_fix_1': 1399, 'ctl_gr_1': 444, 'ctl_ist_1': 70, 'ctl_md_1': 79, 'ctl_mg_1': 96, 'ctl_now2_1': 412,
          'ctl_rt_1': 127, 'ctl_s0_1': 448, 'ctl_sc_1': 117, 'ctl_t0_1': 1423, 'ctl_t2_1': 1375, 'ctl_up0_1': 153,
          'ctl_up1_1': 129, 'ctl_viel_1': 188, 'ctl_zw_1': 372, 'scan_20261210_175724': 151,
          'scan_20261210_175804': 142, 'scan_20261210_180025': 103, 'scan_20261210_180049': 81, 'step_00': 1312,
          'step_01': 1288, 'step_10_fehler': 67, 'step_27': 312, 'step_28': 288, 'step_29': 270,
          'step_47_fehler': 1264, 'step_75_fehler': 1114, 'ctl_t96_1': 106}


def arr(path):
    return np.asarray(Image.open(path).convert('RGB')).astype(np.float32)


def have_auto():
    return all(os.path.exists(os.path.join(AUTO, n + '.png')) for n in LABELS)


# ---------------------------------------------------------------- Erkennung im Lager

class ChestDetectTest(unittest.TestCase):
    """Vorher: Kachel 6 Zellen, Vorlage (index.json ItemShape_3x2_4) 5 Zellen -> "Unknown", nie zusammengefuehrt."""

    def chests(self, path):
        res = D.detect(Image.open(path))
        return [e for e in res['stash'] if e['id'] == CHEST], res['stash']

    def test_two_rare_chests_in_stash(self):
        chests, stash = self.chests(os.path.join(KISTEN, 'sweep_00.png'))
        self.assertEqual([(e['r'], e['unsure']) for e in chests], [('Rare', False), ('Rare', False)])
        self.assertEqual([e['cells_rel'] for e in chests], [[[0, 0], [1, 0], [2, 0], [0, 1], [1, 1], [2, 1]]] * 2)
        self.assertFalse([e for e in stash if e['id'] == 'Unknown'])
        self.assertTrue(all(e['new'] for e in chests))               # beide mit rotem X/Rahmen im Bild

    def test_chest_in_long_stash(self):
        for name in ('sweep_06.png', 'sweep_17.png'):
            chests, _ = self.chests(os.path.join(LANG, name))
            self.assertEqual([e['r'] for e in chests], ['Rare'], name)

    def test_templates_full_3x2_only_for_chest(self):
        _, temps = D.load_templates()
        cells = {len(t['cells']) for t in temps if t['id'] == CHEST}
        self.assertEqual(cells, {6})
        self.assertEqual({len(t['cells']) for t in temps if t['id'] == 'TommyGun'}, {5})


# ---------------------------------------------------------------- Bewertung

def board(items, stash=(), cols=8, rows=6):
    return {'grid': {'cols': cols, 'rows': rows}, 'items': list(items), 'stash': list(stash)}


LASER = {'id': 'Laserpointer', 'r': 'Rare', 'cells': ['A1', 'B1']}   # markiert D1/E1 (Krit-Chance)
REVOLVER = {'id': 'Revolver', 'r': 'Rare', 'cells': ['D1', 'E1']}
CHEST_A = ['A3', 'B3', 'C3', 'A4', 'B4', 'C4']
CHEST_B = ['D3', 'E3', 'F3', 'D4', 'E4', 'F4']                       # direkt rechts daneben: markieren sich
CHEST_FAR = ['E5', 'F5', 'G5', 'E6', 'F6', 'G6']                      # Ecke zu CHEST_A, nicht benachbart


def score(b, scrap, detail=False):
    st = M.load_board(b)
    assert not st['warnings'], st['warnings']
    wg = M.make_weights({'scrap': scrap})
    res = M.evaluate(st['insts'], st['place'], st['cellset'], detail=detail, weights=wg)
    ie = IE.IncEval(st['insts'], st['cellset'], st['place'], wg)
    assert ie.score == (res[0] if detail else res)                  # IncEval bitgleich
    return res


class ChestModelTest(unittest.TestCase):
    def test_shape_and_marks(self):
        self.assertEqual(len(M.shape_for(CHEST)), 6)
        self.assertEqual(len(M.shape_for('TommyGun')), 5)               # andere 3x2 bleiben 5 Zellen
        self.assertEqual(len(M.selector_for(CHEST, 'Epic')), 2 * 2 * M.CHEST_RAY + 3 * 2 * M.CHEST_RAY)

    def test_epic_chest_raises_value_with_scrap(self):
        b = board([LASER, REVOLVER, {'id': CHEST, 'r': 'Epic', 'cells': CHEST_A}])
        base = score(board([LASER, REVOLVER]), 290)
        self.assertEqual(score(b, None), base)                          # Schrott unbekannt: Effekt 0
        self.assertEqual(score(b, 0), base)
        s, d = score(b, 290, detail=True)
        self.assertAlmostEqual(d['chest_crit'], 290 * 0.0008, places=6)
        self.assertGreater(s, base * 1.03)                              # gemessen +4,2 %

    def test_without_crit_chance_no_gain(self):
        b = board([REVOLVER, {'id': CHEST, 'r': 'Epic', 'cells': CHEST_A}])
        self.assertEqual(score(b, 290), score(board([REVOLVER]), 290))

    def test_two_marking_chests_cancel(self):
        two = board([LASER, REVOLVER, {'id': CHEST, 'r': 'Epic', 'cells': CHEST_A},
                     {'id': CHEST, 'r': 'Super', 'cells': CHEST_B}])
        s, d = score(two, 290, detail=True)
        self.assertEqual(d['chests'], frozenset())
        self.assertEqual(s, score(board([LASER, REVOLVER]), 290))

    def test_same_row_or_column_far_apart_cancel(self):
        # im Spiel beobachtet: Markierung reicht ueber ganze Zeilen/Spalten -> beide aus
        for far in (['F3', 'G3', 'H3', 'F4', 'G4', 'H4'], ['A5', 'B5', 'C5', 'A6', 'B6', 'C6']):
            with self.subTest(far=far[0]):
                two = board([LASER, REVOLVER, {'id': CHEST, 'r': 'Epic', 'cells': CHEST_A},
                             {'id': CHEST, 'r': 'Epic', 'cells': far}])
                _, d = score(two, 290, detail=True)
                self.assertEqual(d['chests'], frozenset())

    def test_two_apart_chests_stack(self):
        two = board([LASER, REVOLVER, {'id': CHEST, 'r': 'Rare', 'cells': CHEST_A},
                     {'id': CHEST, 'r': 'Rare', 'cells': CHEST_FAR}])
        _, d = score(two, 290, detail=True)
        self.assertEqual(len(d['chests']), 2)
        self.assertAlmostEqual(d['chest_crit'], 2 * 290 * 0.0004, places=6)

    def test_scrap_weight_validation(self):
        self.assertNotIn('scrap', M.make_weights({'scrap': None}))
        self.assertEqual(M.make_weights({'scrap': 290})['scrap'], 290)
        for bad in (-1, 2.5, True, '290', M.SCRAP_MAX + 1):
            with self.assertRaises(ValueError):
                M.make_weights({'scrap': bad})

    def test_description_is_honest(self):
        b = board([LASER, REVOLVER, {'id': CHEST, 'r': 'Epic', 'cells': CHEST_A}])
        st = M.load_board(b)

        def note(scrap):
            v = M.export_view('jetzt', st, st['place'], st['place'], weights=M.make_weights({'scrap': scrap}), board=b)
            return next(i['d'] for i in v['items'] if i['id'] == CHEST)
        self.assertIn('Schrott unbekannt', note(None))
        self.assertIn('290 Schrott → +23,2 % Krit-Schaden', note(290))
        two = board([{'id': CHEST, 'r': 'Epic', 'cells': CHEST_A}, {'id': CHEST, 'r': 'Epic', 'cells': CHEST_B}])
        st2 = M.load_board(two)
        v = M.export_view('jetzt', st2, st2['place'], st2['place'], weights=M.make_weights({'scrap': 290}), board=two)
        self.assertTrue(all('aufgehoben' in i['d'] for i in v['items']))


class ChestParityTest(unittest.TestCase):
    """IncEval bleibt bei Zufallszuegen mit mehreren Kisten bitgleich zu model.evaluate (auch Koop ohne Synergie)."""
    EXTRA = [(CHEST, 'Rare'), (CHEST, 'Epic'), (CHEST, 'Super'), ('Laserpointer', 'Rare'), ('Dice', 'Rare'),
             ('Grenade', 'Rare'), ('Scope', 'Rare'), ('Gem', 'Rare')]

    def run_moves(self, wg, n=1500):
        """Gibt (Zuege mit Kisten-Zuschlag, Zuege mit aufgehobener Kiste) zurueck."""
        with open(os.path.join(DATA, 'bench_ctl_t0.json'), encoding='utf-8') as f:
            b = json.load(f)
        b = {**b, 'stash': list(b.get('stash') or []) + [{'id': i, 'r': r} for i, r in self.EXTRA]}
        st = M.load_board(b)
        insts, cs = st['insts'], st['cellset']
        place, rng = dict(M.resolve_ambiguous(insts, st['place'], cs, wg, ())), random.Random(16)
        ev = IE.IncEval(insts, cs, place, wg)
        byk, cl = {i.k: i for i in insts}, sorted(cs)
        movable = [i for i in insts if i.k not in st['fixed']]
        amps = [i for i in movable if i.sel]
        targets = [i for i in insts if i.known and O._is_target(i.id)]
        moves = bonus = cancel = 0
        while moves < n:
            new = O._propose(insts, place, cs, cl, rng, movable, st['fixed'], byk, True, amps, targets)
            if new is None:
                continue
            moves += 1
            sc = ev.apply([(k, v) for k, v in new.items() if v != place[k]])
            self.assertEqual(sc, M.evaluate(insts, new, cs, weights=wg), f'Zug {moves}')
            bonus += ev._wgc is not ev.WG
            cancel += len(ev._chests()) < sum(1 for k in ev.L_chest if ev.pl[k] is not None)
            if rng.random() < 0.5:
                ev.commit()
                place = new
            else:
                ev.undo()
        self.assertEqual(ev.state_key(), IE.IncEval(insts, cs, place, wg).state_key())
        return bonus, cancel

    def test_single_player(self):
        bonus, cancel = self.run_moves(M.make_weights({'scrap': 290}))
        self.assertGreater(bonus, 300)                                  # gemessen 834 von 1500
        self.assertGreater(cancel, 10)                                  # gemessen 34

    def test_coop_without_cross_synergy(self):
        bonus, _ = self.run_moves(M.make_weights({'scrap': 1138}, coop={'split_col': 7, 'cross_synergy': False}), n=800)
        self.assertGreater(bonus, 100)          # Kisten wirken in genug Stellungen (Zeilen/Spalten-Markierung: 197 von 800)


# ---------------------------------------------------------------- Schrott ablesen

class ScrapReadTest(unittest.TestCase):
    def test_test_images(self):
        for name in sorted(os.listdir(KISTEN)):
            if name.startswith('sweep_'):
                self.assertEqual(SC.read(arr(os.path.join(KISTEN, name))), 290, name)
        for name in sorted(os.listdir(LANG)):
            self.assertEqual(SC.read(arr(os.path.join(LANG, name))), 356, name)

    @unittest.skipUnless(have_auto(), 'Bildschirmfotos fehlen')
    def test_hand_labelled_images(self):
        for name, value in LABELS.items():
            self.assertEqual(SC.read(arr(os.path.join(AUTO, name + '.png'))), value, name)

    def test_table_one_key_per_char(self):
        t = SC._load()
        vals = [v for k, v in t.items() if not k.startswith('_')]
        self.assertEqual(sorted(vals), sorted('0123456789.'))

    def test_no_badge_and_covered_digit(self):
        self.assertIsNone(SC.read(np.zeros((1080, 1920, 3), np.float32)))
        a = arr(os.path.join(KISTEN, 'sweep_00.png'))
        a[38:46, 1846:1860] = SC.TAN                      # obere Haelfte der "9" verdeckt (wie Mauszeiger)
        self.assertIsNone(SC.read(a))

    def test_detect_reports_scrap(self):
        self.assertEqual(D.detect(Image.open(os.path.join(KISTEN, 'sweep_00.png')))['scrap_count'], 290)

    def test_learn_needs_two_confirmations(self):
        a = arr(os.path.join(LANG, 'sweep_00.png'))
        with tempfile.TemporaryDirectory() as d, mock.patch.object(SC, 'DIGITS_FILE', os.path.join(d, 's.json')):
            self.assertIsNone(SC.read(a))                              # leere Tabelle: nie raten
            self.assertEqual(SC.learn(a, 3560), 0)                     # Zeichenzahl passt nicht: nichts vormerken
            self.assertEqual(SC._load(), {})
            self.assertEqual(SC.learn(a, 356), 0)                      # erste Sichtung: vorgemerkt
            self.assertIsNone(SC.read(a))
            self.assertEqual(SC.learn(a, 356), 3)                      # zweite Bestaetigung
            self.assertEqual(SC.read(a), 356)
            self.assertEqual(SC.learn(a, 357), 0)                      # Widerspruch zu Bekanntem
            self.assertEqual(SC.read(a), 356)

    def test_repeated_digit_is_one_sighting(self):
        a = arr(os.path.join(AUTO, 'ctl_gr_1.png')) if have_auto() else None
        if a is None:
            self.skipTest('Bildschirmfotos fehlen')
        with tempfile.TemporaryDirectory() as d, mock.patch.object(SC, 'DIGITS_FILE', os.path.join(d, 's.json')):
            self.assertEqual(SC.learn(a, 444), 0)                      # "444": nicht dreimal bestaetigt
            self.assertIsNone(SC.read(a))
            self.assertEqual(SC.learn(a, 445), 0)                      # ein Zeichenbild fuer zwei Ziffern
            self.assertEqual(SC.learn(a, 444), 1)
            self.assertEqual(SC.read(a), 444)


# ---------------------------------------------------------------- Uebernahme im Server

class ScrapServerTest(unittest.TestCase):
    def setUp(self):
        self.app = S.App(quick_s=0.3, deep_s=0.3, procs=1)
        self.res = board([LASER, REVOLVER, {'id': CHEST, 'r': 'Epic', 'cells': CHEST_A}])

    def tearDown(self):
        self.app.shutdown()

    def test_scan_sets_scrap_unless_manual(self):
        self.assertTrue(self.app.apply_detection({**self.res, 'scrap_count': 290}))
        self.assertEqual((self.app.scrap, self.app.scrap_manual), (290, False))
        self.assertNotIn('scrap_count', self.app.board)
        self.assertTrue(self.app.apply_detection({**self.res, 'scrap_count': 300}))   # Kiste: neu rechnen
        self.assertFalse(self.app.apply_detection({**self.res, 'scrap_count': None}))  # nicht gelesen: bleibt
        self.assertEqual(self.app.scrap, 300)
        self.app.set_scrap(500)
        self.app.apply_detection({**self.res, 'scrap_count': 310})
        self.assertEqual((self.app.scrap, self.app.scrap_manual), (500, True))       # eingetragener Wert gilt
        self.app.set_scrap(None)
        self.app.apply_detection({**self.res, 'scrap_count': 310})
        self.assertEqual(self.app.scrap, 310)

    def test_fresh_scan_diag_kept_stale_cleared(self):
        """GPT-Fund 12.12.: Die Diagnose zum Bild dieses Scans (z. B. Skalierung aus) bleibt; eine alte geht."""
        bad = dict(ok=False, rows=[], cause='Auflösung', fix='Anpassung einschalten')
        self.app.diag = bad
        self.app.apply_detection(self.res, keep_diag=True)
        self.assertIs(self.app.diag, bad)
        self.app.apply_detection({**self.res, 'scrap_count': 1})
        self.assertIsNone(self.app.diag)

    def test_without_chest_scrap_does_not_recompute(self):
        plain = board([LASER, REVOLVER])
        self.assertTrue(self.app.apply_detection({**plain, 'scrap_count': 290}))
        self.assertFalse(self.app.apply_detection({**plain, 'scrap_count': 300}))
        self.assertEqual(self.app.scrap, 300)

    def test_scrap_reaches_evaluation(self):
        self.app.apply_detection({**self.res, 'scrap_count': 290})
        self.assertEqual(self.app._eval_overrides()['scrap'], 290)
        with self.app.lock:
            views = self.app._build_views()
        d = next(i['d'] for i in views['jetzt']['items'] if i['id'] == CHEST)
        self.assertIn('290 Schrott', d)
        job = self.app.job_id
        self.app.set_scrap(100)                                                   # eingetragener Wert: neu rechnen
        self.assertGreater(self.app.job_id, job)


if __name__ == '__main__':
    unittest.main()
