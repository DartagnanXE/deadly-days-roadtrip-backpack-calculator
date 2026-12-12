"""F9 schneller und robuster (ohne Spiel, Maus und Bild sind Attrappen)."""
import json
import logging
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from rechner import build as B  # noqa: E402
from rechner import mouse  # noqa: E402
from rechner import server as S  # noqa: E402
from rechner import upgrade as UP  # noqa: E402

S.LOG.setLevel(logging.CRITICAL)
B.LOG.setLevel(logging.CRITICAL)
GRID = {'x0': 0, 'y0': 0, 'pitch': 66}


def builder():
    with mock.patch.object(B.DI, 'load_templates', return_value=(None, None)):
        b = B.Builder(lambda: (None, 'x'), lambda: 1, lambda x, y: (x, y))
    b.grid, b.size = dict(GRID), (1920, 1080)
    return b


class _Werkbank(unittest.TestCase):
    """Eigene Werkbank-Datei: gelernte Grenzen aus dem echten Spielstand beeinflussen die Tests nicht."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.old = UP.WERKBANK_FILE
        UP.WERKBANK_FILE, UP._wb = os.path.join(self.tmp, 'wb.json'), None

    def tearDown(self):
        UP.WERKBANK_FILE, UP._wb = self.old, None


def act(op, iid, **kw):
    return dict(op=op, id=iid, **kw)


class ExecuteSkipTest(unittest.TestCase):
    """A2: Einzelfehler ueberspringen (samt abhaengigen Schritten), der Rest laeuft weiter."""

    def run_list(self, acts, fail):
        """fail: id -> Funktion(b), die beim Ausfuehren dieser Aktion etwas tut/wirft. Rueckgabe (erledigt, gelaufen)."""
        b, ran = builder(), []

        def run_act(a):
            ran.append((a['op'], a['id']))
            if a['id'] in fail:
                fail[a['id']](b)
        with mock.patch.object(B.mouse, 'refocus', return_value=True), \
                mock.patch.object(b, '_look', return_value=(None, {'items': []})), \
                mock.patch.object(b, '_run_act', side_effect=run_act):
            n = b.execute(acts)
        return b, n, ran

    def test_not_found_is_skipped_with_same_item(self):
        def missing(b):
            raise B.NotDone('Dart nicht im Lager gefunden')
        acts = [act('sell', 'Dart', r='Rare'), act('sell', 'Bat', r='Rare'),
                act('place', 'Dart', r='Epic', cells=['A1'], rr=0), act('place', 'Grenade', r='Rare', cells=['B1'], rr=0)]
        b, n, ran = self.run_list(acts, {'Dart': missing})
        self.assertEqual(ran, [('sell', 'Dart'), ('sell', 'Bat'), ('place', 'Grenade')])   # zweiter Dart-Schritt entfaellt
        self.assertEqual(n, 2)
        self.assertEqual([s[0] for s in b.skipped], [0, 2])

    def test_known_taint_skips_actions_on_those_cells(self):
        def refused(b):
            b._moved += 1                                    # gezogen, Rucksack aber wie vorher bis auf B2
            e = B.MergeSkipped('MP nicht aufgewertet', ('SMG', 'Rare'))
            e.taint = frozenset({'B2'})
            raise e
        acts = [act('merge', 'SMG', r='Rare', src={'where': 'lager'}, dst={'where': 'tmp'}),
                act('place', 'Grenade', r='Rare', cells=['B2'], rr=0), act('place', 'Bat', r='Rare', cells=['C3'], rr=0)]
        b, n, ran = self.run_list(acts, {'SMG': refused})
        self.assertEqual(ran, [('merge', 'SMG'), ('place', 'Bat')])
        self.assertIsInstance(b.skipped[0][3], B.MergeSkipped)

    def test_unclear_state_stops(self):
        def moved_then_failed(b):
            b._moved += 1                                    # etwas wurde bewegt, Zustand unbekannt
            raise B.NotDone('Form passt nicht')
        with self.assertRaises(B.NotDone):
            self.run_list([act('sell', 'Dart', r='Rare'), act('sell', 'Bat', r='Rare')], {'Dart': moved_then_failed})

    def test_plain_stop_and_hand_items_stop(self):
        def plain(b):
            raise B.Stop('Inventar nicht sichtbar')

        def arm(b):
            raise B.NotDone('Roboterarm nicht im Lager gefunden')
        with self.assertRaises(B.Stop):
            self.run_list([act('sell', 'Dart', r='Rare')], {'Dart': plain})
        with self.assertRaises(B.NotDone):                   # fehlende Haende: lieber neu erfassen
            self.run_list([act('place', 'RobotArm', r='Rare', cells=['A1'], rr=0)], {'RobotArm': arm})


class LagerMapTest(unittest.TestCase):
    """A1: kein Vollscan nach "ins Lager"; neu erfassen nur, wenn die Suche danach scheitert."""

    def test_to_lager_marks_insert_no_stale_flag(self):
        b = builder()
        res = {'grid': dict(GRID), 'scroll': {'x0': 1500, 'track': (100, 1000)}}
        with mock.patch.object(B.mouse, 'drag'), mock.patch.object(B.mouse, 'cursor', return_value=(0, 0)), \
                mock.patch.object(b, '_guard'), mock.patch.object(b, '_cells_state', return_value={'A1': 'empty'}):
            b.to_lager({'id': 'Bat', 'cells': ['A1']}, res, None)
        self.assertEqual(b._inserted, 1)
        self.assertFalse(hasattr(b, 'lager_map_stale'))

    def test_execute_does_not_rescan_after_to_lager(self):
        b, rescan = builder(), mock.Mock(return_value=[])

        def run_act(a):
            if a['op'] == 'to_lager':
                b._inserted += 1
        with mock.patch.object(B.mouse, 'refocus', return_value=True), \
                mock.patch.object(b, '_look', return_value=(None, {'items': []})), \
                mock.patch.object(b, '_run_act', side_effect=run_act):
            b.execute([act('to_lager', 'Bat', cells=['A1']), act('sell', 'Dart', r='Rare')], rescan=rescan)
        rescan.assert_not_called()

    def test_find_rescans_once_only_after_insert(self):
        b = builder()
        b._rescan = mock.Mock(return_value=[dict(id='Bat', r='Rare', list_y=10.0)])
        hit = ({'id': 'Bat'}, None, {})
        with mock.patch.object(b, '_find', side_effect=[B.NotDone('weg'), hit]):
            b._inserted = 2
            self.assertEqual(b.find('Bat', 'Rare'), hit)
        b._rescan.assert_called_once()
        self.assertEqual((b._inserted, b.lager_map[0]['id']), (0, 'Bat'))
        with mock.patch.object(b, '_find', side_effect=B.NotDone('weg')):
            with self.assertRaises(B.NotDone):              # Karte frisch: nicht noch einmal erfassen
                b.find('Bat', 'Rare')
        b._rescan.assert_called_once()


class SoldMergeTest(_Werkbank):
    """A3: Rucksack-Aufwertung, deren Ergebnis ausgeraeumt und verkauft wird, entfaellt; Teile werden verkauft."""

    def merge(self, r, src, dst_cells):
        return dict(op='merge', id='Grenade', r=r, src=src, dst={'where': 'bag', 'cells': dst_cells}, repair=[])

    def plan(self, sell_after, clear, sell=()):
        return dict(sell=list(sell), sell_after=list(sell_after), clear=list(clear), place=[], expansions=[], bag=[])

    def test_healthkit_case(self):
        mg = [self.merge('Uncommon', {'where': 'lager'}, ['B2'])]
        plan = self.plan([('Grenade', 'Rare')], [dict(id='Grenade', cells=['B2'])], [('Dart', 'Rare')])
        out, new = S.drop_sold_bag_merges(mg, plan)
        self.assertEqual(out, [])
        self.assertEqual(new['sell'], [('Dart', 'Rare'), ('Grenade', 'Uncommon')])
        self.assertEqual(new['sell_after'], [('Grenade', 'Uncommon')])
        self.assertEqual(plan['sell_after'], [('Grenade', 'Rare')])          # Eingabe unveraendert

    def test_chain_from_the_top_with_bench(self):
        bench = dict(op='merge', id='Grenade', r='Common', src={'where': 'lager'}, dst={'where': 'tmp'}, repair=[])
        mg = [bench, self.merge('Uncommon', {'where': 'lager'}, ['B2'])]
        plan = self.plan([('Grenade', 'Rare')], [dict(id='Grenade', cells=['B2'])])
        out, new = S.drop_sold_bag_merges(mg, plan)
        out, sell = S.useful_merges(out, new['sell'], None)
        self.assertEqual(out, [])
        self.assertEqual(sorted(sell), [('Grenade', 'Common'), ('Grenade', 'Common')])

    def test_source_in_bag_is_cleared_too(self):
        mg = [self.merge('Uncommon', {'where': 'bag', 'cells': ['D1']}, ['B2'])]
        out, new = S.drop_sold_bag_merges(mg, self.plan([('Grenade', 'Rare')], [dict(id='Grenade', cells=['B2'])]))
        self.assertEqual(out, [])
        self.assertIn(dict(id='Grenade', cells=['D1']), new['clear'])
        self.assertEqual(new['sell_after'], [('Grenade', 'Uncommon')] * 2)

    def test_kept_result_and_targets_unchanged(self):
        mg = [self.merge('Uncommon', {'where': 'lager'}, ['B2'])]
        kept = self.plan([], [])                                              # bleibt im Rucksack
        self.assertEqual(S.drop_sold_bag_merges(mg, kept)[0], mg)
        sold = self.plan([('Grenade', 'Rare')], [dict(id='Grenade', cells=['B2'])])
        self.assertEqual(S.drop_sold_bag_merges(mg, sold, targets={'Grenade'})[0], mg)


class OrderTest(_Werkbank):
    """A4: Lager-Schritte entlang der Liste, am naeheren Ende beginnend; Ketten bleiben zusammen."""

    def test_start_near_bottom_sells_bottom_up(self):
        b = builder()
        b.lager_map = [dict(id='A', r='Common', list_y=100), dict(id='B', r='Rare', list_y=900),
                       dict(id='C', r='Rare', list_y=500)]
        acts = [act('sell', 'A', r='Common'), act('sell', 'B', r='Rare'), act('sell', 'C', r='Rare')]
        self.assertEqual([a['id'] for a in b.order_sells(acts, start_y=1200)], ['B', 'C', 'A'])
        self.assertEqual([a['id'] for a in b.order_sells(acts, start_y=0)], ['A', 'C', 'B'])

    def test_bag_merges_by_position_chain_kept(self):
        b = builder()
        b.lager_map = [dict(id='G', r='Common', list_y=800), dict(id='G', r='Uncommon', list_y=50),
                       dict(id='K', r='Rare', list_y=300)]
        m = [act('merge', 'G', r='Common', src={'where': 'lager'}, dst={'where': 'bag', 'cells': ['A1']}),
             act('merge', 'K', r='Rare', src={'where': 'lager'}, dst={'where': 'bag', 'cells': ['C1']}),
             act('merge', 'G', r='Uncommon', src={'where': 'lager'}, dst={'where': 'bag', 'cells': ['A1']})]
        got = [(a['id'], a['r']) for a in b.order_sells(m, start_y=0)]
        self.assertEqual(got, [('G', 'Common'), ('G', 'Uncommon'), ('K', 'Rare')])   # G-Gruppe ab y=50, Kette bleibt

    def test_bag_chain_waits_for_bench(self):
        # Uncommon im Rucksack, 2x Common + Rare im Lager -> Kette Common..Epic, nicht zerrissen
        board = {'grid': {'cols': 6, 'rows': 4}, 'items': [{'id': 'Grenade', 'r': 'Uncommon', 'cells': ['A1']}],
                 'stash': [{'id': 'Grenade', 'r': 'Common'}, {'id': 'Grenade', 'r': 'Common'},
                           {'id': 'Grenade', 'r': 'Rare'}]}
        _, mg = UP.plan(board)
        plan = {'sell': [], 'clear': [dict(id='Bat', cells=['F4'])], 'place': [], 'expansions': [], 'merges': mg}
        ops = [(a['op'], a.get('r')) for a in B.actions(plan)]
        self.assertEqual(ops, [('to_lager', None), ('merge', 'Common'), ('merge', 'Uncommon'), ('merge', 'Rare')])

    def test_merge_refuses_wrong_target_rarity_before_drag(self):
        b = builder()
        bag = {'items': [{'id': 'Grenade', 'r': 'Uncommon', 'cells': ['A1']}], 'grid': dict(GRID)}
        a = act('merge', 'Grenade', r='Rare', src={'where': 'lager'}, dst={'where': 'bag', 'cells': ['A1']})
        with mock.patch.object(b, '_look_cached', return_value=(None, bag)), mock.patch.object(B.mouse, 'drag') as d:
            with self.assertRaises(B.NotDone):
                b.merge(a)
        d.assert_not_called()


class OnPlanTest(unittest.TestCase):
    """A5: die wirklich ausgefuehrte Reihenfolge geht einmal an on_plan und in den Server (run_plan, Anzeige)."""

    def test_builder_reports_order(self):
        b, seen = builder(), []
        b.lager_map = [dict(id='A', r='Rare', list_y=500), dict(id='B', r='Rare', list_y=10)]
        with mock.patch.object(B.mouse, 'refocus', return_value=True), \
                mock.patch.object(b, '_look', return_value=(None, {'items': []})), \
                mock.patch.object(b, '_run_act'):
            b.execute([act('sell', 'A', r='Rare'), act('sell', 'B', r='Rare')], on_plan=seen.append)
        self.assertEqual([[a['id'] for a in s] for s in seen], [['B', 'A']])

    def test_server_keeps_run_plan_and_view(self):
        from rechner import build
        app = S.App(quick_s=0.3, deep_s=0.3, procs=1)
        steps = []

        class FakeBuilder:
            def __init__(self, *a, **k):
                self.lager_map = []

            def execute(self, acts, on_step=None, on_plan=None, **k):
                order = list(reversed(acts))
                on_plan(order)
                on_step(0, order[0])
                steps.append(dict(app.build_info))
                return len(acts)
        try:
            app._build_begin()
            tr = dict(t0=0, outcome='fertig', note='', passes=0, actions=0, changed=False, seq=0)
            acts = [act('sell', 'Dart', r='Rare'), act('sell', 'Bat', r='Rare')]
            with mock.patch.object(build, 'Builder', FakeBuilder):
                self.assertTrue(app._build_execute(build, mock.Mock(), 1, acts, tr))
            self.assertEqual([a['id'] for a in app.run_plan], ['Bat', 'Dart'])
            self.assertEqual(steps[0]['acts'][steps[0]['i']]['id'], 'Bat')       # Live-Zeile nennt das richtige Item
        finally:
            app.shutdown()

    def test_server_skips_count_as_one_deviation(self):
        from rechner import build
        app = S.App(quick_s=0.3, deep_s=0.3, procs=1)

        class FakeBuilder:
            def __init__(self, *a, **k):
                self.lager_map = []

            def execute(self, acts, **k):
                self.skipped = [(0, acts[0], 'nicht gelungen', build.MergeSkipped('x', ('SMG', 'Rare'))),
                                (1, acts[1], 'haengt ab', None)]
                return 1
        try:
            tr = dict(t0=0, outcome='fertig', note='', passes=0, actions=0, changed=False, seq=0)
            acts = [act('merge', 'SMG', r='Rare'), act('place', 'SMG', r='Epic'), act('sell', 'Bat', r='Rare')]
            with mock.patch.object(build, 'Builder', FakeBuilder), mock.patch.object(app, 'skip_merge') as sk:
                self.assertIs(app._build_execute(build, mock.Mock(), 1, acts, tr), False)
            sk.assert_called_once_with(('SMG', 'Rare'))
            self.assertEqual(tr['actions'], 1)
        finally:
            app.shutdown()


class HoldsPersistTest(unittest.TestCase):
    """A6: Haltezeiten bleiben ueber einen Neustart erhalten; Standard unveraendert."""

    def tearDown(self):
        mouse.set_holds(mouse.REPAIR_HOLD_DEFAULT, mouse.SELL_HOLD_DEFAULT)

    def test_saved_and_loaded(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(S, 'PREFS_FILE', os.path.join(d, 'e.json')):
            app = S.App(quick_s=0.3, deep_s=0.3, procs=1)
            self.assertEqual(app.holds, dict(repair=1.2, sell=2.0))
            app.set_holds(0.8, 1.6)
            app.shutdown()
            mouse.set_holds(1.2, 2.0)                                  # wie ein Neustart
            app2 = S.App(quick_s=0.3, deep_s=0.3, procs=1)
            app2.shutdown()
            self.assertEqual(app2.holds, dict(repair=0.8, sell=1.6))
            self.assertEqual((mouse.REPAIR_HOLD, mouse.SELL_HOLD), (0.8, 1.6))

    def test_bad_saved_value_falls_back(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(S, 'PREFS_FILE', os.path.join(d, 'e.json')):
            with open(S.PREFS_FILE, 'w', encoding='utf-8') as f:
                json.dump({'holds': {'repair': 99, 'sell': 'x'}}, f)
            app = S.App(quick_s=0.3, deep_s=0.3, procs=1)
            app.shutdown()
            self.assertEqual(app.holds, dict(repair=1.2, sell=2.0))


class RescueTest(unittest.TestCase):
    """A7: nach dem Abbruch nicht ohne Waffe enden."""

    def bag(self, items):
        return {'items': items, 'cells_usable': ['A1', 'B1', 'A2', 'B2'], 'grid': dict(GRID)}

    def test_places_first_found_weapon(self):
        b = builder()
        e = {'id': 'SMG', 'r': 'Rare', 'cells_rel': [[0, 0], [1, 0]], 'grab': (1600, 300)}
        with mock.patch.object(B.mouse, 'refocus', return_value=True), \
                mock.patch.object(b, '_look', return_value=(None, self.bag([]))), \
                mock.patch.object(b, '_find', side_effect=[B.NotDone('weg'), (e, None, {})]), \
                mock.patch.object(b, '_guard'), mock.patch.object(B.mouse, 'drag') as d, \
                mock.patch.object(B.mouse, 'cursor', return_value=(0, 0)), \
                mock.patch.object(b, '_cells_state', return_value={'A1': 'item', 'B1': 'item'}):
            self.assertEqual(b.rescue_weapon([('LMG', 'Epic'), ('SMG', 'Rare')]), B.M.item_name('SMG'))
        d.assert_called_once()

    def test_nothing_when_weapon_present(self):
        b = builder()
        with mock.patch.object(B.mouse, 'refocus', return_value=True), \
                mock.patch.object(b, '_look', return_value=(None, self.bag([{'id': 'SMG', 'cells': ['A1']}]))), \
                mock.patch.object(b, '_find') as f:
            self.assertIsNone(b.rescue_weapon([('SMG', 'Rare')]))
        f.assert_not_called()

    def test_loop_rescues_after_last_failure(self):
        from rechner import build
        app = S.App(quick_s=0.3, deep_s=0.3, procs=1)

        class FakeBuilder:
            def __init__(self, *a, **k):
                self.lager_map = []

            def execute(self, acts, **k):
                raise build.Stop('liegt nicht auf A1')
        try:
            with mock.patch.object(app, 'sweep_scan'), mock.patch.object(app, '_wait_plan', return_value=True), \
                    mock.patch.object(app, 'build_plan', return_value={}), \
                    mock.patch.object(build, 'actions', return_value=[act('sell', 'Dart', r='Rare')]), \
                    mock.patch.object(build, 'Builder', FakeBuilder), \
                    mock.patch.object(app, '_build_rescue') as rescue:
                app.run_build()
            rescue.assert_called_once()
            self.assertEqual(app.state()['build_result']['status'], S.BR_FAIL)
        finally:
            app.shutdown()


class MouseOwnerTest(unittest.TestCase):
    """A8: F8 waehrend F9 abgewiesen, F10 wirkt sofort (Planwarten, Halten, Mausrad)."""

    def test_sweep_lock_held_during_build(self):
        from rechner import build
        app = S.App(quick_s=0.3, deep_s=0.3, procs=1)
        free = []

        class FakeBuilder:
            def __init__(self, *a, **k):
                self.lager_map = []

            def execute(self, acts, **k):
                ok = app._sweep_lock.acquire(blocking=False)   # so prueft sweep_scan (F8)
                free.append(ok)
                if ok:
                    app._sweep_lock.release()
                return len(acts)
        try:
            app.last_sweep = time.monotonic()
            with mock.patch.object(app, 'sweep_scan'), mock.patch.object(app, '_wait_plan', return_value=True), \
                    mock.patch.object(app, 'build_plan', return_value={}), \
                    mock.patch.object(build, 'actions', side_effect=[[act('sell', 'Dart', r='Rare')], []]), \
                    mock.patch.object(build, 'Builder', FakeBuilder):
                app.run_build()
            self.assertEqual(free, [False])
            self.assertTrue(app._sweep_lock.acquire(blocking=False))   # danach wieder frei
            app._sweep_lock.release()
        finally:
            app.shutdown()

    def test_wait_plan_returns_on_halt(self):
        app = S.App(quick_s=0.3, deep_s=0.3, procs=1)
        try:
            app.halt.set()
            t0 = time.monotonic()
            self.assertFalse(app._wait_plan(30))
            self.assertLess(time.monotonic() - t0, 1.0)
        finally:
            app.shutdown()

    def test_hold_and_wheel_stop(self):
        evs = []
        with mock.patch.object(mouse, '_ev', side_effect=lambda f, *a, **k: evs.append(f)), \
                mock.patch.object(mouse.time, 'sleep'):
            t0 = time.monotonic()
            self.assertFalse(mouse.hold('right', 3.0, stop=lambda: True))
            self.assertLess(time.monotonic() - t0, 1.0)
            self.assertEqual(evs, [mouse.RDOWN, mouse.RUP])               # Taste wieder losgelassen
            evs.clear()
            self.assertFalse(mouse.wheel(5, stop=lambda: True))
            self.assertEqual(evs, [])

    def test_builder_hold_stop_is_user_stop(self):
        b = builder()
        b.stopped = lambda: True
        with mock.patch.object(B.mouse, 'hold', return_value=False):
            with self.assertRaises(B.UserStop):
                b._hold('right', 2.0)


if __name__ == '__main__':
    unittest.main()
