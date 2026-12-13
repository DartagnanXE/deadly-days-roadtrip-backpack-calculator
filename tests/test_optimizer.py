"""Optimierer: kurze Laeufe, gueltige Anordnung, Abbruch, Umzugsstrafe."""
import json
import os
import sys
import threading
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import random  # noqa: E402

from rechner import inceval as IE  # noqa: E402
from rechner import model as M  # noqa: E402
from rechner import optimizer as O  # noqa: E402

BOARD_PATH = os.path.join(os.path.dirname(ROOT), 'analyse', 'board_referenz.json')


def small_board():
    return {'grid': {'cols': 6, 'rows': 4}, 'items': [
        {'id': 'Dart', 'r': 'Rare', 'cells': ['A1']},
        {'id': 'Magnet', 'r': 'Epic', 'cells': ['F4']},
        {'id': 'BalloonPump', 'r': 'Uncommon', 'cells': ['C2', 'D2']},
    ]}


class StashTest(unittest.TestCase):
    """Lager-Items werden eingeplant, wenn sie etwas bringen; Feld-Items duerfen ins Lager."""

    def board(self):
        return {'grid': {'cols': 4, 'rows': 2}, 'items': [{'id': 'Dart', 'r': 'Rare', 'cells': ['A1']}],
                'stash': [{'id': 'Revolver', 'r': 'Rare'}, {'id': 'Dice', 'r': 'Rare'}]}

    def test_stash_loaded_unplaced(self):
        st = M.load_board(self.board())
        self.assertEqual(len(st['stash_ks']), 2)
        self.assertEqual([st['place'][k] for k in st['stash_ks']], [None, None])

    def test_weapon_from_stash_gets_placed(self):
        res = O.optimize(self.board(), seconds=1.5, procs=1)
        placed = [i['id'] for i in res['board']['items']]
        self.assertIn('Revolver', placed)                # leeres Feld + Waffe im Lager -> einsetzen
        self.assertGreater(res['best']['weapons_per_s'], 0)
        ids = sorted(placed + [s['id'] for s in res['board']['stash']])
        self.assertEqual(ids, ['Dart', 'Dice', 'Revolver'])

    def test_character_item_never_goes_to_stash(self):
        b = {'grid': {'cols': 2, 'rows': 1}, 'items': [{'id': 'SherrifStar_Character', 'r': 'Character', 'cells': ['A1']}],
             'stash': [{'id': 'Revolver', 'r': 'Rare'}]}
        res = O.optimize(b, seconds=1.5, procs=1)
        self.assertIn('SherrifStar_Character', [i['id'] for i in res['board']['items']])

    def test_unknown_stash_item_stays(self):
        b = self.board()
        b['stash'].append({'id': 'Unknown', 'r': 'Common'})
        st = M.load_board(b)
        self.assertEqual(len(st['stash_ks']), 2)
        self.assertTrue(any('Unknown' in w for w in st['warnings']))
        out = M.place_to_board(b, st['insts'], st['place'])
        self.assertEqual(len(out['stash']), 3)


class GreedyFillTest(unittest.TestCase):
    """Freie Zellen + Lager-Items mit positivem Beitrag: sie werden eingesetzt (Nachpolieren und kurzer Lauf)."""

    def board(self):
        return {'grid': {'cols': 5, 'rows': 3}, 'items': [{'id': 'Revolver', 'r': 'Rare', 'cells': ['A1', 'B1']}],
                'stash': [{'id': 'Firework', 'r': 'Rare'}, {'id': 'Magnet', 'r': 'Epic'}]}

    def test_polish_fills_free_cells_from_stash(self):
        st = M.load_board(self.board())
        wg = M.make_weights(None)
        ref = dict(st['place'])
        before = M.evaluate(st['insts'], ref, st['cellset'], weights=wg)
        score, place = O.polish(st['insts'], ref, st['cellset'], ref, st['fixed'], wg, None, True)
        self.assertGreater(score, before)
        self.assertTrue(all(place[k] is not None for k in st['stash_ks']))   # beide Lager-Items eingesetzt
        occ = O.build_occ(st['insts'], place)
        self.assertEqual(len(occ), sum(len(i.shape) for i in st['insts']))  # keine Ueberlappung
        self.assertTrue(set(occ) <= st['cellset'])
        _, d = M.evaluate(st['insts'], place, st['cellset'], detail=True, weights=wg)
        self.assertIn('Explosion', [w for _, _, w in d['links']])          # Feuerwerk liegt an der Waffe

    def test_short_optimize_uses_positive_stash_item(self):
        res = O.optimize(self.board(), seconds=1.5, procs=1)
        placed = [i['id'] for i in res['board']['items']]
        self.assertIn('Firework', placed)
        self.assertIn('Magnet', placed)
        self.assertGreater(res['best']['score'], res['current']['score'])


class PenaltyTest(unittest.TestCase):
    def test_penalty_per_move(self):
        ref = {0: (0, 0, 0), 1: (0, 1, 1)}
        moved = {0: (0, 2, 0), 1: (0, 1, 1)}
        self.assertAlmostEqual(O.penal(100.0, ref, ref) - O.penal(100.0, moved, ref), O.MOVE_PEN)


class AnnealTest(unittest.TestCase):
    def test_anneal_keeps_valid_layout(self):
        b = small_board()
        st = M.load_board(b)
        ref = dict(st['place'])
        score, place, iters = O.anneal(st['insts'], ref, st['cellset'], 0.3, 1, ref)
        self.assertGreater(iters, 0)
        self.assertGreaterEqual(O.penal(score, place, ref), O.penal(M.evaluate(st['insts'], ref, st['cellset']), ref, ref))
        occ = O.build_occ(st['insts'], place)
        self.assertEqual(len(occ), sum(len(i.shape) for i in st['insts']))
        self.assertTrue(set(occ) <= st['cellset'])

    def test_locked_item_stays(self):
        st = M.load_board(small_board())
        ref = dict(st['place'])
        _, place, _ = O.anneal(st['insts'], ref, st['cellset'], 0.2, 3, ref, locked={1})
        self.assertEqual(place[1], ref[1])


@unittest.skipUnless(os.path.exists(BOARD_PATH), 'analyse/board_referenz.json fehlt')
class OptimizeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(BOARD_PATH, encoding='utf-8') as f:
            cls.board = json.load(f)

    def test_short_run_improves_and_returns_valid_board(self):
        seen = []
        res = O.optimize(self.board, seconds=2, procs=2, callback=seen.append)
        self.assertGreater(res['best']['score'], res['current']['score'])
        self.assertFalse(res['cancelled'])
        self.assertGreater(res['iterations'], 0)
        self.assertTrue(seen and 'best_place' in seen[-1] and 'pct' in seen[-1])
        M.load_board(res['board'])  # wirft bei Ueberlappung oder Zellen ausserhalb
        before = sorted(i['id'] for i in self.board['items'] + self.board.get('stash', []))
        after = sorted(i['id'] for i in res['board']['items'] + res['board'].get('stash', []))
        self.assertEqual(after, before)                  # nichts geht verloren, nichts kommt dazu

    def test_stop_event_cancels_quickly(self):
        stop = threading.Event()
        threading.Timer(1.0, stop.set).start()
        t0 = time.monotonic()
        res = O.optimize(self.board, seconds=30, procs=2, stop_event=stop)
        self.assertTrue(res['cancelled'])
        self.assertLess(time.monotonic() - t0, 15)
        self.assertGreaterEqual(res['best']['score'], res['current']['score'])

    def test_bad_weights_rejected(self):
        with self.assertRaises(ValueError):
            O.optimize(self.board, seconds=1, procs=1, weights={'w_speed': 99})


if __name__ == '__main__':
    unittest.main()


class WeaponModeTest(unittest.TestCase):
    """Nur Nahkampf: Fernkampfwaffen fliegen raus (auch aus dem Rucksack), Wurf-Items bleiben erlaubt."""

    def test_only_melee_removes_ranged(self):
        b = {'grid': {'cols': 4, 'rows': 2}, 'only': 'nah',
             'items': [{'id': 'Revolver', 'r': 'Rare', 'cells': ['A1', 'B1']}, {'id': 'Dart', 'r': 'Rare', 'cells': ['C1']}],
             'stash': [{'id': 'Machete', 'r': 'Rare'}, {'id': 'Pistol', 'r': 'Common'}, {'id': 'Grenade', 'r': 'Rare'}]}
        st = M.load_board(b)
        self.assertEqual(len(st['banned']), 1)                         # Revolver im Rucksack
        res = O.optimize(b, seconds=1.5, procs=1)
        placed = [i['id'] for i in res['board']['items']]
        self.assertNotIn('Revolver', placed)
        self.assertNotIn('Pistol', placed)
        self.assertIn('Machete', placed)                               # Nahkampfwaffe wird eingeplant


class DumbbellHandsTest(unittest.TestCase):
    """Hantel macht eine Zweihandwaffe einhaendig; die Auswahl muss dann exakt sein, nicht gierig."""

    def test_two_one_handers_beat_strongest_two_hander(self):
        from types import SimpleNamespace as N
        from rechner import model as M
        on = [N(id='LMG', r='Epic', k=0), N(id='Shotgun', r='Epic', k=1), N(id='SMG', r='Epic', k=2)]
        B = {i: {**M.new_buffs(), 'dumb': d} for i, d in enumerate((1, 0, 1))}
        total, eq, used = M._weapons(on, B, 2, M.WEIGHTS)
        self.assertEqual({k for k, (dps, _) in eq.items() if dps > 0}, {0, 2})
        self.assertEqual(used, 2)


class StartAndErrorTest(unittest.TestCase):
    """Vertiefung beginnt beim Ergebnis der schnellen Runde; abgestuerzte Rechenprozesse melden einen Fehler."""

    BOARD = {'grid': {'cols': 6, 'rows': 4}, 'items': [
        {'id': 'Shotgun', 'r': 'Rare', 'cells': ['A1', 'B1']},
        {'id': 'Dice', 'r': 'Rare', 'cells': ['E4', 'F3']}]}

    def test_start_is_used_and_never_worse(self):
        first = O.optimize(self.BOARD, seconds=1.0, procs=1)
        again = O.optimize(self.BOARD, seconds=0.5, procs=1, seed=1, start=first['place'])
        self.assertGreaterEqual(again['best']['score'], first['best']['score'] - 1e-9)

    def test_invalid_start_is_ignored(self):
        res = O.optimize(self.BOARD, seconds=0.3, procs=1, start={0: (0, 99, 99), 1: None})
        self.assertIn('place', res)

    def test_worker_crash_raises(self):
        from unittest import mock
        with mock.patch.object(O, '_collect', side_effect=RuntimeError('Rechenprozess 0 abgestuerzt')):
            with self.assertRaises(RuntimeError):
                O.optimize(self.BOARD, seconds=0.3, procs=1)


class IncEvalTest(unittest.TestCase):
    """Inkrementelle Bewertung: an echten Suchzuegen bitgleich zu model.evaluate, Undo stellt den Zustand her."""

    ZOO = [('ShieldGenerator', 'Epic'), ('BodyArmor', 'Rare'), ('Dumbell', 'Rare'), ('RobotArm', 'Rare'),
           ('Scope', 'Rare'), ('Yoyo', 'Epic'), ('Spring', 'Rare'), ('Socks', 'Rare'), ('LightningShoes', 'Rare'),
           ('Razorblade', 'Rare'), ('Gem', 'Rare'), ('TommyGun', 'Rare'), ('Molotov', 'Rare'), ('Alarm', 'Special')]

    def board(self):
        with open(os.path.join(ROOT, 'tests', 'data', 'bench_ctl_t0.json'), encoding='utf-8') as f:
            b = json.load(f)
        return {**b, 'stash': list(b.get('stash') or []) + [{'id': i, 'r': r} for i, r in self.ZOO]}

    def test_random_moves_match_full_evaluate(self):
        st = M.load_board(self.board())
        insts, cs, wg = st['insts'], st['cellset'], M.make_weights(None)
        ref = M.resolve_ambiguous(insts, st['place'], cs, wg, ())
        place, rng = dict(ref), random.Random(5)
        ev = IE.IncEval(insts, cs, place, wg)
        self.assertEqual(ev.score, M.evaluate(insts, place, cs, weights=wg))
        byk, cl = {i.k: i for i in insts}, sorted(cs)
        movable = [i for i in insts if i.k not in st['fixed']]
        amps = [i for i in movable if i.sel]
        targets = [i for i in insts if i.known and O._is_target(i.id)]
        moves = accepted = 0
        while moves < 2000:
            new = O._propose(insts, place, cs, cl, rng, movable, st['fixed'], byk, True, amps, targets)
            if new is None:
                continue
            moves += 1
            snap = ev.state_key() if moves % 100 == 0 else None
            sc = ev.apply([(k, v) for k, v in new.items() if v != place[k]])
            self.assertEqual(sc, M.evaluate(insts, new, cs, weights=wg), f'Zug {moves}')
            if rng.random() < 0.4:
                ev.commit()
                place, accepted = new, accepted + 1
            else:
                ev.undo()
                if snap is not None:
                    self.assertEqual(ev.state_key(), snap, f'Undo nach Zug {moves}')
        self.assertGreater(accepted, 500)
        self.assertEqual(ev.state_key(), IE.IncEval(insts, cs, place, wg).state_key())   # wie Neuaufbau

    def test_weapon_dps_matches_model(self):
        rng = random.Random(1)
        for wid in ('TommyGun', 'Shotgun', 'LMG', 'RocketLauncher', 'Revolver', 'SMG'):
            self.assertIsNotNone(M.weapon_base(wid, 'Rare'), wid)
            for _ in range(50):
                b = {**M.new_buffs(), 'dmg': rng.random(), 'aps': rng.random(), 'clip': rng.random(),
                     'reload': -rng.random() / 2, 'yoyo': rng.random(), 'fork': rng.randint(0, 2),
                     'crit': rng.random(), 'dumb': rng.randint(0, 1), 'pierce': rng.randint(0, 3)}
                i = type('I', (), {'id': wid, 'r': 'Rare', 'k': 0})()
                total, eq, _ = M._weapons([i], {0: b}, 4, M.WEIGHTS)
                dps, need = IE.weapon_dps(i, M.weapon_base(wid, 'Rare'), b, M.WEIGHTS)
                self.assertEqual((dps, need), eq[0], wid)

    def test_overlapping_start_falls_back_to_full_evaluate(self):
        st = M.load_board(small_board())
        place = {**st['place'], 1: st['place'][0]}                    # zwei Items auf derselben Zelle
        with self.assertRaises(ValueError):
            IE.IncEval(st['insts'], st['cellset'], place)
        ev, inc = IE.make_evaluator(st['insts'], st['cellset'], place)
        self.assertFalse(inc)
        self.assertEqual(ev.score, M.evaluate(st['insts'], place, st['cellset']))

    def test_safety_net_reports_and_uses_model_value(self):
        from unittest import mock

        class Q:
            def __init__(self):
                self.items = []

            def put(self, x):
                self.items.append(x)
        st = M.load_board(small_board())
        wg = M.make_weights(None)
        ref = dict(st['place'])
        q = Q()
        with mock.patch.object(IE.IncEval, '_score', lambda self: 123.0):     # absichtlich falsche Bewertung
            O._run_task(0, (None, 0.2, 1, O.COARSE_T, []), st, ref, wg, q, None, 0)
        kinds = [x[0] for x in q.items]
        self.assertIn('warn', kinds)
        done = [x for x in q.items if x[0] == 'done'][0]
        self.assertEqual(done[2], M.evaluate(st['insts'], done[4], st['cellset'], weights=wg))


def core_board():
    """Kleines Feld mit Waffe, Verstaerkern, Wurf-Items, Scope und Lager (Runde 4: Starts und Pool)."""
    return {'grid': {'cols': 7, 'rows': 6}, 'items': [
        {'id': 'TommyGun', 'r': 'Epic', 'cells': ['A1', 'B1', 'C1', 'A2', 'B2']},
        {'id': 'Dart', 'r': 'Rare', 'cells': ['E1']},
        {'id': 'Magazines', 'r': 'Rare', 'cells': ['D1', 'D2']},
        {'id': 'Grenade', 'r': 'Common', 'cells': ['A4']},
        {'id': 'Firework', 'r': 'Rare', 'cells': ['B5']},
        {'id': 'Scope', 'r': 'Epic', 'cells': ['G1']},
        {'id': 'GlassBottle', 'r': 'Common', 'cells': ['D5', 'E5']},
        {'id': 'Rollerblades', 'r': 'Rare', 'cells': ['F3', 'G3']},
    ], 'stash': [{'id': 'Grenade', 'r': 'Rare'}, {'id': 'BalloonPump', 'r': 'Uncommon'}]}


class StructStartTest(unittest.TestCase):
    """Methode 1: strukturierte Starts sind legal, deterministisch je Seed und schnell."""

    def setUp(self):
        from rechner import starts as S
        self.S = S
        self.st = M.load_board(core_board())
        self.wg = M.make_weights(None)
        self.ref = dict(self.st['place'])

    def build(self, kind, seed):
        st = self.st
        return self.S.construct(st['insts'], self.ref, st['cellset'], self.ref, kind, seed, frozenset(), self.wg,
                                True, budget=2.0)

    def test_legal_and_deterministic(self):
        st = self.st
        for kind in self.S.KINDS:
            for seed in range(4):
                c = self.build(kind, seed)
                self.assertIsNotNone(c, (kind, seed))
                self.assertEqual(set(c), set(self.ref))
                self.assertTrue(self.S.legal(st['insts'], c, st['cellset'], self.wg))
                self.assertTrue(O._valid(st['insts'], c, st['cellset']))
                self.assertEqual(c, self.build(kind, seed))

    def test_anchor_moves_main_weapon(self):
        for seed in range(4):
            self.assertNotEqual(self.build('anker', seed)[0], self.ref[0])

    def test_fast(self):
        t0 = time.perf_counter()
        for seed in range(5):
            self.build('wurf', seed)
            self.build('anker', seed)
        self.assertLess((time.perf_counter() - t0) / 10, 0.25)

    def test_illegal_hands_rejected(self):
        st = self.st
        two = M.load_board({**core_board(), 'stash': [{'id': 'TommyGun', 'r': 'Rare'}]})
        place = dict(two['place'])
        k2 = [i.k for i in two['insts'] if i.id == 'TommyGun' and place[i.k] is None][0]
        place[k2] = (0, 2, 2)                              # zweite Zweihand-Waffe: 4 Haende noetig, 2 da
        self.assertTrue(O._valid(two['insts'], place, two['cellset']))
        self.assertFalse(self.S.legal(two['insts'], place, two['cellset'], self.wg))
        self.assertTrue(self.S.legal(st['insts'], self.ref, st['cellset'], self.wg))

    def test_unknown_kind(self):
        with self.assertRaises(ValueError):
            self.build('quatsch', 0)

    def test_stage_plan_assigns_builds(self):
        plan = O._stage_plan(0, 8, None, None, [], self.st, [[]], self.wg)
        builds = {w: b for w, (_, _, b) in enumerate(plan) if b}
        self.assertEqual(builds, dict(O.STRUCT_STARTS))


class PoolTest(unittest.TestCase):
    """Methode 2: Signatur und Auswahl des Diversitaetspools."""

    def setUp(self):
        from rechner import starts as S
        self.S = S
        self.st = M.load_board(core_board())
        self.wg = M.make_weights(None)
        self.ref = dict(self.st['place'])

    def sig(self, place):
        return self.S.signature(self.st['insts'], place, self.st['cellset'], self.wg)

    def test_signature_same_and_weapon_pose(self):
        self.assertEqual(self.sig(self.ref), self.sig(dict(self.ref)))
        moved = {**self.ref, 0: (0, 0, 2)}                  # Waffe zwei Zeilen tiefer (A3-C3, A4-B4)
        moved[3] = (0, 5, 5)                                  # Granate aus dem Weg
        self.assertTrue(O._valid(self.st['insts'], moved, self.st['cellset']))
        self.assertNotEqual(self.sig(moved)[0], self.sig(self.ref)[0])
        self.assertTrue(self.S.distinct(self.sig(moved), self.sig(self.ref)))
        self.assertFalse(self.S.distinct(self.sig(self.ref), self.sig(self.ref)))

    def test_same_type_items_are_interchangeable(self):
        st = M.load_board({**core_board(), 'stash': []})
        st2 = M.load_board({**core_board(), 'items': list(reversed(core_board()['items'])), 'stash': []})
        s1 = self.S.signature(st['insts'], st['place'], st['cellset'], self.wg)
        s2 = self.S.signature(st2['insts'], st2['place'], st2['cellset'], self.wg)
        self.assertEqual(s1, s2)

    def test_select_pool_margin_and_distinct(self):
        w = (('TommyGun', 'Epic', (0, 0, 0)),)
        w2 = (('TommyGun', 'Epic', (0, 1, 0)),)
        sig = lambda weap, links=(): (weap, links, (), ())  # noqa: E731
        best = dict(lval=10.0, sig=sig(w), wid=-1)
        cands = [dict(lval=9.99, sig=sig(w), wid=0),                       # gleiche Struktur -> nein
                 dict(lval=9.98, sig=sig(w, ((('Dart', 'R', 'TommyGun', 'E', 'x', 0), 1),)), wid=1),   # 1 Link
                 dict(lval=9.975, sig=sig(w2), wid=2),                     # andere Waffenpose -> ja
                 dict(lval=9.974, sig=sig(w2), wid=3),                     # wie wid 2 -> nein
                 dict(lval=9.95, sig=sig(w, ((('Dart', 'R', 'TommyGun', 'E', 'x', 0), 2),)), wid=4),   # 2 Links
                 dict(lval=9.96, sig=sig((('TommyGun', 'Epic', (1, 0, 0)),)), wid=5)]   # ausserhalb Marge
        wids = lambda n, m: [c['wid'] for c in self.S.select_pool(best, cands, n, m)]  # noqa: E731
        self.assertEqual(wids(2, 0.03), [2])           # wid 5 liegt unter 10 - 0,03
        self.assertEqual(wids(2, 0.05), [2, 5])
        self.assertEqual(wids(3, 0.05), [2, 5, 4])     # 2 abweichende Links reichen
        self.assertEqual(wids(2, 0.02), [])
        self.assertEqual(wids(0, 0.05), [])

    def test_stage_plan_puts_alternatives_last(self):
        place_b = {**self.ref, 0: (0, 0, 2), 3: (0, 5, 5)}
        best = dict(lval=O.penal(M.evaluate(self.st['insts'], self.ref, self.st['cellset'], weights=self.wg),
                                 self.ref, self.ref), place=self.ref, var=0)
        finals = [dict(wid=3, lval=best['lval'] - 0.01, place=place_b, var=0),
                  dict(wid=4, lval=best['lval'] - 0.5, place=place_b, var=0)]
        from unittest import mock
        with mock.patch.object(O, 'POOL_ALTS', 2):
            plan = O._stage_plan(1, 8, None, best, finals, self.st, [[]], self.wg)
        self.assertEqual([p[0] for p in plan[:7]], [self.ref] * 7)
        self.assertEqual(plan[7][0], place_b)
        self.assertTrue(all(b is None for _, _, b in plan))
        off = O._stage_plan(1, 8, None, best, finals, self.st, [[]], self.wg) if O.POOL_ALTS == 0 else None
        if off is not None:                                 # Produktion: Pool aus -> alle ab dem Bestwert
            self.assertEqual([p[0] for p in off], [self.ref] * 8)
