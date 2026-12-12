"""Starter der Windows-App: Server im selben Prozess, eigenes Fenster (pywebview/WebView2), sonst Standardbrowser.

Aufruf:  python -m rechner.app [--port N] [--browser] [--no-hotkeys] [--quit-after S]
Als Exe: RucksackRechner.exe (gebaut mit werkzeuge/build_exe.py). Die Exe liegt in einem onedir-Ordner, dessen
Inhaltsordner der Exe-Ordner selbst ist (PyInstaller contents_directory='.'). Dadurch zeigen die Pfade in model.py
und server.py (abgeleitet von __file__) ohne Aenderung auf <Exe-Ordner>/daten, <Exe-Ordner>/rechner/web und
<Exe-Ordner>/logs; Einstellungen und Logs liegen also dauerhaft neben der Exe, nicht in einem Temp-Ordner.

Der Optimierer startet Prozesse per multiprocessing (spawn): Der Einstieg ruft deshalb freeze_support() auf,
bevor er irgendetwas anderes importiert (werkzeuge/rucksack_start.py bzw. unten)."""
from __future__ import annotations

import argparse
import json
import logging
import multiprocessing
import os
import sys
import threading
import time
import urllib.request
import webbrowser

LOG = logging.getLogger('rechner.app')
TITLE = 'Rucksack-Rechner'
WINDOW_SIZE, WINDOW_MIN = (1280, 800), (1000, 640)
WINDOW_BG = '#111237'                  # Navy-Hintergrund des Spiels, damit beim Laden nichts weiss aufblitzt
IDLE_EXIT_S = 180                      # Browser-Modus: so lange ohne Abfrage der Seite -> App beendet sich
PROBE_TIMEOUT_S = 1.5


def app_root() -> str:
    """Ordner mit daten/ und rechner/web: in der Exe der Exe-Ordner (_MEIPASS), sonst der Projektordner."""
    if getattr(sys, 'frozen', False):
        return getattr(sys, '_MEIPASS', None) or os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def writable_root() -> str:
    """Ordner fuer schreibbare Dateien (Logs, Fenster-Speicher): in der Exe neben der Exe, sonst der Projektordner."""
    if getattr(sys, 'frozen', False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return app_root()


def check_paths(data_dir: str, web_dir: str) -> list:
    """Fehlende Pflicht-Dateien als Liste von Meldungen (leer = alles da)."""
    need = [os.path.join(data_dir, 'items.json'), os.path.join(data_dir, 'icons'), os.path.join(web_dir, 'plan.html')]
    return [f'fehlt: {p}' for p in need if not os.path.exists(p)]


def _quiet_streams():
    """Fensteranwendung ohne Konsole: sys.stdout/stderr sind None; Logging und print sollen nicht stolpern."""
    for name in ('stdout', 'stderr'):
        if getattr(sys, name) is None:
            setattr(sys, name, open(os.devnull, 'w', encoding='utf-8'))


def probe(port: int) -> bool:
    """True, wenn auf dem Port schon ein Rucksack-Rechner antwortet."""
    try:
        with urllib.request.urlopen(f'http://127.0.0.1:{port}/state', timeout=PROBE_TIMEOUT_S) as r:
            return r.status == 200 and 'rev' in json.loads(r.read().decode('utf-8'))
    except (OSError, ValueError):
        return False


class Runtime:
    """Server-Thread, Hotkeys und Auto-Modus; stop() raeumt alles ab."""

    def __init__(self, server_mod, app, srv, hotkeys: bool):
        self.S, self.app, self.srv = server_mod, app, srv
        self.hk = server_mod._hotkey(app) if hotkeys else None
        if hotkeys:
            server_mod._start_auto(app)
        self.last_poll = time.monotonic()
        orig = app.state

        def tracked():
            self.last_poll = time.monotonic()
            return orig()
        app.state = tracked                          # Instanz-Attribut: misst, ob die Seite noch abfragt
        self.thread = threading.Thread(target=srv.serve_forever, name='http', daemon=True)
        self.thread.start()

    @property
    def port(self) -> int:
        return self.srv.server_address[1]

    def stop(self):
        for hk in (self.hk, getattr(self.app, 'hk9', None), getattr(self.app, 'hk10', None)):
            if hk is not None:
                hk.stop()
        if self.app.auto is not None:
            self.app.auto.stop()
        self.srv.shutdown()
        self.srv.server_close()
        self.app.shutdown()
        LOG.info('App beendet')


def start_runtime(port: int, hotkeys: bool, strict_port: bool):
    """Server binden: gewuenschter Port, bei Belegung (ausser strict_port) ein freier. None, wenn ein anderer
    Rucksack-Rechner den Port schon bedient (dann zeigt das Fenster jenen)."""
    from rechner import server as S
    app = S.App()
    try:
        srv = S.make_server(app, port=port)
    except OSError as e:
        if probe(port):
            LOG.warning('Port %d: Rucksack-Rechner laeuft schon, Fenster zeigt ihn (%s)', port, e)
            return None
        if strict_port:
            raise
        LOG.warning('Port %d belegt (%s), nehme einen freien Port', port, e)
        srv = S.make_server(app, port=0)
    return Runtime(S, app, srv, hotkeys)


WEBVIEW_OFFLINE_ARGS = ('--disable-background-networking', '--disable-component-update', '--disable-sync',
                        '--disable-domain-reliability', '--no-first-run', '--no-pings',
                        '--disable-features=msSmartScreenProtection,msEdgeTranslate,msEdgeCollections')


WINDOW_FAIL = {'reason': ''}   # warum kein eigenes Fenster (fuer die Anzeige im Browser)
WEBVIEW2_HINT = ('Für das eigene Fenster die „Microsoft Edge WebView2 Runtime“ (Evergreen) von Microsoft installieren '
                 'und den Rechner neu starten. Im Browser funktioniert alles genauso.')


WEBVIEW2_GUID = '{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}'   # Evergreen-Runtime laut Microsoft-Doku


def webview2_version() -> str | None:
    """Installierte WebView2-Runtime (Version) aus der Registry oder None (nur Windows)."""
    try:
        import winreg
    except ImportError:
        return None
    keys = ((winreg.HKEY_LOCAL_MACHINE, rf'SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{WEBVIEW2_GUID}'),
            (winreg.HKEY_LOCAL_MACHINE, rf'SOFTWARE\Microsoft\EdgeUpdate\Clients\{WEBVIEW2_GUID}'),
            (winreg.HKEY_CURRENT_USER, rf'Software\Microsoft\EdgeUpdate\Clients\{WEBVIEW2_GUID}'))
    for root, path in keys:
        try:
            with winreg.OpenKey(root, path) as k:
                v = winreg.QueryValueEx(k, 'pv')[0]
                if v and v != '0.0.0.0':
                    return str(v)
        except OSError:
            continue
    return None


def open_window(url: str, storage: str) -> bool:
    """Natives Fenster (blockiert bis zum Schliessen). False, wenn pywebview/WebView2 nicht verfuegbar ist."""
    try:
        import webview
    except ImportError as e:
        LOG.warning('pywebview fehlt (%s), oeffne den Browser', e)
        WINDOW_FAIL['reason'] = f'Fensterbaustein fehlt ({e})'
        return False
    try:
        # Offline und still: WebView2 ohne Hintergrund-Netz (Updates, SmartScreen, Uebersetzen, Sync, Telemetrie-
        # Berichte). Die App braucht kein Internet; sie spricht nur mit dem eigenen Server auf 127.0.0.1.
        os.environ['WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS'] = ' '.join(WEBVIEW_OFFLINE_ARGS)
        webview.settings['ALLOW_DOWNLOADS'] = True   # Builds teilen: /builds/<id>.html mit Speichern-Dialog statt Abbruch
        win = webview.create_window(TITLE, url, width=WINDOW_SIZE[0], height=WINDOW_SIZE[1], min_size=WINDOW_MIN,
                                    background_color=WINDOW_BG, text_select=True)
        win.events.loaded += lambda: LOG.info('Fenster geladen: %s', url)
        os.makedirs(storage, exist_ok=True)
        webview.start(gui='edgechromium', private_mode=False, storage_path=storage)
    except Exception as e:  # WebView2-Laufzeit fehlt o. ae.: nicht abstuerzen, Browser nehmen
        LOG.warning('Eigenes Fenster nicht moeglich (%s: %s), oeffne den Browser', type(e).__name__, e)
        WINDOW_FAIL['reason'] = f'{type(e).__name__}: {e}'[:300]
        return False
    LOG.info('Fenster geschlossen')
    return True


def run_browser(url: str, rt, quit_after: float | None):
    """Browser oeffnen und laufen lassen, bis die Seite IDLE_EXIT_S lang nicht mehr abfragt (oder Strg+C)."""
    webbrowser.open(url)
    t0 = time.monotonic()
    try:
        while rt is not None:
            time.sleep(1.0)
            now = time.monotonic()
            if quit_after is not None and now - t0 >= quit_after:
                break
            if now - rt.last_poll > IDLE_EXIT_S:
                LOG.info('Seite seit %d s nicht mehr offen: beende', IDLE_EXIT_S)
                break
    except KeyboardInterrupt:
        pass


def _quit_timer(seconds: float):
    """Testhilfe --quit-after: Fenster nach S Sekunden schliessen."""
    def close():
        time.sleep(seconds)
        try:
            import webview
            for w in list(webview.windows):
                w.destroy()
        except Exception as e:  # nur Testhilfe; Fehler protokollieren
            LOG.warning('Fenster liess sich nicht schliessen: %s', e)
    threading.Thread(target=close, name='quit-after', daemon=True).start()


def parse_args(argv=None):
    p = argparse.ArgumentParser(prog='RucksackRechner', description=TITLE)
    p.add_argument('--port', type=int, default=None, help='Port (Standard 8765; belegt -> freier Port)')
    p.add_argument('--browser', action='store_true', help='im Standardbrowser statt im eigenen Fenster')
    p.add_argument('--no-hotkeys', action='store_true', help='F8/F9/F10 und Auto-Modus nicht aktivieren (Tests)')
    p.add_argument('--quit-after', type=float, default=None, help='nach S Sekunden beenden (Tests)')
    p.add_argument('--headless', action='store_true',
                   help='ohne Fenster und Browser, nur der Rechner (Tests; stiehlt dem Spiel nicht den Fokus)')
    return p.parse_args(argv)


def prepare_game_data(ask: bool) -> bool:
    """Spieldaten vor dem Laden des Modells prüfen und bei Bedarf aus dem Spiel auslesen (rechner/spielstart.py).
    False: Ohne Spieldaten kann die App nicht starten (Meldung wurde gezeigt)."""
    from rechner import spielstart
    root = app_root()
    data_dir = os.path.join(root, 'daten')
    res = spielstart.ensure(data_dir, os.path.join(data_dir, 'spiel'), ask=ask)
    LOG.info('Spieldaten: %s (%s) %s', res.action, res.game_root, res.message)
    if not res.ok:
        spielstart._message_box(spielstart.fail_text(res), error=True)
    return res.ok


def main(argv=None):
    _quiet_streams()
    args = parse_args(argv)
    from rechner import logsetup
    logsetup.setup()
    if not prepare_game_data(ask=not args.headless):
        return
    from rechner import model as M
    from rechner import server as S
    LOG.info('Start: Programmordner %s, Daten %s, Web %s, frozen=%s', app_root(), M.DATA_DIR, S.WEB_DIR,
             bool(getattr(sys, 'frozen', False)))
    for msg in check_paths(M.GAME_DIR, S.WEB_DIR):
        LOG.error('Pfad: %s', msg)
    port = args.port if args.port is not None else S.PORT
    rt = start_runtime(port, hotkeys=not args.no_hotkeys, strict_port=args.port is not None)
    url = f'http://127.0.0.1:{rt.port if rt else port}/'
    LOG.info('Rucksack-Rechner laeuft auf %s', url)
    try:
        if args.headless:
            time.sleep(args.quit_after if args.quit_after is not None else 3600)
            return
        if args.quit_after is not None and not args.browser:
            _quit_timer(args.quit_after)
        if args.browser or not open_window(url, os.path.join(writable_root(), 'logs', 'webview')):
            if rt is not None and not args.browser:      # im Browser klar sagen, warum kein eigenes Fenster
                wv = webview2_version()
                why = WINDOW_FAIL['reason'] or 'unbekannt'
                why = f'{why} · WebView2 ' + (f'installiert ({wv})' if wv else 'NICHT installiert')
                LOG.warning('Browser statt Fenster: %s', why)
                rt.app.window_note = dict(reason=why, fix=WEBVIEW2_HINT)
            run_browser(url, rt, args.quit_after)
    finally:
        if rt is not None:
            rt.stop()


if __name__ == '__main__':
    multiprocessing.freeze_support()
    main()
