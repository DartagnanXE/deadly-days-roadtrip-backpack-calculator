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
    aware = win.get('dpi_aware')
    if aware is not None:
        ok = aware == 2
        dpi = win.get('dpi_scale')
        rows.append(_row('dpi', ok, 'Rechner arbeitet in echten Bildschirmpixeln' if ok else
                         'Rechner sieht skalierte Koordinaten (Windows-Skalierung)',
                         (f'Skalierung laut Spielfenster {dpi} %. ' if dpi else '') +
                         ('' if ok else 'Rechner neu starten; bleibt es, Windows-Skalierung auf 100 % stellen.')))
    tested = (w, h) == REF
    mode = scale.get('mode')
    if tested:
        rows.append(_row('res', True, 'Auflösung 1920×1080 (so getestet)'))
    elif mode != 'auto':
        rows.append(_row('res', False, f'Auflösung {w}×{h}, Umrechnung aus',
                         'Unten „Anpassung einschalten“ drücken.'))
    else:
        factor = scale.get('factor') or 1
        warn = scale.get('warning')
        rows.append(_row('res', not warn, f'Auflösung {w}×{h}, umgerechnet ×{1 / factor:.2f} auf 1920×1080',
                         warn or ('Seitenverhältnis 16:9 – Umrechnung passt.' if scale.get('aspect') == '16:9' else '')))
        if w < REF[0]:
            rows.append(_row('small', None if scale.get('found') else False, 'Spielbild kleiner als 1920×1080',
                             'Items werden erkannt, Lagerzähler und Schrott oft nicht: Schrott selbst eintragen, F9 nur '
                             'als Anleitung.' if scale.get('found') else
                             'Kleine Bilder verlieren Details: Spiel größer stellen (mindestens 1920×1080).'))
    if scale.get('colors') == 'fehlt':
        rows.append(_row('colors', False, 'Farben des Spiels weichen zu stark ab',
                         'Farbfilter (Grafikkarte, ReShade) oder HDR ausschalten oder ein offenes Fenster im Spiel schließen.'))
    elif scale.get('colors') not in (None, 'gleich'):
        rows.append(_row('colors', True, 'Helligkeit/Farben des Spiels angeglichen',
                         'Dein Spiel ist heller, dunkler oder farbiger eingestellt als das Testbild. Kein Handeln nötig.'))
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
    from .phase import ST_LIVE, live_phase
    ph = live_phase(img)
    if ph:
        return [_row('phase', False, f'{ST_LIVE} ({ph})',
                     'Der Rechner baut nur im Bus zwischen den Phasen um. Erst wählen bzw. weiterspielen, dann F8.')]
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
    if not res:
        rows.append(_row('items', False, 'Items nicht erkannt',
                         'Raster gefunden, aber die Erkennung lieferte nichts – Inventar ganz öffnen und F8.'))
    else:
        items = res.get('items') or []
        unknown = sum(1 for i in items if i.get('id') == 'Unknown')
        unsure = sum(1 for i in items if i.get('unsure') and i.get('id') != 'Unknown')
        ok = not unknown and unsure <= 2                 # gleiche Regel wie die F9-Sperre (server.scan_doubt)
        rows.append(_row('items', ok, f'{len(items)} Items im Rucksack erkannt',
                         ', '.join(x for x in (f'{unknown} unbekannt' if unknown else '',
                                               f'{unsure} unsicher' if unsure else '') if x)
                         + ('' if ok else ' – F9 gesperrt, unter „Prüfen“ berichtigen oder F8')))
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
