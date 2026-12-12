"""Schrott-Bestand oben rechts ablesen (helles Schild mit Zahnrad-Mutter und Zahl, z. B. "290" oder "1.138").

Gleiches Verfahren wie lager_count: Pixel-Schrift, jedes Zeichen wird auf 5x7 Felder normiert und mit gelernten
Zeichen (daten/schrott_ziffern.json) verglichen. Unbekanntes Zeichen, Mauszeiger oder ungleich hohe Ziffern ->
None, niemals raten. Die Schrift hat einen braunen Schatten und Luecken zwischen den Strichen; Zeichen werden
darum an Schrift+Schatten getrennt, verglichen wird nur das schwarze Zeichen.

Startwerte der Tabelle: Zeichen fuer Zeichen an 41 echten Bildern (1920x1080) mit von Hand abgelesenem Wert
geprueft (tests/test_scrap_count.py). Weitere Zeichen (z. B. andere Aufloesung) lernt learn() aus einem bekannten
Wert, uebernommen erst nach zwei gleichen Bestaetigungen.
"""
from __future__ import annotations

import json
import os
import re

import numpy as np

from .lager_count import _norm

TAN = np.array([204, 172, 138], dtype=np.float32)      # Schild
TAN_TOL = 12.0
AREA = (0.75, 0.0, 1.0, 0.12)                          # Suchbereich (Anteil Breite/Hoehe): oben rechts
MIN_ROWS, MIN_COLS = 10, 40                            # Schild mindestens so gross (px), sonst keins
INK_TOL, INK_MAX = 15.0, 0.7                           # Schrift + Schatten = abgedunkeltes Schild-Braun
BLACK_MAX = 60.0                                       # Zeichen selbst: schwarz (Summe RGB)
HEIGHT_TOL = 1                                         # alle Ziffern gleich hoch (px), sonst verdeckt
NUMBER = re.compile(r'^\d{1,3}(\.\d{3})*$')            # Tausenderpunkt wie im Spiel ("1.138")
DIGITS_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'daten',
                           'schrott_ziffern.json')


def _badge(a: np.ndarray) -> np.ndarray | None:
    """Innenflaeche des Schrott-Schilds (Bildpixel) oder None."""
    h, w = a.shape[:2]
    sub = a[int(AREA[1] * h):int(AREA[3] * h), int(AREA[0] * w):int(AREA[2] * w)]
    tan = np.abs(sub - TAN).sum(axis=-1) < TAN_TOL
    rf = tan.mean(axis=1)
    if rf.max() <= 0:
        return None
    rows = np.nonzero(rf > 0.5 * rf.max())[0]
    if len(rows) < MIN_ROWS:
        return None
    cols = np.nonzero(tan[rows[0]:rows[-1] + 1].mean(axis=0) > 0.3)[0]
    if len(cols) < MIN_COLS:
        return None
    return sub[rows[0]:rows[-1] + 1, cols[0]:cols[-1] + 1]


def _parts(inner: np.ndarray) -> list[tuple[int, int]]:
    """Spaltenbereiche je Zeichen: Schrift samt Schatten zusammenhaengend, nur Bereiche mit schwarzem Zeichen."""
    t = np.clip((inner @ TAN) / float(TAN @ TAN), 0.0, 1.0)
    ink = (np.abs(inner - t[..., None] * TAN).sum(axis=-1) < INK_TOL) & (t < INK_MAX)
    on = ink.any(axis=0)
    parts, start = [], None
    for x, v in enumerate(list(on) + [False]):
        if v and start is None:
            start = x
        elif not v and start is not None:
            parts.append((start, x))
            start = None
    black = inner.sum(axis=-1) < BLACK_MAX
    return [(s, e) for s, e in parts if black[:, s:e].any()]


def glyphs(a: np.ndarray) -> list[tuple[str, int]] | None:
    """Zeichen im Schrott-Schild als (normierter Schluessel, Hoehe in px); None ohne Schild oder Zeichen."""
    inner = _badge(a)
    if inner is None:
        return None
    black = inner.sum(axis=-1) < BLACK_MAX
    out = []
    for s, e in _parts(inner):
        ys = np.nonzero(black[:, s:e].any(axis=1))[0]
        out.append((_norm(black[:, s:e]), int(ys[-1] - ys[0] + 1)))
    return out or None


def _load() -> dict:
    try:
        with open(DIGITS_FILE, encoding='utf-8') as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def read(a: np.ndarray, table: dict | None = None) -> int | None:
    """Schrott-Bestand oder None (kein Schild, unbekanntes Zeichen, verdeckte Ziffer, kein Zahlformat)."""
    table = _load() if table is None else table
    gl = glyphs(a)
    if not gl:
        return None
    chars = [table.get(k) for k, _ in gl]
    if any(not isinstance(c, str) for c in chars):
        return None
    heights = [hh for (_, hh), c in zip(gl, chars) if c.isdigit()]
    if not heights or max(heights) - min(heights) > HEIGHT_TOL:
        return None
    text = ''.join(chars)
    return int(text.replace('.', '')) if NUMBER.match(text) else None


def fmt(value: int) -> str:
    """Zahl wie im Spiel geschrieben (Tausenderpunkt)."""
    return f'{value:,}'.replace(',', '.')


def learn(a: np.ndarray, value: int) -> int:
    """Zeichen aus einem bekannten Schrott-Wert lernen. Rueckgabe: Zahl neu uebernommener Zeichen.
    Ein neues Zeichen gilt erst nach zwei gleichen Bestaetigungen (vorgemerkt unter '_pending'); passt die
    Zeichenzahl nicht oder widerspricht ein Zeichen Bekanntem, wird nichts gelernt und nichts vorgemerkt."""
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return 0
    gl = glyphs(a)
    text = fmt(value)
    if not gl or len(gl) != len(text):
        return 0
    table = _load()
    pending = dict(table.get('_pending') or {})
    seen: dict = {}
    for (k, _), ch in zip(gl, text):
        if seen.setdefault(k, ch) != ch:
            return 0                                   # ein Zeichenbild fuer zwei Ziffern: Wert passt nicht
    pairs = list(seen.items())                         # je Zeichen eine Sichtung pro Aufruf (nicht "244" = 2x "4")
    if any(table.get(k) not in (None, ch) for k, ch in pairs):
        return 0
    new, changed = 0, False
    for k, ch in pairs:
        if table.get(k) is not None:
            continue
        if pending.get(k) == ch:                       # zweite Bestaetigung: uebernehmen
            table[k] = ch
            pending.pop(k)
            new, changed = new + 1, True
        elif pending.get(k) != ch:
            pending[k] = ch                            # erste Sichtung: nur vormerken
            changed = True
    if changed:
        table['_pending'] = pending
        tmp = DIGITS_FILE + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(table, f, indent=1, sort_keys=True)
        os.replace(tmp, DIGITS_FILE)
    return new
