"""Maussteuerung fuers Spiel (Windows). Gemessen am 10.12.2026 im laufenden Spiel:
- Eingaben ueber mouse_event kommen an, Klicks ueber SendInput nicht.
- Hover braucht eine echte Bewegung: Zeiger setzen und kurz wackeln.
- Reparieren = linke Taste halten (Standard 0,7 s), Verkaufen = rechte Taste halten (1,5 s),
  Ziehen = links druecken, gleiten, loslassen; Drehen = Rechtsklick beim Halten (90 Grad im Uhrzeigersinn).
"""
from __future__ import annotations

import ctypes
import sys
import time
from ctypes import wintypes

MOVE, LDOWN, LUP, RDOWN, RUP, WHEEL = 0x1, 0x2, 0x4, 0x8, 0x10, 0x800
REPAIR_HOLD_DEFAULT, SELL_HOLD_DEFAULT = 1.2, 2.0   # s, mit Reserve ueber den Spiel-Standardwerten (0,7 / 1,5 s)
REPAIR_HOLD, SELL_HOLD = REPAIR_HOLD_DEFAULT, SELL_HOLD_DEFAULT   # aktuell (Einstellung, gespeichert im Server)


def set_holds(repair: float, sell: float):
    """Haltezeiten an die Spiel-Einstellung anpassen ("Zeit zum Reparieren/Verkaufen", 0,1-3 s) plus Reserve."""
    global REPAIR_HOLD, SELL_HOLD
    REPAIR_HOLD, SELL_HOLD = repair, sell


_u32 = ctypes.windll.user32 if sys.platform == 'win32' else None


def _ev(flags, dx=0, dy=0, data=0):
    _u32.mouse_event(flags, ctypes.c_ulong(dx).value, ctypes.c_ulong(dy).value, ctypes.c_ulong(data).value, 0)


def cursor() -> tuple[int, int]:
    pt = wintypes.POINT()
    _u32.GetCursorPos(ctypes.byref(pt))
    return pt.x, pt.y


def place(x: int, y: int, settle: float = 0.06):
    """Zeiger setzen und wackeln, damit das Spiel Hover setzt."""
    _u32.SetCursorPos(int(x), int(y))
    for _ in range(2):
        _ev(MOVE, 1, 0)
        _wait(0.02)
        _ev(MOVE, -1, 0)
        _wait(0.02)
    _wait(settle)


# Tempo (live 11.12.2026, echter Umbau): Faktor 0,7 auf alle Maus-Wartezeiten -> 7/7 Aktionen fehlerfrei;
# 0,5 -> Fehlablagen. Haltezeiten (Reparieren/Verkaufen) bleiben unveraendert (Spielvorgabe).
SPEED = 0.7


def _wait(seconds: float):
    time.sleep(max(0.0, seconds * SPEED))


GLIDE_STEPS, GLIDE_DT, GLIDE_END = 6, 0.008, 0.05   # Ziehen: Zwischenpunkte, Takt, Ruhe am Ziel (s)


def glide(x: int, y: int, steps: int = GLIDE_STEPS):
    """In kleinen Schritten zum Ziel bewegen (beim Ziehen)."""
    sx, sy = cursor()
    for i in range(1, steps + 1):
        _u32.SetCursorPos(int(sx + (x - sx) * i / steps), int(sy + (y - sy) * i / steps))
        _ev(MOVE, 1, 0)
        _ev(MOVE, -1, 0)
        _wait(GLIDE_DT)
    _wait(GLIDE_END)


HOLD_POLL = 0.05         # s: so oft prueft hold() den Stopp (F10)


def hold(button: str, seconds: float, stop=None) -> bool:
    """Taste `seconds` lang halten. stop(): F10 -> sofort loslassen, Rueckgabe False (Aktion abgebrochen)."""
    down, up = (LDOWN, LUP) if button == 'left' else (RDOWN, RUP)
    _ev(down)
    end = time.monotonic() + seconds
    ok = True
    try:
        while True:
            left = end - time.monotonic()
            if left <= 0:
                break
            if stop is not None and stop():
                ok = False
                break
            time.sleep(min(HOLD_POLL, left))
    finally:
        _ev(up)                                           # immer loslassen, auch bei Fehlern
    time.sleep(0.15)
    return ok


def wheel(notches: int, stop=None) -> bool:
    """Mausrad drehen; stop(): F10 -> nach der laufenden Raste aufhoeren, Rueckgabe False."""
    step = 120 if notches > 0 else -120
    for _ in range(abs(notches)):
        if stop is not None and stop():
            return False
        _ev(WHEEL, data=step)
        _wait(0.012)
    return True


MERGE_HOVER = 1.1        # s still ueber dem gleichen Item halten: erst dann oeffnet das Spiel das Upgrade-Fenster
                         # (im Spiel gemessen: ohne Pause wurde Rare->Epic "verweigert"). Nicht mit SPEED skaliert.


def drag(x0: int, y0: int, x1: int, y1: int, rotations: int = 0, hover: float = 0.0):
    """Item bei (x0, y0) greifen, k-mal drehen, bei (x1, y1) ablegen. hover: vor dem Loslassen so lange still
    halten (Aufwerten: MERGE_HOVER)."""
    place(x0, y0)
    _ev(LDOWN)
    _wait(0.06)
    if rotations % 4:
        glide((x0 + x1) // 2, (y0 + y1) // 2)
    for _ in range(rotations % 4):
        _ev(RDOWN)
        _wait(0.04)
        _ev(RUP)
        _wait(0.12)
    glide(x1, y1)
    if hover > 0:
        time.sleep(hover)                                 # Spielvorgabe, nicht verkuerzen
    _ev(LUP)
    _wait(0.1)


def focus(hwnd) -> bool:
    """Spielfenster nach vorn holen (kurzer Alt-Druck erlaubt das aus einem Hintergrundprozess)."""
    _u32.keybd_event(0x12, 0, 0, 0)
    _u32.SetForegroundWindow(hwnd)
    _u32.keybd_event(0x12, 0, 2, 0)
    time.sleep(0.3)               # Fokus: nicht verkuerzen
    return _u32.GetForegroundWindow() == hwnd


FOCUS_TRIES = 2          # so oft in Folge versuchen, das Spiel zurueckzuholen (Zaehler gilt je Verlust)


def refocus(hwnd, tries=FOCUS_TRIES) -> bool:
    """Fokus zurueckholen: bis zu `tries` Versuche in Folge; nach Erfolg beginnt der naechste Verlust wieder bei 1."""
    for n in range(1, tries + 1):
        if focus(hwnd):
            return True
        time.sleep(0.4 * n)
    return False
