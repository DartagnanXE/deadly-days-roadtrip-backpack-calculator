"""Rucksack in den festen 14x12-Rahmen des Spiels umrechnen (dunkelblaues Raster um den Rucksack).

Freie Rahmenfelder sind die Plaetze, an die Rucksack-Erweiterungen angelegt werden koennen.
Lage des Rahmens gemessen an analyse/auto/probe_2.png (1920x1080, Skalierung 80 %): linke obere Ecke
bei x=702, y=148, Zellabstand wie das Rucksack-Raster. Nur fuer Vollbild-Aufnahmen (16:9, >=1600 px breit);
sonst bleibt das Ergebnis unveraendert.
"""
from __future__ import annotations

from . import detect_grid
from .detect_items import cell_index

FRAME_COLS, FRAME_ROWS = 14, 12
FRAME_X, FRAME_Y = detect_grid.FRAME_X, detect_grid.FRAME_Y


def _shift(names: list, dc: int, dr: int) -> list:
    out = []
    for n in names:
        c, r = cell_index(n)
        out.append(detect_grid.cell_name(c + dc, r + dr))
    return out


def reframe(res: dict, width: int, height: int) -> dict:
    """Neues Ergebnis in Rahmen-Koordinaten (A1 = Rahmenecke) mit frame=True, oder res unveraendert."""
    g = res['grid']
    p = g['pitch']
    if width < 1600 or abs(width / height - 16 / 9) > 0.05:
        return res
    c0 = round((FRAME_X * width - g['x0']) / p)
    r0 = round((FRAME_Y * height - g['y0']) / p)
    dc, dr = -c0, -r0
    if dc < 0 or dr < 0 or dc + g['cols'] > FRAME_COLS or dr + g['rows'] > FRAME_ROWS:
        return res                                          # Rucksack passt nicht in den erwarteten Rahmen
    usable = _shift(res['cells_usable'], dc, dr)
    every = [detect_grid.cell_name(c, r) for r in range(FRAME_ROWS) for c in range(FRAME_COLS)]
    used = set(usable)
    out = dict(res)
    out['grid'] = {**g, 'x0': round(g['x0'] - dc * p, 2), 'y0': round(g['y0'] - dr * p, 2),
                   'cols': FRAME_COLS, 'rows': FRAME_ROWS}
    out['cells_usable'] = usable
    out['outside'] = [n for n in every if n not in used]
    out['items'] = [{**it, 'cells': _shift(it['cells'], dc, dr)} for it in res['items']]
    out['frame'] = True
    return out
