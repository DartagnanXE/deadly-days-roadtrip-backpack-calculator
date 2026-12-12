"""Lager aus mehreren Scans beim Scrollen zusammensetzen.

Jeder Scan liefert die ganz sichtbaren Lager-Items mit Listenposition list_y und das Sichtfenster
(stash_view: offset, height, thumb). Neue Liste = alte Eintraege ausserhalb des Fensters + aktueller Scan.
Aendert sich die Grifflaenge der Bildlaufleiste, hat sich die Listenlaenge geaendert (Item weg/dazu):
dann beginnt das Lager neu, weil sich die Positionen verschoben haben.
Kommt der Scan vom Durchlauf (stash_view['measured'] gesetzt), ist der Versatz aus dem Bildinhalt gemessen:
dann gilt er unveraendert (kein Massstab aus der Leiste, keine Ausrichtung an Items).
"""
from .detect_stash import VIEW_FACTOR

THUMB_TOL = 3          # px: kleinere Abweichung der Grifflaenge ist Messrauschen
ALIGN_MAX = 2.5        # Zellen: Suchbereich der Bildregistrierung (Leisten-Umrechnung springt bei langem Lager um 1 Item)
EDGE_TOL = 0.1         # Zellen: Messtoleranz, ob eine Kachel ganz im Sichtfenster lag
MIN_OVERLAP = 3.2      # Zellen: Mindestueberlappung zweier Scrollstellen (groesste Erweiterung ~2,8 Zellen hoch)
END_TOL = 0.15         # Zellen: Messfehler der Listenlaenge (aus der Grifflaenge geschaetzt); kein Item ist so klein


def _rows(e: dict, pitch: float) -> float:
    """Hoehe der Kachel in Listen-Pixeln (Zellen x Abstand, ohne Fuge)."""
    return float(e.get('h', 1)) * pitch * (1 - 1 / 22)


def merge(prev: dict | None, scan: dict) -> dict:
    """prev/Ergebnis: {'items': [...], 'thumb': int|None, 'complete': bool}. scan: Ausgabe von detect()."""
    view = scan.get('stash_view')
    items = [dict(e) for e in scan.get('stash') or []]
    if view is not None:                                 # Doppelmeldung im selben Bild: unsicher ueber sicher -> weg
        p0 = view['pitch']
        items = [n for n in items if not _vague(n) or not any(not _vague(o) and _overlap(o, n, p0) > 0.5 * p0
                                                             for o in items)]
        # zwei unsichere Meldungen an derselben Stelle (live 11.12.2026: Discord-Overlay verdeckt eine UZI ->
        # 'UZI unsicher' + 'Unknown', Lager 29 statt 28): nur die sicherere behalten
        items = [n for n in items if not _vague(n) or not any(
            o is not n and _vague(o) and _overlap(o, n, p0) > 0.5 * p0
            and (o.get('conf') or 0, o['id'] != 'Unknown') > (n.get('conf') or 0, n['id'] != 'Unknown')
            for o in items)]
    scale = float((prev or {}).get('scale') or 1.0)
    # Versatz vom Durchlauf (sweep.Stitcher) aus dem Bildinhalt gemessen: kein Massstab aus der Leiste, kein Ausrichten
    stitched = view is not None and 'measured' in view
    if stitched:
        scale = float(view.get('scale') or 1.0)
    if view is not None and prev is not None and prev.get('items') and all('list_y' in e for e in prev['items']):
        raw, pre = view['offset'], 0.0
        if not stitched:
            pre = raw * (scale - 1.0)                    # gelernter Massstab der Griff-Umrechnung (live 11.12.2026:
        if pre:                                          # 38 Items, Fehler wuchs je Schritt um ~42 px -> Neustart)
            for e in items:
                e['list_y'] = round(e['list_y'] + pre, 1)
            view = {**view, 'offset': view['offset'] + pre}
        d = 0.0 if view.get('measured') else _align(prev['items'], items, view['pitch'])   # Rest-Drift ausgleichen
        if d:
            for e in items:
                e['list_y'] = round(e['list_y'] + d, 1)
            view = {**view, 'offset': view['offset'] + d}
        if not stitched and raw > 4 * view['pitch'] and (pre or d):   # Massstab nachlernen (ab etwas Weg)
            scale = max(0.8, min(1.25, (raw + pre + d) / raw))
    if view is None:
        if prev is not None and prev.get('thumb') is not None:
            return prev                                  # Leiste kurz nicht erkannt (Maus darauf): Lager behalten
        return {'items': items, 'thumb': None, 'seen': None}   # ohne Leiste ist alles sichtbar
    if prev is not None and any('list_y' not in e for e in prev.get('items', [])):
        prev = None                                      # frueherer Scan ohne Listenpositionen: neu beginnen
    lo, hi, pitch = view['offset'], view['offset'] + view['height'], view['pitch']
    same = prev is not None and prev.get('thumb') is not None and abs(prev['thumb'] - view['thumb']) <= THUMB_TOL
    inside = [e for e in (prev or {}).get('items', [])
              if e['list_y'] >= lo - EDGE_TOL * pitch and e['list_y'] + _rows(e, pitch) <= hi + EDGE_TOL * pitch]
    if same:
        items = [n for n in items if not _vague(n) or not any(_overlap(o, n, pitch) > 0.5 * pitch and not _vague(o)
                                                             for o in inside)]   # Unbekanntes verdraengt Bekanntes nicht
        outside = [o for o in prev['items'] if o not in inside]
        items = [n for n in items if not any(_overlap(o, n, pitch) > 0.5 * pitch for o in outside)]
        # ein Item am Fensterrand, das ein bekanntes, teils ausserhalb liegendes Item ueberlappt, ist dessen Bruchstueck
    if same and _contradicts(inside, items, pitch):
        same = False                                     # an derselben Stelle ein anderes Item: Lager veraendert
    keep = []
    if same:
        # Items im Fenster: der neue Scan ersetzt passende; ein altes Item ohne Gegenstueck bleibt
        # (einzelne Erkennung kann ein Item uebersehen, z. B. eine Tuer am Rand)
        for e in prev['items']:
            if _vague(e) and any(not _vague(n) and _overlap(e, n, pitch) > 0.5 * pitch for n in items):
                continue                                 # jetzt sicher erkannt: das Unsichere ersetzen
            if e not in inside or not any(_same(e, n, pitch) for n in items):
                keep.append(e)
    seen = _union((prev.get('seen') or [] if same else []) + [[lo, hi]], MIN_OVERLAP * pitch)
    merged = sorted(keep + items, key=lambda e: e['list_y'])
    merged = _drop_vague_twins(merged, pitch)
    h, th = view['height'], max(1, view['thumb'])
    total = max(h, (h - th) * VIEW_FACTOR * h / th + h)  # Listenlaenge: groesster Versatz + Sichtfenster
    total = (total - h) * scale + h                      # nur der Scrollweg wird mit dem Massstab gestreckt
    if view.get('measured') and view.get('end'):
        total = view['offset'] + h                       # unten angekommen, Versatz gemessen: Listenlaenge bekannt
    return {'items': merged, 'thumb': view['thumb'], 'seen': seen, 'total': total, 'pitch': pitch, 'scale': scale,
            'offset': lo}


def _drop_vague_twins(items: list, pitch: float) -> list:
    """Zwei Eintraege an derselben Listenstelle, mindestens einer unsicher (auch aus verschiedenen Bildern, live
    11.12.2026: Overlay -> 'UZI unsicher' + 'Unknown'): nur den besseren behalten (sicher vor unsicher, dann conf)."""
    def rank(e):
        return (not _vague(e), e['id'] != 'Unknown', e.get('conf') or 0.0)
    out = []
    for e in items:
        twin = next((o for o in out if (_vague(o) or _vague(e)) and _overlap(o, e, pitch) > 0.5 * pitch), None)
        if twin is None:
            out.append(e)
        elif rank(e) > rank(twin):
            out[out.index(twin)] = e
    return out


def _align(old: list, new: list, pitch: float) -> float:
    """Versatz (Listen-px), der die neuen Items am besten auf die bekannten legt (Bildregistrierung). Gesucht wird
    im Bereich +-ALIGN_MAX Zellen; gewertet wird, wie viele neue Items mit gleicher ID an passender Stelle liegen
    (Toleranz 0,25 Zellen). Bei Gleichstand gewinnt der kleinere Versatz. Weniger als 2 Treffer: 0."""
    cands = {round(o['list_y'] - n['list_y'], 1) for n in new for o in old
             if o['id'] == n['id'] and abs(o['list_y'] - n['list_y']) <= ALIGN_MAX * pitch}
    best, hits = 0.0, 1
    for c in sorted(cands, key=abs):
        h = sum(1 for n in new if any(o['id'] == n['id'] and abs(o['list_y'] - (n['list_y'] + c)) <= 0.25 * pitch
                                       for o in old))
        if h > hits:
            best, hits = c, h
    return best if hits >= 2 else 0.0


def _within(e: dict, spans: list, pitch: float) -> bool:
    """Liegt das Item ganz in einem schon gesehenen Abschnitt?"""
    return any(e['list_y'] >= a - EDGE_TOL * pitch and e['list_y'] + _rows(e, pitch) <= b + EDGE_TOL * pitch
               for a, b in spans)


def _same(o: dict, n: dict, pitch: float) -> bool:
    return o['id'] == n['id'] and abs(o['list_y'] - n['list_y']) <= 0.5 * pitch


def _vague(e: dict) -> bool:
    """Nicht sicher erkannt (z. B. kaputtes Item, Zeiger davor): kein Beleg fuer ein veraendertes Lager."""
    return e['id'] == 'Unknown' or bool(e.get('unsure'))


def _overlap(o: dict, n: dict, pitch: float) -> float:
    return min(o['list_y'] + _rows(o, pitch), n['list_y'] + _rows(n, pitch)) - max(o['list_y'], n['list_y'])


def _contradicts(old: list, new: list, pitch: float) -> bool:
    """Liegt an der Stelle eines bekannten Items jetzt ein anderes? (Ueberlappung der Listenbereiche)
    Unsichere Erkennungen zaehlen nicht als Widerspruch."""
    for o in old:
        for n in new:
            if _overlap(o, n, pitch) > 0.5 * pitch and o['id'] != n['id'] and not _vague(o) and not _vague(n):
                return True
    return False


def _union(spans: list, overlap: float) -> list:
    """Gesehene Abschnitte vereinigen. Zwei Abschnitte gelten nur als lueckenlos, wenn sie sich um mindestens
    `overlap` ueberlappen: sonst kann ein grosses Item genau auf der Grenze liegen und nie ganz sichtbar sein."""
    out = []
    for a, b in sorted(spans):
        if out and a <= out[-1][1] - overlap:
            out[-1][1] = max(out[-1][1], b)
        elif out and b <= out[-1][1]:
            continue                                     # liegt ganz im vorigen Abschnitt
        else:
            out.append([a, b])
    return out


def coverage(state: dict | None) -> float:
    """Anteil der Lagerliste, der lueckenlos gesehen wurde (1.0 = alles; Luecken zaehlen nicht)."""
    if not state or state.get('seen') is None:
        return 1.0
    return min(1.0, max(b - a for a, b in state['seen']) / max(1.0, state['total']))


def complete(state: dict | None) -> bool:
    if not state or state.get('seen') is None:
        return True
    tol = max(2.0, END_TOL * state.get('pitch', 66.0))
    return len(state['seen']) == 1 and state['seen'][0][0] <= 2 and state['seen'][0][1] >= state['total'] - tol
