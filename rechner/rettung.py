"""Rettungsmodus: Passt das Raster nicht (unbekannte oder viele unsichere Items), andere Lagen durchprobieren.

Anlass live 13.12.2026: Raster 6 px verrutscht -> 5 statt 18 Felder, „Unknown“, F9 gesperrt. Statt aufzugeben, sucht
der Rechner selbst: Er nimmt die festen Spielmasse und die staerksten Kantenlagen im Bild als Vorschlaege, liest den
Rucksack mit jedem davon und behaelt den besten. Gewechselt wird nur, wenn das Ergebnis klar besser ist; sonst bleibt
alles, wie es war (F9 bleibt dann gesperrt, geraten wird nie).
"""
from __future__ import annotations

import logging
import time

import numpy as np

from . import detect_grid as DG

LOG = logging.getLogger('rechner.rettung')
MAX_UNSURE = 2                     # so viele unsichere Items sind normal (gleiche Grenze wie die F9-Sperre)
PEAKS = 5                          # Kantenlagen je Achse
BUDGET_S = 6.0                     # laenger sucht der Rechner nicht
BETTER = 1.0                       # so viel muss das neue Ergebnis besser sein (Punkte = sichere Felder)
RETRY_S = 60.0                     # Erfolgloses (gleiches Raster, gleiche Problemfelder) frueher nicht wiederholen
KEEP = 0.9                         # so viele der bisher belegten Felder muss ein neues Raster auch belegt sehen
_failed: dict = {}                 # Schluessel -> Zeitpunkt des erfolglosen Versuchs


def poor(items: list | None) -> bool:
    if items is None:
        return True
    return any(i.get('id') == 'Unknown' for i in items) or \
        sum(1 for i in items if i.get('unsure') and not i.get('disabled')) > MAX_UNSURE


def score(g: dict | None, items: list | None) -> float:
    """Guete: sicher erkannte Felder zaehlen voll, unsichere wenig, unbekannte schaden; leere Felder stuetzen etwas."""
    if g is None or items is None:
        return -1e9
    s = 0.1 * len(g['empty'])
    for i in items:
        n = len(i['cells'])
        s += -0.5 * n if i.get('id') == 'Unknown' else (0.3 if i.get('unsure') else 1.0) * n * float(i.get('conf') or 0)
    return s


def covers(old: dict | None, new: dict, unknown=()) -> bool:
    """Sieht das neue Raster ueberall dort etwas, wo bisher etwas lag? Sonst „loeste“ es ein unbekanntes Item, indem es
    das Item uebersieht, und F9 waere zu Unrecht frei. unknown: Felder unbekannter Items, davon darf keins fehlen."""
    if old is None or not old.get('occupied'):
        return True
    def spots(g):
        q = g['grid']
        return np.array([(q['x0'] + (ord(n[0]) - 64.5) * q['pitch'], q['y0'] + (int(n[1:]) - 0.5) * q['pitch'])
                         for n in g['occupied']])
    if not new.get('occupied'):
        return False
    a, b = spots(old), spots(new)
    gap = np.abs(a[:, None] - b[None]).max(axis=-1).min(axis=1)         # Abstand zur naechsten belegten Zellmitte
    seen = gap <= 0.75 * new['grid']['pitch']
    return float(seen.mean()) >= KEEP and all(ok for ok, n in zip(seen, old['occupied']) if n in unknown)


def _phases(profile: np.ndarray, pitch: float) -> list[tuple[float, float]]:
    """Staerkste Lagen der Zellgrenzen im Kantenprofil als (Staerke 0-1, Lage), verschieden, beste zuerst."""
    ph = np.arange(0, pitch, 1.0)
    val = DG._comb(profile, pitch, ph, pitch / DG.UNITS * 1.5)
    top = max(float(val.max()), 1e-9)
    out = []
    for i in np.argsort(-val):
        if all(min(abs(ph[i] - q), pitch - abs(ph[i] - q)) > 3 for _, q in out):
            out.append((float(val[i]) / top, float(ph[i])))
        if len(out) == PEAKS:
            break
    return out


def corners(a: np.ndarray, left: int, g: dict | None) -> tuple[list, tuple | None]:
    """(Rasterlagen, vielversprechende zuerst; Suchbereich). Erst die feste Lage des Spiels, dann die Kanten im Bild."""
    h, w = a.shape[:2]
    fr = DG.frame_rect(w, h)
    if fr is None or not left:
        return [], None
    std = DG.GRID_PITCH * w
    wide = (max(left, fr[0] - std), max(0, fr[1] - std), min(w, fr[2] + std), min(h, fr[3] + std))
    x0, y0, x1, y1 = (int(v) for v in wide)
    sub = a[y0:y1, x0:x1]
    px, py = DG._edge_profile(sub, axis=1), DG._edge_profile(sub, axis=0)
    pitches = [std]
    if g is not None and 0.6 * std <= g['grid']['pitch'] <= 1.6 * std and abs(g['grid']['pitch'] - std) > 0.3:
        pitches.append(g['grid']['pitch'])
    found = [(u + v, DG._to_corner(x0 + x, y0 + y, p))
             for p in pitches for u, x in _phases(px, p) for v, y in _phases(py, p)]
    found.sort(key=lambda t: -t[0])
    return [DG._to_corner(DG.GRID_X * w, DG.GRID_Y * h, std)] + [c for _, c in found], (x0, y0, x1, y1)


def _fine(corner, comp, states, read, best, deadline) -> tuple:
    """Bis 2 px verschieben: Der Symbolvergleich reagiert auf jeden Pixel."""
    x, y, p = corner
    for dx in (-2, -1, 0, 1, 2):
        for dy in (-2, -1, 0, 1, 2):
            if time.monotonic() > deadline:
                return best
            g = DG.grid_result(x + dx, y + dy, p, comp, states)
            its = read(g)
            val = score(g, its)
            if val > best[0] + 1e-6:
                best = (val, g, its)
    return best


def improve(a: np.ndarray, left: int, g: dict | None, items: list | None, read) -> tuple:
    """(Raster, Items), wenn moeglich besser. read(g) -> Items fuer ein Raster."""
    bad = sorted(c for i in items or [] if i.get('unsure') for c in i['cells'])
    key = (None if g is None else tuple(round(float(g['grid'][k]), 1) for k in ('x0', 'y0', 'pitch')), tuple(bad))
    if g is None:                                        # ohne Raster unterscheidet nur das Bild selbst die Faelle
        key = ('bild', hash((a[::45, ::45] // 16).astype(np.uint8).tobytes()))
    if time.monotonic() - _failed.get(key, -1e9) < RETRY_S:
        return g, items
    unknown = {str(c) for i in items or [] if i.get('id') == 'Unknown' for c in i['cells']}
    t0, best, tried, at = time.monotonic(), (score(g, items), g, items), 0, None
    base = best[0]
    places, area = corners(a, left, g)
    for corner in places:
        if time.monotonic() - t0 > BUDGET_S:
            break
        tried += 1
        comp, states = DG._bag_cells(a, *corner, left, area, area)
        cand = DG.grid_result(*corner, comp, states) if comp is not None and len(comp) >= DG.MIN_CELLS else None
        if cand is None or not covers(g, cand, unknown):
            continue
        its = read(cand)
        val = score(cand, its)
        if val > max(best[0], base + BETTER):
            best, at = (val, cand, its), (corner, comp, states)
            if not poor(its):                            # alles erkannt: nicht weitersuchen
                break
    if at is not None:
        best = _fine(*at, read, best, t0 + BUDGET_S)
    if best[1] is g:
        if len(_failed) > 50:
            _failed.clear()
        _failed[key] = time.monotonic()
        LOG.info('Rettungsmodus: %d andere Raster versucht, keins besser', tried)
        return g, items
    LOG.warning('Rettungsmodus: Raster neu gelegt (%s statt %s), Guete %.1f statt %.1f', best[1]['grid'],
                None if g is None else g['grid'], best[0], score(g, items))
    return best[1], best[2]
