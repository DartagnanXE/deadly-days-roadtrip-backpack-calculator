"""F9 transparent (r14 Paket B): Fortschritt state['run'], Klartext, Restzeit, Abweichungen und Modus „Nur planen“."""
import http.client
import json
import logging
import os
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from rechner import build  # noqa: E402
from rechner import model as M  # noqa: E402
from rechner import server as S  # noqa: E402

S.LOG.setLevel(logging.CRITICAL)
ACTS = [dict(op='sell', id='Dart', r='Rare'), dict(op='sell', id='Magnet', r='Epic'),
        dict(op='to_lager', id='Revolver', cells=['A1', 'B1'])]


class TempPrefs(unittest.TestCase):
    """Einstellungen in eine Temp-Datei, damit kein Test die echten prefs schreibt."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.prefs = mock.patch.object(S, 'PREFS_FILE', os.path.join(self.tmp.name, 'prefs.json'))
        self.prefs.start()

    def tearDown(self):
        self.prefs.stop()
        self.tmp.cleanup()


class TextTest(unittest.TestCase):
    def test_act_text_german(self):
        sell = S.run_step_view(dict(op='sell', id='Dart', r='Rare'))
        self.assertEqual(sell['text'], f'Verkaufe {M.item_name("Dart")} (Selten)')
        merge = S.act_text(dict(op='merge', id='SMG', name='MP', r='Uncommon', where='tmp'))
        self.assertEqual(merge, 'Werte MP auf (Ungewöhnlich → Selten) an der Werkbank')
        self.assertEqual(S.act_text(dict(op='expansion', id='Backpack_4Slot_2x2', name='x')), 'Lege Erweiterung 4 Felder (2×2) an')
        self.assertIn('ins Lager', S.run_step_view(ACTS[2])['text'])

    def test_phase_and_reason(self):
        txt = '20:12:00 F9: Glasflasche nicht im Lager gefunden – erfasse und plane neu'
        self.assertEqual(S._run_phase_of(txt), 'dev')
        self.assertEqual(S._run_reason(txt), 'Glasflasche nicht im Lager gefunden')
        self.assertEqual(S._run_reason('Übersprungen: MP – keine freie Hand'), 'übersprungen: keine freie Hand')
        self.assertEqual(S._run_phase_of('F9: Scan ist frisch – plane direkt'), 'rechnen')
        self.assertEqual(S._run_phase_of('F9 Anlauf 2: Lager erfassen …'), 'scannen')
        self.assertIsNone(S._run_phase_of('Fertig: 40 Lager-Items'))

    def test_eta_uses_defaults_then_measured(self):
        steps = [dict(op='sell', state='done'), dict(op='sell', state='now'), dict(op='merge', state='open')]
        self.assertEqual(S.run_eta(steps, 1, 1.0, {}), S.RUN_EST_S['sell'] - 1.0 + S.RUN_EST_S['merge'])
        self.assertEqual(S.run_eta(steps, 1, 0.0, {'sell': [2.0], 'merge': [10.0, 12.0]}), 13.0)
        self.assertEqual(S.run_eta(steps, 1, 99.0, {}), S.RUN_EST_S['merge'])     # ueberzogen: nicht negativ


class RunFlowTest(unittest.TestCase):
    """Echter run_build mit Ersatz-Builder: Fortschritt, Reihenfolge aus run_plan, Abweichung, Ende."""

    def _run(self, execute, plans=1):
        app = S.App(quick_s=0.3, deep_s=0.3, procs=1)
        app.last_sweep = S.time.monotonic()
        calls, snaps = [], []

        class FakeBuilder:
            def __init__(self, *a, **k):
                self.lager_map, self.status = [], a[3] if len(a) > 3 else (lambda t: None)

            def execute(self, acts, **k):
                return execute(self, app, acts, k, snaps)

        def actions(plan):
            calls.append(1)
            return [dict(a) for a in ACTS] if len(calls) <= plans else []
        with mock.patch.object(app, 'sweep_scan'), mock.patch.object(app, '_wait_plan', return_value=True), \
                mock.patch.object(app, 'build_plan', return_value={}), \
                mock.patch.object(build, 'actions', side_effect=actions), \
                mock.patch.object(build, 'Builder', FakeBuilder):
            app.run_build()
        final = app.state()['run']
        app.shutdown()
        return snaps, final

    @staticmethod
    def _report(k, app, order):
        if k.get('on_plan'):
            k['on_plan'](order)
        else:
            app.run_plan = order                         # Schnittstelle aus Paket A (Builder meldet die Reihenfolge)

    def test_progress_follows_executed_order(self):
        def execute(b, app, acts, k, snaps):
            order = [acts[1], acts[0], acts[2]]          # Builder sortiert die Verkaeufe um
            self._report(k, app, order)
            for i, a in enumerate(order):
                k['on_step'](i, a)
                snaps.append(app.state()['run'])
            return len(order)
        snaps, final = self._run(execute)
        mid = snaps[1]
        self.assertTrue(mid['active'])
        self.assertEqual((mid['phase'], mid['step'], mid['total']), ('umbauen', 2, 3))
        self.assertEqual(mid['text'], f'Verkaufe {M.item_name("Dart")} (Selten)')     # nicht das Item der alten Liste
        self.assertEqual([s['state'] for s in mid['steps']], ['done', 'now', 'open'])
        self.assertIn('ins Lager', mid['next'])
        self.assertIsNotNone(mid['eta_s'])
        self.assertFalse(final['active'])
        self.assertEqual(final['phase'], S.BR_DONE)
        self.assertEqual([s['state'] for s in final['steps']], ['done'] * 3)
        self.assertEqual(final['done_total'], 3)

    def test_deviation_keeps_reason_and_history(self):
        tries = []

        def execute(b, app, acts, k, snaps):
            tries.append(1)
            self._report(k, app, list(acts))
            for i, a in enumerate(acts):
                k['on_step'](i, a)
                if len(tries) == 1 and i == 1:
                    raise build.Stop('Glasflasche nicht im Lager gefunden')
            return len(acts)
        snaps, final = self._run(execute, plans=2)
        self.assertEqual(len(tries), 2)
        dev = final['devs'][0]
        self.assertEqual((dev['attempt'], dev['step']), (1, 2))
        self.assertIn('Glasflasche', dev['why'])
        self.assertEqual(final['history'][0]['attempt'], 1)
        self.assertEqual(final['history'][0]['done'], 1)
        self.assertEqual(final['attempt'], 2)

    def test_skipped_steps_red_with_reason(self):
        def execute(b, app, acts, k, snaps):
            self._report(k, app, list(acts))
            k['on_step'](0, acts[0])
            k['on_step'](1, acts[1])
            b.status(f'Übersprungen: {M.item_name("Magnet")} – nicht im Lager gefunden')
            b.status(f'Übersprungen: {M.item_name("Revolver")} – haengt von einem uebersprungenen Schritt ab')
            snaps.append(app.state()['run'])
            return 1
        snaps, final = self._run(execute)
        self.assertEqual([s['state'] for s in snaps[0]['steps']][1:], ['fail', 'fail'])
        self.assertEqual(snaps[0]['steps'][1]['why'], 'übersprungen: nicht im Lager gefunden')
        self.assertEqual([s['state'] for s in final['steps']], ['done', 'fail', 'fail'])

    def test_skip_then_continue_marks_only_the_skipped_step(self):
        def execute(b, app, acts, k, snaps):
            self._report(k, app, list(acts))
            k['on_step'](0, acts[0])
            k['on_step'](1, acts[1])
            b.status(f'Übersprungen: {M.item_name("Magnet")} – nicht im Lager gefunden')
            k['on_step'](2, acts[2])
            b.skipped = [(1, acts[1], 'nicht im Lager gefunden', None)]
            return 2
        _, final = self._run(execute)
        self.assertEqual([s['state'] for s in final['steps']], ['done', 'fail', 'done'])
        self.assertEqual(len(final['devs']), 1)

    def test_no_run_no_view(self):
        app = S.App(quick_s=0.3, deep_s=0.3, procs=1)
        app._set_sweep('läuft …')                        # F8 allein ist kein F9-Lauf
        self.assertIsNone(app.state()['run'])
        app.shutdown()


class PlanOnlyTest(TempPrefs):
    def _app(self):
        app = S.App(quick_s=0.3, deep_s=0.3, procs=1)
        app.board = {'items': [], 'stash': [dict(id='Magnet', r='Epic', list_y=10), dict(id='Dart', r='Rare', list_y=50)]}
        app.views = dict(jetzt={}, optimal=dict(items=[dict(id='SMG', n='MP', r='Rare', c=[[0, 0], [1, 0]], rr=0, k=0)],
                                                exp_placed=[dict(id='Backpack_1Slot_1x1', n='E', c=[[5, 5]])], score=12,
                                                stash=[]))
        return app

    def test_setting_is_saved_and_default_off(self):
        # r21 E3: ohne einstellungen.json (frische Installation) zeigt F9 nur die Anleitung; mit Datei ohne Eintrag: aus
        fresh = S.App(quick_s=0.3, deep_s=0.3, procs=1)
        self.assertTrue(fresh.plan_only)
        fresh.shutdown()
        with open(S.PREFS_FILE, 'w', encoding='utf-8') as f:
            json.dump({'weapon_mode': 'fern'}, f)
        app = S.App(quick_s=0.3, deep_s=0.3, procs=1)
        self.assertFalse(app.plan_only)
        app.set_plan_only(True)
        with self.assertRaises(ValueError):
            app.set_plan_only('ja')
        app.shutdown()
        again = S.App(quick_s=0.3, deep_s=0.3, procs=1)
        self.assertTrue(again.plan_only)
        self.assertTrue(again.state()['plan_only'])
        again.shutdown()

    def test_f9_plans_without_mouse(self):
        app = self._app()
        app.set_plan_only(True)
        with mock.patch.object(app, 'run_build') as rb, mock.patch.object(app, 'build_plan', return_value={}), \
                mock.patch.object(build, 'actions', return_value=[dict(a) for a in ACTS]), \
                mock.patch.object(build.Builder, '__init__', side_effect=AssertionError('kein Builder')):
            app.press_f9()
        rb.assert_not_called()
        P = app.state()['preview']
        self.assertEqual([s['id'] for s in P['steps']], ['Magnet', 'Dart', 'Revolver'])   # wie F9: Lagerreihenfolge
        self.assertEqual([s['n'] for s in P['steps']], [1, 2, 3])
        self.assertTrue(P['steps'][0]['text'].startswith('Verkaufe'))
        self.assertEqual(P['end']['items'][0]['id'], 'SMG')
        self.assertIn([5, 5], P['end']['cells'])
        self.assertFalse(P['stale'])
        app.board = {'items': [{'id': 'Dart', 'r': 'Rare', 'cells': ['A1']}], 'stash': []}
        self.assertTrue(app.state()['preview']['stale'])
        app.shutdown()

    def test_f9_without_plan_reports_instead_of_moving(self):
        app = S.App(quick_s=0.3, deep_s=0.3, procs=1)
        app.set_plan_only(True)
        with mock.patch.object(app, 'run_build') as rb:
            status = app.press_f9()
        rb.assert_not_called()
        self.assertIn('Noch kein Plan', status)
        self.assertIsNone(app.state()['preview'])
        app.shutdown()

    def test_auto_mode_still_runs_autopilot(self):
        app = S.App(quick_s=0.3, deep_s=0.3, procs=1)
        app.set_plan_only(False)                         # frische Installation startet mit „Nur Anleitung“ (r21 E3)
        with mock.patch.object(app, 'run_build', return_value='ok') as rb:
            app.press_f9()
        rb.assert_called_once()
        app.shutdown()

    def test_auto_from_plan_forces_fresh_scan(self):
        app = S.App(quick_s=0.3, deep_s=0.3, procs=1)
        app.last_sweep = time.monotonic()
        app.auto_from_plan(0)
        self.assertIsNotNone(app.last_sweep)             # nichts nachgebaut: frischer Scan gilt weiter
        app.auto_from_plan(2)
        self.assertIsNone(app.last_sweep)                # von Hand umgebaut: F9 erfasst zuerst neu
        for bad in (-1, 'zwei', True, 1.5):
            with self.assertRaises(ValueError):
                app.auto_from_plan(bad)
        app.shutdown()


class RoutesTest(TempPrefs):
    def setUp(self):
        super().setUp()
        self.app = S.App(quick_s=0.3, deep_s=0.3, procs=1)
        self.srv = S.make_server(self.app, port=0)
        self.port = self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        self.app.shutdown()
        super().tearDown()

    def post(self, path, body):
        c = http.client.HTTPConnection('127.0.0.1', self.port, timeout=10)
        c.request('POST', path, json.dumps(body), {'Content-Type': 'application/json', 'Host': f'127.0.0.1:{self.port}'})
        r = c.getresponse()
        data = json.loads(r.read())
        c.close()
        return r.status, data

    def test_plan_only_route(self):
        self.assertEqual(self.post('/plan_only', {'on': 'ja'})[0], 400)
        code, st = self.post('/plan_only', {'on': True})
        self.assertEqual((code, st['plan_only']), (200, True))

    def test_build_in_plan_mode_without_plan_is_400(self):
        self.post('/plan_only', {'on': True})
        with mock.patch.object(self.app, 'run_build') as rb:
            code, data = self.post('/build', {})
        self.assertEqual(code, 400)
        self.assertIn('Noch kein Plan', data['error'])
        rb.assert_not_called()

    def test_build_auto_starts_autopilot(self):
        self.post('/plan_only', {'on': True})
        self.app.last_sweep = time.monotonic()
        started = threading.Event()
        with mock.patch.object(self.app, 'run_build', side_effect=started.set):
            code, _ = self.post('/build/auto', {'done': 3})
            self.assertTrue(started.wait(5))
        self.assertEqual(code, 200)
        self.assertIsNone(self.app.last_sweep)
        self.assertEqual(self.post('/build/auto', {'done': -2})[0], 400)


if __name__ == '__main__':
    unittest.main()


class DeepViewTest(unittest.TestCase):
    """Unter dem F9-Balken sehen, dass die Tiefenrechnung schon parallel laeuft."""

    def test_deep_gain_against_plan_in_build(self):
        app = S.App(quick_s=0.3, deep_s=0.3, procs=1)
        app.progress = dict(phase='tief', pct=40.0, elapsed=12.0, iterations=1, busy=True)
        app.job_id, app.plan = 7, {'score': 110}
        app.build_ref = (7, 100)
        d = app.state()['deep']
        self.assertTrue(d['busy'])
        self.assertEqual(d['gain'], 10.0)
        app.build_ref = (6, 100)                                  # anderer Rechenauftrag: kein Vergleich
        self.assertIsNone(app.state()['deep']['gain'])
        app.shutdown()
