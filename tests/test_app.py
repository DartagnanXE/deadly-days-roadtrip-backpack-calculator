"""Starter der Windows-App (rechner/app.py): Pfade in Exe und Quelltext, Argumente, Port-Wahl, Bau-Schutz."""
import http.client
import json
import logging
import os
import socket
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'werkzeuge'))

from rechner import app as A  # noqa: E402
from rechner import server as S  # noqa: E402
import build_exe  # noqa: E402

A.LOG.setLevel(logging.CRITICAL)
S.LOG.setLevel(logging.CRITICAL)


class PathTest(unittest.TestCase):
    def test_source_paths_point_to_project(self):
        with mock.patch.object(sys, 'frozen', False, create=True):
            self.assertEqual(A.app_root(), ROOT)
            self.assertEqual(A.writable_root(), ROOT)

    def test_frozen_uses_meipass_for_data_and_exe_dir_for_writes(self):
        exe = os.path.join(os.sep, 'apps', 'RR', 'RucksackRechner.exe')
        inner = os.path.join(os.sep, 'apps', 'RR', 'intern')
        with mock.patch.object(sys, 'frozen', True, create=True), mock.patch.object(sys, '_MEIPASS', inner, create=True), \
                mock.patch.object(sys, 'executable', exe):
            self.assertEqual(A.app_root(), inner)
            self.assertEqual(A.writable_root(), os.path.dirname(exe))

    def test_frozen_without_meipass_falls_back_to_exe_dir(self):
        exe = os.path.join(os.sep, 'apps', 'RR', 'RucksackRechner.exe')
        with mock.patch.object(sys, 'frozen', True, create=True), mock.patch.object(sys, 'executable', exe):
            if hasattr(sys, '_MEIPASS'):
                self.skipTest('_MEIPASS gesetzt')
            self.assertEqual(A.app_root(), os.path.dirname(exe))

    def test_check_paths_reports_missing_and_accepts_complete(self):
        with tempfile.TemporaryDirectory() as d:
            data, web = os.path.join(d, 'daten'), os.path.join(d, 'web')
            self.assertEqual(len(A.check_paths(data, web)), 3)
            os.makedirs(os.path.join(data, 'icons'))
            os.makedirs(web)
            for p in (os.path.join(data, 'items.json'), os.path.join(web, 'plan.html')):
                with open(p, 'w', encoding='utf-8') as f:
                    f.write('{}')
            self.assertEqual(A.check_paths(data, web), [])

    def test_project_has_required_files(self):
        from rechner import model as M
        self.assertEqual(A.check_paths(M.GAME_DIR, S.WEB_DIR), [])


class ArgsTest(unittest.TestCase):
    def test_defaults(self):
        a = A.parse_args([])
        self.assertIsNone(a.port)
        self.assertFalse(a.browser or a.no_hotkeys)
        self.assertIsNone(a.quit_after)

    def test_test_flags(self):
        a = A.parse_args(['--port', '8790', '--no-hotkeys', '--quit-after', '12.5', '--browser'])
        self.assertEqual((a.port, a.no_hotkeys, a.quit_after, a.browser), (8790, True, 12.5, True))

    def test_bad_port_is_rejected(self):
        with mock.patch('sys.stderr'), self.assertRaises(SystemExit):
            A.parse_args(['--port', 'x'])


class _Stub(BaseHTTPRequestHandler):
    body = b'{"rev": 0}'

    def do_GET(self):
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.end_headers()
        self.wfile.write(self.body)

    def log_message(self, *a):
        pass


def _serve(handler):
    srv = ThreadingHTTPServer(('127.0.0.1', 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


class PortTest(unittest.TestCase):
    def test_probe_recognises_rechner_only(self):
        srv = _serve(_Stub)
        other = _serve(type('Other', (_Stub,), {'body': b'{"x": 1}'}))
        try:
            self.assertTrue(A.probe(srv.server_address[1]))
            self.assertFalse(A.probe(other.server_address[1]))
        finally:
            for s in (srv, other):
                s.shutdown()
                s.server_close()
        with socket.socket() as s:
            s.bind(('127.0.0.1', 0))
            free = s.getsockname()[1]
        self.assertFalse(A.probe(free))

    def _blocked_port(self):
        s = socket.socket()
        s.bind(('127.0.0.1', 0))
        s.listen(1)
        self.addCleanup(s.close)
        return s.getsockname()[1]

    def test_strict_port_raises_when_taken_by_other(self):
        port = self._blocked_port()
        with mock.patch.object(A, 'probe', return_value=False), self.assertRaises(OSError):
            A.start_runtime(port, hotkeys=False, strict_port=True)

    def test_default_port_falls_back_to_free_port_and_serves(self):
        port = self._blocked_port()
        with mock.patch.object(A, 'probe', return_value=False):
            rt = A.start_runtime(port, hotkeys=False, strict_port=False)
        try:
            self.assertNotEqual(rt.port, port)
            c = http.client.HTTPConnection('127.0.0.1', rt.port, timeout=5)
            c.request('GET', '/state')
            r = c.getresponse()
            st = json.loads(r.read())
            self.assertEqual(r.status, 200)
            self.assertIn('build', st)
            self.assertIn('werkbank', st)
        finally:
            rt.stop()

    def test_running_rechner_is_reused(self):
        port = self._blocked_port()
        with mock.patch.object(A, 'probe', return_value=True):
            self.assertIsNone(A.start_runtime(port, hotkeys=False, strict_port=True))


class BuildProtectionTest(unittest.TestCase):
    """Schreibbare Dateien werden nicht in die Exe gepackt und beim Neubau gesichert."""

    def test_spec_excludes_writable_and_build_keeps_them(self):
        with open(os.path.join(ROOT, 'werkzeuge', 'RucksackRechner.spec'), encoding='utf-8') as f:
            spec = f.read()
        names = ('nie_verkaufen.json', 'werkbank.json', 'anbau_verboten.json', 'builds')
        for n in names:
            self.assertIn(f"'{n}'", spec.split('WRITABLE =')[1].split('\n')[0])
            self.assertIn(os.path.join('daten', n), build_exe.KEEP)
        self.assertIn('logs', build_exe.KEEP)
        self.assertIn("contents_directory='.'", spec)

    def test_save_and_restore_user_files(self):
        with tempfile.TemporaryDirectory() as d:
            app_dir, keep = os.path.join(d, 'app'), os.path.join(d, 'keep')
            os.makedirs(os.path.join(app_dir, 'daten'))
            with open(os.path.join(app_dir, 'daten', 'werkbank.json'), 'w', encoding='utf-8') as f:
                f.write('{"max": "Epic"}')
            with mock.patch.object(build_exe, 'APP_DIR', app_dir), mock.patch.object(build_exe, 'KEEP_DIR', keep):
                build_exe.save_user_files()
                self.assertFalse(os.path.exists(os.path.join(app_dir, 'daten', 'werkbank.json')))
                build_exe.restore_user_files()
            with open(os.path.join(app_dir, 'daten', 'werkbank.json'), encoding='utf-8') as f:
                self.assertEqual(json.load(f), {'max': 'Epic'})


if __name__ == '__main__':
    unittest.main()
