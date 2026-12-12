"""Lager-Spalte links: sichtbare Items erkennen und ihre Lage in der ganzen (scrollbaren) Liste bestimmen.

Gemessen an analyse/lager_23_{oben,mitte,ende}.png (Lager 23/5, 1920x1080, 80 % Skalierung):
- Hintergrund ist Holz in wenigen festen Farben; die "Tueren" (Trenner mit 2-3 Faechern) sind Taschenbraun.
- Eine Lager-Kachel ist 21 Einheiten gross wie eine Feldzelle, mit Tarnmuster und farbigem Rahmen
  (rot = muss weg, hell = unter der Maus). Oben rechts ragen "!" und "X" bis ~1/3 Zelle ueber die Kachel;
  linke und untere Kante sind sauber.
- Bildlaufleiste: grauer Griff in einer braunen Schiene rechts in der Spalte. Griffposition x Schiene/Griff
  ergibt den Versatz der Liste; damit bekommt jedes Item eine feste Listenposition (list_y) und mehrere
  Scans beim Scrollen lassen sich zusammensetzen.
"""
from __future__ import annotations

from collections import deque

import numpy as np

from . import detect_grid
from . import detect_items as DI

WOOD_PALETTE = np.array([
    (66, 49, 36), (57, 44, 33), (52, 40, 33), (43, 32, 26),   # Holz, Fugen
    (75, 56, 44), (32, 25, 24),                                # Seitenwand, Kante
    (16, 17, 53), (17, 18, 55), (15, 16, 53),                  # Spielhintergrund neben der Spalte
    (98, 69, 59), (93, 66, 56), (82, 59, 50),                  # Tueren (Taschenbraun)
    (80, 60, 48),                                              # Schiene der Bildlaufleiste
], dtype=np.float32)
WOOD_TOL = 10.0
THUMB = np.array([135, 133, 128], dtype=np.float32)            # Griff (zwei Grautoene 131/139)
THUMB_TOL = 20.0
TRACK = np.array([80, 60, 48], dtype=np.float32)
TRACK_TOL = 15.0
MIN_TRACK_FRAC = 0.5          # Schiene mindestens halb so hoch wie das Bild, sonst keine Lagerspalte
PROTRUDE = 0.1                # Rundungszugabe beim Abrunden der Kachelgroesse (Zellen)
CELL_FILL = 0.5               # Formzelle belegt, wenn so viel ihrer Mitte kein Holz ist
MAX_CELLS = 4
OVER_W, OVER_H = 0.85, 0.35   # "!" und "X" oben rechts (Zellen), gemessen an Dart/AK47
DOTS_W, DOTS_H = 0.55, 0.35   # Hand-Punkte unten links
OVERLAY_PALETTE = np.array([
    (239, 120, 120), (175, 80, 80),                            # roter Rahmen "muss weg", rotes X
    (208, 186, 33), (158, 142, 25),                            # gelbes "!"
    (64, 64, 64),                                              # Zeichen-Strich in "!" und "X"
], dtype=np.float32)
BAG_BROWN = WOOD_PALETTE[7:10]  # Tueren = Rucksack-Erweiterungen (Backpack_*): Taschenbraun
BP_CELL = 22.0                # Fachabstand einer Erweiterung (Einheiten)
SLOT, SLOT_TOL = 19.0, 2.5    # Fach: Quadrat ~19 Einheiten (gemessen)
BP_RIM = 8.0                  # Umriss ohne Faecher, gemessen: 1x2 = 30x52, 1x3 = 33x71 Einheiten
BP_MIN_W = 28.0               # Erweiterung ist mindestens 35 Einheiten breit (Spieldaten size), mit Reserve
BP_SLOT_TOP, BP_SLOT_LEFT = 5, 6   # Bildpunkte vom Umriss bis zum ersten Fach (gemessen an 1x3: 50->55, 48->54)
X_UP, X_LEFT, X_RIGHT, X_MIN = 0.3, 0.3, 0.25, 0.08   # Suchfenster rotes X (Zellen), Mindestanteil
BOTTOM_RED = 0.3             # Anteil der Unterkante mit rotem Rahmen
EDGE_RED = 0.6               # Anteil der linken Kante mit rotem Rahmen
LIST_TOP, LIST_BOTTOM, LIST_RIGHT = 106 / 1080, 1011 / 1080, 342 / 1920
FAST_OFFSETS = np.array([(dx, dy) for dy in (-1, 0, 1) for dx in (-1, 0, 1)], dtype=int)   # +-1 px reicht (Kachel liegt exakt)
VIEW_FACTOR = 1.094           # Sichtfeld / Schienenlaenge, gemessen live (ctl_cal_1-3): 96 px Griff = 192 px Liste
STATIC_PALETTE = WOOD_PALETTE[:9]   # Holz, Wand, Spielhintergrund stehen beim Bildlauf still (Tueren wandern mit)
SHIFT_WIN = (0.7, 1.4, 1.0)   # Suchfenster um die Leisten-Schaetzung: [0,7*s - 1 Zelle, 1,4*s + 1 Zelle]
SHIFT_MIN_OVERLAP = 1.5       # Zellen: so viel muss sich im Abgleich mindestens ueberlappen
SHIFT_MIN_FG = 0.5            # Zellen-Flaechen Items im Ueberlappungsbereich, sonst kein Abgleich
SHIFT_RATIO = 0.5             # bester Fehler hoechstens halb so gross wie der beste fremde Versatz (gemessen <= 0,25)


def _near(a: np.ndarray, color: np.ndarray, tol: float) -> np.ndarray:
    return np.abs(a - color).sum(axis=-1) < tol


def scrollbar(a: np.ndarray, right: int) -> dict | None:
    """Griff und Schiene der Lager-Bildlaufleiste links von x=right. None ohne erkennbare Leiste."""
    region = a[:, :right]
    th = _near(region, THUMB, THUMB_TOL)
    colsum = th.sum(axis=0)
    if colsum.max() < 0.1 * a.shape[0]:
        return None
    cols = np.nonzero(colsum >= 0.8 * colsum.max())[0]
    x = int(np.median(cols))
    on = th[:, x] | _near(region[:, x], TRACK, TRACK_TOL)
    ys = np.nonzero(on)[0]
    runs = np.split(ys, np.nonzero(np.diff(ys) > 3)[0] + 1)
    track = max(runs, key=len)
    if len(track) < MIN_TRACK_FRAC * a.shape[0]:
        return None
    tys = np.nonzero(th[track[0]:track[-1] + 1, x])[0] + track[0]
    if len(tys) == 0:
        return None
    t0, t1 = int(track[0]), int(track[-1]) + 1
    if t0 <= 2 or t1 >= a.shape[0] - 2:
        return None                                        # Bildausschnitt schneidet die Leiste: Geometrie unbekannt
    g0, g1 = int(tys.min()), int(tys.max()) + 1
    return {'x0': int(cols.min()), 'x1': int(cols.max()) + 1, 'track': (t0, t1), 'thumb': (g0, g1),
            # Listenversatz in Pixeln: Griffweg x (Sichtfeld / Grifflaenge); Sichtfeld ~ Schienenlaenge
            'offset': (g0 - t0) * VIEW_FACTOR * (t1 - t0) / max(1, g1 - g0)}


def list_features(a: np.ndarray, sb: dict, pitch: float) -> tuple:
    """Lagerspalte fuer den Bildabgleich: alle Zeilen, eine Spalte je Pixel-Art-Block, stillstehendes Holz = 0.
    Rueckgabe (Farben float32 [Zeilen, Spalten, 3], Maske 'kein Holz')."""
    t0, t1 = sb['track']
    k = max(1, int(round(pitch / detect_grid.UNITS)))
    r = a[t0:t1, k // 2:max(k // 2 + 1, sb['x0'] - k):k].astype(np.float32)
    static = np.zeros(r.shape[:2], bool)
    for col in STATIC_PALETTE:
        static |= _near(r, col, WOOD_TOL)
    r[static] = 0.0
    return r, ~static


def _shift_err(fa: tuple, fb: tuple, d: int, step: int) -> tuple:
    """Mittlerer Farbfehler, wenn Bild B um d Zeilen weiter gescrollt ist (A[y + d] = B[y]); (Fehler, Pixel)."""
    (A, ma), (B, mb) = fa, fb
    n = min(A.shape[0], B.shape[0])
    if d >= 0:
        x, y, mx, my = A[d:n:step], B[:n - d:step], ma[d:n:step], mb[:n - d:step]
    else:
        x, y, mx, my = A[:n + d:step], B[-d:n:step], ma[:n + d:step], mb[-d:n:step]
    fg = int((mx | my).sum())
    return float(np.abs(x - y).sum()) / max(1, fg), fg * step


def list_shift(fa: tuple, fb: tuple, est: float, pitch: float) -> float | None:
    """Listen-Versatz (px) von Bild A nach Bild B aus dem Bildinhalt (list_features); est = Schaetzung aus der
    Bildlaufleiste, nur fuer das Suchfenster. Grob je Pixel-Art-Block, dann pixelgenau. None ohne eindeutigen
    Treffer (zu wenig Ueberlappung oder Items, mehrdeutig, Treffer am Fensterrand)."""
    n = min(fa[0].shape[0], fb[0].shape[0])
    k = max(1, int(round(pitch / detect_grid.UNITS)))
    lo_f, hi_f, pad = SHIFT_WIN
    lo = int(max(-pad * pitch, lo_f * est - pad * pitch)) // k * k
    hi = int(min(n - SHIFT_MIN_OVERLAP * pitch, hi_f * est + pad * pitch))
    if hi - lo < 2 * k:
        return None
    ds = np.arange(lo, hi + 1, k)
    coarse = [_shift_err(fa, fb, int(d), k) for d in ds]
    errs = np.array([e if fg >= SHIFT_MIN_FG * pitch * pitch / k else np.inf for e, fg in coarse])
    j = int(np.argmin(errs))
    if not np.isfinite(errs[j]) or j in (0, len(ds) - 1):
        return None
    far = errs[np.abs(ds - ds[j]) > pitch / 2]
    fine = [(_shift_err(fa, fb, int(d), 1)[0], int(d)) for d in range(ds[j] - k, ds[j] + k + 1)]
    best, d = min(fine)
    if far.size and best > SHIFT_RATIO * float(far.min()):
        return None
    return float(d)


def _components(fg: np.ndarray) -> list:
    """Zusammenhaengende Vordergrund-Flaechen (4er-Nachbarschaft): Rahmen (x0, y0, x1, y1) je Flaeche."""
    h, w = fg.shape
    seen = np.zeros_like(fg)
    out = []
    for y, x in zip(*np.nonzero(fg)):
        if seen[y, x]:
            continue
        seen[y, x] = True
        q, x0, y0, x1, y1 = deque([(y, x)]), x, y, x, y
        while q:
            cy, cx = q.popleft()
            x0, x1, y0, y1 = min(x0, cx), max(x1, cx), min(y0, cy), max(y1, cy)
            for ny, nx in ((cy + 1, cx), (cy - 1, cx), (cy, cx + 1), (cy, cx - 1)):
                if 0 <= ny < h and 0 <= nx < w and fg[ny, nx] and not seen[ny, nx]:
                    seen[ny, nx] = True
                    q.append((ny, nx))
        out.append((x0, y0, x1 + 1, y1 + 1))
    return out


def _snap(fg: np.ndarray, box: tuple, pitch: float, k: int) -> tuple | None:
    """Kachel aus einer Flaeche: linke/untere Kante sauber, oben/rechts Ueberstand ("!", "X").
    Rueckgabe ((x0, y0) in Pixeln, cols, rows, belegte Zellen) oder None."""
    unit = pitch / detect_grid.UNITS
    x0, y0, x1, y1 = (v * k for v in box)
    cols = int(np.floor((x1 - x0 + unit) / pitch + PROTRUDE))
    rows = int(np.floor((y1 - y0 + unit) / pitch + PROTRUDE))
    if not (1 <= cols <= MAX_CELLS and 1 <= rows <= MAX_CELLS):
        return None
    top = y1 + unit - rows * pitch
    cells = []
    for r in range(rows):
        for c in range(cols):
            cx0, cy0 = x0 + c * pitch + 4 * unit, top + r * pitch + 4 * unit
            sub = fg[int(cy0 / k):int((cy0 + 13 * unit) / k), int(cx0 / k):int((cx0 + 13 * unit) / k)]
            if sub.size and sub.mean() > CELL_FILL:
                cells.append((c, r))
    if not cells:
        return None
    return (float(x0), float(top)), cols, rows, sorted(cells)


_MASKED = {}


def _masked(t: dict) -> dict | None:
    key = id(t)
    if key not in _MASKED:
        _MASKED[key] = _masked_calc(t)
    return _MASKED[key]


def _masked_calc(t: dict) -> dict | None:
    """Vorlage ohne die Bildschirm-Overlays der Lager-Kachel: "!" und "X" oben rechts, Hand-Punkte unten
    links (beide sitzen fest am Bildschirm, drehen also nicht mit dem Symbol)."""
    w, h, C = t['w'] * DI.CELL, t['h'] * DI.CELL, DI.CELL
    ys, xs = t['ys'], t['xs']
    keep = ~(((ys < OVER_H * C) & (xs > w - OVER_W * C)) | ((ys > h - DOTS_H * C) & (xs < DOTS_W * C)))
    if keep.sum() < DI.MIN_PIXELS:
        return None
    vals = t['vals'][keep]
    vals = vals - vals.mean()
    return dict(t, ys=ys[keep], xs=xs[keep], vals=vals, norm=float(np.sqrt((vals ** 2).sum())) + 1e-6)


_FORMS: dict = {}


def _forms(temps: list) -> dict:
    """Vorlagen mit Overlay-Maske nach Form (Zellenliste), Reihenfolge wie temps; je Vorlagensatz einmal.
    Ersetzt den Durchlauf ueber alle Vorlagen je Lager-Kachel."""
    hit = _FORMS.get(id(temps))
    if hit is None or hit[0] is not temps:
        by: dict = {}
        for t in temps:
            mt = _masked(t)
            if mt is not None:
                by.setdefault(tuple(t['cells']), []).append((t, mt))
        hit = (temps, by)
        _FORMS[id(temps)] = hit
    return hit[1]


def _match(S: np.ndarray, cells: list, temps: list) -> dict | None:
    """Bestes Item fuer eine Lager-Kachel (wie detect_items._match_stash_item, mit Overlay-Maske).
    Ohne Buendelung: die gebuendelte Naeherung war im Lager langsamer (t3 0,44 s gegen 0,22 s, gemessen)."""
    best = {}
    anchor = np.zeros((1, 2), dtype=int)
    pad = DI.Padded(S)
    for t, mt in _forms(temps).get(tuple(cells), ()):
        v, _ = pad.best_offset(mt, anchor, DI.STASH_OFFSETS)
        sc = float(v[0]) - (DI.SCALE_PENALTY if t['scale'] != 1.0 else 0.0)
        if sc > best.get(t['id'], {'score': -9.0})['score']:
            best[t['id']] = {'id': t['id'], 'score': sc, 'anchor': (0, 0), 'alpha': t['alpha'], 'cells': cells,
                             'k': t['k']}
    if not best:
        return None
    ranked = sorted(best.values(), key=lambda c: c['score'], reverse=True)
    return dict(ranked[0], margin=ranked[0]['score'] - (ranked[1]['score'] if len(ranked) > 1 else 0.0))


def _entry(a, red, fg, box, pitch, k, t0, sb, index, temps, cells_override=None, img8=None):
    """Lager-Eintrag fuer einen Kachelrahmen (box in Bloecken) oder None. img8 = DI.to_image8(a)."""
    snap = _snap(fg, box, pitch, k)
    if snap is None:
        return None
    (x0, y0), cols, rows, cells = snap
    if cells_override is not None:
        cells = cells_override
    S = DI.resample_grid(a, {'x0': x0, 'y0': y0 + t0, 'pitch': pitch, 'cols': cols, 'rows': rows}, img8)
    m = _match(S, cells, temps)
    e = DI._stash_entry(S, m, cells, index)
    e['score'] = m['score'] if m else -1.0
    e['rot'] = m['k'] if m else None                     # Drehung des Symbols (0-3, im Uhrzeigersinn)
    e['cells_rel'] = [list(c) for c in sorted(cells, key=lambda p: (p[1], p[0]))]
    gc, gr = e['cells_rel'][0]                           # Greifpunkt: Mitte des ersten Feldes (Bildkoordinaten)
    e['grab'] = [round(float(x0 + (gc + 0.5) * pitch)), round(float(y0 + t0 + (gr + 0.5) * pitch))]
    e['list_y'] = round(float(y0 + sb['offset']), 1)
    e['h'] = rows
    e['new'] = _has_x(red, x0, y0, cols, rows, pitch)          # rotes X: erst aktivieren (Linksklick)
    e['box'] = [round(float(x0)), round(float(y0 + t0)), cols, rows]   # Bildkoordinaten fuer Klicks
    return e


def _pair_diagonals(boxes: list, pitch: float, k: int) -> list:
    """Zwei 1-Feld-Kacheln, die sich nur an einer Ecke beruehren (z. B. Wuerfel), als EIN Kasten zurueckgeben.
    Gemessen 10.12.2026: kaputter Wuerfel zerfiel ohne roten Rahmen in "Dartpfeil" + "Granate" (je 72 %)."""
    one = [b for b in boxes if (b[2] - b[0]) * k < 1.4 * pitch and (b[3] - b[1]) * k < 1.4 * pitch]
    used, out = set(), []
    for i, a_ in enumerate(one):
        for b_ in one[i + 1:]:
            if id(a_) in used or id(b_) in used:
                continue
            top, low = (a_, b_) if a_[1] < b_[1] else (b_, a_)
            dy = (low[1] - top[3]) * k                        # Luecke senkrecht
            dx = min(abs(low[0] - top[2]), abs(top[0] - low[2])) * k
            if -0.3 * pitch <= dy <= 0.3 * pitch and dx <= 0.3 * pitch and (low[0] >= top[2] - 2 or low[2] <= top[0] + 2):
                used.update((id(a_), id(b_)))
                out.append((min(a_[0], b_[0]), top[1], max(a_[2], b_[2]), low[3]))
    return [b for b in boxes if id(b) not in used] + out


def _has_x(red: np.ndarray, x0: float, y0: float, cols: int, rows: int, pitch: float) -> bool:
    """Neues Item (rotes X, erst aktivieren): roter Rahmen an der linken Kante oder, unter der Maus
    (heller Rahmen), das rote X, das oben rechts ueber die Kachel hinausragt."""
    u = pitch / detect_grid.UNITS
    region = red                                           # nur fuer die Breitenpruefung unten
    # Unterkante: jede Form hat unten Kacheln; roter Rahmen dort = kaputt (L-Formen haben links oben keine Kachel)
    yb0, yb1 = int(y0 + rows * pitch - 2.5 * u), int(y0 + rows * pitch)
    xa0, xa1 = max(0, int(x0)), min(region.shape[1], int(x0 + cols * pitch - u))
    if yb1 > yb0 and xa1 > xa0 and red[yb0:yb1, xa0:xa1].any(axis=0).mean() > BOTTOM_RED:
        return True
    ya, yb = int(y0 + 2 * u), int(y0 + rows * pitch - 3 * u)
    xa, xb = max(0, int(x0 - u)), int(x0 + 2 * u)
    if yb > ya and red[ya:yb, xa:xb].any(axis=1).mean() > EDGE_RED:
        return True
    xr = x0 + cols * pitch - u
    ya, yb = max(0, int(y0 - X_UP * pitch)), max(0, int(y0 - 1.5 * u))
    xa, xb = int(xr - X_LEFT * pitch), min(region.shape[1], int(xr + X_RIGHT * pitch))
    if yb <= ya or xb <= xa:
        return False
    # Zeilen, die ueber die ganze Kachelbreite rot sind, sind der Rahmen des Items darueber, nicht das X
    wide = red[ya:yb, int(x0):int(xr)].mean(axis=1) > 0.6
    win = red[ya:yb, xa:xb][~wide]
    return bool(win.size and win.mean() > X_MIN)


def no_scrollbar(a: np.ndarray, panel_right: int) -> dict | None:
    """Lager passt ganz ins Fenster (keine Leiste): Listenbereich aus festen Massen (live gemessen, 1920x1080:
    Liste y 106-1011, Leiste ab x 342). Nur fuer Vollbild mit erkannter Lagerspalte."""
    h, w = a.shape[:2]
    if panel_right <= 0 or w < 1600 or abs(w / h - 16 / 9) > 0.05:
        return None
    t0, t1 = int(LIST_TOP * h), int(LIST_BOTTOM * h)
    return {'x0': int(LIST_RIGHT * w), 'x1': int(LIST_RIGHT * w) + 12, 'track': (t0, t1), 'thumb': (t0, t1),
            'offset': 0.0, 'no_bar': True}


def detect(a: np.ndarray, pitch: float, panel_right: int, index: dict, temps: list,
           img8=None) -> dict | None:
    """Sichtbare Lager-Items. Rueckgabe {items: [...mit list_y...], cut, scroll} oder None ohne Lagerspalte.
    img8 = DI.to_image8(a), falls schon vorhanden (sonst hier einmal je Bild statt je Item)."""
    sb = scrollbar(a, panel_right) or no_scrollbar(a, panel_right)
    if sb is None:
        return None
    t0, t1 = sb['track']
    k = max(1, int(round(pitch / detect_grid.UNITS)))         # ein Pixel-Art-Pixel
    region = a[t0:t1, :sb['x0'] - k]
    h, w = region.shape[0] // k, region.shape[1] // k
    region = region[:h * k, :w * k]
    # Pixel-Art: ein Bildpunkt je Block genuegt (9x schneller als Mehrheit ueber den Block, gemessen gleiches Ergebnis)
    small = region[k // 2::k, k // 2::k][:h, :w]
    wood = np.zeros(small.shape[:2], bool)
    for col in WOOD_PALETTE:
        wood |= _near(small, col, WOOD_TOL)
    over = np.zeros(small.shape[:2], bool)
    for col in OVERLAY_PALETTE:
        over |= _near(small, col, WOOD_TOL)
    # Rahmen und Zeichen zaehlen nicht: sonst verbinden "!"/"X" untereinanderliegende Kacheln
    fg = ~(wood | over)
    red = _near(region, OVERLAY_PALETTE[0], WOOD_TOL) | _near(region, OVERLAY_PALETTE[1], WOOD_TOL)   # einmal
    # am Listenanfang/-ende ist eine Kachel am Rand vollstaendig (oben, unten)
    edges = (sb['thumb'][0] <= t0 + 2, sb['thumb'][1] >= t1 - 2)
    items, cut = [], 0
    boxes = []
    for box in _components(fg):
        bw, bh = (box[2] - box[0]) * k, (box[3] - box[1]) * k
        if bw < 0.6 * pitch or bh < 0.6 * pitch:
            continue                                           # Splitter, Holzmaserung
        if (box[1] == 0 and not edges[0]) or (box[3] >= h - 1 and not edges[1]):
            cut += 1                                           # vom Bildlauf angeschnitten
            continue
        boxes.append(box)
    boxes = _pair_diagonals(boxes, pitch, k)
    if boxes and img8 is None:
        img8 = DI.to_image8(a)
    for box in boxes:
        e = _entry(a, red, fg, box, pitch, k, t0, sb, index, temps, img8=img8)
        if e is not None:
            items.append(e)
    items += _backpacks(region, pitch, k, index, sb, edges)
    items.sort(key=lambda e: e['list_y'])
    return {'items': items, 'cut': cut, 'scroll': sb}


def _bp_shapes(index: dict) -> list:
    """(id, Zellen normiert, Drehung egal) fuer alle Rucksack-Erweiterungen."""
    out = []
    for iid, meta in index.items():
        if not iid.startswith('Backpack_') or not meta.get('cells'):
            continue
        cells = [tuple(c) for c in meta['cells']]
        for k in range(4):
            w = max(x for x, _ in cells) + 1
            h = max(y for _, y in cells) + 1
            rc, _, _ = DI._rot_cells(cells, w, h, k)
            out.append((iid, frozenset(rc), (meta.get('ladder') or ['Common'])[0]))
    return out


def _backpacks(region: np.ndarray, pitch: float, k: int, index: dict, sb: dict, edges: tuple) -> list:
    """Rucksack-Erweiterungen in der Lagerspalte: taschenbraune Flaechen; die Form ergibt sich aus den
    Faechern darin (je ein Quadrat von ~19 Einheiten im Abstand 22). Die Umrisshoehe taugt nicht, weil
    "!"/"X" des Items darunter oft hineinragen."""
    unit = pitch / detect_grid.UNITS
    h, w = region.shape[0] // k, region.shape[1] // k
    sub = region[k // 2::k, k // 2::k][:h, :w]
    small = np.zeros(sub.shape[:2], bool)
    for col in BAG_BROWN:
        small |= _near(sub, col, WOOD_TOL)
    comps = _components(small)

    def size(b):
        return (b[2] - b[0]) * k / unit, (b[3] - b[1]) * k / unit
    slots = [b for b in comps if all(abs(v - SLOT) <= SLOT_TOL for v in size(b))]
    outers = [b for b in comps if size(b)[0] >= BP_MIN_W and b not in slots]
    shapes, out = _bp_shapes(index), []
    for ob in outers:
        inner = [b for b in slots if b[0] >= ob[0] - 2 and b[2] <= ob[2] + 2 and b[1] >= ob[1] - 2 and b[3] <= ob[3] + 2]
        if (ob[1] == 0 and not edges[0]) or (ob[3] >= h and not edges[1]):
            continue                                       # angeschnitten
        if inner:
            sx, sy = min(b[0] for b in inner), min(b[1] for b in inner)
            first = min(inner, key=lambda b: (b[1], b[0]))
            grab = [(first[0] + first[2]) * k / 2, (first[1] + first[3]) * k / 2]
            cells = frozenset((int(round((b[0] - sx) * k / (BP_CELL * unit))),
                               int(round((b[1] - sy) * k / (BP_CELL * unit)))) for b in inner)
        else:                                              # Faecher verschwommen (skaliertes Bild): Umriss
            wu, hu = size(ob)
            cols, rows = int(round((wu - BP_RIM) / BP_CELL)), int(round((hu - BP_RIM) / BP_CELL))
            cells = frozenset((c, r) for c in range(cols) for r in range(rows))
            grab = [ob[0] * k + (BP_RIM / 2 + BP_CELL / 2) * unit, ob[1] * k + (BP_RIM / 2 + BP_CELL / 2) * unit]
        hit = [sh for sh in shapes if sh[1] == cells]
        if not hit:
            continue
        out.append(_bp_entry(hit[0], cells, (ob[0] * k, ob[1] * k), grab, sb))
    out += _bp_from_slots([b for b in slots if not any(_inside(b, ob) for ob in outers)], k, unit, h, shapes, sb, edges)
    return out


def _inside(b: tuple, ob: tuple, tol: int = 2) -> bool:
    return b[0] >= ob[0] - tol and b[2] <= ob[2] + tol and b[1] >= ob[1] - tol and b[3] <= ob[3] + tol


def _bp_entry(hit: tuple, cells: frozenset, top_left: tuple, grab: list, sb: dict) -> dict:
    """Eintrag einer erkannten Erweiterung; top_left und grab in Pixeln relativ zum Schienenanfang."""
    iid, _, rar = hit
    rows = max(r for _, r in cells) + 1
    return {'id': iid, 'r': rar, 'conf': 0.9, 'unsure': False, 'expansion': True, 'rot': None,
            'cells_rel': [list(c) for c in sorted(cells, key=lambda p: (p[1], p[0]))],
            'box': [round(float(top_left[0])), round(float(top_left[1] + sb['track'][0])), 0, rows],
            'grab': [round(float(grab[0])), round(float(grab[1] + sb['track'][0]))],
            'list_y': round(float(top_left[1] + sb['offset']), 1), 'h': rows}


def _bp_from_slots(orphans: list, k: int, unit: float, h: int, shapes: list, sb: dict, edges: tuple) -> list:
    """Ersatzweg: Erweiterungen allein an ihren Faechern erkennen, wenn der Umriss zerfallen ist (live 12.12.2026:
    das gelbe "!" darueber teilte den Umriss einer 1x1-Erweiterung, Breite 26 statt >= 28 Einheiten). Faecher im
    Abstand BP_CELL bilden eine Gruppe; ihre Form muss eine Backpack_*-Form sein. Am Bildrand muss eine ganze Zelle
    Abstand bleiben (sonst evtl. angeschnitten: unten koennte ein weiteres Fach fehlen), ausser die Liste endet dort."""
    step, out, left = BP_CELL * unit / k, [], list(orphans)
    while left:
        group, todo = [], [left.pop(0)]
        while todo:
            b = todo.pop()
            group.append(b)
            near = [o for o in left if (abs(o[0] - b[0]) <= 2 and abs(abs(o[1] - b[1]) - step) <= 2)
                    or (abs(o[1] - b[1]) <= 2 and abs(abs(o[0] - b[0]) - step) <= 2)]
            for o in near:
                left.remove(o)
            todo += near
        y0, y1 = min(b[1] for b in group), max(b[3] for b in group)
        if (y0 < step and not edges[0]) or (h - y1 < step and not edges[1]):
            continue                                       # evtl. angeschnitten: anderes Bild der Durchsicht zaehlt
        sx = min(b[0] for b in group)
        cells = frozenset((int(round((b[0] - sx) / step)), int(round((b[1] - y0) / step))) for b in group)
        hit = [sh for sh in shapes if sh[1] == cells]
        if not hit:
            continue
        first = min(group, key=lambda b: (b[1], b[0]))
        grab = [(first[0] + first[2]) * k / 2, (first[1] + first[3]) * k / 2]
        top_left = ((sx - BP_SLOT_LEFT) * k, (y0 - BP_SLOT_TOP) * k)
        out.append(_bp_entry(hit[0], cells, top_left, grab, sb))
    return out
