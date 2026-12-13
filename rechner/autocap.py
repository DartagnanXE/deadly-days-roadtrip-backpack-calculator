"""Sichere Aufnahme nur des Spielfensters (Windows, nur Standard-Bibliothek + mss).

Schutz vor fremden Inhalten:
- Erster Weg: Windows liefert das Bild des Spielfensters selbst (PrintWindow mit PW_RENDERFULLCONTENT).
  Fenster, die darueber liegen (Chat, Benachrichtigung, Taskleiste), sind darin gar nicht enthalten, und das
  Spielbild darunter ist vollstaendig. Nicht entfernbar: Overlays, die sich ins Spiel einklinken und in dessen
  eigenes Bild zeichnen (z. B. Discord-/Steam-Ingame-Overlay).
- Rueckfall, wenn das Fensterbild leer bleibt: nur das Rechteck des Spielfensters (Prozess
  DDSurvivors-Win64-Shipping.exe) vom Bildschirm, nie der ganze Monitor. Ist das Spiel minimiert oder nicht
  gestartet, gibt es kein Bild.
- Im Rueckfall wird jedes sichtbare Fenster, das in der Fensterreihenfolge ueber dem Spiel liegt und es ueberlappt
  (Chat, Benachrichtigung, Taskleiste), wird im Bild geschwaerzt, bevor irgendetwas damit passiert.
  Ist mehr als MAX_COVERED verdeckt, wird gar kein Bild geliefert.
- Bilder bleiben im Speicher; gespeichert wird nur ausserhalb dieses Moduls (server.py: nur bei erkanntem
  Inventar mit Aenderung, hoechstens KEEP_FILES Dateien).
"""
from __future__ import annotations

import ctypes
import logging
import os
import sys
from ctypes import wintypes
from dataclasses import dataclass

import numpy as np
from PIL import Image

from . import anpassung, bericht

LOG = logging.getLogger('rechner.autocap')
GAME_EXE = 'ddsurvivors-win64-shipping.exe'
MAX_COVERED = 0.5
GW_HWNDPREV = 3
DWMWA_CLOAKED = 14
WS_EX_TRANSPARENT = 0x20
GWL_EXSTYLE = -20
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
PW_CLIENTONLY_FULL = 0x1 | 0x2     # PrintWindow: nur Clientbereich, auch DirectX-/Flip-Inhalte (ab Windows 8.1)
WINDOW_MIN_STD = 1.0               # Fensterbild mit kleinerer Streuung gilt als leer (schwarz) -> Rueckfall

REF_W, REF_H = 1920, 1080          # Referenz: alle Erkennungs-Schwellen und Pixelwerte sind hier gemessen
SCALE_MODES = ('aus', 'auto')      # Skalier-Modus: aus = Bild wie aufgenommen, auto = auf die Referenz umrechnen
ASPECT_TOL = 0.01                  # relative Abweichung vom 16:9, die noch als 16:9 gilt (1366x768: 0,05 %)
BAR_MAX = 12.0                     # mittlerer Grauwert, bis zu dem der Rand neben dem 16:9-Ausschnitt als Balken gilt

_ON_WINDOWS = sys.platform == 'win32'
if _ON_WINDOWS:
    _u32, _k32 = ctypes.windll.user32, ctypes.windll.kernel32
    try:
        _dwm = ctypes.windll.dwmapi
    except OSError:  # pragma: no cover - dwmapi fehlt nur auf sehr alten Systemen
        _dwm = None
    try:  # echte Pixel-Koordinaten (Skalierung), sonst stimmen Fensterrechtecke nicht
        if not _u32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):
            LOG.info('DPI-Modus war schon gesetzt (Fehler %s)', _k32.GetLastError())
    except (AttributeError, OSError) as e:
        LOG.warning('DPI-Modus nicht setzbar (%s): Fensterrechtecke koennen bei Windows-Skalierung abweichen', e)
    _u32.GetWindowLongW.restype = ctypes.c_long
    _ENUM = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)


def _exe_of(hwnd) -> str:
    pid = wintypes.DWORD()
    _u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    h = _k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
    if not h:
        return ''
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = wintypes.DWORD(len(buf))
        if not _k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            return ''
        return os.path.basename(buf.value).lower()
    finally:
        _k32.CloseHandle(h)


def find_game() -> int | None:
    """Sichtbares Hauptfenster des Spiels oder None."""
    found = []

    def cb(hwnd, _):
        if _u32.IsWindowVisible(hwnd) and _u32.GetWindowTextLengthW(hwnd) > 0 and _exe_of(hwnd) == GAME_EXE:
            found.append(hwnd)
            return False
        return True
    _u32.EnumWindows(_ENUM(cb), 0)
    return found[0] if found else None


def _client_rect(hwnd) -> tuple[int, int, int, int]:
    r = wintypes.RECT()
    _u32.GetClientRect(hwnd, ctypes.byref(r))
    pt = wintypes.POINT(0, 0)
    _u32.ClientToScreen(hwnd, ctypes.byref(pt))
    return pt.x, pt.y, pt.x + r.right, pt.y + r.bottom


class _MONITORINFO(ctypes.Structure):
    _fields_ = [('cbSize', wintypes.DWORD), ('rcMonitor', wintypes.RECT), ('rcWork', wintypes.RECT),
                ('dwFlags', wintypes.DWORD)]


MONITOR_DEFAULTTONEAREST = 2


def window_info(hwnd=None) -> dict | None:
    """Fenster des Spiels fuer die Diagnose: Clientgroesse, Monitor, Windows-Skalierung, Fenstermodus. None ohne Spiel."""
    if not _ON_WINDOWS:
        return None
    hwnd = hwnd if hwnd is not None else find_game()
    if hwnd is None:
        return None
    x0, y0, x1, y1 = _client_rect(hwnd)
    out = dict(client=(x1 - x0, y1 - y0), minimized=bool(_u32.IsIconic(hwnd)))
    try:
        mon = _u32.MonitorFromWindow(hwnd, MONITOR_DEFAULTTONEAREST)
        mi = _MONITORINFO()
        mi.cbSize = ctypes.sizeof(_MONITORINFO)
        if _u32.GetMonitorInfoW(mon, ctypes.byref(mi)):
            m = mi.rcMonitor
            out['monitor'] = (m.right - m.left, m.bottom - m.top)
            full = (x0, y0, x1, y1) == (m.left, m.top, m.right, m.bottom)
            out['mode'] = 'Vollbild / Fenster-Vollbild' if full else 'Fenster'
    except (AttributeError, OSError) as e:  # aeltere Windows-Versionen: ohne Monitorangabe weiter
        LOG.debug('Monitorabfrage nicht moeglich: %s', e)
    try:
        _u32.GetThreadDpiAwarenessContext.restype = ctypes.c_void_p
        _u32.GetAwarenessFromDpiAwarenessContext.argtypes = [ctypes.c_void_p]
        dpi = _u32.GetDpiForWindow(hwnd)
        out['dpi_scale'] = round(dpi / 96 * 100) if dpi else None
        out['dpi_aware'] = int(_u32.GetAwarenessFromDpiAwarenessContext(_u32.GetThreadDpiAwarenessContext()))
    except (AttributeError, OSError) as e:
        LOG.debug('DPI-Abfrage nicht moeglich: %s', e)
    return out


def _cloaked(hwnd) -> bool:
    if _dwm is None:
        return False
    val = ctypes.c_int(0)
    res = _dwm.DwmGetWindowAttribute(hwnd, DWMWA_CLOAKED, ctypes.byref(val), ctypes.sizeof(val))
    return res == 0 and val.value != 0


def occluders(hwnd, rect) -> list[tuple[int, int, int, int]]:
    """Rechtecke (Bildschirm) aller sichtbaren Fenster ueber dem Spiel, die es ueberlappen."""
    out = []
    x0, y0, x1, y1 = rect
    h = _u32.GetWindow(hwnd, GW_HWNDPREV)
    while h:
        if (_u32.IsWindowVisible(h) and not _u32.IsIconic(h) and not _cloaked(h)
                and not (_u32.GetWindowLongW(h, GWL_EXSTYLE) & WS_EX_TRANSPARENT)):
            r = wintypes.RECT()
            _u32.GetWindowRect(h, ctypes.byref(r))
            ix0, iy0, ix1, iy1 = max(x0, r.left), max(y0, r.top), min(x1, r.right), min(y1, r.bottom)
            if ix1 > ix0 and iy1 > iy0:
                out.append((ix0, iy0, ix1, iy1))
        h = _u32.GetWindow(h, GW_HWNDPREV)
    return out


def blackout(img: np.ndarray, rect, covers) -> float:
    """Verdeckte Bereiche schwaerzen (in place). Rueckgabe: verdeckter Anteil des Spielbilds."""
    x0, y0 = rect[0], rect[1]
    mask = np.zeros(img.shape[:2], bool)
    for cx0, cy0, cx1, cy1 in covers:
        mask[max(0, cy0 - y0):max(0, cy1 - y0), max(0, cx0 - x0):max(0, cx1 - x0)] = True
    img[mask] = 0
    return float(mask.mean()) if mask.size else 1.0


def capture() -> tuple[Image.Image | None, str]:
    """Bild nur des Spielfensters (Fensterbild, Rueckfall: Bildschirm mit geschwaerzten Fremdfenstern)."""
    return _capture()[:2]


def capture_for_report() -> tuple[Image.Image | None, str, Image.Image | None, bool]:
    """(Bild, Hinweis, unveraendertes Bild derselben Aufnahme, direkt vom Spielfenster?). Nur direkte Bilder duerfen in
    den teilbaren Bericht: Beim Rueckfall ueber den Bildschirm koennten Einblendungen fremder Programme dabei sein."""
    img, why, arr, direct = _capture()
    return img, why, None if arr is None else Image.fromarray(arr), direct


def screen_used() -> bool:
    """Kam seit dem Start eine Aufnahme ueber den Bildschirm statt direkt vom Spielfenster?"""
    return _STATE['screen']


def _capture() -> tuple[Image.Image | None, str, np.ndarray | None, bool]:
    if not _ON_WINDOWS:
        return None, 'kein Windows', None, False
    _STATE['raw'] = None                                 # scheitert die Aufnahme, gilt kein aelteres Bild als aktuell
    hwnd = find_game()
    if hwnd is None:
        return None, 'Spiel nicht gefunden', None, False
    if _u32.IsIconic(hwnd):
        return None, 'Spiel minimiert', None, False
    rect = _client_rect(hwnd)
    if rect[2] - rect[0] < 200 or rect[3] - rect[1] < 200:
        return None, 'Spielfenster zu klein', None, False
    arr = grab_window(hwnd, rect[2] - rect[0], rect[3] - rect[1])
    why, direct = 'ok', arr is not None
    if arr is None:                                    # Rueckfall: Bildschirmausschnitt, Fremdfenster schwaerzen
        arr, why = _grab_screen(hwnd, rect)
        if arr is None:
            return None, why, None, False
        _STATE['screen'] = True
    w, h = rect[2] - rect[0], rect[3] - rect[1]
    box, colors, stop = ADAPT.measure_run(arr, crop_16_9(w, h))    # Groesse, Lage und Farben an der Landmarke messen
    t = Transform(w, h, rect[0], rect[1], _STATE['mode'], box)
    _STATE.update(size=(t.w, t.h), bars=bars(arr, crop_16_9(t.w, t.h)), raw=arr)
    img = t.to_ref(Image.fromarray(colors.apply(arr)))
    if direct:
        bericht.SHOTS.note(img, stop or why)             # die letzten Aufnahmen fuer „Problem melden“ (nur im Speicher)
    if stop:                                             # nur im F9-Lauf: mit diesem Bild nicht weitermachen
        LOG.warning('F9: %s', stop)
        return None, stop, arr, direct
    return img, why, arr, direct


def _grab_screen(hwnd, rect) -> tuple[np.ndarray | None, str]:
    """Bildschirmausschnitt des Spielfensters mit geschwaerzten Fremdfenstern; (None, Grund) bei zu viel Deckung."""
    before = occluders(hwnd, rect)
    from . import capture as cap                       # mss erst hier laden (nur Windows)
    arr = np.array(cap.grab_region(rect))
    covers = list(dict.fromkeys(before + occluders(hwnd, rect)))      # auch, was waehrend der Aufnahme aufgeht
    covered = blackout(arr, rect, covers)
    if covered > MAX_COVERED:
        return None, f'Spiel zu {covered:.0%} verdeckt'
    return arr, 'ok' if not covers else f'{len(covers)} Fenster geschwaerzt'


class _BIH(ctypes.Structure):
    _fields_ = [('biSize', wintypes.DWORD), ('biWidth', ctypes.c_long), ('biHeight', ctypes.c_long),
                ('biPlanes', wintypes.WORD), ('biBitCount', wintypes.WORD), ('biCompression', wintypes.DWORD),
                ('biSizeImage', wintypes.DWORD), ('biXPelsPerMeter', ctypes.c_long),
                ('biYPelsPerMeter', ctypes.c_long), ('biClrUsed', wintypes.DWORD), ('biClrImportant', wintypes.DWORD)]


def grab_window(hwnd, w: int, h: int) -> np.ndarray | None:
    """Bild nur des Spielfensters (RGB, h x w) direkt von Windows, ohne darueberliegende Fenster.

    None, wenn Windows kein brauchbares Bild liefert (Aufruf scheitert oder Bild ist leer/schwarz)."""
    if not _ON_WINDOWS:
        return None
    g32 = ctypes.windll.gdi32
    hdc = _u32.GetDC(hwnd)
    if not hdc:
        return None
    mdc = g32.CreateCompatibleDC(hdc)
    bmp = g32.CreateCompatibleBitmap(hdc, w, h)
    try:
        if not (mdc and bmp):
            return None
        old = g32.SelectObject(mdc, bmp)
        ok = _u32.PrintWindow(hwnd, mdc, PW_CLIENTONLY_FULL)
        g32.SelectObject(mdc, old)
        if not ok:
            return None
        bih = _BIH(ctypes.sizeof(_BIH), w, -h, 1, 32, 0, 0, 0, 0, 0, 0)   # oben-nach-unten, BGRX
        buf = np.empty((h, w, 4), np.uint8)                                 # direkt hinein, ohne Kopie
        if g32.GetDIBits(mdc, bmp, 0, h, buf.ctypes.data_as(ctypes.c_void_p), ctypes.byref(bih), 0) != h:
            return None
    finally:
        if bmp:
            g32.DeleteObject(bmp)
        if mdc:
            g32.DeleteDC(mdc)
        _u32.ReleaseDC(hwnd, hdc)
    return window_pixels(buf, w, h)


def window_pixels(raw, w: int, h: int) -> np.ndarray | None:
    """BGRX-Daten (bytes oder Array) -> RGB-Array; None, wenn das Bild leer ist (z. B. schwarzes Fensterbild).

    Leer-Pruefung auf jedem 8. Pixel: die volle Streuung ueber 2 Mio. Pixel kostet je Aufnahme ~25 ms."""
    bgrx = np.frombuffer(raw, np.uint8).reshape(h, w, 4) if isinstance(raw, bytes) else raw
    if float(bgrx[::8, ::8, :3].std()) < WINDOW_MIN_STD:
        return None
    return np.ascontiguousarray(bgrx[:, :, 2::-1])


def game_origin() -> tuple[int, int]:
    """Bildschirmposition der linken oberen Ecke des Spielbilds (fuer Mausbewegungen)."""
    hwnd = find_game()
    if hwnd is None:
        raise OSError('Spiel nicht gefunden')
    r = _client_rect(hwnd)
    return r[0], r[1]


# ---------- Skalier-Modus: die einzige Stelle, an der Spielbild und Bildschirm umgerechnet werden ----------
def crop_16_9(w: int, h: int) -> tuple[int, int, int, int]:
    """Groesster mittiger 16:9-Ausschnitt (x, y, Breite, Hoehe) im Clientbereich w x h."""
    ratio = w / h
    if abs(ratio / (16 / 9) - 1) <= ASPECT_TOL:
        return 0, 0, w, h
    if ratio > 16 / 9:                                   # breiter (21:9): Raender links/rechts
        cw = round(h * 16 / 9)
        return (w - cw) // 2, 0, cw, h
    ch = round(w * 9 / 16)                               # hoeher (16:10): Raender oben/unten
    return 0, (h - ch) // 2, w, ch


def aspect_name(w: int, h: int) -> str:
    """'16:9', '16:10', '21:9' oder 'B:H' (gerundet) fuer die Anzeige."""
    r = w / h
    for name, val in (('16:9', 16 / 9), ('16:10', 16 / 10), ('21:9', 64 / 27), ('4:3', 4 / 3)):
        if abs(r / val - 1) <= 0.02:
            return name
    return f'{r:.2f}:1'


@dataclass(frozen=True)
class Transform:
    """Abbildung Spielbild (Clientbereich w x h, Ursprung ox/oy auf dem Bildschirm) <-> Referenzbild.

    Modus 'aus' oder Referenzgroesse: Identitaet, das Bild bleibt unveraendert. Modus 'auto': mittigen
    16:9-Ausschnitt nehmen und auf REF_W x REF_H skalieren; Referenzpunkte zurueck auf den Bildschirm."""
    w: int
    h: int
    ox: int = 0
    oy: int = 0
    mode: str = 'aus'
    box: tuple | None = None       # gemessener Ausschnitt (anpassung.py); None = mittiges 16:9

    @property
    def crop(self) -> tuple[int, int, int, int]:
        return (self.box or crop_16_9(self.w, self.h)) if self.mode == 'auto' else (0, 0, self.w, self.h)

    @property
    def active(self) -> bool:
        """Wird das Bild umgerechnet? Nicht bei 'aus' und nicht bei genau 1920x1080 mit ueblicher Anordnung."""
        return self.mode == 'auto' and ((self.w, self.h) != (REF_W, REF_H) or self.crop != (0, 0, REF_W, REF_H))

    @property
    def scale(self) -> tuple[float, float]:
        """(sx, sy): Bildschirmpixel je Referenzpixel; Identitaet ohne Umrechnung."""
        if not self.active:
            return 1.0, 1.0
        _, _, cw, ch = self.crop
        return cw / REF_W, ch / REF_H

    def to_screen(self, x: float, y: float) -> tuple[int, int]:
        """Punkt im (Referenz-)Bild -> Bildschirm. Ohne Umrechnung exakt wie frueher: int(ox + x)."""
        if not self.active:
            return int(self.ox + x), int(self.oy + y)
        cx, cy, _, _ = self.crop
        sx, sy = self.scale
        return int(round(self.ox + cx + x * sx)), int(round(self.oy + cy + y * sy))

    def to_ref(self, img: Image.Image) -> Image.Image:
        """Aufnahme -> Referenzbild. Ohne Umrechnung wird dasselbe Bild-Objekt zurueckgegeben."""
        if not self.active:
            return img
        if img.size != (self.w, self.h):
            raise ValueError(f'Bild {img.size} passt nicht zur Fenstergroesse {(self.w, self.h)}')
        cx, cy, cw, ch = self.crop
        part = img if (cx, cy, cw, ch) == (0, 0, self.w, self.h) else img.crop((cx, cy, cx + cw, cy + ch))
        # Verkleinern flaechentreu: LANCZOS ueberschwingt an den harten Kanten der Pixelgrafik. Gemessen 13.12.2026 an
        # einer echten 2560x1440-Aufnahme: BOX 8/8 Lager-Items und Schrott gelesen, LANCZOS 2/8 und kein Schrott
        # Vergroessern ohne Mischfarben (NEAREST): so zeichnet auch das Spiel seine Pixelgrafik
        return part.resize((REF_W, REF_H), Image.Resampling.BOX if cw > REF_W else Image.Resampling.NEAREST)


def bars(arr: np.ndarray, crop: tuple[int, int, int, int]) -> bool | None:
    """Liegen ausserhalb des 16:9-Ausschnitts schwarze Balken (Letterbox/Pillarbox)? None: kein Rand."""
    cx, cy, cw, ch = crop
    h, w = arr.shape[:2]
    if (cw, ch) == (w, h):
        return None
    mask = np.ones((h, w), bool)
    mask[cy:cy + ch, cx:cx + cw] = False
    edge = arr[mask]
    return bool(edge.size) and float(edge.mean()) <= BAR_MAX


ADAPT = anpassung.Anpassung()
_STATE = {'mode': 'aus', 'size': None, 'bars': None, 'raw': None, 'screen': False}   # Modus und letzte Aufnahme (fuer die Anzeige)


def set_scale_mode(mode: str):
    if mode not in SCALE_MODES:
        raise ValueError(f'Skalier-Modus muss einer von {SCALE_MODES} sein')
    _STATE['mode'] = mode


def scale_mode() -> str:
    return _STATE['mode']


def scale_info(size: tuple[int, int] | None = None, mode: str | None = None, has_bars: bool | None = None) -> dict:
    """Anzeige fuer State/Oberflaeche: Aufloesung, Faktor, Ausschnitt, Hinweis bzw. Warnung."""
    mode = mode or _STATE['mode']
    size = size or _STATE['size']
    out = dict(mode=mode, width=None, height=None, aspect=None, factor=None, crop=None, hint='', warning='',
               tested=True)
    if not size:
        return out
    w, h = size
    adapt = ADAPT if ADAPT.size == (w, h) and ADAPT.found else None
    t = Transform(w, h, mode=mode, box=adapt.box if adapt else None)
    out.update(found=adapt is not None, colors=(ADAPT.model.name if ADAPT.color_ok else 'fehlt') if adapt else None)
    asp = aspect_name(w, h)
    out.update(width=w, height=h, aspect=asp, factor=round(t.scale[0], 4), crop=list(t.crop))
    if (w, h) == (REF_W, REF_H):
        return out
    if mode == 'aus':
        out['hint'] = f'Auflösung {w}×{h} – Skalier-Modus einschalten (getestet ist nur 1920×1080).'
    elif crop_16_9(w, h)[2:] != (w, h) and adapt:
        out.update(tested=False, hint=f'Seitenverhältnis {asp}: Lagerkopf gefunden, Größe und Lage gemessen. Noch '
                   'nicht mit einem echten Spielbild geprüft – F9 erst mit „Nur Anleitung“.')
    elif crop_16_9(w, h)[2:] != (w, h):
        found = {True: 'schwarze Balken erkannt', False: 'keine Balken erkannt'}.get(has_bars, 'Balken unbekannt')
        out.update(tested=False, warning=f'Seitenverhältnis {asp} ist ungetestet: der Rechner nimmt den mittleren '
                   f'16:9-Ausschnitt ({found}). Ordnet das Spiel seine Oberfläche anders an, stimmen Erkennung '
                   'und Mausziele nicht.')
    return out


def last_bars() -> bool | None:
    return _STATE['bars']


def transform(hwnd=None) -> Transform:
    """Aktuelle Abbildung fuer das Spielfenster (Fenster kann verschoben sein: Ursprung frisch)."""
    hwnd = hwnd if hwnd is not None else find_game()
    if hwnd is None:
        raise OSError('Spiel nicht gefunden')
    x0, y0, x1, y1 = _client_rect(hwnd)
    w, h = x1 - x0, y1 - y0
    return Transform(w, h, x0, y0, _STATE['mode'], ADAPT.current_box((w, h)))


def to_screen(x: float, y: float) -> tuple[int, int]:
    """Punkt im aufgenommenen (Referenz-)Bild -> Bildschirmpunkt fuer die Maus."""
    return transform().to_screen(x, y)


def client_size(hwnd) -> tuple[int, int]:
    x0, y0, x1, y1 = _client_rect(hwnd)
    return x1 - x0, y1 - y0
