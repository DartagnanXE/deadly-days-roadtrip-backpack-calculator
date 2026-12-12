"""Umbau-Logik ohne Spiel: Drehmodell, Ablegeziel, Lager ohne Leiste, Arbeitsliste."""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from rechner import build as B  # noqa: E402
from rechner import stash_merge as SM  # noqa: E402


class RotationTest(unittest.TestCase):
    def test_clockwise_like_game(self):
        # im Spiel gemessen: 2x1 waagerecht, am linken Feld gegriffen, 1x gedreht -> senkrecht nach unten
        self.assertEqual(B.rot_offsets([(0, 0), (1, 0)], (0, 0), 1), [(0, 0), (0, 1)])
        self.assertEqual(B.rot_offsets([(0, 0), (1, 0)], (0, 0), 4), [(0, 0), (1, 0)])

    def test_drop_cell_finds_rotation(self):
        opts = list(B.drop_cell([(0, 0), (0, 1)], (0, 0), [(7, 8), (8, 8)]))   # senkrecht -> waagerecht H9 I9
        self.assertTrue(any(k in (1, 3) for k, _, _ in opts))
        self.assertEqual(list(B.drop_cell([(0, 0)], (0, 0), [(1, 1), (2, 2)])), [])   # Form passt nicht


class MergeRobustTest(unittest.TestCase):
    V = {'offset': 0.0, 'height': 900, 'thumb': 400, 'pitch': 66.0}

    def scan(self, off, items):
        return {'stash': [{'id': i, 'r': 'Rare', 'list_y': y, 'h': 1} for i, y in items],
                'stash_view': {**self.V, 'offset': off}}

    def test_missed_item_is_kept_not_reset(self):
        st = SM.merge(None, self.scan(0, [('A', 100), ('B', 600)]))
        st = SM.merge(st, self.scan(400, [('C', 1200)]))          # B in diesem Bild uebersehen
        self.assertEqual([e['id'] for e in st['items']], ['A', 'B', 'C'])

    def test_complete_needs_top(self):
        st = SM.merge(None, self.scan(500, [('A', 600)]))
        st['total'] = 1400
        self.assertFalse(SM.complete(st))                         # unten zu Ende, aber oben nie gesehen


if __name__ == '__main__':
    unittest.main()


class UpgradeTest(unittest.TestCase):
    """Aufwerten wie im Spiel gemessen: 2 gleiche, gleiche Stufe -> naechste Stufe, Ziel im Rucksack."""

    def board(self, items, stash):
        return {'grid': {'cols': 6, 'rows': 4}, 'items': items, 'stash': stash}

    def test_lager_onto_bag_and_chain(self):
        from rechner import upgrade as UP
        b = self.board([{'id': 'Grenade', 'r': 'Uncommon', 'cells': ['A1']}],
                       [{'id': 'Grenade', 'r': 'Common', 'new': True}, {'id': 'Grenade', 'r': 'Common', 'new': True}])
        nb, mg = UP.plan(b)
        self.assertEqual([(m['r'], m['src']['where'], m['dst']['where']) for m in mg],
                         [('Common', 'lager', 'tmp'), ('Uncommon', 'lager', 'bag')])
        self.assertEqual([(i['id'], i['r']) for i in nb['items']], [('Grenade', 'Rare')])
        self.assertEqual(nb['stash'], [])
        self.assertEqual(mg[0]['repair'], ['Common', 'Common'])     # kaputte erst reparieren
        # Reihenfolge (live 11.12.2026): erst 2x Common -> Uncommon, dann Uncommon auf den Rucksack
        plan = {'sell': [], 'clear': [], 'place': [], 'expansions': [], 'merges': mg}
        ops = [(a['op'], a.get('r'), a['dst']['where']) for a in B.actions(plan) if a['op'] == 'merge']
        self.assertEqual(ops, [('merge', 'Common', 'tmp'), ('merge', 'Uncommon', 'bag')])

    def test_ladder_to_the_top_not_for_characters(self):
        from rechner import upgrade as UP
        self.assertEqual(UP.next_rarity('LMG', 'Epic'), 'Super')            # LMG geht bis rot
        self.assertEqual(UP.next_rarity('RobotArm', 'Legendary'), 'Mythic')  # live gesehen 10.12.2026
        self.assertIsNone(UP.next_rarity('LMG', 'Super'))                   # Ende der Leiter
        self.assertIsNone(UP.next_rarity('SherrifStar_Character', 'Character'))
        self.assertEqual(UP.next_rarity('Grenade', 'Common'), 'Uncommon')

    def test_rarity_below_data_ladder_uses_base_ladder(self):
        # live 11.12.2026: Rollschuhe lagen Uncommon im Spiel, Spieldaten kennen nur Rare/Epic -> nie zusammengefuehrt
        from rechner import upgrade as UP
        self.assertEqual(UP.next_rarity('Rollerblades', 'Uncommon'), 'Rare')
        self.assertEqual(UP.next_rarity('Rollerblades', 'Rare'), 'Epic')
        b = {'items': [{'id': 'Rollerblades', 'r': 'Uncommon', 'cells': ['G4', 'H4']},
                       {'id': 'Rollerblades', 'r': 'Uncommon', 'cells': ['J5', 'K5']}], 'stash': []}
        nb, mg = UP.plan(b)
        self.assertEqual([(m['id'], m['r']) for m in mg], [('Rollerblades', 'Uncommon')])
        self.assertEqual([(i['id'], i['r']) for i in nb['items']], [('Rollerblades', 'Rare')])


class WerkbankCapTest(unittest.TestCase):
    """Aufwert-Grenze je Spielstand: von Hand, gelernt (Spiel verweigert), nie unter live Gelungenem."""

    def setUp(self):
        import tempfile
        from rechner import upgrade as UP
        self.UP, self.tmp = UP, tempfile.mkdtemp()
        self.old = UP.WERKBANK_FILE
        UP.WERKBANK_FILE, UP._wb = os.path.join(self.tmp, 'wb.json'), None

    def tearDown(self):
        self.UP.WERKBANK_FILE, self.UP._wb = self.old, None

    def test_manual_cap(self):
        UP = self.UP
        UP.set_max('Epic')
        self.assertEqual(UP.next_rarity('LMG', 'Rare'), 'Epic')
        self.assertIsNone(UP.next_rarity('LMG', 'Epic'))
        UP._wb = None                                               # aus der Datei neu laden
        self.assertEqual(UP.cap(), 'Epic')
        UP.set_max(None)
        self.assertEqual(UP.next_rarity('LMG', 'Epic'), 'Super')

    def test_learned_from_refusal_and_plan_respects_it(self):
        UP = self.UP
        self.assertTrue(UP.note_refused('Epic', 'Super'))
        self.assertIsNone(UP.next_rarity('LMG', 'Epic'))
        b = {'grid': {'cols': 6, 'rows': 4}, 'items': [{'id': 'Grenade', 'r': 'Epic', 'cells': ['A1']}],
             'stash': [{'id': 'Grenade', 'r': 'Epic'}]}
        self.assertEqual(UP.plan(b)[1], [])                         # keine Aufwertung ueber die Grenze
        UP.note_success('Super')                                    # spaeter doch gelungen (Fortschritt): Sperre weg
        self.assertIsNone(UP.cap())

    def test_refusal_below_confirmed_is_misdrop(self):
        UP = self.UP
        UP.note_success('Epic')
        self.assertFalse(UP.note_refused('Rare', 'Epic'))           # Epic ging schon: Fehlwurf, keine Grenze
        self.assertIsNone(UP.cap())

    def test_learned_expires(self):
        UP = self.UP
        UP.note_refused('Rare', 'Epic')
        UP._wb['learned_t'] -= UP.LEARN_TTL_S + 1
        self.assertIsNone(UP.cap())

    def test_bad_value(self):
        with self.assertRaises(ValueError):
            self.UP.set_max('Gold')


class AlignTest(unittest.TestCase):
    def test_drift_is_corrected_no_duplicates(self):
        V = {'offset': 0.0, 'height': 900, 'thumb': 400, 'pitch': 66.0}
        st = SM.merge(None, {'stash': [{'id': i, 'r': 'Rare', 'list_y': y, 'h': 1} for i, y in
                                       [('A', 100), ('B', 500), ('C', 700), ('D', 850)]], 'stash_view': V})
        drift = 40                                           # Griff-Umrechnung liegt 40 px daneben
        st = SM.merge(st, {'stash': [{'id': i, 'r': 'Rare', 'list_y': y + drift, 'h': 1} for i, y in
                                     [('B', 500), ('C', 700), ('D', 850), ('E', 1100)]],
                           'stash_view': {**V, 'offset': 400 + drift}})
        self.assertEqual([e['id'] for e in st['items']], ['A', 'B', 'C', 'D', 'E'])


class LookCacheTest(unittest.TestCase):
    """Volle Erkennung (~0,9 s) nur neu, wenn seit der letzten eine Mausaktion das Feld veraendert haben kann."""

    def test_reuse_until_mouse_action(self):
        from unittest import mock
        b = B.Builder.__new__(B.Builder)
        b._mut, b._seen, b.last_pos = 0, None, None
        calls = []

        def look():
            calls.append(1)
            b._seen = (b._mut, 'a', {'n': len(calls)})
            return b._seen[1], b._seen[2]
        with mock.patch.object(b, '_look', side_effect=look):
            self.assertEqual(b._look_cached()[1], {'n': 1})
            self.assertEqual(b._look_cached()[1], {'n': 1})      # nichts passiert: wiederverwendet
            b._done(10, 10)                                       # Ziehen/Halten/Scrollen
            self.assertEqual(b._look_cached()[1], {'n': 2})
        self.assertEqual(len(calls), 2)


class SellOrderPositionTest(unittest.TestCase):
    def test_sells_top_to_bottom_other_order_kept(self):
        b = B.Builder.__new__(B.Builder)
        b.lager_map = [dict(id='A', r='Common', list_y=300), dict(id='B', r='Rare', list_y=10),
                       dict(id='A', r='Common', list_y=50)]
        acts = [dict(op='sell', id='A', r='Common'), dict(op='sell', id='B', r='Rare'), dict(op='sell', id='X', r='Rare'),
                dict(op='merge', id='M', r='Common'), dict(op='sell', id='A', r='Common')]
        got = [(a['op'], a['id']) for a in b.order_sells(acts)]
        self.assertEqual(got, [('sell', 'B'), ('sell', 'A'), ('sell', 'X'), ('merge', 'M'), ('sell', 'A')])


class ChainOrderTest(unittest.TestCase):
    def test_bag_source_made_by_later_step_waits(self):
        # live 11.12.2026 20:55: 2x Uncommon (Lager) -> Rare an der Werkbank, Rare -> auf G2/H2 (Rare->Epic),
        # danach erst Epic(G2/H2) auf Epic(E2/F2) -> Super
        m_u = dict(op='merge', id='BalloonPump', r='Uncommon', src={'where': 'lager'}, dst={'where': 'tmp'}, repair=[])
        m_r = dict(op='merge', id='BalloonPump', r='Rare', src={'where': 'lager'},
                   dst={'where': 'bag', 'cells': ['G2', 'H2']}, repair=[])
        m_e = dict(op='merge', id='BalloonPump', r='Epic', src={'where': 'bag', 'cells': ['G2', 'H2']},
                   dst={'where': 'bag', 'cells': ['E2', 'F2']}, repair=[])
        plan = {'sell': [], 'clear': [], 'place': [], 'expansions': [], 'merges': [m_u, m_r, m_e]}
        order = [a['r'] for a in B.actions(plan) if a['op'] == 'merge']
        self.assertEqual(order, ['Uncommon', 'Rare', 'Epic'])


class DropHeldTest(unittest.TestCase):
    def _b(self, states):
        from unittest import mock
        b = B.Builder.__new__(B.Builder)
        b._mut, b._seen, b.last_pos, b.stopped = 0, None, None, lambda: False
        b.to_screen = lambda x, y: (int(x), int(y))
        b._cells_state = mock.Mock(return_value=states)
        b._guard = mock.Mock()
        return b

    def test_bag_source_empty_clicks_there(self):
        from unittest import mock
        b = self._b({'G2': 'empty', 'H2': 'empty'})
        res = {'grid': {'x0': 100, 'y0': 200, 'pitch': 50, 'cols': 10, 'rows': 10}}
        act = dict(id='BalloonPump', src={'where': 'bag', 'cells': ['G2', 'H2']}, dst={'where': 'bag', 'cells': ['E2', 'F2']})
        with mock.patch.object(B.mouse, 'place') as pl, mock.patch.object(B.mouse, 'hold') as ho:
            self.assertTrue(b._drop_held(act, res, None))
        pl.assert_called_once_with(100 + 7 * 50, 200 + 1.5 * 50)
        ho.assert_called_once()

    def test_bag_source_still_there_no_click(self):
        from unittest import mock
        b = self._b({'G2': 'item', 'H2': 'item'})
        act = dict(id='X', src={'where': 'bag', 'cells': ['G2', 'H2']}, dst={'where': 'bag', 'cells': ['E2']})
        with mock.patch.object(B.mouse, 'hold') as ho:
            self.assertFalse(b._drop_held(act, {'grid': {}}, None))
        ho.assert_not_called()


class LadderJumpTest(unittest.TestCase):
    def test_below_ladder_jumps_to_first_rung(self):
        # live 11.12.2026 22:46: 2x Schatzkiste Common (Daten ab Rare) -> Spiel machte Rare, nicht Uncommon
        from rechner import upgrade as UP
        self.assertEqual(UP.next_rarity('TreasureChest', 'Common'), 'Rare')
        self.assertEqual(UP.next_rarity('Rollerblades', 'Uncommon'), 'Rare')


class SkipChainTest(unittest.TestCase):
    def test_dependent_skip_taints_its_cells(self):
        # Schritt 1 (Aufwerten) scheitert -> Schritt 2 (Kiste weg von A9..) haengt ab -> Schritt 3 (auf A10) auch
        from unittest import mock
        b = B.Builder.__new__(B.Builder)
        b._mut, b._seen, b.last_pos, b._moved, b.lager_map = 0, None, None, 0, []
        b.game_hwnd = lambda: 1
        b.status = lambda t: None
        ran = []
        acts = [dict(op='merge', id='TreasureChest', r='Common', src={'where': 'bag', 'cells': ['G10']},
                     dst={'where': 'bag', 'cells': ['A9']}),
                dict(op='move_bag', id='TreasureChest', r='Rare', cells=['A3'], origin=['A9', 'A10']),
                dict(op='move_bag', id='ApplePie', r='Rare', cells=['A10'], origin=['M1'])]

        def run(act):
            ran.append(act['id'])
            if act['op'] == 'merge':
                e = B.MergeSkipped('nicht gelungen', ('TreasureChest', 'Common'))
                e.taint = frozenset({'G10', 'A9'})
                raise e
        with mock.patch.object(B.mouse, 'refocus', return_value=True), \
                mock.patch.object(b, '_look', return_value=(None, {})), \
                mock.patch.object(b, 'order_sells', side_effect=lambda a, y=None: a), \
                mock.patch.object(b, '_view_y', return_value=None), \
                mock.patch.object(b, '_run_act', side_effect=run):
            b.execute(acts)
        self.assertEqual(ran, ['TreasureChest'])
        self.assertEqual(len(b.skipped), 3)


class FocusMouseTest(unittest.TestCase):
    """Live 12.12.: nach Fokusverlust setzte das Spiel den Zeiger um, der Umbau brach mit „Maus bewegt“ ab."""

    def _builder(self):
        b = B.Builder.__new__(B.Builder)
        b.stopped = lambda: False
        b.hwnd, b.last_pos, b.actions = 1, (1305, 97), 0
        return b

    def _run(self, cursors):
        from unittest import mock
        win = mock.Mock()
        win.user32.GetForegroundWindow.return_value = 2          # Spiel hat den Fokus verloren
        b = self._builder()
        with mock.patch('ctypes.windll', win, create=True), mock.patch.object(B.mouse, 'refocus', return_value=True), \
                mock.patch.object(B.mouse, 'place'), mock.patch.object(B.mouse, 'cursor', side_effect=cursors), \
                mock.patch.object(B, 'FOCUS_SETTLE', 0):
            b._guard()

    def test_game_resets_cursor_once_no_abort(self):
        self._run([(1404, 140), (1305, 97), (1305, 97)])           # erst versetzt, nach Neusetzen richtig

    def test_cursor_keeps_moving_aborts(self):
        with self.assertRaises(B.UserStop):
            self._run([(1404, 140)] * 10)


class FocusStopTest(unittest.TestCase):
    """R4-02: F10 waehrend der Wartezeit nach der Fokus-Rueckholung stoppt sofort."""

    def test_stop_during_focus_wait(self):
        from unittest import mock
        win = mock.Mock()
        win.user32.GetForegroundWindow.return_value = 2
        b = B.Builder.__new__(B.Builder)
        stops = iter([False, True])
        b.stopped = lambda: next(stops, True)
        b.hwnd, b.last_pos, b.actions = 1, (100, 100), 0
        with mock.patch('ctypes.windll', win, create=True), mock.patch.object(B.mouse, 'refocus', return_value=True), \
                mock.patch.object(B.mouse, 'place') as place, mock.patch.object(B, 'FOCUS_SETTLE', 0):
            with self.assertRaisesRegex(B.UserStop, 'Gestoppt'):
                b._guard()
        place.assert_not_called()


class RepairScrapTest(unittest.TestCase):
    """Live 12.12.: Reparaturen kosteten im Spiel ein Vielfaches (Faktor je 8 Tage), der Rechner rechnete x1;
    der Schrott ging aus, Aufwertungen scheiterten ohne Grund."""
    ECON = {'repair_base': 12, 'mult': {'Uncommon': 1.5, 'Rare': 2.0}}

    def _b(self, scraps):
        from unittest import mock
        b = B.Builder.__new__(B.Builder)
        b.economy, b.repair_mult, b.learned = self.ECON, 1, []
        b.on_repair_mult = b.learned.append
        b._scrap_now = mock.Mock(side_effect=scraps)
        b._screen = lambda x, y: (x, y)
        b._guard, b._hold, b._done = mock.Mock(), mock.Mock(), mock.Mock()
        return b

    def test_not_enough_scrap_skips_without_touching_the_game(self):
        from unittest import mock
        b = self._b([30])
        b.repair_mult = 2                                         # schon gemessen: Uncommon kostet 2 x 18 = 36
        with mock.patch.object(B.mouse, 'place') as place:
            with self.assertRaisesRegex(B.NotDone, 'Schrott reicht nicht.*36.*30'):
                b.repair_if_broken({'id': 'Rifle', 'r': 'Uncommon', 'new': True, 'grab': (1, 1)})
            # Faktor 1: 18 je Uncommon-Reparatur; mit gelerntem Faktor 2 ist es 36
        place.assert_not_called()

    def test_learns_real_factor_from_scrap_change(self):
        from unittest import mock
        b = self._b([300, 252])                                   # Rare kostet 24 x 2 = 48
        with mock.patch.object(B.mouse, 'place'):
            b.repair_if_broken({'id': 'Radar', 'r': 'Rare', 'new': True, 'grab': (1, 1)})
        self.assertEqual((b.repair_mult, b.learned), (2, [2]))

    def test_repair_without_scrap_change_is_reported(self):
        from unittest import mock
        b = self._b([300, 300])
        with mock.patch.object(B.mouse, 'place'):
            with self.assertRaisesRegex(B.NotDone, 'nicht gelungen'):
                b.repair_if_broken({'id': 'Radar', 'r': 'Rare', 'new': True, 'grab': (1, 1)})
