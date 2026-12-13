"""Koop (Runde 6): Paritaet ohne Koop gegen die Referenz vor dem Umbau, Haende je Spieler, Grenze, IncEval."""
import json
import os
import random
import unittest
from unittest import mock

from rechner import inceval as IE
from rechner import model as M

HERE = os.path.dirname(os.path.abspath(__file__))
REF = os.path.join(HERE, 'out', 'forschung', 'r6_parity_ref.json')


def _snap(insts, place, cs, wg):
    s, d = M.evaluate(insts, place, cs, detail=True, weights=wg)
    return [s, d['weapons_total'], d['thrown'], d['speed'], d['protect'], list(d['hands']), sorted(d['links'])]


def _place(rows):
    return {k: None if p is None else tuple(p) for k, p in rows}


@unittest.skipUnless(os.path.exists(REF), 'Paritaets-Referenz fehlt')
class ParityWithoutCoopTest(unittest.TestCase):
    def setUp(self):
        """Die Referenz ist aelter als die Sheriffstern-Nachladekugeln (13.12.): nur diese hier herausnehmen, alles
        andere muss bitgleich bleiben."""
        real = M._apply_link

        def without_bullets(s, T, b, *rest):
            what = real(s, T, b, *rest)
            b['mags'] = 0
            return 'Nachladen' if what == 'Nachladen + Nachladekugeln' else what
        p = mock.patch.object(M, '_apply_link', without_bullets)
        p.start()
        self.addCleanup(p.stop)

    def test_bit_identical_to_reference(self):
        with open(REF, encoding='utf-8') as f:
            ref = json.load(f)
        n = 0
        for name, case in ref.items():
            st = M.load_board(case['board'])
            wg = M.make_weights({'sheriff_reload': 0.05})     # Referenz kannte den Stern nur mit fest -5 %
            for row in case['rows']:
                got = json.loads(json.dumps(_snap(st['insts'], _place(row['place']), st['cellset'], wg)))
                self.assertEqual(got, row['ref'], name)
                n += 1
        self.assertGreaterEqual(n, 300)


def _full_board(items, coop=None):
    b = {'grid': {'cols': 14, 'rows': 12}, 'items': items}
    if coop is not None:
        b['coop'] = coop
    return b


def _ev(board, detail=True):
    st = M.load_board(board)
    wg = M.make_weights(None, coop=M.coop_config(board))
    return M.evaluate(st['insts'], st['place'], st['cellset'], detail=detail, weights=wg)


SG = 'Shotgun'      # zweihaendig, 3x1


class CoopConfigTest(unittest.TestCase):
    def test_defaults_and_errors(self):
        self.assertIsNone(M.coop_config({'items': []}))
        self.assertEqual(M.coop_config({'items': [], 'coop': {}}), dict(split_col=7, cross_synergy=True))
        for bad in ({'split_col': 0}, {'split_col': 14}, {'split_col': True}, {'cross_synergy': 1}, []):
            with self.assertRaises(ValueError):
                M.coop_config({'items': [], 'coop': bad})

    def test_weights_without_coop_have_no_key(self):
        self.assertNotIn('coop', M.make_weights(None))
        self.assertEqual(M.make_weights(None, coop={'split_col': 7, 'cross_synergy': False})['coop']['split_col'], 7)


class CoopHandsTest(unittest.TestCase):
    ITEMS = [{'id': SG, 'r': 'Rare', 'cells': ['A1', 'B1', 'C1']}, {'id': SG, 'r': 'Rare', 'cells': ['H1', 'I1', 'J1']}]

    def test_each_player_has_own_hands(self):
        s1, d1 = _ev(_full_board(self.ITEMS))
        s2, d2 = _ev(_full_board(self.ITEMS, {'split_col': 7}))
        self.assertEqual(d1['hands'], (2, 2))
        self.assertFalse(d1['hands_ok'])                     # allein: zwei Zweihaender, zwei Haende
        self.assertEqual(d2['players'], [(2, 2), (2, 2)])
        self.assertTrue(d2['hands_ok'])
        self.assertEqual(d2['hands'], (4, 4))
        dps = [v[0] for v in d2['equipped'].values()]
        self.assertEqual(d2['weapons_total'], dps[0] + dps[1])   # Summe beider Spieler
        self.assertGreater(s2, s1)

    def test_robot_arm_counts_only_for_its_owner(self):
        arm = {'id': 'RobotArm', 'r': 'Rare', 'cells': ['B5', 'C5', 'A6', 'B6']}
        _, d = _ev(_full_board(self.ITEMS + [arm], {'split_col': 7}))
        self.assertEqual([h for _, h in d['players']], [3.0, 2])

    def test_three_weapons_one_side_is_over_hands(self):
        third = {'id': SG, 'r': 'Rare', 'cells': ['A3', 'B3', 'C3']}
        s, d = _ev(_full_board(self.ITEMS + [third], {'split_col': 7}))
        self.assertFalse(d['hands_ok'])
        self.assertEqual(d['players'], [(2, 2), (2, 2)])


class CoopBorderTest(unittest.TestCase):
    def test_item_across_border_is_penalised(self):
        items = [{'id': SG, 'r': 'Rare', 'cells': ['F1', 'G1', 'H1']}]
        s_in, d_in = _ev(_full_board([{'id': SG, 'r': 'Rare', 'cells': ['B1', 'C1', 'D1']}], {'split_col': 7}))
        s, d = _ev(_full_board(items, {'split_col': 7}))
        self.assertEqual(d['straddle'], 1)
        self.assertFalse(d['hands_ok'])
        self.assertAlmostEqual(s / s_in, M.COOP_STRADDLE)
        self.assertEqual(d['side'], {0: 0})                   # linke Kante zaehlt

    def _cross_case(self):
        """Ein Verstaerker links, der eine Waffe rechts (Spalte H) markiert."""
        for amp in ('Dart', 'BalloonPump', 'Magazines', 'Drill'):
            src = M.Inst(1, amp, 'Rare')
            for o, (cells, marks) in enumerate(src.orients):
                for x in range(7):
                    for y in range(0, 4):
                        abs_c = [(cx + x, cy + y) for cx, cy in cells]
                        abs_m = [(mx + x, my + y) for mx, my in marks]
                        if max(c[0] for c in abs_c) < 7 and (7, 1) in abs_m and min(c[1] for c in abs_c) >= 0 \
                                and not any(c in abs_c for c in [(7, 1), (8, 1), (9, 1)]):
                            return [{'id': SG, 'r': 'Rare', 'cells': ['H2', 'I2', 'J2']},
                                    {'id': amp, 'r': 'Rare', 'cells': [M.name(c) for c in abs_c], 'rot': M.rr_of(src, o)}]
        self.skipTest('kein passender Verstaerker gefunden')

    def test_cross_synergy_setting(self):
        items = self._cross_case()
        _, on = _ev(_full_board(items, {'split_col': 7, 'cross_synergy': True}))
        _, off = _ev(_full_board(items, {'split_col': 7, 'cross_synergy': False}))
        self.assertTrue(any(a == 1 and t == 0 for a, t, _ in on['links']))
        self.assertFalse(off['links'])


class CoopIncEvalTest(unittest.TestCase):
    """IncEval bleibt im Koop bitgleich zu model.evaluate (echte Suchzuege, Undo, Neuaufbau)."""
    ZOO = [('ShieldGenerator', 'Epic'), ('BodyArmor', 'Rare'), ('Dumbell', 'Rare'), ('RobotArm', 'Rare'),
           ('Scope', 'Rare'), ('Yoyo', 'Epic'), ('Spring', 'Rare'), ('Socks', 'Rare'), ('LightningShoes', 'Rare'),
           ('Razorblade', 'Rare'), ('Gem', 'Rare'), ('TommyGun', 'Rare'), ('Molotov', 'Rare'), ('RobotArm', 'Epic'),
           ('Shotgun', 'Rare'), ('Revolver', 'Rare')]

    def board(self, coop):
        with open(os.path.join(HERE, 'data', 'bench_ctl_t0.json'), encoding='utf-8') as f:
            b = json.load(f)
        return {**b, 'coop': coop, 'stash': list(b.get('stash') or []) + [{'id': i, 'r': r} for i, r in self.ZOO]}

    def _run(self, coop, seed, n=1500):
        from rechner import optimizer as O
        board = self.board(coop)
        st = M.load_board(board)
        insts, cs = st['insts'], st['cellset']
        wg = M.make_weights(None, coop=M.coop_config(board))
        place, rng = dict(st['place']), random.Random(seed)
        ev = IE.IncEval(insts, cs, place, wg)
        self.assertEqual(ev.score, M.evaluate(insts, place, cs, weights=wg))
        byk, cl = {i.k: i for i in insts}, sorted(cs)
        movable = [i for i in insts if i.k not in st['fixed']]
        amps = [i for i in movable if i.sel]
        targets = [i for i in insts if i.known and O._is_target(i.id)]
        moves = straddled = 0
        while moves < n:
            new = O._propose(insts, place, cs, cl, rng, movable, st['fixed'], byk, True, amps, targets)
            if new is None:
                continue
            moves += 1
            snap = ev.state_key() if moves % 100 == 0 else None
            sc = ev.apply([(k, v) for k, v in new.items() if v != place[k]])
            full, d = M.evaluate(insts, new, cs, detail=True, weights=wg)
            self.assertEqual(sc, full, f'Zug {moves}')
            self.assertEqual(ev.links(), sorted(d['links']), f'Links Zug {moves}')
            straddled += d['straddle'] > 0
            if rng.random() < 0.4:
                ev.commit()
                place = new
            else:
                ev.undo()
                if snap is not None:
                    self.assertEqual(ev.state_key(), snap, f'Undo nach Zug {moves}')
        self.assertEqual(ev.state_key(), IE.IncEval(insts, cs, place, wg).state_key())
        return straddled

    def test_coop_cross_on(self):
        self.assertGreater(self._run({'split_col': 7, 'cross_synergy': True}, 11), 0)

    def test_coop_cross_off(self):
        self._run({'split_col': 7, 'cross_synergy': False}, 12)

    def test_coop_other_split(self):
        self._run({'split_col': 5, 'cross_synergy': False}, 13)


class CoopExpansionTest(unittest.TestCase):
    def test_pieces_stay_in_one_half(self):
        from rechner import expansions as X
        active = {(x, y) for x in range(4, 10) for y in range(4, 8)}
        frame = {(x, y) for x in range(14) for y in range(11)}
        for iid in ('Backpack_4Slot_2x2', 'Backpack_6Slot_2x3', 'Backpack_1Slot_1x1'):
            free = X.placements(iid, active, frame)
            coop = X.placements(iid, active, frame, 7)
            self.assertTrue(coop, iid)
            self.assertLessEqual(len(coop), len(free), iid)
            if iid != 'Backpack_1Slot_1x1':                  # 1x1 kann die Grenze nie ueberdecken
                self.assertLess(len(coop), len(free), iid)
            for pl in coop:
                self.assertEqual(len({x < 7 for x, _ in pl}), 1, (iid, sorted(pl)))

    def test_variants_with_split(self):
        from rechner import expansions as X
        active = {(x, y) for x in range(4, 10) for y in range(4, 8)}
        frame = {(x, y) for x in range(14) for y in range(11)}
        parts = [(0, 'Backpack_4Slot_2x2'), (1, 'Backpack_6Slot_2x3')]
        for layout in X.variants(active, frame, parts, 6, 3, 7)[1:]:
            for _, _, cs in layout:
                self.assertEqual(len({x < 7 for x, _ in cs}), 1)


class CoopOptimizeTest(unittest.TestCase):
    def test_short_run_respects_players(self):
        from rechner import optimizer as O
        items = [{'id': SG, 'r': 'Rare', 'cells': ['A1', 'B1', 'C1']}, {'id': SG, 'r': 'Rare', 'cells': ['A3', 'B3', 'C3']}]
        board = _full_board(items, {'split_col': 7})
        board['stash'] = [{'id': 'Revolver', 'r': 'Rare'}, {'id': 'Dart', 'r': 'Rare'}]
        res = O.optimize(board, seconds=3, procs=2)
        st = M.load_board(board)
        wg = M.make_weights(None, coop=M.coop_config(board))
        _, d = M.evaluate(st['insts'], res['place'], st['cellset'], detail=True, weights=wg)
        self.assertTrue(d['hands_ok'])                       # Waffen auf beide Spieler verteilt, nichts ueber der Grenze
        self.assertEqual(d['straddle'], 0)
        self.assertEqual(set(d['side'][k] for k, (dps, _) in d['equipped'].items() if dps > 0), {0, 1})
        self.assertEqual(res['board'].get('coop'), {'split_col': 7})


class CoopViewAndServerTest(unittest.TestCase):
    ITEMS = [{'id': SG, 'r': 'Rare', 'cells': ['A1', 'B1', 'C1']}, {'id': SG, 'r': 'Rare', 'cells': ['H1', 'I1', 'J1']}]

    def test_export_view_players(self):
        board = _full_board(self.ITEMS, {'split_col': 7, 'cross_synergy': False})
        st = M.load_board(board)
        wg = M.make_weights(None, coop=M.coop_config(board))
        v = M.export_view('jetzt', st, st['place'], st['place'], weights=wg, board=board)
        self.assertEqual(v['coop'], dict(split_col=7, cross=False, straddle=0, players=[[2, 2], [2, 2]]))
        self.assertEqual(sorted(i['pl'] for i in v['items']), [0, 1])
        v1 = M.export_view('jetzt', st, st['place'], st['place'], weights=M.make_weights(None), board=board)
        self.assertIsNone(v1['coop'])
        self.assertNotIn('pl', v1['items'][0])

    def test_server_coop_settings(self):
        import tempfile
        from unittest import mock
        from rechner import detect_grid as G
        from rechner import server as S
        with tempfile.TemporaryDirectory() as d, mock.patch.object(S, 'PREFS_FILE', os.path.join(d, 'e.json')):
            app = S.App(quick_s=0.5, deep_s=0.5, procs=1)
            try:
                app.set_board(_full_board(self.ITEMS, {'split_col': 7}))
                st = app.state()                                            # Standard: Koop aus, trotz Scan-Grenze
                self.assertEqual(st['coop'], dict(mode='aus', cross=True, active=None))
                self.assertFalse(G.coop_detect_on())
                app.set_coop(mode='auto')
                self.assertTrue(G.coop_detect_on())
                self.assertEqual(app.state()['coop']['active'], dict(split_col=7, cross_synergy=True))
                self.assertEqual(app.board['coop'], {'split_col': 7})          # Scan-Wert bleibt erhalten
                app.set_coop(cross=False)
                self.assertFalse(app.state()['coop']['active']['cross_synergy'])
                app.set_coop(mode='aus')
                self.assertIsNone(app.state()['coop']['active'])
                self.assertFalse(G.coop_detect_on())
                app.set_coop(mode='auto')
                self.assertEqual(app.state()['coop']['active'], dict(split_col=7, cross_synergy=False))
                app.set_board(_full_board(self.ITEMS))
                self.assertIsNone(app.state()['coop']['active'])
                app.set_coop(mode='an')
                self.assertEqual(app.state()['coop']['active']['split_col'], 7)   # Mitte des 14er-Rahmens
                for bad in (dict(mode='x'), dict(cross='ja')):
                    with self.assertRaises(ValueError):
                        app.set_coop(**bad)
                with open(S.PREFS_FILE, encoding='utf-8') as f:                  # gespeichert wie die anderen
                    # r21 E3: erstes Schreiben einer frischen Installation speichert F9 „Nur Anleitung“ mit
                    self.assertEqual(json.load(f), dict(plan_only=True, coop_mode='an', coop_cross=False))
                again = S.App(quick_s=0.5, deep_s=0.5, procs=1)
                self.assertEqual((again.coop_mode, again.coop_cross), ('an', False))
                again.shutdown()
            finally:
                app.shutdown()
                G.set_coop_detect(False)

    def test_server_coop_default_off_and_bad_prefs(self):
        import tempfile
        from unittest import mock
        from rechner import detect_grid as G
        from rechner import server as S
        with tempfile.TemporaryDirectory() as d, mock.patch.object(S, 'PREFS_FILE', os.path.join(d, 'e.json')):
            with open(S.PREFS_FILE, 'w', encoding='utf-8') as f:
                json.dump(dict(coop_mode='vielleicht', coop_cross='ja'), f)
            G.set_coop_detect(True)
            app = S.App(quick_s=0.5, deep_s=0.5, procs=1)
            try:
                self.assertEqual((app.coop_mode, app.coop_cross), ('aus', True))
                self.assertFalse(G.coop_detect_on())
            finally:
                app.shutdown()
                G.set_coop_detect(False)
