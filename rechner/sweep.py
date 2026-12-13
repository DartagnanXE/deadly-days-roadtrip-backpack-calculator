"""Lager auf Knopfdruck selbst durchscrollen und scannen (Windows).

Ablauf: Spielfenster aufnehmen und Feld erkennen -> Maus ueber die Lagerspalte -> mit dem Mausrad ganz
nach oben -> schrittweise nach unten, nach jedem Schritt warten, bis das Bild steht, Lager erkennen und
zusammensetzen -> bis die Bildlaufleiste unten ist -> Maus zurueck an die alte Stelle.

Sicherheit: nur wenn das Spiel das aktive Fenster ist; Abbruch, sobald der Mauszeiger von Hand bewegt
wird oder das Spiel den Fokus verliert; hoechstens MAX_STEPS Schritte und MAX_SECONDS Sekunden.
Der Listen-Versatz zwischen zwei Bildern wird aus dem Bildinhalt gemessen (Stitcher), die Bildlaufleiste
dient nur als Grobschaetzung; daraus wird auch die Schrittweite (Pixel je Mausrad-Raste) nachgefuehrt.
"""
from __future__ import annotations

import ctypes
import logging
import sys
import time
from ctypes import wintypes

from . import detect_grid, detect_stash, lager_count
from . import detect_items as DI
from . import stash_merge as SM

LOG = logging.getLogger('rechner.sweep')
WHEEL_DELTA = 120
TOP_NOTCHES = 60              # je Versuch nach oben drehen (32 px je Raste gemessen)
MAX_STEPS, MAX_SECONDS = 40, 60.0
SETTLE_S, SETTLE_MAX_S = 0.15, 1.5   # nach dem Drehen warten, bis die Leiste zweimal gleich steht
OVERLAP_CELLS = SM.MIN_OVERLAP + 0.5  # Schritt so waehlen, dass Nachbarbilder sicher lueckenlos sind
STEP_SAFETY = 1.25            # Sicherheitsabstand auf die gemessene Raste, damit Nachbarbilder sicher ueberlappen
CURSOR_TOL = 4                # px: weicht der Zeiger mehr ab, hat der Spieler die Maus bewegt
STASH_SLACK = 1               # so viele Lager-Items darf die Kopfzeile mehr zaehlen als sichtbar (Rand angeschnitten)
DROP_LEFT = 5.7               # Zellen links vom Rucksack-Raster: freies Holz im Lager (gemessen x=322 bei Raster x0=700)
HOVER_GAP = 0.3               # Zellen links der Leiste: freies Holz (gemessen: x=322 bei Leiste x=342)

_ON_WINDOWS = sys.platform == 'win32'
if _ON_WINDOWS:
    _u32 = ctypes.windll.user32



class Aborted(Exception):
    """Durchlauf abgebrochen (Maus bewegt, Fokus weg, Zeit um)."""


def _wheel(notches: int):
    """Mausrad drehen: positiv = nach oben, negativ = nach unten. mouse_event statt SendInput: das Spiel
    nimmt so erzeugte Eingaben an (gemessen 10.12.2026: SendInput-Klicks kamen nicht an)."""
    step = WHEEL_DELTA if notches > 0 else -WHEEL_DELTA
    for _ in range(abs(notches)):
        _u32.mouse_event(0x0800, 0, 0, ctypes.c_ulong(step).value, 0)
        time.sleep(0.03)


def _place(x: int, y: int):
    """Zeiger setzen und kurz wackeln, damit das Spiel eine echte Bewegung (Hover) sieht."""
    _u32.SetCursorPos(x, y)
    for _ in range(2):
        _u32.mouse_event(0x1, 1, 0, 0, 0)
        time.sleep(0.03)
        _u32.mouse_event(0x1, ctypes.c_ulong(-1).value, 0, 0, 0)
        time.sleep(0.03)


def _cursor() -> tuple[int, int]:
    pt = wintypes.POINT()
    _u32.GetCursorPos(ctypes.byref(pt))
    return pt.x, pt.y


class Sweep:
    """capture() -> (Bild, Grund) wie autocap.capture; game_hwnd() -> Fenster oder None;
    to_screen(x, y) -> Bildschirmpunkt zu einem Punkt im aufgenommenen Bild (autocap.to_screen, Skalier-Modus)."""

    def __init__(self, capture, game_hwnd, to_screen, status=lambda text: None, stopped=lambda: False):
        self.capture, self.game_hwnd, self.to_screen, self.status = capture, game_hwnd, to_screen, status
        self.stopped = stopped
        self.index, self.temps = DI.load_templates()
        self.last_a = None
        self.frames = []

    def _check(self, hwnd, want, t0):
        if self.stopped():
            raise Aborted('Gestoppt')
        if _u32.GetForegroundWindow() != hwnd:
            from . import mouse
            if not mouse.refocus(hwnd):                    # 2 Versuche in Folge, danach Abbruch
                raise Aborted('Spiel hat den Fokus verloren (2 Versuche)')
            mouse.place(*want)                             # Maus wieder dorthin, wo der Durchlauf sie erwartet
        cx, cy = _cursor()
        if abs(cx - want[0]) > CURSOR_TOL or abs(cy - want[1]) > CURSOR_TOL:
            raise Aborted(f'Maus wurde bewegt (erwartet {tuple(want)}, ist {(cx, cy)})')
        if time.monotonic() - t0 > MAX_SECONDS:
            raise Aborted('Zeit abgelaufen')

    def _frame(self, pitch, panel):
        img, why = self.capture()
        if img is None:
            raise Aborted(why)
        a = detect_grid.to_array(img)
        self.last_a = a
        self.frames.append(img)
        return detect_stash.detect(a, pitch, panel, self.index, self.temps)

    def _settled(self, pitch, panel, hwnd, want, t0):
        """Nach dem Drehen: Bilder holen, bis die Griffposition zweimal gleich ist."""
        last, t_end = None, time.monotonic() + SETTLE_MAX_S
        while True:
            time.sleep(SETTLE_S)
            self._check(hwnd, want, t0)
            sv = self._frame(pitch, panel)
            pos = sv['scroll']['thumb'] if sv else None
            if (pos is not None and pos == last) or time.monotonic() > t_end:
                return sv
            last = pos

    @staticmethod
    def _missing(res) -> int:
        """Wie viele Lager-Items die Kopfzeile mehr zaehlt, als sichtbar erkannt wurden."""
        lc = res.get('lager_count')
        return max(0, lc[0] - len(res.get('stash') or [])) if lc else 0

    def _hidden_by_cursor(self, res) -> bool:
        """Keine Bildlaufleiste, aber das Spiel zaehlt mehr Lager-Items als sichtbar: meist haengt ein Item am
        Zeiger und verdeckt den Lagerrand (live 12.12.: Erste-Hilfe-Kasten nach gescheiterter Aufwertung, F8 las
        8 von 28 und meldete „lueckenlos“). Dann das Item im Lager ablegen (Klick auf die Lagerflaeche, wie beim
        Einlagern) und True zurueckgeben (neu lesen)."""
        if self._missing(res) <= STASH_SLACK:
            return False
        if self.stopped():                                 # F10 gilt sofort, auch hier
            raise Aborted('Gestoppt')
        hwnd = self.game_hwnd()
        if hwnd is None or _u32.GetForegroundWindow() != hwnd:   # nur ins Spiel klicken, nie woandershin
            raise Aborted('Lager nicht lesbar und Spiel nicht im Vordergrund – Item am Zeiger selbst ablegen, dann F8')
        from . import mouse
        g = res['grid']
        x, y = self.to_screen(g['x0'] - DROP_LEFT * g['pitch'], g['y0'] + 6 * g['pitch'])
        LOG.warning('Lager: %d Items mehr gezaehlt als sichtbar, keine Leiste – lege moegliches Item am Zeiger ab',
                    self._missing(res))
        mouse.place(x, y)
        if self.stopped() or _u32.GetForegroundWindow() != hwnd:   # waehrend der Mausbewegung kann F10 kommen
            raise Aborted('Gestoppt, bevor geklickt wurde')
        mouse.hold('left', 0.08)
        time.sleep(0.4)
        return True

    def run(self) -> tuple[dict, dict]:
        """Rueckgabe (Erkennung des Feldes, zusammengesetztes Lager). Aborted bei Abbruch."""
        if not _ON_WINDOWS:
            raise Aborted('nur unter Windows')
        hwnd = self.game_hwnd()
        if hwnd is None:
            raise Aborted('Spiel nicht gefunden')
        if _u32.GetForegroundWindow() != hwnd:
            from . import mouse                            # Spiel selbst nach vorn holen (z. B. Knopf auf der Seite)
            if not mouse.refocus(hwnd):
                raise Aborted('Spiel laesst sich nicht nach vorn holen – drück F8 im Spiel')
        img, why = self.capture()
        if img is None:
            raise Aborted(why)
        res = DI.detect(img)
        if res is None:
            from .phase import no_inventory_reason
            raise Aborted(no_inventory_reason(img))
        view = res.get('stash_view')
        if view is None and self._hidden_by_cursor(res):   # Leiste verdeckt? Item am Zeiger ablegen, neu lesen
            img, why = self.capture()
            res = DI.detect(img) if img is not None else None
            if res is None:
                raise Aborted(why or 'Inventar nach dem Ablegen nicht sichtbar')
            view = res.get('stash_view')
            if view is None and (self._missing(res) > STASH_SLACK or not res.get('lager_count')):
                lc = res.get('lager_count') or ('?',)
                raise Aborted(f'Lager nicht lesbar: Spiel zeigt {lc[0]}, erkannt {len(res.get("stash") or [])} – '
                              'hängt ein Item am Mauszeiger oder verdeckt etwas die Lagerleiste?')
        if view is None:                                   # keine Leiste: alles ist schon sichtbar
            return res, SM.merge(None, res)
        a = detect_grid.to_array(img)
        panel, pitch = detect_grid.stash_panel_right(a), res['grid']['pitch']
        sb = detect_stash.scrollbar(a, panel)
        # freie Holzflaeche links neben der Leiste: dort liegt kein Item, also keine Beschreibung, die die Leiste verdeckt
        want = self.to_screen(sb['x0'] - int(HOVER_GAP * pitch), (sb['track'][0] + sb['track'][1]) // 2)
        home = _cursor()
        t0 = time.monotonic()
        _place(*want)
        time.sleep(0.05)
        placed = _cursor()                                 # manche Spiele versetzen den Zeiger leicht
        LOG.info('F8-Durchlauf: Maus auf %s (war %s), Zeiger meldet %s', want, home, placed)
        if abs(placed[0] - want[0]) > 40 or abs(placed[1] - want[1]) > 40:
            raise Aborted(f'Spiel laesst die Maus nicht setzen (Zeiger bei {placed})')
        want = placed
        try:
            self.status('Lager: nach oben scrollen …')
            sv = None
            for _ in range(4):                             # so lange hoch, bis der Griff oben anliegt
                _wheel(TOP_NOTCHES)
                sv = self._settled(pitch, panel, hwnd, want, t0)
                if sv is not None and sv['scroll']['thumb'][0] <= sv['scroll']['track'][0] + 2:
                    break
            else:
                raise Aborted('Lager laesst sich nicht ganz nach oben scrollen')
            state, stitch, step, moved, bar_notch = None, Stitcher(pitch), 1, 0, None
            for i in range(MAX_STEPS):
                if sv is None:
                    raise Aborted('Lagerleiste nicht erkannt')
                before = sv['scroll']['offset']
                state = stitch.add(self.last_a, sv, moved)
                LOG.info('Schritt %d: Griff %s, Versatz %.0f (Leiste %.0f, %s), %d sichtbar, %d gesamt', i + 1,
                         sv['scroll']['thumb'], stitch.offset, before, 'gemessen' if stitch.measured else 'geschaetzt',
                         len(sv['items']), len(state['items']))
                self.status(f'Lager: Schritt {i + 1}, {len(state["items"])} Items erkannt …')
                if sv['scroll']['thumb'][1] >= sv['scroll']['track'][1] - 2:
                    break                                  # unten angekommen
                per_notch = stitch.per_notch or bar_notch  # Leiste nur, solange kein Bildabgleich gelang
                if per_notch:
                    step = _step(sv, pitch, per_notch)
                    LOG.info('Mausrad: %.1f px je Raste, Schritt %d Rasten', per_notch, step)
                _wheel(-step)
                moved = step
                sv = self._settled(pitch, panel, hwnd, want, t0)
                if sv is not None and bar_notch is None and sv['scroll']['offset'] > before:
                    bar_notch = (sv['scroll']['offset'] - before) / step
            else:
                raise Aborted('zu viele Schritte')
            _save_frames(self.frames)
            if SM.complete(state):                         # lueckenlos: wahre Anzahl bekannt -> Ziffern lernen
                n = lager_count.learn(self.last_a, len(state['items']))
                if n:
                    LOG.info('Lager-Kopf: %d neue Ziffern gelernt (Anzahl %d)', n, len(state['items']))
                state['game_count'] = lager_count.read(self.last_a)
            return res, state
        finally:
            if _cursor() == want:                         # nur zuruecksetzen, wenn der Spieler die Maus nicht hat
                _u32.SetCursorPos(*home)


def _save_frames(frames: list):
    """Bilder des letzten Durchlaufs (nur Spielfenster) nach analyse/auto/sweep_XX.png, zur Fehlersuche."""
    import os
    from .auto import SAVE_DIR
    os.makedirs(SAVE_DIR, exist_ok=True)
    for f in os.listdir(SAVE_DIR):
        if f.startswith('sweep_') and f.endswith('.png'):
            os.remove(os.path.join(SAVE_DIR, f))
    for i, img in enumerate(frames):
        img.save(os.path.join(SAVE_DIR, f'sweep_{i:02d}.png'))


class Stitcher:
    """Bilder eines Durchlaufs zum Lager zusammensetzen (ohne Maus, auch offline nutzbar). Der Listen-Versatz je
    Bildpaar kommt aus dem Bildinhalt (detect_stash.list_shift), die Leiste nur als Grobschaetzung: live 11.12.2026
    (Lager 40) schaetzte sie 21 Rasten auf 604 statt 672 px und eine Raste auf 24 statt 32 px -> Neustart, 9 Items."""

    def __init__(self, pitch: float):
        self.pitch, self.state = pitch, None
        self.per_notch = None        # px je Raste, groesster gemessener Wert (Raste schwankt, gemessen 30-32 px)
        self.offset, self.measured = 0.0, False
        self._prev = None            # (Merkmale, Leisten-Versatz, Versatz) des vorigen Bildes
        self._ratio = None           # gemessener / Leisten-Versatz: fuer Listenlaenge und fehlgeschlagenen Abgleich

    def add(self, a, sv: dict, notches: int = 0) -> dict:
        """Ein Bild (Array + detect_stash.detect) dazunehmen; notches = Rasten seit dem vorigen Bild."""
        sb = sv['scroll']
        if sb.get('no_bar'):                             # keine Leiste: nichts zu verschieben, wie bisher
            self.state = SM.merge(self.state, {'stash': sv['items'], 'stash_view': _view(sv, self.pitch)})
            return self.state
        feat, raw = detect_stash.list_features(a, sb, self.pitch), float(sb['offset'])
        if self._prev is None:
            off, measured = raw, sb['thumb'][0] <= sb['track'][0] + 2   # ganz oben: Versatz genau 0
        else:
            pfeat, praw, poff = self._prev
            d = detect_stash.list_shift(pfeat, feat, raw - praw, self.pitch)
            measured = d is not None
            if d is None:
                d = (raw - praw) * (self._ratio or 1.0)
                LOG.info('Bildabgleich ohne eindeutigen Treffer: Versatz aus der Leiste geschaetzt (%+.0f px)', d)
            elif notches > 0 and d > 0:
                self.per_notch = max(self.per_notch or 0.0, d / notches)
            off = poff + d
        if measured and raw > 4 * self.pitch:
            self._ratio = max(0.8, min(1.25, off / raw))
        end = sb['thumb'][1] >= sb['track'][1] - 2
        view = {**_view(sv, self.pitch), 'offset': round(off, 1), 'measured': measured, 'end': end,
                'scale': self._ratio or 1.0}
        items = [{**e, 'list_y': round(e['list_y'] + off - raw, 1)} for e in sv['items']]
        self.state = SM.merge(self.state, {'stash': items, 'stash_view': view})
        if not measured:                                 # geschaetzt: merge richtet an bekannten Items aus
            off = float(self.state.get('offset', off))
        self._prev, self.offset, self.measured = (feat, raw, off), off, measured
        return self.state


def _step(sv: dict, pitch: float, per_notch: float) -> int:
    """Rasten je Schritt: Nachbarbilder ueberlappen sicher um OVERLAP_CELLS (Bildabgleich und Lueckenlosigkeit)."""
    room = sv['scroll']['track'][1] - sv['scroll']['track'][0] - OVERLAP_CELLS * pitch
    return max(1, int(room // (per_notch * STEP_SAFETY)))


def _view(sv: dict, pitch: float) -> dict:
    sb = sv['scroll']
    return {'offset': round(sb['offset'], 1), 'height': sb['track'][1] - sb['track'][0],
            'thumb': sb['thumb'][1] - sb['thumb'][0], 'pitch': pitch}
