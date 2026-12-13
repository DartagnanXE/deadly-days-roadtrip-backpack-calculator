"""Zahl im Lager-Kopf ablesen ("LAGER 23/5": 23 Items im Lager, 5 Plaetze).

Die Schrift ist eine Pixel-Schrift ohne Kantenglaettung: jede Ziffer sieht immer pixelgleich aus. Erkannt wird
per Vergleich mit gelernten Ziffernbildern (daten/ziffern.json). Bekannte Ziffern stammen aus echten Bildern
mit bekanntem Wert (analyse/auto/probe_2.png "23/5", analyse/spielfeld.png "11/11"); weitere lernt
learn(), sobald ein lueckenloser Lager-Durchlauf die wahre Anzahl kennt. Unbekannte Zeichen -> None,
niemals raten.
"""
from __future__ import annotations

import json
import os

import numpy as np

BOX = np.array([55, 55, 70], dtype=np.float32)        # dunkles Kopf-Schild
BOX_TOL, TEXT_DIST = 12.0, 60.0
AREA = (0.0, 0.0, 0.25, 0.12)                          # Suchbereich (Anteil Breite/Hoehe): oben links
GLYPH_W, GLYPH_H = 5, 7
EDGE = 6                                               # px Rand des Schilds, der nicht zur Schrift gehoert
DIGITS_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'daten', 'ziffern.json')


def _header_text(a: np.ndarray) -> np.ndarray | None:
    """Schrift-Maske im Kopf-Schild (Bildpixel), nur innerhalb des dunklen Schilds."""
    h, w = a.shape[:2]
    sub = a[int(AREA[1] * h):int(AREA[3] * h), int(AREA[0] * w):int(AREA[2] * w)]
    box = np.abs(sub - BOX).sum(axis=-1) < BOX_TOL
    rf, cf = box.mean(axis=1), box.mean(axis=0)
    rows = np.nonzero(rf > 0.5 * rf.max())[0] if rf.max() > 0 else []
    if len(rows) < 10:
        return None
    band = box[rows[0]:rows[-1] + 1]
    cf = band.mean(axis=0)
    cols = np.nonzero(cf > 0.3)[0]
    if len(cols) < 40:
        return None
    inner = sub[rows[0]:rows[-1] + 1, cols[0]:cols[-1] + 1]
    text = np.sqrt(((inner - BOX) ** 2).sum(axis=-1)) > TEXT_DIST
    m = EDGE
    text[:m], text[-m:], text[:, :m], text[:, -m:] = False, False, False, False   # runde Schildkanten
    return text


def _norm(g: np.ndarray) -> str:
    """Zeichen auf 5x7 Felder bringen (Flaechenmittel), als Schluessel '01110|...'."""
    ys, xs = np.nonzero(g)
    g = g[ys.min():ys.max() + 1, xs.min():xs.max() + 1].astype(np.float32)
    out = []
    for r in range(GLYPH_H):
        y0, y1 = int(r * g.shape[0] / GLYPH_H), max(int(r * g.shape[0] / GLYPH_H) + 1, int((r + 1) * g.shape[0] / GLYPH_H))
        row = ''
        for c in range(GLYPH_W):
            x0 = int(c * g.shape[1] / GLYPH_W)
            x1 = max(x0 + 1, int((c + 1) * g.shape[1] / GLYPH_W))
            row += '1' if g[y0:y1, x0:x1].mean() >= 0.5 else '0'
        out.append(row)
    return f'{g.shape[1] > 0.45 * g.shape[0]:d}:' + '|'.join(out)   # schmal (z. B. "1") vs. breit


def _parts(text: np.ndarray) -> list[tuple[int, int]]:
    """Zeichen als (Anfang, Ende) in Spalten."""
    on = text.any(axis=0)
    parts, start = [], None
    for x, v in enumerate(list(on) + [False]):
        if v and start is None:
            start = x
        elif not v and start is not None:
            parts.append((start, x))
            start = None
    return parts


def counter_like(a: np.ndarray) -> bool:
    """Aufbau „Wort, Leerzeichen, n/p“ ohne Kenntnis der Zeichen (kleine Spielbilder, andere Sprache): mindestens
    vier Zeichen, deutliche Luecke, danach 3 bis 7 Zeichen. Im Laden steht nur das Wort (keine Luecke)."""
    text = _header_text(a)
    if text is None or not text.any():
        return False
    parts = _parts(text)
    if len(parts) < 7:
        return False
    gaps = [s - e for (_, e), (s, _) in zip(parts, parts[1:])]
    space = int(np.argmax(gaps))
    rest = sorted(gaps[:space] + gaps[space + 1:])
    return space >= 3 and 3 <= len(parts) - space - 1 <= 7 and gaps[space] >= 1.8 * max(1, rest[len(rest) // 2]) \
        and gaps[space] > rest[-1]


def glyphs(a: np.ndarray) -> list[str] | None:
    """Zeichen nach dem Wort LAGER als normierte Schluessel."""
    text = _header_text(a)
    if text is None or not text.any():
        return None
    parts = _parts(text)
    if len(parts) < 3:
        return None
    gaps = [s - e for (_, e), (s, _) in zip(parts, parts[1:])]
    space = int(np.argmax(gaps))                       # groesste Luecke = Leerzeichen nach LAGER
    return [_norm(text[:, s:e]) for s, e in parts[space + 1:]]


# Zeichen aus einer echten 2560x1440-Aufnahme („17/6“, 13.12.2026) nach der Umrechnung auf 1920x1080
SCALED = {'1:11111|11111|00001|00010|00010|00110|00110': '7', '1:11111|11111|00001|00010|00010|00110|00100': '7',
          '1:00001|00011|00011|00100|00100|11000|11000': '/', '1:01111|11111|11001|11110|11111|11001|01111': '6'}
NEAR, NEAR_GAP = 2, 3      # umgerechnete Schrift: so viele Felder duerfen abweichen, so viel weiter weg muss das
#                            naechste andere Zeichen sein (0 und 8 liegen nur 2 auseinander: dann lieber unbekannt)


def _load() -> dict:
    try:
        with open(DIGITS_FILE, encoding='utf-8') as f:
            data = json.load(f)
        return {**SCALED, **data} if isinstance(data, dict) else dict(SCALED)
    except (OSError, ValueError):
        return dict(SCALED)


def _char(key: str, table: dict) -> str | None:
    """Zeichen zum Schluessel: genau bekannt oder eindeutig am naechsten; sonst None (niemals raten)."""
    hit = table.get(key)
    if isinstance(hit, str):
        return hit
    dist = {}
    for k, ch in table.items():
        if isinstance(ch, str) and len(k) == len(key) and k[0] == key[0]:
            d = sum(x != y for x, y in zip(k, key))
            dist[ch] = min(d, dist.get(ch, 99))
    order = sorted(dist.items(), key=lambda t: t[1])
    if not order or order[0][1] > NEAR or (len(order) > 1 and order[1][1] - order[0][1] < NEAR_GAP):
        return None
    return order[0][0]


def read(a: np.ndarray, table: dict | None = None) -> tuple[int, int] | None:
    """(Items im Lager, Plaetze) oder None, wenn ein Zeichen unbekannt ist."""
    table = _load() if table is None else table
    keys = glyphs(a)
    if not keys:
        return None
    chars = [_char(k, table) for k in keys]
    if any(not isinstance(c, str) for c in chars):
        return None
    text = ''.join(chars)
    if text.count('/') != 1:
        return None
    left, right = text.split('/')
    return (int(left), int(right)) if left.isdigit() and right.isdigit() else None


def learn(a: np.ndarray, count: int, cap: int | None = None) -> int:
    """Ziffern mit bekannter Anzahl (und ggf. Platzzahl) lernen. Rueckgabe: Zahl neu uebernommener Zeichen.

    Ein neues Zeichen gilt erst, wenn zwei getrennte Durchlaeufe denselben Wert liefern (vorgemerkt unter
    '_pending'). Live 11.12.2026: ein einziger Durchlauf mit falscher Anzahl hatte "4" als 5 und "7" als 6
    eingetragen; danach las F9 "LAGER 40/7" als 50/6 und brach ab."""
    keys = glyphs(a)
    if not keys:
        return 0
    table = _load()
    pending = dict(table.get('_pending') or {})
    slash = [i for i, k in enumerate(keys) if _char(k, table) == '/']
    if len(slash) != 1:
        return 0                                       # ohne bekannten Schraegstrich keine sichere Zuordnung
    i = slash[0]
    left, right = keys[:i], keys[i + 1:]
    pairs = []
    for ks, val in ((left, count), (right, cap)):
        if val is None or len(ks) != len(str(val)):
            continue
        pairs += list(zip(ks, str(val)))
    if any(table.get(k) not in (None, ch) for k, ch in pairs):
        return 0                                       # Widerspruch zu Bekanntem: nichts lernen, nichts vormerken
    new, changed = 0, False
    for k, ch in pairs:
        if table.get(k) is not None:
            continue
        if pending.get(k) == ch:                       # zweite Bestaetigung: uebernehmen
            table[k] = ch
            pending.pop(k)
            new, changed = new + 1, True
        elif pending.get(k) != ch:
            pending[k] = ch                            # erste Sichtung (oder neuer Wert): nur vormerken
            changed = True
    if changed:
        table['_pending'] = pending
        tmp = DIGITS_FILE + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump({k: v for k, v in table.items() if SCALED.get(k) != v}, f, indent=1, sort_keys=True)   # nur Gelerntes
        os.replace(tmp, DIGITS_FILE)
    return new


def header_ok(a: np.ndarray, table: dict | None = None) -> bool:
    """Ist das der Inventar-Bildschirm im Bus? Merkmal: Kopf "LAGER n/p" mit Schraegstrich (im Laden steht nur
    "LAGER", im Kampf gibt es kein Schild). Ziffern muessen dafuer nicht bekannt sein."""
    table = _load() if table is None else table
    keys = glyphs(a)
    return bool(keys) and (any(_char(k, table) == '/' for k in keys) or counter_like(a))
