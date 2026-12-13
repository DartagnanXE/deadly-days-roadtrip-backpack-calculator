"""Findet das Inventar-Raster im Bildschirmfoto: Zellabstand, Ursprung, nutzbare Zellen.

Geometrie (gemessen an analyse/spielfeld.png): Eine Zelle sind 22 Pixel-Art-Einheiten, davon 21 Einheiten
Feld (leere Zelle: dunkelbrauner Rahmen, Innen Taschenbraun; belegte Zelle: farbige Kachel) und 1 Einheit
Fuge in Taschenbraun rechts/unten. Der Zellabstand in Bildpixeln ist variabel (Feld waechst, Spiel skaliert).

Nur numpy + Pillow (laeuft unter Windows-Python ohne scipy).
"""
from __future__ import annotations

from collections import deque

import logging

import numpy as np
from PIL import Image

LOG = logging.getLogger('rechner.detect_grid')
UNITS = 22                       # Pixel-Art-Einheiten je Zelle (21 Feld + 1 Fuge)
BAG = np.array([98, 69, 59])     # Taschenbraun: Fuge und Innenflaeche leerer Zellen
OUTLINE = np.array([82, 59, 50])  # dunkler Rahmen leerer Zellen
FRAME = np.array([93, 66, 56])   # Taschenrand ausserhalb des Rasters
BROWN_TOL = 16.0                 # Farbabstand fuer "braun" (Weichzeichnung durch 80 %-Skalierung)
# Kachelfarben je Seltenheit: Hauptfarbe aus Inventory/Rarities/*.uasset (linear -> sRGB) x 0,87
# (Abdunklung durch Kacheltextur, gemessen an analyse/spielfeld.png); Character gemessen.
RARITY_COLORS = {
    'Common': (168, 168, 168), 'Uncommon': (124, 192, 139), 'Rare': (102, 167, 196),
    'Epic': (195, 117, 195), 'Super': (187, 85, 85), 'Legendary': (213, 172, 101),
    'Mythic': (199, 126, 95), 'Ultimate': (110, 117, 168), 'Special': (67, 67, 67),
    'Character': (112, 92, 76),
}
TILE_TOL = 40.0                  # Farbabstand Kachel (Glanzverlauf, Weichzeichnung)
# Character-Braun liegt nahe am Taschenbraun, Special (Farbe nicht gemessen, NEEDS_REVIEW) nahe an Grau
# und am Taschenrand -> enger.
NARROW_TOL = {'Character': 14.0, 'Special': 14.0}
EDGE_TILE_MIN = 0.5        # Randstreifen einer Zelle: so viel Kachelfarbe = Item, auch wenn das Symbol innen alles deckt
TILE_STRIDE = 4                  # Raster fuer die grobe Kachelmaske in bag_region
REGION_GROW = 1.3                # mit Kacheln so viel groesser: Tasche war ohne Kacheln zerfallen
GLOSS = 0.4                      # Glanzverlauf: Kachelfarbe bis zu 40 % Richtung Weiss
PITCH_MIN, PITCH_MAX = 24.0, 160.0
MAX_COLS, MAX_ROWS = 14, 12          # Spielrahmen (groesster Rucksack)
MIN_CELLS = 4                    # darunter gilt das Inventar als nicht sichtbar (Startrucksack ist klein)
WOOD = np.array([66, 49, 36])    # Holz der Lagerspalte links (gemessen an analyse/lager_23.png, spielfeld.png)
WOOD_TOL = 12
WOOD_COL_FRAC = 0.25             # Spalte gilt als Lagerholz, wenn so viel ihrer Hoehe Holz ist
PANEL_MAX_X = 0.4                # Lagerspalte liegt im linken Bildteil
PANEL_MARGIN = 0.06              # Vorhang/Rand rechts neben dem Holz (Anteil der Bildbreite)
COLS = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ'


def cell_name(col: int, row: int) -> str:
    return f'{COLS[col]}{row + 1}'


def to_array(img) -> np.ndarray:
    if isinstance(img, np.ndarray):
        return img[..., :3].astype(np.float32)
    return np.asarray(img.convert('RGB')).astype(np.float32)


def _dist(a: np.ndarray, color: np.ndarray) -> np.ndarray:
    return np.sqrt(((a - color) ** 2).sum(axis=-1))


def brown_mask(a: np.ndarray) -> np.ndarray:
    """Pixel in Taschen-, Rahmen- oder Fugenbraun."""
    d = np.minimum(np.minimum(_dist(a, BAG), _dist(a, OUTLINE)), _dist(a, FRAME))
    return d < BROWN_TOL


def _largest_span(profile: np.ndarray, frac: float, win: int) -> tuple[int, int] | None:
    """Laengster zusammenhaengender Abschnitt, in dem das geglaettete Profil >= frac * max ist."""
    win = max(1, min(win, len(profile)))
    profile = np.convolve(profile, np.ones(win) / win, mode='same')
    if profile.max() <= 0:
        return None
    on = profile >= frac * profile.max()
    best, start = None, None
    for i, v in enumerate(list(on) + [False]):
        if v and start is None:
            start = i
        elif not v and start is not None:
            if best is None or i - start > best[1] - best[0]:
                best = (start, i)
            start = None
    return best


def stash_panel_right(a: np.ndarray) -> int:
    """Rechte Kante der Lagerspalte (Holz links im Bild) inkl. Rand; 0, wenn keine sichtbar ist.
    Die Lagerspalte enthaelt Taschenbraun (Tuer unten) und darf nicht als Tasche gelten.
    Nur die linken PANEL_MAX_X der Spalten werden geprueft (Spalten sind unabhaengig, gleiches Ergebnis);
    gemessen nativ t3: 0,11 -> 0,04 s je Aufruf (tests/out/forschung/r2_detect_bericht.md)."""
    sub = a[:, :int(np.ceil(PANEL_MAX_X * a.shape[1]))]
    wood = np.abs(sub - WOOD).sum(axis=-1) < WOOD_TOL
    xs = np.where(wood.mean(axis=0) > WOOD_COL_FRAC)[0]
    xs = xs[xs < PANEL_MAX_X * a.shape[1]]
    if len(xs) == 0:
        return 0
    return int(xs.max() + PANEL_MARGIN * a.shape[1])


def _tile_mask(a: np.ndarray) -> np.ndarray:
    """Pixel in einer Kachelfarbe (grob, jedes TILE_STRIDE-te Pixel): Ein dicht belegter Rucksack ist in der Mitte
    kaum braun; ohne Kacheln zerfiel er in Teilstuecke (live 12.12.2026: abgesetzter linker Arm, Mitte voller Items)."""
    s = a[::TILE_STRIDE, ::TILE_STRIDE]
    hit = np.zeros(s.shape[:2], bool)
    for name in RARITY_COLORS:
        if name not in NARROW_TOL:                       # Character/Special liegen zu nah an Braun und Grau
            hit |= tile_distance(s, name) < TILE_TOL
    full = np.repeat(np.repeat(hit, TILE_STRIDE, axis=0), TILE_STRIDE, axis=1)
    return full[:a.shape[0], :a.shape[1]]


def _region(m: np.ndarray) -> tuple[int, int, int, int] | None:
    win = max(m.shape) // 16                     # glaettet ueber etwa zwei Zellen
    xs = _largest_span(m.sum(axis=0).astype(np.float32), 0.2, win)
    if xs is None:
        return None
    ys = _largest_span(m[:, xs[0]:xs[1]].sum(axis=1).astype(np.float32), 0.2, win)
    if ys is None:
        return None
    return xs[0], ys[0], xs[1], ys[1]


def bag_region(a: np.ndarray, panel: int | None = None) -> tuple[int, int, int, int] | None:
    """Grobe Lage der Tasche: Bereich mit vielen braunen Pixeln (x0, y0, x1, y1), Lagerspalte ausgenommen.
    panel = stash_panel_right(a), falls schon bekannt; Braunmaske nur rechts davon (links ohnehin False).
    Zerfaellt die Tasche ohne Kacheln in ein Teilstueck (dicht belegte Mitte), gilt der Bereich mit Kacheln."""
    left = stash_panel_right(a) if panel is None else panel
    m = np.zeros(a.shape[:2], bool)
    m[:, left:] = brown_mask(a[:, left:])
    reg = _region(m)
    m[:, left:] |= _tile_mask(a[:, left:])
    wide = _region(m)
    if reg is None or (wide is not None and _area(wide) > REGION_GROW * _area(reg) and _contains(wide, reg)):
        return wide
    return reg


def _contains(outer: tuple[int, int, int, int], inner: tuple[int, int, int, int]) -> bool:
    """Der Kachelbereich muss die Mitte der braunen Tasche enthalten (sonst gewinnt z. B. eine fremde graue Flaeche)."""
    cx, cy = (inner[0] + inner[2]) / 2, (inner[1] + inner[3]) / 2
    return outer[0] <= cx <= outer[2] and outer[1] <= cy <= outer[3]


def _area(reg: tuple[int, int, int, int]) -> int:
    return (reg[2] - reg[0]) * (reg[3] - reg[1])


def _edge_profile(a: np.ndarray, axis: int) -> np.ndarray:
    """Summe der Farbspruenge quer zur Achse; Index i = Kante zwischen Pixel i-1 und i."""
    d = np.abs(np.diff(a, axis=axis)).sum(axis=-1)
    p = d.sum(axis=1 - axis)
    return np.concatenate([[0.0], p])


def _comb(profile: np.ndarray, pitch: float, phases: np.ndarray, width: float) -> np.ndarray:
    """Kontrast je Phase: Kanten an Zellgrenzen minus Kanten auf Zellmitte."""
    n = len(profile)
    cs = np.concatenate([[0.0], np.cumsum(profile)])
    k = np.arange(int(n / pitch) + 2)
    pos = phases[:, None] + k[None, :] * pitch           # Zellgrenzen
    mid = pos + pitch / 2
    w = max(1.0, width)

    def window(c):
        lo = np.clip(np.round(c - w).astype(int), 0, n)
        hi = np.clip(np.round(c + w).astype(int) + 1, 0, n)
        valid = (c - w >= 0) & (c + w < n)
        s = (cs[hi] - cs[lo]) * valid
        return s.sum(axis=1), valid.sum(axis=1)

    s_on, n_on = window(pos)
    s_off, n_off = window(mid)
    # je Fensterbreite normiert, sonst bevorzugt der Kamm grosse Abstaende (breiteres Fenster)
    return (s_on / np.maximum(n_on, 1) - s_off / np.maximum(n_off, 1)) / (2 * w + 1)


def _regress_teeth(profile: np.ndarray, pitch: float, phase: float) -> tuple[float, float]:
    """Verfeinert Abstand und Phase: Schwerpunkt der Kanten je Zellgrenze, dann gewichtete Gerade."""
    n = len(profile)
    for _ in range(3):
        ks, cs, ws = [], [], []
        for k in range(-1, int(n / pitch) + 2):
            t = phase + k * pitch
            lo, hi = int(round(t - pitch / 6)), int(round(t + pitch / 6)) + 1
            if lo < 0 or hi > n:
                continue
            seg = profile[lo:hi]
            mass = seg.sum()
            if mass <= 0:
                continue
            ks.append(k)
            cs.append((seg * np.arange(lo, hi)).sum() / mass)
            ws.append(mass)
        if len(ks) < 3:
            break
        ks, cs, ws = np.array(ks, float), np.array(cs), np.array(ws)
        keep = ws >= 0.3 * np.median(ws)
        if keep.sum() < 3:
            break
        A = np.stack([ks[keep], np.ones(keep.sum())], axis=1) * np.sqrt(ws[keep])[:, None]
        sol, *_ = np.linalg.lstsq(A, cs[keep] * np.sqrt(ws[keep]), rcond=None)
        pitch, phase = float(sol[0]), float(sol[1])
    return pitch, phase


def _gap_score(bag: np.ndarray, p: float, phase: float) -> tuple[float, float]:
    """Fugenmodell fuer einen Abstand: braune Fuge (1 Einheit) vor jedem Zellanfang, links und rechts
    davon Rahmen oder Kachelrand (nicht taschenbraun). bag = Anteil taschenbrauner Pixel je Spalte;
    t ist der erste Pixel der Zelle. Rueckgabe (Wert, beste Phase nahe `phase`)."""
    n = len(bag)
    xs = np.arange(n, dtype=float)
    u = p / UNITS
    phases = np.arange(phase - 3, phase + 3.01, 0.25)
    k = np.arange(-1, int(n / p) + 2)
    t = phases[:, None] + k[None, :] * p
    valid = (t - 2 * u >= 0) & (t + u < n - 1)
    # Kante Fuge->Zelle bei t und Kante Zelle->Fuge bei t-u (je Pixel genau)
    val = (np.interp(t - 1, xs, bag) - np.interp(t, xs, bag)
           + np.interp(t - u, xs, bag) - np.interp(t - u - 1, xs, bag))
    sc = (val * valid).sum(axis=1) / np.maximum(valid.sum(axis=1), 1)
    i = int(np.argmax(sc))
    return float(sc[i]), float(phases[i])


def _refine_gap(bags: list, pitch: float, phases: list) -> tuple[float, list]:
    """Feinabgleich am Fugenmodell, gemeinsamer Abstand fuer beide Achsen (quadratische Zellen)."""
    best = (pitch, list(phases), -np.inf)
    for p in np.arange(pitch - REFINE_SPAN, pitch + REFINE_SPAN + 0.01, 0.02):
        res = [_gap_score(bag, p, ph) for bag, ph in zip(bags, phases)]
        total = sum(r[0] for r in res)
        if total > best[2]:
            best = (float(p), [r[1] for r in res], total)
    return best[0], best[1]


HARMONIC_GAIN = 0.5              # Verdoppeln, wenn der doppelte Abstand so stark ungleich trifft
REFINE_SPAN = 1.0                # Suchbreite Feinabgleich Zellabstand (px)


def _comb_curve(profile: np.ndarray, pitches: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Bester Kammwert und Phase je Zellabstand."""
    scores, phs = np.empty(len(pitches)), np.empty(len(pitches))
    for j, pitch in enumerate(pitches):
        phases = np.arange(0, pitch, 1.0)
        sc = _comb(profile, pitch, phases, pitch / UNITS * 1.5)
        i = int(np.argmax(sc))
        scores[j], phs[j] = sc[i], phases[i]
    return scores, phs


def _is_subharmonic(profile: np.ndarray, pitch: float, phase: float) -> float:
    """Verhaeltnis Kamm bei doppeltem Abstand (bessere der zwei Phasen) zu Kamm beim Abstand, gleiche
    Fensterbreite. Echter Abstand: beim Verdoppeln liegen auch die Gegenzaehne auf Zellgrenzen -> ~0.
    Halber Abstand: eine der zwei Phasen trifft nur echte Grenzen -> gross."""
    w = pitch / UNITS * 1.5
    base = float(_comb(profile, pitch, np.array([phase]), w)[0])
    if base <= 0:
        return 0.0
    dbl = _comb(profile, 2 * pitch, np.array([phase, phase + pitch]), w)
    return float(dbl.max()) / base


def _undo_subharmonic(profiles: list, pitches: np.ndarray, curves: list, i: int) -> int:
    """Halber Zellabstand (Kamm trifft auch Zellmitten, z. B. Symbolkanten) -> verdoppeln."""
    while True:
        near = np.nonzero(np.abs(pitches - 2 * pitches[i]) <= 0.25)[0]
        if len(near) == 0:
            return i
        gain = np.mean([_is_subharmonic(p, float(pitches[i]), float(ph[i])) for p, (_, ph) in zip(profiles, curves)])
        if gain < HARMONIC_GAIN:
            return i
        i = int(near[0])


def fit_grid(profiles: list, bags: list) -> tuple[float, list]:
    """Gemeinsamer Zellabstand und Phase je Achse aus den Kantenprofilen (x, y)."""
    lim = min(PITCH_MAX, min(len(p) for p in profiles) / 3)
    pitches = np.arange(PITCH_MIN, lim, 0.25)
    if len(pitches) == 0:
        return 0.0, [0.0 for _ in profiles]
    curves = [_comb_curve(p, pitches) for p in profiles]
    total = sum(sc / max(float(sc.max()), 1e-6) for sc, _ in curves)
    i = _undo_subharmonic(profiles, pitches, curves, int(np.argmax(total)))
    fits = [_regress_teeth(p, float(pitches[i]), float(ph[i])) for p, (_, ph) in zip(profiles, curves)]
    pitch = float(np.mean([f[0] for f in fits]))
    return _refine_gap(bags, pitch, [f[1] for f in fits])


def tile_distance(px: np.ndarray, rarity: str) -> np.ndarray:
    """Abstand zur Kachelfarbe einer Seltenheit inkl. Glanzverlauf (Strecke Grundfarbe -> heller)."""
    base = np.array(RARITY_COLORS[rarity], dtype=np.float32)
    light = base + GLOSS * (255 - base)
    d = light - base
    t = np.clip(((px - base) * d).sum(axis=-1) / max(float((d * d).sum()), 1e-6), 0, 1)
    return np.sqrt(((px - (base + t[..., None] * d)) ** 2).sum(axis=-1))


def tile_fraction(px: np.ndarray) -> float:
    """Anteil der Pixel in irgendeiner Kachelfarbe."""
    px = px.reshape(-1, 3)
    hit = np.zeros(len(px), bool)
    for name in RARITY_COLORS:
        hit |= tile_distance(px, name) < NARROW_TOL.get(name, TILE_TOL)
    return float(hit.mean())


def classify_cell(a: np.ndarray, x: float, y: float, pitch: float) -> str:
    """'empty' (leere braune Zelle), 'item' (Kachel) oder 'out' (kein Feld)."""
    unit = pitch / UNITS
    h, w = a.shape[:2]
    x0, y0 = int(round(x)), int(round(y))
    x1, y1 = int(round(x + 21 * unit)), int(round(y + 21 * unit))
    if x0 < 0 or y0 < 0 or x1 > w or y1 > h:
        return 'out'
    c = a[y0:y1, x0:x1]
    ins = max(1, int(round(3 * unit)))
    inner = c[ins:-ins, ins:-ins]
    r = max(1, int(round(unit)))
    ring = np.concatenate([c[:r].reshape(-1, 3), c[-r:].reshape(-1, 3),
                           c[:, :r].reshape(-1, 3), c[:, -r:].reshape(-1, 3)])
    ring_outline = (_dist(ring, OUTLINE) < BROWN_TOL * 0.8).mean()
    inner_bag = (_dist(inner, BAG) < BROWN_TOL * 0.8).mean()
    if ring_outline > 0.5 and inner_bag > 0.6:
        return 'empty'
    if tile_fraction(inner) >= 0.25:
        return 'item'
    # Grosses Symbol (z. B. Uran, Speziell 1x1) verdeckt fast den ganzen Innenbereich: der Kachelhintergrund bleibt
    # am Rand sichtbar. Gemessen 12.12.: Uran-Rand 0,89 Kachelfarbe, alle 1508 echten Nicht-Felder aus 35 Bildern 0,0.
    band = np.ones(c.shape[:2], bool)
    band[:r] = band[-r:] = False
    band[:, :r] = band[:, -r:] = False
    band[ins:-ins, ins:-ins] = False
    if tile_fraction(c[band]) >= EDGE_TILE_MIN:
        return 'item'
    return 'out'


def _components(cells: dict) -> list[set]:
    """Zusammenhaengende Gruppen nutzbarer Zellen (4er-Nachbarschaft)."""
    seen, comps = set(), []
    for start in cells:
        if start in seen:
            continue
        comp, q = set(), deque([start])
        seen.add(start)
        while q:
            cx, cy = q.popleft()
            comp.add((cx, cy))
            for n in ((cx + 1, cy), (cx - 1, cy), (cx, cy + 1), (cx, cy - 1)):
                if n in cells and n not in seen:
                    seen.add(n)
                    q.append(n)
        comps.append(comp)
    return sorted(comps, key=len, reverse=True)


FRAME_X, FRAME_Y = 702.3 / 1920, 148.4 / 1080     # linke obere Ecke des 14x12-Rahmens (live gemessen)
FRAME_PITCH = 65.795 / 1920


def frame_rect(w: int, h: int):
    """Spielrahmen (x0, y0, x1, y1) fuer Vollbild 16:9, sonst None."""
    if w < 1600 or abs(w / h - 16 / 9) > 0.05:
        return None
    x0, y0, p = FRAME_X * w, FRAME_Y * h, FRAME_PITCH * w
    return x0, y0, x0 + MAX_COLS * p, y0 + MAX_ROWS * p


def _bag_component(comps: list, reg: tuple, ox: float, oy: float, pitch: float) -> set | None:
    """Die Zellgruppe, die am meisten mit der Taschen-Region ueberlappt (nicht einfach die groesste)."""
    rx0, ry0, rx1, ry1 = reg

    def inside(comp):
        return sum(1 for c, r in comp
                   if rx0 <= ox + (c + .5) * pitch <= rx1 and ry0 <= oy + (r + .5) * pitch <= ry1)
    best = max(comps, key=lambda cp: (inside(cp), len(cp)), default=None)
    return best if best is not None and inside(best) > 0 else None


# ---------------- Koop-Ansicht (zwei Rucksaecke, blau | gruen) ----------------
# GIF-Einzelbilder der Steam-Seite: Umriss links blau (83, 147, 181), rechts gruen (85, 187, 102),
# je eine waagrechte Linie ueber der eigenen Haelfte und eine senkrechte an der Grenze. Schwellen an den GIFs
# gemessen; an einem echten 1920x1080-Koop-Bild noch nicht geprueft (NEEDS_REVIEW).
COOP_RUN = 0.18          # waagrechte Linie: zusammenhaengend mindestens so viel der Bildbreite (Kacheln: max. 3 Zellen)
COOP_THIN = 0.5          # ober-/unterhalb der Linie hoechstens dieser Anteil gleichfarbig (Kacheln sind hoch)
_coop_detect = False      # Koop-Erkennung (experimentell) nur, wenn der Spieler den Schalter einschaltet (server.set_coop)


def set_coop_detect(on: bool) -> None:
    """Koop-Erkennung ein-/ausschalten (Standard aus: kein detect_coop je Scan, keine Fehlalarme)."""
    global _coop_detect
    _coop_detect = bool(on)


def coop_detect_on() -> bool:
    return _coop_detect


def _player_masks(a: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(blau, gruen): kraeftige Spielerfarben (Rare-/Uncommon-Kacheln fallen auch hinein, Linien trennt _hrun)."""
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    blue = (b - r > 60) & (b - g > 15) & (b > 120)
    green = (g - r > 60) & (g - b > 40) & (g > 120)
    return blue, green


def _longest_run(row: np.ndarray, bridge: int) -> tuple[int, int]:
    """Laengster Lauf (x0, x1) in einer 0/1-Zeile; Luecken bis bridge Pixel (Dithering, Weichzeichnung) zaehlen mit."""
    d = np.diff(np.concatenate(([0], row.astype(np.int8), [0])))
    starts, ends = np.nonzero(d == 1)[0], np.nonzero(d == -1)[0]
    best, cur = (0, 0), None
    for x0, x1 in zip(starts, ends):
        cur = (cur[0], int(x1)) if cur is not None and x0 - cur[1] <= bridge else (int(x0), int(x1))
        if cur[1] - cur[0] > best[1] - best[0]:
            best = cur
    return best


def _hrun(mask: np.ndarray, min_len: int, thin: int) -> tuple[int, int, int] | None:
    """Laengste duenne waagrechte Linie: (y, x0, x1) oder None. Je Zeile zusammen mit den Nachbarzeilen."""
    best = None
    h = mask.shape[0]
    for y in np.nonzero(mask.sum(axis=1) >= min_len // 2)[0]:
        x0, x1 = _longest_run(mask[max(0, y - 1):y + 2].any(axis=0), max(2, thin // 2))
        if x1 - x0 < min_len or (best is not None and x1 - x0 <= best[2] - best[1]):
            continue
        above = mask[max(0, y - thin), x0:x1].mean()
        below = mask[min(h - 1, y + thin), x0:x1].mean()
        if min(above, below) <= COOP_THIN:
            best = (int(y), x0, x1)
    return best


def detect_coop(img) -> dict | None:
    """Koop-Ansicht erkennen: blaue Linie links, gruene rechts, auf gleicher Hoehe und aneinander anschliessend.
    Rueckgabe dict(split_x (Pixel der Grenze), line_y, blue=(x0, x1), green=(x0, x1)) oder None (Einzelspieler)."""
    a = to_array(img)
    h, w = a.shape[:2]
    blue, green = _player_masks(a)
    thin = max(4, round(w / 300))
    lb = _hrun(blue, int(COOP_RUN * w), thin)
    lg = _hrun(green, int(COOP_RUN * w), thin)
    if lb is None or lg is None or abs(lb[0] - lg[0]) > max(3, h // 100):
        return None
    gap = lg[1] - lb[2]
    if not -0.02 * w <= gap <= 0.03 * w:
        return None
    return dict(split_x=(lb[2] + lg[1]) / 2, line_y=(lb[0] + lg[0]) / 2, blue=(lb[1], lb[2]), green=(lg[1], lg[2]))


def _clear_coop_lines(a: np.ndarray, co: dict) -> np.ndarray:
    """Kopie ohne Koop-Umriss: Linienpixel (waagrecht ueber dem Feld, senkrecht an der Grenze) in Rahmen- bzw.
    Fugenbraun, damit Taschen-Region und Raster wie im Einzelspieler gefunden werden."""
    out = a.copy()
    blue, green = _player_masks(a)
    line = blue | green
    w = a.shape[1]
    t = max(4, round(w / 300))
    y, x0, x1 = int(round(co['line_y'])), co['blue'][0], co['green'][1]
    band = np.zeros(line.shape, bool)
    band[max(0, y - t):y + t + 1, x0:x1] = True
    out[band & line] = FRAME
    sx = int(round(co['split_x']))
    band[:] = False
    band[y + t + 1:, max(0, sx - t):sx + t + 1] = True
    out[band & line] = BAG
    return out


def detect(img, panel: int | None = None, coop: bool | None = None) -> dict | None:
    """Raster finden. Rueckgabe None, wenn kein Inventar sichtbar (< MIN_CELLS Zellen)."""
    return detect_array(to_array(img), panel, coop)


# Feste Lage des Spielrasters (Ecke A1, Feldabstand) bei 1920x1080. Gemessen 13.12.2026 an allen Inventarbildern im Bus:
# x 700,8-702,0, y 146,8-147,9, Abstand 65,9-66,0
GRID_X, GRID_Y, GRID_PITCH = 701.0 / 1920, 147.0 / 1080, 66.0 / 1920
GRID_OFF = 2.5                   # so viele px darf die Messung abweichen, bevor das feste Raster gegenprueft


def _fit(a: np.ndarray, reg: tuple) -> tuple | None:
    """Raster aus den Kanten der Tasche: (x und y der ersten Zelle im Bild, Abstand) oder None."""
    rx0, ry0, rx1, ry1 = reg
    sub = a[ry0:ry1, rx0:rx1]
    if sub.shape[0] < 3 * PITCH_MIN or sub.shape[1] < 3 * PITCH_MIN:
        return None
    bag = (_dist(sub, BAG) < BROWN_TOL * 0.8).astype(np.float32)
    pitch, (phx, phy) = fit_grid([_edge_profile(sub, axis=1), _edge_profile(sub, axis=0)],
                                 [bag.mean(axis=0), bag.mean(axis=1)])
    if pitch < PITCH_MIN:
        return None
    return _to_corner(rx0 + phx, ry0 + phy, pitch)


def _to_corner(x, y, pitch) -> tuple:
    return x - np.ceil(x / pitch) * pitch, y - np.ceil(y / pitch) * pitch, pitch    # Gitter ueber das ganze Bild


def _fixed_grid(a: np.ndarray, fit: tuple | None) -> tuple | None:
    """Festes Spielraster, wenn die Messung davon abweicht (live 13.12.2026: kleiner, treppenfoermiger Rucksack mit
    wenigen Items, Messung 6 px zu tief -> 5 statt 18 Felder, „Unknown“); sonst None (Messung gilt)."""
    h, w = a.shape[:2]
    x, y, p = GRID_X * w, GRID_Y * h, GRID_PITCH * w
    if fit is not None:
        off = [abs((u - v + p / 2) % p - p / 2) for u, v in ((fit[0] + round((x - fit[0]) / fit[2]) * fit[2], x),
                                                             (fit[1] + round((y - fit[1]) / fit[2]) * fit[2], y))]
        if max(off) <= GRID_OFF and abs(fit[2] - p) <= 0.5:
            return None
    return _to_corner(x, y, p)


def _bag_cells(a, ox, oy, pitch, left, fr, reg) -> tuple:
    """(Zellen der Tasche, Zustand je Zelle) fuer ein Raster; (None, ...) ohne Tasche."""
    states = {}
    for r in range(int((a.shape[0] - oy) / pitch) + 1):
        for c in range(int((a.shape[1] - ox) / pitch) + 1):
            if ox + c * pitch < left:                    # Lagerspalte gehoert nicht zum Feld
                continue
            if fr is not None:                           # nur im 14x12-Rahmen (unten liegt z. B. das rote Banner)
                cx, cy = ox + (c + 0.5) * pitch, oy + (r + 0.5) * pitch
                if not (fr[0] <= cx <= fr[2] and fr[1] <= cy <= fr[3]):
                    continue
            s = classify_cell(a, ox + c * pitch, oy + r * pitch, pitch)
            if s != 'out':
                states[(c, r)] = s
    return _bag_component(_components(states), reg, ox, oy, pitch), states


def grid_result(ox, oy, pitch, comp, states) -> dict | None:
    """Raster und Felderlisten aus den Zellen der Tasche; None, wenn groesser als der Spielrahmen."""
    span_c = max(c for c, _ in comp) - min(c for c, _ in comp) + 1
    span_r = max(r for _, r in comp) - min(r for _, r in comp) + 1
    if span_c > MAX_COLS or span_r > MAX_ROWS:
        return None                                      # groesser als der Spielrahmen: kein Rucksack (z. B. Kampfbild)
    c0 = min(c for c, _ in comp)
    r0 = min(r for _, r in comp)
    cols = max(c for c, _ in comp) - c0 + 1
    rows = max(r for _, r in comp) - r0 + 1
    usable, empty, occupied, outside = [], [], [], []
    for r in range(rows):
        for c in range(cols):
            key = (c + c0, r + r0)
            name = cell_name(c, r)
            if key in comp:
                usable.append(name)
                (empty if states[key] == 'empty' else occupied).append(name)
            else:
                outside.append(name)
    res = {
        'grid': {'x0': round(float(ox + c0 * pitch), 2), 'y0': round(float(oy + r0 * pitch), 2),
                 'pitch': round(float(pitch), 3), 'cols': cols, 'rows': rows},
        'cells_usable': usable, 'empty': empty, 'occupied': occupied, 'outside': outside,
    }
    return res


def detect_array(a: np.ndarray, panel: int | None = None, coop: bool | None = None) -> dict | None:
    """Wie detect, fuer ein Array aus to_array; panel = stash_panel_right(a), falls schon berechnet
    (vorher bis zu 3 Aufrufe je Bild allein hier, gemessen r2_detect_bericht.md).
    coop: Koop-Ansicht suchen (None = Schalter set_coop_detect, Standard aus)."""
    co = detect_coop(a) if (_coop_detect if coop is None else coop) else None
    if co is not None:
        a = _clear_coop_lines(a, co)
    left = stash_panel_right(a) if panel is None else panel
    reg = bag_region(a, left)
    fr = frame_rect(a.shape[1], a.shape[0]) if left else None
    fit = _fit(a, reg) if reg is not None else None
    comp, states = _bag_cells(a, *fit, left, fr, reg) if fit else (None, {})
    fixed = _fixed_grid(a, fit) if fr is not None else None
    if fixed is not None:                                # gemessenes Raster weicht vom festen ab: das bessere gilt
        comp2, states2 = _bag_cells(a, *fixed, left, fr, reg or tuple(int(v) for v in fr))
        if comp2 is not None and len(comp2) > len(comp or ()):
            LOG.info('Raster: feste Lage statt Messung (%d statt %d Felder)', len(comp2), len(comp or ()))
            fit, comp, states = fixed, comp2, states2
    if comp is None or len(comp) < MIN_CELLS:
        return None
    ox, oy, pitch = fit
    res = grid_result(ox, oy, pitch, comp, states)
    if res is None:
        return None
    if co is not None:                                   # Grenze in Pixeln; Spalte rechnet coop_split nach Reframe
        res['coop'] = {'split_x': round(float(co['split_x']), 1)}
    return res


def coop_split(res: dict) -> dict | None:
    """Koop-Grenze als Board-Feld {'split_col': n} aus res['coop']['split_x'] und res['grid'] (nach reframe);
    None ohne Koop oder wenn die Grenze nicht im Raster liegt."""
    co, g = res.get('coop'), res.get('grid') or {}
    if not co or not g.get('pitch'):
        return None
    n = int(round((co['split_x'] - g['x0']) / g['pitch']))
    return {'split_col': n} if 1 <= n < g.get('cols', 0) else None


if __name__ == '__main__':
    import json
    import sys
    res = detect(Image.open(sys.argv[1]))
    sys.stdout.write(json.dumps(res, indent=1) + '\n')
