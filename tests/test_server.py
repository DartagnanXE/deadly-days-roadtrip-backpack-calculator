"""Server: Routen, Eingabe-Pruefung, Rechnung im Hintergrund, Scan mit Ersatz-Erkennung, Korrekturen."""
import http.client
import json
import logging
import os
import sys
import threading
import time
import types
import unittest
import urllib.error
import urllib.request
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from rechner import model as M  # noqa: E402
from rechner import server as S  # noqa: E402

S.LOG.setLevel(logging.CRITICAL)  # erwartete Fehler-Logs der Negativ-Tests nicht ausgeben
BOARD_PATH = os.path.join(os.path.dirname(ROOT), 'analyse', 'board_referenz.json')
SMALL = {'grid': {'cols': 6, 'rows': 4}, 'items': [
    {'id': 'Dart', 'r': 'Rare', 'cells': ['A1'], 'conf': 0.5, 'unsure': True},
    {'id': 'Magnet', 'r': 'Epic', 'cells': ['F4']},
]}


def wait_for(fn, timeout=30.0):
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout:
        v = fn()
        if v:
            return v
        time.sleep(0.1)
    return None


def fake_modules(grab_result, detect_result):
    cap = types.ModuleType('rechner.autocap')
    cap.capture = lambda: (grab_result, 'ok' if grab_result is not None else 'Spiel nicht gefunden')
    det = types.ModuleType('rechner.detect_items')
    det.detect = lambda img: detect_result
    return {'rechner.autocap': cap, 'rechner.detect_items': det}


class HttpTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = S.App(quick_s=1.5, deep_s=1.5, procs=2)
        cls.srv = S.make_server(cls.app, port=0)
        cls.port = cls.srv.server_address[1]
        cls.thread = threading.Thread(target=cls.srv.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        cls.app.shutdown()

    def req(self, method, path, body=None, ctype='application/json', host=None):
        conn = http.client.HTTPConnection('127.0.0.1', self.port, timeout=30)
        headers = {'Host': host or f'127.0.0.1:{self.port}'}
        data = None
        if body is not None:
            data = body if isinstance(body, bytes) else json.dumps(body).encode()
            headers['Content-Type'] = ctype
        conn.request(method, path, body=data, headers=headers)
        r = conn.getresponse()
        raw = r.read()
        conn.close()
        return r.status, r.getheader('Content-Type', ''), raw

    def state(self):
        return json.loads(self.req('GET', '/state')[2])

    def test_page_served(self):
        code, ctype, raw = self.req('GET', '/')
        self.assertEqual(code, 200)
        self.assertIn('text/html', ctype)
        self.assertIn(b'/state', raw)
        self.assertIn(f"const BOOT = '{self.app.boot}'".encode(), raw)   # Kennung dieses Starts eingesetzt
        self.assertNotIn(b'__BOOT_ID__', raw)

    def test_state_and_catalog(self):
        st = self.state()
        for key in ('rev', 'status', 'progress', 'weights', 'tunable', 'views'):
            self.assertIn(key, st)
        self.assertEqual(set(st['weights']), set(M.TUNABLE))
        code, _, raw = self.req('GET', '/catalog')
        self.assertEqual(code, 200)
        self.assertGreater(len(json.loads(raw)), 50)

    def test_icons(self):
        icons = sorted(f for f in os.listdir(S.ICON_DIR) if f.endswith('.png')) if os.path.isdir(S.ICON_DIR) else []
        if icons:
            code, ctype, raw = self.req('GET', '/icons/' + icons[0])
            self.assertEqual((code, ctype), (200, 'image/png'))
            self.assertTrue(raw.startswith(b'\x89PNG'))
        self.assertEqual(self.req('GET', '/icons/GibtEsNicht_123.png')[0], 404)
        self.assertEqual(self.req('GET', '/icons/../model.py')[0], 404)
        self.assertEqual(self.req('GET', '/icons/..%2Fmodel.png')[0], 404)

    def test_wrong_host_rejected(self):
        self.assertEqual(self.req('GET', '/state', host='evil.example:80')[0], 403)

    def test_bad_posts_rejected(self):
        self.assertEqual(self.req('POST', '/board', b'{kaputt')[0], 400)
        self.assertEqual(self.req('POST', '/board', {'items': 'x'})[0], 400)
        self.assertEqual(self.req('POST', '/board', [1, 2])[0], 400)
        self.assertEqual(self.req('POST', '/board', {'items': [{'id': 'Dart', 'cells': [5]}]})[0], 400)
        self.assertEqual(self.req('POST', '/board', SMALL, ctype='text/plain')[0], 400)
        self.assertEqual(self.req('POST', '/settings', {'w_speed': 99})[0], 400)
        self.assertEqual(self.req('POST', '/nirgends', {})[0], 404)

    @unittest.skipUnless(os.path.exists(BOARD_PATH), 'analyse/board_referenz.json fehlt')
    def test_board_triggers_plan(self):
        with open(BOARD_PATH, encoding='utf-8') as f:
            board = json.load(f)
        code, _, raw = self.req('POST', '/board', board)
        self.assertEqual(code, 200)
        from rechner import upgrade as UP
        st0 = M.load_board(UP.plan(board)[0])                 # gerechnet wird mit dem aufgewerteten Bestand
        expected = M.evaluate(st0['insts'], M.resolve_ambiguous(st0['insts'], st0['place'], st0['cellset']), st0['cellset'])
        self.assertEqual(json.loads(raw)['views']['jetzt']['score'], round(expected))
        st = wait_for(lambda: (lambda s: s if s['views'] and s['views']['optimal'] and not s['progress']['busy'] else None)(self.state()))
        self.assertIsNotNone(st, 'kein Plan nach 30 s')
        self.assertGreater(st['views']['optimal']['score'], st['views']['jetzt']['score'])
        self.assertEqual(st['status'], 'Fertig')
        self.assertEqual(st['grid']['cols'], 14)

    def test_settings_roundtrip(self):
        code, _, raw = self.req('POST', '/settings', {'w_speed': 1.0})
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(raw)['weights']['w_speed'], 1.0)
        self.req('POST', '/settings', {'w_speed': M.WEIGHTS['w_speed']})


class ScanTest(unittest.TestCase):
    def setUp(self):
        self.app = S.App(quick_s=0.5, deep_s=0.5, procs=1)

    def tearDown(self):
        self.app.shutdown()

    def test_detection_missing(self):
        with mock.patch.dict(sys.modules, {'rechner.autocap': None}):
            self.assertEqual(self.app.scan(), S.ST_NO_DETECT)

    def test_inventory_not_visible(self):
        with mock.patch.dict(sys.modules, fake_modules(None, None)):
            self.assertIn('Spiel nicht gefunden', self.app.scan())   # kein Bild ohne Spielfenster
        with mock.patch.dict(sys.modules, fake_modules(object(), None)):
            self.assertEqual(self.app.scan(), S.ST_NO_INV)

    def test_detection_garbage_is_reported(self):
        with mock.patch.dict(sys.modules, fake_modules(object(), ['kein', 'board'])):
            self.assertIn('unbrauchbar', self.app.scan())

    def test_detection_error_is_reported(self):
        mods = fake_modules(object(), None)
        mods['rechner.detect_items'].detect = mock.Mock(side_effect=RuntimeError('kaputt'))
        with mock.patch.dict(sys.modules, mods):
            self.assertIn('kaputt', self.app.scan())

    def test_scan_sets_board_and_keeps_corrections(self):
        with mock.patch.dict(sys.modules, fake_modules(object(), SMALL)):
            self.app.scan()
        self.assertEqual(self.app.board['items'][0]['id'], 'Dart')
        corrected = {**SMALL, 'items': [{**SMALL['items'][0], 'id': 'Gem', 'r': 'Epic', 'unsure': False, 'corrected_from': 'Dart'},
                                        SMALL['items'][1]]}
        self.app.set_board(corrected)
        with mock.patch.dict(sys.modules, fake_modules(object(), SMALL)):
            self.app.scan()
        first = self.app.board['items'][0]
        self.assertEqual((first['id'], first['r'], first['unsure']), ('Gem', 'Epic', False))   # gleiche Form (1x1)
        moved = {**SMALL, 'items': [{**SMALL['items'][0], 'cells': ['B1']}, SMALL['items'][1]]}
        with mock.patch.dict(sys.modules, fake_modules(object(), moved)):
            self.app.scan()
        self.assertEqual(self.app.board['items'][0]['id'], 'Dart')  # andere Stelle: Korrektur gilt nicht

    def test_stash_scans_merge_and_unchanged_scan_keeps_plan(self):
        view = {'offset': 0.0, 'height': 900, 'thumb': 400, 'pitch': 66.0}
        top = {**SMALL, 'stash': [{'id': 'Revolver', 'r': 'Rare', 'list_y': 10.0, 'h': 1}], 'stash_view': view}
        low = {**SMALL, 'stash': [{'id': 'Dice', 'r': 'Rare', 'list_y': 1210.0, 'h': 1}],
               'stash_view': {**view, 'offset': 1200.0}}
        self.assertTrue(self.app.apply_detection(top))
        job = self.app.job_id
        self.assertTrue(self.app.apply_detection(low))         # neues Lager-Item -> neu rechnen
        self.assertEqual([e['id'] for e in self.app.board['stash']], ['Revolver', 'Dice'])
        self.assertFalse(self.app.board['stash_info']['complete'])   # Luecke zwischen 900 und 1200
        job = self.app.job_id
        self.assertFalse(self.app.apply_detection(low))        # dasselbe nochmal: kein neuer Auftrag
        self.assertEqual(self.app.job_id, job)

    def test_never_sell_list_persists_and_validates(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d, mock.patch.object(S, 'NEVER_FILE', os.path.join(d, 'nie.json')):
            self.app.set_never('Revolver', True)
            self.assertEqual(S._load_never(), {'Revolver'})
            self.app.set_never('Revolver', False)
            self.assertEqual(S._load_never(), set())
            with self.assertRaises(ValueError):
                self.app.set_never('../../etc', True)
        with self.assertRaises(ValueError):
            self.app.set_lager_cap(-1)
        self.app.set_lager_cap(7)
        self.assertEqual(self.app.state()['lager_cap'], 7)

    def test_reset_forgets_everything(self):
        self.app.set_board(SMALL)
        self.app.reset()
        st = self.app.state()
        self.assertIsNone(st['board'])
        self.assertIsNone(st['views'])
        self.assertEqual(st['status'], S.ST_IDLE)

    def test_new_job_replaces_old(self):
        self.app.set_board(SMALL)
        first = self.app.job_id
        self.app.set_board(SMALL)
        self.assertEqual(self.app.job_id, first + 1)
        st = wait_for(lambda: (lambda s: s if not s['progress']['busy'] and s['views']['optimal'] else None)(self.app.state()))
        self.assertIsNotNone(st)
        self.assertGreaterEqual(st['views']['optimal']['score'], st['views']['jetzt']['score'])



class UpdateRestartLockTest(unittest.TestCase):
    """GPT-Fund 12.12.: Nach angenommenem Neustart darf kein F8/F9 mehr starten (os._exit mitten im Lauf)."""

    def setUp(self):
        self.app = S.App(quick_s=0.5, deep_s=0.5, procs=1)

    def tearDown(self):
        self.app.shutdown()

    def test_restart_keeps_build_and_sweep_locks(self):
        with mock.patch('subprocess.Popen') as popen, mock.patch.object(S.threading, 'Thread') as th, \
                mock.patch.object(S.threading, 'Timer') as timer:
            self.assertEqual(self.app._update_restart('/x'), {'restarting': True})
        popen.assert_called_once()
        th.return_value.start.assert_called_once()
        timer.assert_called_once_with(S.RESTART_EXIT_S, S.os._exit, args=(0,))   # Notausstieg unabhaengig vom Fenster
        timer.return_value.start.assert_called_once()
        self.assertTrue(self.app._restarting)
        self.assertTrue(self.app._build_lock.locked() and self.app._sweep_lock.locked())
        self.assertFalse(self.app._build_lock.acquire(blocking=False))   # F9 kommt nicht mehr an die Sperre

    def test_restart_refused_while_f9_runs_and_nothing_held(self):
        self.assertTrue(self.app._build_lock.acquire(blocking=False))
        try:
            with self.assertRaises(ValueError):
                self.app._update_restart('/x')
            self.assertFalse(self.app._sweep_lock.locked() or self.app._update_lock.locked())
        finally:
            self.app._build_lock.release()

    def test_restart_failure_releases_locks(self):
        with mock.patch('subprocess.Popen', side_effect=OSError('kaputt')):
            with self.assertRaises(ValueError):
                self.app._update_restart('/x')
        self.assertFalse(self.app._build_lock.locked() or self.app._sweep_lock.locked() or self.app._update_lock.locked())

    def test_update_actions_need_install_lock(self):
        """GPT-Fund 6: eine zweite Instanz (ohne Installationssperre) darf nichts laden, bestaetigen, neu starten."""
        from starter import apply as A
        with mock.patch.object(S.UPD, 'app_root', return_value='/x'), mock.patch.object(A, 'holds_lock', return_value=False):
            for action in ('download', 'file', 'restart', 'confirm'):
                with self.assertRaisesRegex(ValueError, 'zuerst gestarteten'):
                    self.app.update_action(action, {})

    def test_confirm_needs_this_boot(self):
        """GPT-Fund 7: ein alter Browsertab (anderer Start) bestaetigt nie eine neue Version."""
        from starter import apply as A
        with mock.patch.object(S.UPD, 'app_root', return_value='/x'), mock.patch.object(A, 'holds_lock', return_value=True), \
                mock.patch.object(A, 'confirm', return_value=True) as conf:
            with self.assertRaisesRegex(ValueError, 'früheren Start'):
                self.app.update_action('confirm', {'boot': 'alt'})
            conf.assert_not_called()
            self.app.update_action('confirm', {'boot': self.app.boot})
            conf.assert_called_once()
            conf.return_value = False
            with self.assertRaisesRegex(ValueError, 'nicht gespeichert'):
                self.app.update_action('confirm', {'boot': self.app.boot})

    def test_parallel_download_refused(self):
        from starter import apply as A
        with mock.patch.object(S.UPD, 'app_root', return_value='/x'), mock.patch.object(A, 'holds_lock', return_value=True):
            self.assertTrue(self.app._update_lock.acquire(blocking=False))
            try:
                with self.assertRaisesRegex(ValueError, 'schon geladen'):
                    self.app.update_action('download', {})
            finally:
                self.app._update_lock.release()


class F9FlowTest(unittest.TestCase):
    """F9 = Scan + Ausruesten in einem Zug: frischer F8-Scan wird genutzt, nach dem Umbau nur noch Kontrolle."""

    def _run(self, fresh, passes=1, gain=0.0):
        """passes: so viele Durchgaenge liefern Aktionen, danach ist nichts mehr zu tun. gain: Mehrwert der
        waehrend des Umbaus weiterlaufenden Rechnung (r14 A9: nachbessern nur ab REFINE_MIN_GAIN)."""
        from unittest import mock
        from rechner import build
        app = S.App(quick_s=0.5, deep_s=0.5, procs=1)
        app.last_sweep = S.time.monotonic() if fresh else None
        scans, runs, calls = [], [], []

        class FakeBuilder:
            def __init__(self, *a, **k):
                self.lager_map = []

            def execute(self, acts, **k):
                runs.append(len(acts))
                return len(acts)

        def acts(plan):
            calls.append(1)
            return [dict(op='sell', id='Dart', r='Rare')] if len(calls) <= passes else []
        with mock.patch.object(app, 'sweep_scan', side_effect=lambda: scans.append(1)), \
                mock.patch.object(app, '_wait_plan', return_value=True), \
                mock.patch.object(app, 'build_plan', return_value={}), \
                mock.patch.object(build, 'actions', side_effect=acts), \
                mock.patch.object(app, '_refine_gain', return_value=gain), \
                mock.patch.object(build, 'Builder', FakeBuilder):
            app.run_build()
        app.shutdown()
        return len(scans), runs

    def test_fresh_scan_is_reused(self):
        self.assertEqual(self._run(fresh=True), (1, [1]))     # Umbau, dann frischer Scan: nichts mehr zu tun

    def test_stale_scan_scans_first(self):
        self.assertEqual(self._run(fresh=False), (2, [1]))    # Scan vorher + Nachbessern-Scan, genau ein Umbau

    def test_refine_passes_are_limited(self):
        # lohnt sich immer wieder (grosser Gewinn): hoechstens 1 + REFINE_PASSES Umbauten, danach Kontrollscan
        self.assertEqual(self._run(fresh=True, passes=99, gain=1.0),
                         (S.REFINE_PASSES + 1, [1] * (S.REFINE_PASSES + 1)))

    def test_no_refine_without_big_gain(self):
        # r14 A9: Liste fehlerfrei durch, Rechnung kaum besser -> nur Kontrollscan, kein zweiter Umbau
        self.assertEqual(self._run(fresh=True, passes=99, gain=S.REFINE_MIN_GAIN / 2), (1, [1]))


class F9ResultTest(unittest.TestCase):
    """F9 Vorher/Nachher (state.build_result): vorher aus dem ersten Scan, nachher aus dem Kontrollscan."""
    BEFORE = {'grid': {'cols': 6, 'rows': 4}, 'items': [{'id': 'Shotgun', 'r': 'Common', 'cells': ['A1', 'B1', 'C1']}]}
    AFTER = {'grid': {'cols': 6, 'rows': 4}, 'items': [{'id': 'Shotgun', 'r': 'Rare', 'cells': ['A1', 'B1', 'C1']}]}

    def _run(self, fresh=False, execute=None, passes=1):
        """Scans liefern erst BEFORE, danach AFTER (wie nach einem Umbau). execute(app, acts, on_step)."""
        from rechner import build
        app = S.App(quick_s=0.3, deep_s=0.3, procs=1)
        boards = [self.BEFORE] + [self.AFTER] * 9
        if fresh:                                    # F8 vorher: Feld liegt schon vor, F9 scannt nicht zuerst
            app.apply_detection({**boards.pop(0), 'stash': []})
            app.last_sweep = S.time.monotonic()
        calls, seen = [], []

        class FakeBuilder:
            def __init__(self, *a, **k):
                self.lager_map = []

            def execute(self, acts, on_step=None, **k):
                seen.append(dict(app.build_result))
                return execute(app, acts, on_step) if execute else len(acts)

        def acts(plan):
            calls.append(1)
            return [dict(op='sell', id='Dart', r='Rare')] * 3 if len(calls) <= passes else []
        with mock.patch.object(app, 'sweep_scan', side_effect=lambda: app.apply_detection({**boards.pop(0), 'stash': []})), \
                mock.patch.object(app, '_wait_plan', return_value=True), \
                mock.patch.object(app, 'build_plan', return_value={}), \
                mock.patch.object(build, 'actions', side_effect=acts), \
                mock.patch.object(build, 'Builder', FakeBuilder):
            app.run_build()
        result = app.state()['build_result']
        app.shutdown()
        return result, seen

    def _check_before(self, r):
        self.assertEqual((r['before']['score'], r['before']['wsum']), (154, 154))
        self.assertEqual(r['before']['weapons'], [dict(id='Shotgun', n='Schrotflinte', r='Common', dps=154, hands=2)])
        for k in ('thrown', 'speed', 'hands'):
            self.assertIn(k, r['before'])

    def test_without_f8_before_and_after(self):
        r, seen = self._run(fresh=False)
        self._check_before(r)
        self.assertEqual(r['status'], 'fertig')
        self.assertEqual((r['after']['score'], r['after']['weapons'][0]['dps']), (308, 308))
        self.assertEqual(r['deltas']['score'], dict(before=154, after=308, factor=2.0))
        self.assertEqual(r['deltas']['wsum']['factor'], 2.0)
        self.assertEqual((r['passes'], r['actions']), (1, 3))
        self.assertGreaterEqual(r['seconds'], 0)
        self.assertEqual(seen[0]['status'], 'läuft')            # waehrend des Umbaus: nachher offen
        self.assertIsNone(seen[0]['after'])
        self.assertEqual(seen[0]['before'], r['before'])

    def test_with_fresh_f8(self):
        r, _ = self._run(fresh=True)
        self._check_before(r)                                  # vorher = Stand des F8-Scans
        self.assertEqual((r['status'], r['after']['score']), ('fertig', 308))

    def test_user_stop_keeps_intermediate(self):
        from rechner import build

        def stop_after_two(app, acts, on_step):
            on_step(0, acts[0])
            on_step(1, acts[1])
            on_step(2, acts[2])
            raise build.UserStop('Maus bewegt')
        r, _ = self._run(execute=stop_after_two)
        self._check_before(r)
        self.assertEqual(r['status'], 'angehalten')
        self.assertIsNone(r['after'])                          # kein Scan nach der Aenderung: kein falsches Nachher
        self.assertIsNone(r['deltas'])
        self.assertEqual((r['passes'], r['actions']), (0, 2))   # Aktion 3 lief, als gestoppt wurde
        self.assertIn('Maus bewegt', r['note'])

    def test_halt_after_deviation_stops_without_scan(self):
        from rechner import build

        def deviate(app, acts, on_step):
            app.halt.set()                                     # F10 waehrend einer Abweichung
            raise build.Stop('Item nicht gefunden')
        r, _ = self._run(execute=deviate)
        self.assertEqual(r['status'], 'angehalten')            # kein Kontrollscan mehr (Maus bleibt beim Spieler)
        self.assertIsNone(r['after'])

    def test_running_result_visible_in_state(self):
        app = S.App(quick_s=0.3, deep_s=0.3, procs=1)
        try:
            self.assertIsNone(app.state()['build_result'])
            app._build_begin()
            st = app.state()['build_result']
            self.assertEqual((st['status'], st['after'], st['before']), ('läuft', None, None))
        finally:
            app.shutdown()


class TrendTest(unittest.TestCase):
    """F9 wartet nicht die ganze Rechnung ab: los, sobald der Plan eine Weile nicht besser wurde."""

    def _app(self, run_s, calm_s, busy=True):
        app = S.App.__new__(S.App)
        import threading
        app.lock = threading.Lock()
        now = 1000.0
        app.job_t0 = now - run_s
        app.plan = dict(score=1.0, t=now - calm_s)
        app.progress = dict(busy=busy)
        return app, now

    def test_waits_while_improving(self):
        app, now = self._app(run_s=12, calm_s=1)
        self.assertFalse(app._trend_ready(now))

    def test_goes_when_calm(self):
        app, now = self._app(run_s=12, calm_s=S.TREND_CALM_S + 0.1)
        self.assertTrue(app._trend_ready(now))

    def test_not_before_min(self):
        app, now = self._app(run_s=S.TREND_MIN_S - 1, calm_s=S.TREND_MIN_S - 1)
        self.assertFalse(app._trend_ready(now))

    def test_max_and_idle(self):
        self.assertTrue(self._app(run_s=S.TREND_MAX_S + 0.1, calm_s=0)[0]._trend_ready(1000.0))
        self.assertTrue(self._app(run_s=1, calm_s=0, busy=False)[0]._trend_ready(1000.0))


class SignatureRotationTest(unittest.TestCase):
    """Nur die Drehung aendert sich (Flummi 0 -> 180 Grad): muss als Aenderung gelten, sonst bleibt der alte Wert."""

    def test_rotation_changes_signature(self):
        a = {'items': [{'id': 'RubberBall', 'r': 'Common', 'cells': ['B3'], 'rot': 0}], 'stash': []}
        b = {'items': [{'id': 'RubberBall', 'r': 'Common', 'cells': ['B3'], 'rot': 2}], 'stash': []}
        self.assertNotEqual(S._signature(a), S._signature(b))
        self.assertEqual(S._signature(a), S._signature({**a}))


class BudgetReplanTest(unittest.TestCase):
    """Schrott reicht nicht: Ausschluss + Neurechnung statt Abbruch (live 11.12.2026)."""

    def test_replans_once_then_succeeds(self):
        from unittest import mock
        app = S.App(quick_s=0.5, deep_s=0.5, procs=1)
        app.board = {'items': [], 'stash': [{'id': 'Knife', 'r': 'Common', 'list_y': 10}]}
        calls = []

        def plan():
            calls.append(1)
            if len(calls) == 1:
                raise S.ScrapShort('Schrott reicht nicht: 62 + 0 − 72 < 0', 10, 0, 62)
            return {'ok': True}
        with mock.patch.object(app, 'build_plan', side_effect=plan), \
                mock.patch.object(app, '_scrap_skips', return_value=[0]), \
                mock.patch.object(app, 'set_board') as sb, \
                mock.patch.object(app, '_wait_plan', return_value=True):
            self.assertEqual(app._plan_within_budget(), {'ok': True})
        self.assertTrue(sb.call_args[0][0]['stash'][0]['skip'])
        app.shutdown()

    def test_merge_repairs_alone_too_expensive_drops_merges(self):
        """Live 12.12.: 30 Schrott, Aufwert-Reparaturen 78 -> F9 brach ab. Jetzt: Aufwertungen weglassen, neu rechnen."""
        from unittest import mock
        app = S.App(quick_s=0.5, deep_s=0.5, procs=1)
        app.board = {'items': [], 'stash': []}
        app.merges = [dict(op='merge', id='Rifle', r='Uncommon', src={'where': 'lager'}, dst={'where': 'tmp'},
                           repair=['Uncommon', 'Uncommon']),
                      dict(op='merge', id='Grenade', r='Common', src={'where': 'lager'}, dst={'where': 'bag', 'cells': ['A1']},
                           repair=['Common']),
                      dict(op='merge', id='Fork', r='Epic', src={'where': 'lager'}, dst={'where': 'tmp'}, repair=[])]
        calls = []

        def plan():
            calls.append(1)
            if len(calls) == 1:
                raise S.ScrapShort('Schrott reicht nicht: 30 + 0 − 48 < 0', 18, 48, 30)
            return {'ok': True}
        with mock.patch.object(app, 'build_plan', side_effect=plan), \
                mock.patch.object(app, '_scrap_skips') as stash_skips, \
                mock.patch.object(app, 'set_board') as sb, \
                mock.patch.object(app, '_wait_plan', return_value=True):
            self.assertEqual(app._plan_within_budget(), {'ok': True})
        stash_skips.assert_not_called()                          # Aufwert-Reparaturen allein zu teuer
        self.assertEqual(sb.call_args[0][0]['no_merge'], [['Rifle', 'Uncommon']])   # Werkbank vor Rucksack, teuer zuerst
        app.shutdown()

    def test_merge_skips_spare_targets(self):
        app = S.App(quick_s=0.5, deep_s=0.5, procs=1)
        app.targets = {'Rifle'}
        app.merges = [dict(op='merge', id='Rifle', r='Uncommon', src={'where': 'lager'}, dst={'where': 'tmp'},
                           repair=['Uncommon']),
                      dict(op='merge', id='Knife', r='Uncommon', src={'where': 'lager'}, dst={'where': 'tmp'},
                           repair=['Uncommon'])]
        self.assertEqual(app._merge_skips(1), [('Knife', 'Uncommon')])
        app.shutdown()

    def test_other_errors_pass_through(self):
        from unittest import mock
        app = S.App(quick_s=0.5, deep_s=0.5, procs=1)
        with mock.patch.object(app, 'build_plan', side_effect=ValueError('Noch kein Plan')):
            with self.assertRaises(ValueError):
                app._plan_within_budget()
        app.shutdown()


class F9ScanAbortTest(unittest.TestCase):
    """Bricht die Erfassung ab (Maus bewegt, Inventar zu), endet F9 sofort statt 90 s auf einen Plan zu warten."""

    def _run(self, reason):
        from unittest import mock
        app = S.App(quick_s=0.3, deep_s=0.3, procs=1)
        app.last_sweep = None

        def scan():
            app.sweep_error = reason
        with mock.patch.object(app, 'sweep_scan', side_effect=scan), \
                mock.patch.object(app, '_wait_plan', side_effect=AssertionError('darf nicht auf Plan warten')):
            t = S.time.monotonic()
            status = app.run_build()
            took = S.time.monotonic() - t
        r = app.state()['build_result']
        app.shutdown()
        return status, r, took

    def test_mouse_moved_ends_as_halt(self):
        status, r, took = self._run('Maus wurde bewegt (erwartet (1, 2), ist (9, 9))')
        self.assertLess(took, 5)
        self.assertEqual(r['status'], S.BR_HALT)
        self.assertIn('Maus wurde bewegt', status)

    def test_other_abort_ends_as_failure(self):
        status, r, _ = self._run('Inventar nicht sichtbar')
        self.assertEqual(r['status'], S.BR_FAIL)
        self.assertIn('Inventar nicht sichtbar', r['note'])


class F9CountMismatchTest(unittest.TestCase):
    """Lager-Kopf und Zaehlung uneins: F9 baut trotzdem; nicht erkannte Teile bleiben liegen und belegen Platz."""

    def test_hidden_stash(self):
        self.assertEqual(S.hidden_stash({'count': 14, 'game_count': 15}), 1)
        self.assertEqual(S.hidden_stash({'count': 15, 'game_count': 14}), 0)      # zu viel erkannt: nichts freihalten
        self.assertEqual(S.hidden_stash({'count': 14, 'game_count': None}), 0)
        self.assertEqual(S.hidden_stash({}), 0)

    def test_mismatch_scan_stays_fresh(self):
        app = S.App(quick_s=0.3, deep_s=0.3, procs=1)
        app.last_sweep = S.time.monotonic()
        app.board = {'stash_info': {'count': 40, 'game_count': 50}}
        self.assertTrue(app._scan_fresh())                  # kein erzwungener Neu-Scan bei jedem F9
        app.shutdown()

    def test_build_plan_reserves_room_for_hidden(self):
        from unittest import mock
        app = S.App(quick_s=0.3, deep_s=0.3, procs=1)
        app.views = {'jetzt': {'stash': []}, 'optimal': {'stash': [], 'items': []}}
        app.lager_cap = 5
        app.board = {'stash_info': {'count': 14, 'game_count': 15, 'complete': True, 'scrolling': True}}
        seen = {}

        def fake(J, V, never, keep, cap, *a, **k):
            seen['cap'] = cap
            return {'sell': [], 'sell_after': []}
        with mock.patch.object(S, 'make_build_plan', side_effect=fake), \
                mock.patch.object(S, 'drop_sold_bag_merges', side_effect=lambda m, p, t: (m, p)), \
                mock.patch.object(S, 'useful_merges', side_effect=lambda m, s, v, t: (m, s)), \
                mock.patch.object(S, 'target_warning', return_value=None):
            try:
                app.build_plan()
            except Exception:                               # nur der uebergebene Lagerplatz zaehlt hier
                pass
        app.shutdown()
        self.assertEqual(seen.get('cap'), 4)                # 5 Plaetze, 1 Teil nicht erkannt -> 4 fuer den Plan


class F9SkipPersistsTest(unittest.TestCase):
    """Ein gescheitertes Aufwerten bleibt im ganzen F9-Lauf weggelassen, auch wenn ein neuer Scan das Board ersetzt."""

    def test_skip_survives_rescan(self):
        app = S.App(quick_s=0.3, deep_s=0.3, procs=1)
        board = {'grid': {'cols': 6, 'rows': 4}, 'items': [], 'stash': [
            {'id': 'SMG', 'r': 'Uncommon'}, {'id': 'SMG', 'r': 'Uncommon'}]}
        app.set_board(board)
        self.assertTrue(any(m['id'] == 'SMG' for m in app.merges))
        app.skip_merge(('SMG', 'Uncommon'))
        self.assertFalse(any(m['id'] == 'SMG' for m in app.merges))
        app.set_board(board, source='scan')                       # neuer Scan ohne no_merge
        self.assertFalse(any(m['id'] == 'SMG' for m in app.merges))
        app.shutdown()


class ScanDoubtTest(unittest.TestCase):
    """Gestoerte Erkennung (unbekannte oder viele unsichere Items): F9 baut nicht und sagt klar, warum."""

    def test_clean_board_is_fine(self):
        board = {'items': [{'id': 'LMG', 'unsure': True}, {'id': 'Rat', 'unsure': True}, {'id': 'Gem'}], 'stash': []}
        self.assertIsNone(S.scan_doubt(board))
        self.assertIsNone(S.scan_doubt(None))

    def test_unknown_item_blocks(self):
        msg = S.scan_doubt({'items': [{'id': 'Unknown', 'unsure': True}, {'id': 'Gem'}]})
        self.assertIn('F9 gesperrt', msg)
        self.assertIn('ein unbekanntes Item', msg)

    def test_unknown_in_stash_blocks(self):
        self.assertIn('2 Lager-Items nicht erkannt', S.scan_doubt({'items': [], 'stash': [{'id': 'Unknown'}, {'id': 'Unknown'}]}))

    def test_many_unsure_block(self):
        items = [{'id': 'Dart', 'unsure': True} for _ in range(S.UNSURE_MAX + 1)]
        self.assertIn(f'{S.UNSURE_MAX + 1} unsicher erkannte Items', S.scan_doubt({'items': items}))

    def test_build_plan_refuses(self):
        app = S.App.__new__(S.App)
        app.lock = threading.Lock()
        app.views, app.loaded = {'optimal': {}, 'jetzt': {}}, None
        app.never_sell, app.keep_once, app.lager_cap, app.economy, app.scrap = set(), set(), 5, None, None
        app.targets, app.excluded, app.merges = set(), set(), []
        app.board = {'items': [{'id': 'Unknown', 'cells': ['D3'], 'unsure': True}], 'stash': []}
        with self.assertRaisesRegex(ValueError, 'F9 gesperrt'):
            app.build_plan()


class VoidKeepTest(unittest.TestCase):
    """Pflicht im Rucksack: mit der Leeren bleibt der Rucksack standardmaessig, wie er ist; Items ohne Wirkung im
    Modell bleiben immer drin; der Spieler kann jedes Item an- und abwaehlen."""
    BOARD = {'items': [{'id': 'LMG', 'r': 'Epic', 'cells': ['A1']}, {'id': 'HealthKit', 'r': 'Epic', 'cells': ['B1']}],
             'stash': [{'id': 'Void', 'r': 'Super'}, {'id': 'Grenade', 'r': 'Rare'}, {'id': 'Grenade', 'r': 'Epic'}]}

    def test_without_void_only_unmodelled_items(self):
        b = {'items': [{'id': 'LMG', 'r': 'Epic', 'cells': ['A1']}, {'id': 'PlasmaHand', 'r': 'Ultimate', 'cells': ['B1']}],
             'stash': []}
        out = S.with_must(b, {})
        self.assertEqual([i.get('must') for i in out['items']], [None, True])
        plain = {'items': [{'id': 'LMG', 'r': 'Epic', 'cells': ['A1']}], 'stash': []}
        self.assertIs(S.with_must(plain, {}), plain)

    def test_default_with_void_bag_stays_stash_free(self):
        b = S.with_must(self.BOARD, {})
        self.assertTrue(all(i.get('must') for i in b['items']))
        self.assertEqual([e.get('must') for e in b['stash']], [None, None, None])

    def test_player_choice_and_one_stash_copy(self):
        b = S.with_must(self.BOARD, {'HealthKit': False, 'Grenade': True})
        self.assertEqual([i.get('must') for i in b['items']], [True, None])
        self.assertEqual([e.get('must') for e in b['stash']], [None, True, None])

    def test_view_lists_each_item_once(self):
        v = S.must_view(self.BOARD, {'HealthKit': False})
        self.assertEqual([(x['id'], x['where'], x['must']) for x in v['items']],
                         [('LMG', 'bag', True), ('HealthKit', 'bag', False), ('Void', 'lager', False),
                          ('Grenade', 'lager', False)])
        self.assertTrue(v['void'])
        self.assertFalse(v['void_in_bag'])

    def test_carry_unsure(self):
        cur = [{'id': 'LMG', 'r': 'Epic', 'cells': ['A1'], 'unsure': False},
               {'id': 'Rat', 'r': 'Rare', 'cells': ['B1'], 'unsure': True, 'corrected_from': 'Unknown'}]
        new = [{'id': 'LMG', 'r': 'Epic', 'cells': ['A1'], 'unsure': True}]
        out = S.carry_unsure(cur, new)
        self.assertTrue(out[0]['unsure'])
        self.assertTrue(out[1]['unsure'] and out[1]['corrected_from'])

    def test_unknown_id_blocks(self):
        self.assertIn('unbekanntes Item', S.scan_doubt({'items': [{'id': 'FutureItem', 'cells': ['A1']}]}))

    def test_lager_unknown_message_without_fix_card(self):
        msg = S.scan_doubt({'items': [], 'stash': [{'id': 'Unknown'}]})
        self.assertIn('Lager-Item nicht erkannt', msg)
        self.assertNotIn('Prüfen', msg)


class RepairMultTest(unittest.TestCase):
    """Reparatur-Faktor gilt in der Planung (Schrottpruefung, Budget, Anzeige), nicht nur in der Anzeige."""

    def setUp(self):
        self.tmp = __import__('tempfile').TemporaryDirectory()
        self.p = mock.patch.object(S, 'PREFS_FILE', os.path.join(self.tmp.name, 'prefs.json'))
        self.p.start()
        self.app = S.App(quick_s=0.3, deep_s=0.3, procs=1)

    def tearDown(self):
        self.app.shutdown()
        self.p.stop()
        self.tmp.cleanup()

    def test_day_sets_factor_and_effective_prices(self):
        if not self.app.economy:
            self.skipTest('keine Preisdaten')
        base = self.app.economy['repair_base']
        self.app.set_day(12)                                     # Tag 9-16: x2
        self.assertEqual(self.app.repair_mult, 2)
        self.assertEqual(self.app.econ_eff()['repair_base'], 2 * base)
        st = self.app.state()
        self.assertEqual(st['repair_mult']['n'], 2)
        self.assertEqual(st['economy']['repair_base'], 2 * base)

    def test_factor_persists(self):
        self.app.set_repair_mult(3, 'von F9 gemessen')
        again = S.App(quick_s=0.3, deep_s=0.3, procs=1)
        try:
            self.assertEqual((again.repair_mult, again.repair_mult_src), (3, 'von F9 gemessen'))
        finally:
            again.shutdown()

    def test_invalid_values_refused(self):
        for bad in (0, -1, True, '2', 1000):
            with self.assertRaises(ValueError):
                self.app.set_day(bad)


class CropTest(unittest.TestCase):
    """Pruefkarte: echter Ausschnitt der letzten Spielaufnahme je Item (Spielerwunsch 12.12.)."""

    def test_crop_of_cells(self):
        import io

        import numpy as np
        from PIL import Image
        app = S.App(quick_s=0.3, deep_s=0.3, procs=1)
        try:
            self.assertIsNone(app.crop_png(['A1']))                 # noch keine Aufnahme
            a = np.zeros((400, 600, 3), np.uint8)
            a[100:150, 200:250] = (255, 0, 0)                       # Feld A1 rot
            app.shot = (a, {'x0': 200, 'y0': 100, 'pitch': 50})
            im = Image.open(io.BytesIO(app.crop_png(['A1'])))
            self.assertEqual(im.size, (2 * 68, 2 * 68))             # 50 + 2 x 9 Rand, doppelt
            self.assertEqual(im.getpixel((im.width // 2, im.height // 2)), (255, 0, 0))
            wide = Image.open(io.BytesIO(app.crop_png(['A1', 'B1'])))
            self.assertGreater(wide.width, im.width)
        finally:
            app.shutdown()

    def test_crop_route_rejects_bad_names(self):
        for bad in ('/crop/../x.png', '/crop/a1.png', '/crop/A1;rm.png', '/crop/.png'):
            self.assertIsNone(S.CROP_RE.match(bad))
        self.assertTrue(S.CROP_RE.match('/crop/C6-A7-B7.png'))


class CharLevelTest(unittest.TestCase):
    """Charakterlevel (Sheriffstern): bleibt ueber einen Neustart erhalten; nie eingetragen -> None (Karte fragt)."""

    def setUp(self):
        self.tmp = __import__('tempfile').TemporaryDirectory()
        self.p = mock.patch.object(S, 'PREFS_FILE', os.path.join(self.tmp.name, 'prefs.json'))
        self.p.start()
        self.apps = []

    def tearDown(self):
        for a in self.apps:
            a.shutdown()
        self.p.stop()
        self.tmp.cleanup()

    def app(self):
        self.apps.append(S.App(quick_s=0.3, deep_s=0.3, procs=1))
        return self.apps[-1]

    def test_default_then_persisted(self):
        a = self.app()
        self.assertIsNone(a.state()['char_level'])
        self.assertAlmostEqual(a.state()['weights']['sheriff_reload'], 0.5)        # Standard Level 100
        a.set_level(363)
        b = self.app()                                                             # wie nach einem Neustart
        self.assertEqual(b.state()['char_level'], 363)
        self.assertAlmostEqual(b.state()['weights']['sheriff_reload'], 1.815)

    def test_invalid_refused(self):
        a = self.app()
        for bad in (-1, 1001, True, '5', None, 2.5):
            with self.assertRaises(ValueError):
                a.set_level(bad)
        self.assertIsNone(a.char_level)

    def test_level_and_factor_stay_together_over_http(self):
        a = self.app()
        srv = S.make_server(a, port=0)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)

        def post(path, raw):
            req = urllib.request.Request(f'http://127.0.0.1:{srv.server_address[1]}{path}', data=raw,
                                         headers={'Content-Type': 'application/json'})
            try:
                with urllib.request.urlopen(req, timeout=10) as r:
                    return r.status
            except urllib.error.HTTPError as e:
                return e.code
        self.assertEqual(post('/level', b'{"level": 100}'), 200)
        self.assertEqual(post('/settings', b'{"sheriff_reload": 0.05}'), 400)      # Anzeige und Rechnung nie getrennt
        self.assertAlmostEqual(a.state()['weights']['sheriff_reload'], 0.5)
        for bad in (b'[]', b'null', b'5'):
            self.assertEqual(post('/level', bad), 400)
        a.set_board({'grid': {'cols': 10, 'rows': 10}, 'items': [
            {'id': 'LMG', 'r': 'Rare', 'cells': ['C3', 'D3', 'E3', 'F3'], 'rot': 0},
            {'id': 'Alarm', 'r': 'Special', 'cells': ['G5', 'H5', 'G6', 'H6']}]})

        def score():
            wg = M.make_weights(a._eval_overrides())
            st = M.load_board(a.board)
            return M.evaluate(st['insts'], st['place'], st['cellset'], weights=wg)
        before = score()                                                          # Standard 50
        self.assertEqual(post('/threat', b'{"level": 200}'), 200)
        self.assertGreater(score(), before)
        self.assertEqual(post('/settings', b'{"threat": 5}'), 400)
        self.assertEqual(a.state()['weights']['threat'], 200)

    def test_parallel_saves_keep_every_setting(self):
        a = self.app()
        jobs = [threading.Thread(target=f) for f in (
            lambda: [a.set_threat(n) for n in range(150, 201)], lambda: [a.set_repair_mult(n) for n in range(1, 51)],
            lambda: [a.set_settings({'w_speed': n / 50}) for n in range(51)])]
        [j.start() for j in jobs]
        [j.join() for j in jobs]
        p = S._load_prefs()
        self.assertEqual((p['threat_level'], p['repair_mult']['n']), (200, 50))
        self.assertEqual((a.weights['threat'], a.weights['w_speed']), (200, 1.0))


class ThreatLevelTest(unittest.TestCase):
    def test_default_persisted_and_independent_of_char_level(self):
        with __import__('tempfile').TemporaryDirectory() as tmp, \
                mock.patch.object(S, 'PREFS_FILE', os.path.join(tmp, 'prefs.json')):
            a = S.App(quick_s=0.3, deep_s=0.3, procs=1)
            try:
                self.assertIsNone(a.state()['threat_level'])
                self.assertEqual(a.state()['weights']['threat'], 50)               # Standard (Spielervorgabe)
                a.set_level(363)
                a.set_threat(200)
                for bad in (-1, 1001, True, '5', None, 2.5):
                    with self.assertRaises(ValueError):
                        a.set_threat(bad)
            finally:
                a.shutdown()
            b = S.App(quick_s=0.3, deep_s=0.3, procs=1)                             # wie nach einem Neustart
            try:
                st = b.state()
                self.assertEqual((st['char_level'], st['threat_level']), (363, 200))
                self.assertEqual(st['weights']['threat'], 200)
                self.assertAlmostEqual(st['weights']['sheriff_reload'], 1.815)
            finally:
                b.shutdown()


class DisabledOrderTest(unittest.TestCase):
    def test_grey_flag_follows_item_not_list_position(self):
        """GPT-Fund 13.12.: gleiche Anordnung, Liste anders sortiert, anderes Item grau -> Schutz muss mitwandern."""
        a, b = {'id': 'Magnet', 'r': 'Epic', 'cells': ['A1']}, {'id': 'Pistol', 'r': 'Rare', 'cells': ['C3', 'D3']}
        old = {'items': [a, {**b, 'disabled': True}]}
        new = {'items': [b, {**a, 'disabled': True}]}
        self.assertEqual(S._signature(old), S._signature(new))
        self.assertNotEqual(S._disabled_cells(old), S._disabled_cells(new))
        self.assertEqual(S._disabled_cells(old), S._disabled_cells({'items': old['items'][::-1]}))


if __name__ == '__main__':
    unittest.main()
