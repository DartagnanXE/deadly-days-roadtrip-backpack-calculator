"""Genaue Diagnose fuer die Oberflaeche: was klappt, was nicht, welche Einstellung (ohne Maus, nur Spielfenster).

Jede Pruefung ist ein dict(key, ok, label, detail): ok True = klappt, False = klappt nicht, None = nur Angabe.
Reihenfolge = Reihenfolge der Fehlersuche: Spiel -> Fenster -> Aufnahme -> Umrechnung -> Inventar-Teile.
"""
from __future__ import annotations

import logging

import numpy as np

LOG = logging.getLogger('rechner.diagnose')
REF = (1920, 1080)


def _row(key, ok, label, detail=''):
    return dict(key=key, ok=ok, label=label, detail=detail)


def window_rows(win: dict | None, scale: dict) -> list[dict]:
    """Spiel, Fenstermodus, Groesse, Monitor, Windows-Skalierung, Umrechnung."""
    if win is None:
        return [_row('game', False, 'Spiel nicht gefunden', 'Deadly Days starten (DDSurvivors-Win64-Shipping.exe).')]
    rows = [_row('game', True, 'Spiel gefunden')]
    if win.get('minimized'):
        rows.append(_row('min', False, 'Spiel ist minimiert', 'Spiel in den Vordergrund holen.'))
    w, h = win['client']
    mon = win.get('monitor')
    rows.append(_row('mode', None, f'Fenstermodus: {win.get("mode", "unbekannt")}',
                     f'Spielbild {w}×{h}' + (f', Monitor {mon[0]}×{mon[1]}' if mon else '')))
    dpi = win.get('dpi_scale')
    if dpi:
        aware = win.get('dpi_aware')
        ok = aware == 2 or dpi == 100
        rows.append(_row('dpi', ok, f'Windows-Skalierung {dpi} %',
                         'Rechner rechnet in echten Pixeln.' if ok else
                         'Rechner sieht skalierte Koordinaten – Rechner neu starten; bleibt es, Windows-Skalierung 100 %.'))
    tested = (w, h) == REF
    mode = scale.get('mode')
    if tested:
        rows.append(_row('res', True, 'Auflösung 1920×1080 (so getestet)'))
    elif mode != 'auto':
        rows.append(_row('res', False, f'Auflösung {w}×{h}, Umrechnung aus',
                         'Oben im gelben Hinweis „Anpassung einschalten“ drücken.'))
    else:
        factor = scale.get('factor') or 1
        warn = scale.get('warning')
        rows.append(_row('res', not warn, f'Auflösung {w}×{h}, umgerechnet ×{1 / factor:.2f} auf 1920×1080',
                         warn or ('Seitenverhältnis 16:9 – Umrechnung passt.' if scale.get('aspect') == '16:9' else '')))
        if w < REF[0]:
            rows.append(_row('small', False, 'Spielbild kleiner als 1920×1080',
                             'Kleine Bilder verlieren Details: Spiel größer stellen (mindestens 1920×1080).'))
    return rows


def image_rows(img, res: dict | None) -> list[dict]:
    """Inventar-Teile im (Referenz-)Bild: Lagerspalte, Rucksack, Raster, Items, Lagerzaehler, Schrott."""
    from . import detect_grid as DG
    a = DG.to_array(img)
    rows = []
    bright = float(np.asarray(a).mean())
    if bright < 3:
        return [_row('black', False, 'Aufnahme ist schwarz',
                     'Windows liefert kein Bild des Spiels (z. B. exklusives Vollbild): Fenster-Vollbild einstellen.')]
    panel = DG.stash_panel_right(a)
    rows.append(_row('panel', bool(panel), 'Lagerspalte (Holz links) gefunden' if panel else 'Lagerspalte nicht gefunden',
                     '' if panel else 'Inventar im Bus öffnen; Overlays (Discord, Steam) aus.'))
    from .lager_count import header_ok
    head = bool(panel) and header_ok(a)
    rows.append(_row('head', head, 'Lagerkopf „LAGER x/y“ lesbar' if head else 'Lagerkopf „LAGER x/y“ nicht lesbar',
                     '' if head else 'Ohne lesbaren Kopf gilt das Bild nicht als Inventar (Kampf, Laden, Menü). '
                     'Inventar im Bus öffnen; stimmt die Auflösung oben, Overlays aus.'))
    reg = DG.bag_region(a, panel)
    grid = DG.detect_array(a, panel) if reg else None
    if grid is None:
        rows.append(_row('bag', False, 'Rucksack nicht gefunden',
                         'Inventar ganz öffnen. Stimmt die Auflösung oben nicht, findet der Rechner die Felder nicht.'))
        return rows
    g = grid['grid']
    rows.append(_row('bag', True, f'Rucksack gefunden: {len(grid["cells_usable"])} Felder',
                     f'Zellgröße {g["pitch"]:.0f} px (erwartet um 66 px bei 1920×1080)'))
    if res:
        items = res.get('items') or []
        bad = sum(1 for i in items if i.get('id') == 'Unknown' or i.get('unsure'))
        rows.append(_row('items', bad <= 2, f'{len(items)} Items im Rucksack erkannt',
                         f'{bad} davon unsicher' if bad else ''))
        lc = res.get('lager_count')
        rows.append(_row('lager', lc is not None, f'Lagerzähler gelesen: {lc[0]}/{lc[1]}' if lc else
                         'Lagerzähler nicht gelesen', '' if lc else 'Schild „LAGER x/y“ oben links muss frei sichtbar sein.'))
        sc = res.get('scrap_count')
        rows.append(_row('scrap', sc is not None, f'Schrott gelesen: {sc}' if sc is not None else 'Schrott nicht gelesen',
                         '' if sc is not None else 'Schrott-Anzeige oben rechts muss frei sichtbar sein.'))
    return rows


def report(win: dict | None, scale: dict, img=None, res: dict | None = None, why: str = '') -> dict:
    rows = window_rows(win, scale)
    if win is not None and img is None:
        rows.append(_row('cap', False, 'Keine Aufnahme', why or 'Windows lieferte kein Bild des Spielfensters.'))
    elif img is not None:
        rows.append(_row('cap', True, 'Aufnahme des Spielfensters', why if why and why != 'ok' else ''))
        try:
            rows += image_rows(img, res)
        except Exception as e:  # Diagnose darf nie den Rechner stoeren
            LOG.exception('Diagnose der Aufnahme fehlgeschlagen')
            rows.append(_row('err', False, 'Diagnose der Aufnahme fehlgeschlagen', str(e)))
    first = next((r for r in rows if r['ok'] is False), None)
    return dict(ok=first is None, rows=rows, cause=first['label'] if first else '', fix=first['detail'] if first else '')
