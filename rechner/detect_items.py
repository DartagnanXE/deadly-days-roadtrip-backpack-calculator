"""Erkennt die Items im Inventar: Symbolvergleich, Form-Abgleich, Seltenheit aus der Kachelfarbe.

Ablauf: Raster finden (detect_grid) -> Feld auf CELL px je Zelle umrechnen -> fuer jedes Item, jede
Drehung und Skala das Original-Symbol an jede passende Rasterposition legen (alle Formzellen belegt) und
die normierte Korrelation der Symbolpixel messen -> gierige Auswahl ohne Ueberlappung, mit Abgleich der
Kachelfugen -> Seltenheit aus den Kachelpixeln neben dem Symbol.

Ausgabe nach DESIGN.md (Abschnitt "Schnittstelle"). Nur numpy + Pillow.
"""
from __future__ import annotations

import ctypes
import glob
import json
import os
import threading
from collections import deque
from contextlib import contextmanager
from functools import lru_cache

import numpy as np
from PIL import Image

try:
    from . import detect_grid
except ImportError:  # Aufruf als Skript
    import detect_grid  # type: ignore

ICON_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'daten', 'spiel', 'icons')
CELL = 44                     # Vergleichsaufloesung: px je Zelle (Symbol: 22 Einheiten je Zelle)
UNIT = CELL / detect_grid.UNITS
SCALES = (1.0, 0.8, 0.6)      # Spiel zeichnet manche Symbole kleiner (z. B. Flasche, Molotow: 0,6)
SCALE_PENALTY = 0.02          # kleine Strafe fuer verkleinerte Darstellung (seltener)
MAX_PIXELS = 700              # Stichprobe je Vorlage (Laufzeit)
MIN_PIXELS = 25
GRAY_MIN = 0.85               # Graustufen-Abgleich abgeschalteter (ausgegrauter) Items: Mindest-Korrelation
GRAY_LEAD = 0.08              # Vorsprung vor der naechstbesten anderen Vorlage
LUM = np.array([0.299, 0.587, 0.114], np.float32)
MIN_SCORE = 0.45              # darunter kein Treffer
SURE_SCORE = 0.75             # darunter "unsicher"
SURE_MARGIN = 0.04            # Abstand zum besten anderen Item an denselben Zellen
JOIN_PENALTY = 0.08           # je Fuge, die nicht zur Form passt
RARITY_MIN_SHARE = 0.15       # Mindestanteil Pixel in der Kachelfarbe fuer "sicher"
RARITY_LEAD = 1.5             # Vorsprung vor der zweitbesten Farbe fuer "sicher"
RARITY_ORDER = ['Common', 'Uncommon', 'Rare', 'Epic', 'Super', 'Legendary', 'Mythic', 'Ultimate']
RARITY_STEP = {'Common': 0, 'Uncommon': 1, 'Rare': 2, 'Epic': 3, 'Super': 4, 'Legendary': 4,
               'Mythic': 5, 'Ultimate': 6}
# Ausnahmen von index.json (dort ItemShape_3x2_4 = 5 Zellen fuer alle 3x2-Items): die Schatzkiste zeichnet das Spiel
# als volles 3x2 (gemessen 11.12.2026, tests/data/sweep_kisten: Kachel 6 Zellen, vorher darum "Unknown")
FULL_SHAPE = {'TreasureChest': [[0, 0], [1, 0], [2, 0], [0, 1], [1, 1], [2, 1]]}


# ---------------------------------------------------------------- Vorlagen

def _rot_cells(cells: list, w: int, h: int, k: int) -> tuple[list, int, int]:
    """Dreht Zellen k-mal um 90 Grad im Uhrzeigersinn (wie np.rot90(img, -k))."""
    out = [tuple(c) for c in cells]
    for _ in range(k % 4):
        out = [(h - 1 - y, x) for x, y in out]
        w, h = h, w
    return sorted(out), w, h


def _overlay_mask(h: int, w: int, weapon: bool) -> np.ndarray:
    """True = Pixel zaehlt. Ausgeblendet (in ungedrehter Lage): Kachelrand, rotes X oben rechts,
    bei Waffen die Hand-Punkte unten links."""
    m = np.ones((h, w), bool)
    b = int(round(1.5 * UNIT))
    m[:b], m[-b:], m[:, :b], m[:, -b:] = False, False, False, False
    xs = int(round(0.3 * CELL))
    m[:xs, -xs:] = False
    if weapon:
        m[-int(round(0.3 * CELL)):, :int(round(0.5 * CELL))] = False
    return m


def _template(icon: Image.Image, cells: list, weapon: bool, scale: float, k: int) -> dict | None:
    """Vorlage: Pixelkoordinaten (relativ zur gedrehten Formbox) und Farben der Symbolpixel."""
    wc = max(x for x, _ in cells) + 1
    hc = max(y for _, y in cells) + 1
    f = CELL / detect_grid.UNITS * scale
    tw, th = max(1, round(icon.width * f)), max(1, round(icon.height * f))
    res = Image.BILINEAR if scale != 1.0 else Image.NEAREST
    t = np.rot90(np.asarray(icon.resize((tw, th), res)).astype(np.float32), -k)
    over = np.rot90(_overlay_mask(hc * CELL, wc * CELL, weapon), -k)
    rcells, rw, rh = _rot_cells(cells, wc, hc, k)
    bw, bh = rw * CELL, rh * CELL
    th, tw = t.shape[:2]
    gap = int(round(UNIT))                      # Symbol sitzt mittig auf der Kachel (Formbox ohne Fuge)
    ox, oy = int(round((bw - gap - tw) / 2)), int(round((bh - gap - th) / 2))
    canvas = np.zeros((bh, bw, 4), np.float32)
    y0, x0 = max(0, oy), max(0, ox)
    y1, x1 = min(bh, oy + th), min(bw, ox + tw)
    canvas[y0:y1, x0:x1] = t[y0 - oy:y1 - oy, x0 - ox:x1 - ox]
    keep = (canvas[..., 3] > 230) & over
    ys, xs = np.nonzero(keep)
    if len(ys) < MIN_PIXELS:
        return None
    step = max(1, int(np.ceil(len(ys) / MAX_PIXELS)))
    ys, xs = ys[::step], xs[::step]
    vals = canvas[ys, xs, :3]
    vals = vals - vals.mean()
    return {'ys': ys, 'xs': xs, 'vals': vals, 'norm': float(np.sqrt((vals ** 2).sum())) + 1e-6,
            'cells': rcells, 'w': rw, 'h': rh, 'alpha': canvas[..., 3] > 20}


def load_templates(icon_dir: str = ICON_DIR) -> tuple[dict, list]:
    """Liest index.json und baut alle Vorlagen (Item x Drehung x Skala). Ergebnis wird gecacht."""
    return _load_templates(os.path.abspath(icon_dir))


@lru_cache(maxsize=2)
def _load_templates(icon_dir: str) -> tuple[dict, list]:
    with open(os.path.join(icon_dir, 'index.json'), encoding='utf-8') as f:
        index = json.load(f)
    temps = []
    for iid, meta in sorted(index.items()):
        if not meta.get('cells') or iid.startswith('Backpack_'):
            continue
        icon = Image.open(os.path.join(icon_dir, meta['icon'])).convert('RGBA')
        for scale in SCALES:
            seen = set()
            for k in range(4):
                t = _template(icon, FULL_SHAPE.get(iid, meta['cells']), bool(meta.get('weapon')), scale, k)
                if t is None:
                    continue
                key = (tuple(t['cells']), t['vals'].tobytes()[:4096])
                if key in seen:
                    continue
                seen.add(key)
                temps.append(dict(t, id=iid, k=k, scale=scale))
    return index, temps


# ---------------------------------------------------------------- Bild vorbereiten

def to_image8(a: np.ndarray) -> Image.Image:
    """uint8-Bild fuer resample_grid; je Bild einmal erzeugen und weiterreichen (vorher je Lager-Item neu)."""
    return Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))


def resample_grid(a: np.ndarray, grid: dict, img8: Image.Image | None = None) -> np.ndarray:
    """Schneidet das Raster aus und rechnet es auf CELL px je Zelle um (Flaechenmittel).
    img8 = to_image8(a), falls schon vorhanden."""
    x0, y0, p = grid['x0'], grid['y0'], grid['pitch']
    box = (x0, y0, x0 + grid['cols'] * p, y0 + grid['rows'] * p)
    img = to_image8(a) if img8 is None else img8
    out = img.resize((grid['cols'] * CELL, grid['rows'] * CELL), Image.BOX, box=box)
    return np.asarray(out).astype(np.float32)


def cell_index(name: str) -> tuple[int, int]:
    return detect_grid.COLS.index(name[0]), int(name[1:]) - 1


def joins(S: np.ndarray, occupied: set) -> dict:
    """Fugen zwischen benachbarten belegten Zellen: True = gleiche Kachel (keine braune Fuge)."""
    out = {}
    g0, g1 = int(round(21 * UNIT)), int(round(22 * UNIT))
    lo, hi = int(round(4 * UNIT)), int(round(17 * UNIT))
    for (c, r) in occupied:
        for dc, dr in ((1, 0), (0, 1)):
            n = (c + dc, r + dr)
            if n not in occupied:
                continue
            if dc:
                strip = S[r * CELL + lo:r * CELL + hi, c * CELL + g0:c * CELL + g1]
            else:
                strip = S[r * CELL + g0:r * CELL + g1, c * CELL + lo:c * CELL + hi]
            bag = (detect_grid._dist(strip, detect_grid.BAG) < detect_grid.BROWN_TOL * 1.5).mean()
            out[((c, r), n)] = bool(bag < 0.3)
    return out


# ---------------------------------------------------------------- Seltenheit

def rarity_scores(px: np.ndarray) -> dict:
    """Anteil der Pixel je Seltenheitsfarbe."""
    px = px.reshape(-1, 3)
    if len(px) == 0:
        return {}
    return {name: float((detect_grid.tile_distance(px, name)
                         < detect_grid.NARROW_TOL.get(name, detect_grid.TILE_TOL)).mean())
            for name in detect_grid.RARITY_COLORS}


def rarity_votes(px: np.ndarray) -> dict:
    """Anteil der Pixel, deren naechste Kachelfarbe (Abstand relativ zur Toleranz) die jeweilige ist.
    Trennt ueberlappende Farben (z. B. Glanz von Common/Uncommon/Ultimate, Legendary/Mythic)."""
    px = px.reshape(-1, 3)
    if len(px) == 0:
        return {}
    names = list(detect_grid.RARITY_COLORS)
    rel = np.stack([detect_grid.tile_distance(px, n) / detect_grid.NARROW_TOL.get(n, detect_grid.TILE_TOL)
                    for n in names])
    best = rel.argmin(axis=0)
    hit = rel.min(axis=0) < 1.0
    return {n: float(((best == i) & hit).mean()) for i, n in enumerate(names)}


def cell_rarities(S: np.ndarray, c: int, r: int) -> list:
    """Plausible Seltenheiten einer Zelle, beste zuerst (Vorauswahl). Leer = keine Einschraenkung."""
    i = int(round(2 * UNIT))
    sc = rarity_scores(S[r * CELL + i:(r + 1) * CELL - i - 2, c * CELL + i:(c + 1) * CELL - i - 2])
    out = [k for k, v in sc.items() if (v > 0.3 if k in detect_grid.NARROW_TOL else v > 0.1)]
    return sorted(out, key=lambda k: -sc[k])


def _compatible_one(ladder: list, rarity: str) -> bool:
    if rarity in ('Character', 'Special') or any(x in ('Character', 'Special') for x in ladder):
        return rarity in ladder
    steps = [RARITY_STEP[x] for x in ladder if x in RARITY_STEP]
    return bool(steps) and min(steps) - 1 <= RARITY_STEP.get(rarity, -9) <= max(steps) + 1


def compatible(ladder: list, rarities: list) -> bool:
    """Passt eine der Zellfarben zur Item-Stufenleiter (eine Stufe Toleranz)?"""
    if not rarities or not ladder:
        return True
    return any(_compatible_one(ladder, r) for r in rarities)


def item_rarity(S: np.ndarray, cand: dict, ladder: list) -> tuple[str, bool, str | None]:
    """Seltenheit = Kachelfarbe (Entscheidung 09.12.2026), auch ausserhalb der Stufen aus den Spieldaten.
    Rueckgabe (Seltenheit, sicher, Hinweis); Hinweis, wenn die Farbe nicht in der Stufenleiter liegt."""
    c0, r0 = cand['anchor']
    alpha = cand['alpha']
    i = int(round(2 * UNIT))
    px = []
    for cx, cy in cand['cells']:
        ys, xs = slice(cy * CELL + i, (cy + 1) * CELL - i - 2), slice(cx * CELL + i, (cx + 1) * CELL - i - 2)
        free = ~alpha[ys, xs]
        sub = S[(r0 + cy) * CELL:(r0 + cy + 1) * CELL, (c0 + cx) * CELL:(c0 + cx + 1) * CELL]
        px.append(sub[i:CELL - i - 2, i:CELL - i - 2][free])
    sc = rarity_votes(np.concatenate(px) if px else np.zeros((0, 3)))
    if not sc or max(sc.values()) < 0.05:
        return (ladder[0] if ladder else 'Common'), False, 'Kachelfarbe nicht erkannt'
    ranked = sorted(sc, key=sc.get, reverse=True)
    seen = ranked[0]
    strong = sc[seen] >= RARITY_MIN_SHARE and sc[seen] >= RARITY_LEAD * sc[ranked[1]]
    note = None
    if ladder and seen not in ladder:
        note = f'Kachelfarbe {seen} liegt ausserhalb der Spieldaten-Stufen {"/".join(ladder)}'
    return seen, bool(strong), note


# ---------------------------------------------------------------- Symbolvergleich

def _ncc_at(S: np.ndarray, t: dict, anchors: np.ndarray, offsets: np.ndarray | None = None) -> np.ndarray:
    """Normierte Korrelation der Vorlage an mehreren Ankern (Zelle oben links der Formbox),
    optional mit Pixelversatz je Anker (offsets: n x 2, dx/dy)."""
    oy = anchors[:, 1:2] * CELL
    ox = anchors[:, 0:1] * CELL
    if offsets is not None:
        ox = ox + offsets[:, 0:1]
        oy = oy + offsets[:, 1:2]
    Y = np.clip(oy + t['ys'][None, :], 0, S.shape[0] - 1)
    X = np.clip(ox + t['xs'][None, :], 0, S.shape[1] - 1)
    v = S[Y, X]
    v = v - v.mean(axis=(1, 2), keepdims=True)
    num = np.einsum('npc,pc->n', v, t['vals'])
    den = np.sqrt(np.einsum('npc,npc->n', v, v)) * t['norm'] + 1e-6
    return num / den


OFFSETS = np.array([(dx, dy) for dy in (-1, 0, 1) for dx in (-1, 0, 1)], dtype=int)


def _best_offset(S: np.ndarray, t: dict, anchors: np.ndarray,
                 offsets: np.ndarray = OFFSETS) -> tuple[np.ndarray, np.ndarray]:
    """Bester Wert je Anker ueber +-1 px Versatz (gleicht Rundung und Weichzeichnung aus)."""
    n, m = len(anchors), len(offsets)
    rep = np.repeat(anchors, m, axis=0)
    off = np.tile(offsets, (n, 1))
    sc = _ncc_at(S, t, rep, off).reshape(n, m)
    i = sc.argmax(axis=1)
    return sc[np.arange(n), i], offsets[i]


PAD = 4                       # Rand-Padding (px): Versatz +-1 (Rucksack) und +-2 (Lager) liegt innen


class Padded:
    """Feld mit Randwiederholung (np.pad mode=edge) = np.clip-Semantik von _ncc_at, aber flacher Gather.
    Gleiche Arithmetik wie _ncc_at, also bitgleiche Werte (154/154 Bilder, r2_detect_bericht.md)."""

    def __init__(self, S: np.ndarray):
        self.S = S
        self.h, self.w = S.shape[:2]
        sp = np.pad(S, ((PAD, PAD), (PAD, PAD), (0, 0)), mode='edge')
        self.wp = sp.shape[1]
        self.flat = sp.reshape(-1, 3)

    def index(self, ys: np.ndarray, xs: np.ndarray, oy: np.ndarray, ox: np.ndarray) -> np.ndarray | None:
        """Flacher Index (n, p); None, wenn eine Koordinate ausserhalb des Paddings liegt."""
        y = oy + ys[None, :]
        x = ox + xs[None, :]
        if y.min() < -PAD or y.max() > self.h - 1 + PAD or x.min() < -PAD or x.max() > self.w - 1 + PAD:
            return None
        return (y + PAD) * self.wp + (x + PAD)

    def ncc(self, t: dict, anchors: np.ndarray, offsets: np.ndarray | None = None) -> np.ndarray:
        """Wie _ncc_at(S, t, anchors, offsets); ausserhalb des Paddings faellt es auf _ncc_at zurueck."""
        oy = anchors[:, 1:2] * CELL
        ox = anchors[:, 0:1] * CELL
        if offsets is not None:
            ox = ox + offsets[:, 0:1]
            oy = oy + offsets[:, 1:2]
        idx = self.index(t['ys'], t['xs'], oy, ox)
        if idx is None:
            return _ncc_at(self.S, t, anchors, offsets)
        v = self.flat[idx]
        v = v - v.mean(axis=(1, 2), keepdims=True)
        num = np.einsum('npc,pc->n', v, t['vals'])
        den = np.sqrt(np.einsum('npc,npc->n', v, v)) * t['norm'] + 1e-6
        return num / den

    def best_offset(self, t: dict, anchors: np.ndarray,
                    offsets: np.ndarray = OFFSETS) -> tuple[np.ndarray, np.ndarray]:
        """Wie _best_offset, ueber das gepufferte Feld."""
        n, m = len(anchors), len(offsets)
        sc = self.ncc(t, np.repeat(anchors, m, axis=0), np.tile(offsets, (n, 1))).reshape(n, m)
        i = sc.argmax(axis=1)
        return sc[np.arange(n), i], offsets[i]


# Gebuendelte Vorauswahl (nur Rucksack; im Lager gemessen langsamer, r2_detect_bericht.md Aufgabe 2).
# Naeherung aller Vorlagen eines Schluessels per Matrixprodukt; Werte im Pruefband EPS um die Schwelle und
# nicht-finite Werte werden exakt nachgerechnet -> gleiche Entscheidung wie das Original. Gemessener
# Naeherungsfehler in float32 hoechstens 5,18e-5 (154 Bilder); seit float64 (Ausloeschungs-Gegenfall) kleiner.
EPS = 1e-3
_BLAS_LOCK = threading.Lock()
_BLAS_STATE = {'depth': 0, 'prev': None}


@lru_cache(maxsize=1)
def _openblas() -> tuple | None:
    """(get, set) der von numpy mitgelieferten OpenBLAS-Bibliothek (scipy-openblas, numpy.libs) oder None."""
    libdir = os.path.join(os.path.dirname(os.path.dirname(np.__file__)), 'numpy.libs')
    for path in sorted(glob.glob(os.path.join(libdir, '*openblas*'))):
        try:
            lib = ctypes.CDLL(path)
            get, set_ = lib.scipy_openblas_get_num_threads64_, lib.scipy_openblas_set_num_threads64_
        except (OSError, AttributeError):
            continue
        get.restype = ctypes.c_int
        set_.argtypes = [ctypes.c_int]
        return get, set_
    return None


@contextmanager
def _single_thread_product():
    """Matrixprodukt mit genau einem BLAS-Faden. Gemessen nativ t3 (Standard 24 Faeden): 0,97 s Wand bei
    8,2 s CPU gegen 0,56 s Wand bei 0,56 s CPU mit einem Faden; mehr Faeden fressen nur Kerne des parallelen
    Optimierers. Ohne steuerbares OpenBLAS: einsum ohne BLAS (einfaedig, gemessen 0,82 s)."""
    lib = _openblas()
    if lib is None:
        yield lambda x, y: np.einsum('nk,kt->nt', x, y)
        return
    get, set_ = lib
    with _BLAS_LOCK:
        if _BLAS_STATE['depth'] == 0:
            _BLAS_STATE['prev'] = int(get())
            set_(1)
        _BLAS_STATE['depth'] += 1
    try:
        yield np.matmul
    finally:
        with _BLAS_LOCK:
            _BLAS_STATE['depth'] -= 1
            if _BLAS_STATE['depth'] == 0:
                set_(_BLAS_STATE['prev'])


class Bundle:
    """Vorlagen eines Schluessels (Form, w, h, Leiter): Pixelvereinigung und Gewichte fuer ein Matrixprodukt."""

    def __init__(self, ts: list):
        keys = np.concatenate([t['ys'].astype(np.int64) * 4096 + t['xs'] for t in ts])   # xs < 4096
        uni, inv = np.unique(keys, return_inverse=True)
        self.uy, self.ux = uni // 4096, uni % 4096
        nu, nt = len(uni), len(ts)
        wn, wm = np.zeros((nu, 3, nt)), np.zeros((nu, nt))
        self.p3, self.sv, self.norm = np.zeros(nt), np.zeros(nt), np.zeros(nt)
        pos = 0
        for j, t in enumerate(ts):
            u = inv[pos:pos + len(t['ys'])]
            pos += len(t['ys'])
            wn[u, :, j] = t['vals'].astype(np.float64)
            wm[u, j] = 1.0
            self.p3[j] = 3 * len(t['ys'])
            self.sv[j] = float(t['vals'].astype(np.float64).sum())
            self.norm[j] = t['norm']
        # float64: in float32 loescht s2 - p3*m^2 bei fast konstanten Ausschnitten aus (konstruierter
        # Dart-Gegenfall: 0,307 exakt gegen 0,266 genaehert -> falsche Drehung)
        self.wn = wn.reshape(nu * 3, nt)
        self.wm = wm

    def approx(self, pad: Padded, anchors: np.ndarray, product) -> np.ndarray | None:
        """Naeherung der NCC aller Vorlagen an allen Ankern (n, T); NaN = unsicher; None ausserhalb Padding."""
        idx = pad.index(self.uy, self.ux, anchors[:, 1:2] * CELL, anchors[:, 0:1] * CELL)
        if idx is None:
            return None
        v = pad.flat[idx].astype(np.float64)                    # (n, U, 3); float64 gegen Ausloeschung
        n = v.shape[0]
        v = v - v.mean(axis=(1, 2), keepdims=True)              # NCC verschiebungsinvariant; mindert Ausloeschung
        raw = product(v.reshape(n, -1), self.wn).astype(np.float64)                  # Summe v*t
        s1 = product(v.sum(axis=2), self.wm).astype(np.float64)                      # Summe v
        s2 = product(np.einsum('nuc,nuc->nu', v, v), self.wm).astype(np.float64)     # Summe v^2
        m = s1 / self.p3
        den2 = s2 - self.p3 * m * m
        sc = (raw - m * self.sv) / (np.sqrt(np.maximum(den2, 0.0)) * self.norm + 1e-6)
        sc[~(den2 > 1.0)] = np.nan
        return sc


_PLANS: dict = {}


def _plan(index: dict, temps: list) -> tuple[dict, dict]:
    """Vorlagen je Schluessel (Form, w, h, Leiter) in temps-Reihenfolge und Buendel-Cache; je Vorlagensatz
    einmal. Gleicher Schluessel -> gleiche Anker: 109 statt 1 416 Ankersuchen je Bild (gemessen)."""
    hit = _PLANS.get(id(temps))
    if hit is None or hit[0] is not temps or hit[1] is not index:
        plan: dict = {}
        for i, t in enumerate(temps):
            ladder = tuple(index[t['id']].get('ladder') or [])
            plan.setdefault((tuple(t['cells']), t['w'], t['h'], ladder), []).append(i)
        hit = (temps, index, plan, {})
        _PLANS[id(temps)] = hit
    return hit[2], hit[3]


def _bundle(bundles: dict, key: tuple, temps: list, idxs: list) -> Bundle:
    if key not in bundles:                               # Aufbau beim ersten Bild (~0,1 s, NEEDS_REVIEW)
        bundles[key] = Bundle([temps[i] for i in idxs])
    return bundles[key]


def _prefilter(pad: Padded, temps: list, idxs: list, anchors: np.ndarray, ap: np.ndarray | None) -> dict:
    """Vorauswahl wie im Original (Wert >= MIN_SCORE - 0.15) je Vorlage: {Vorlagenindex: Maske ueber Anker}.
    ap = Bundle.approx oder None (dann exakt je Vorlage)."""
    thr = MIN_SCORE - 0.15
    if ap is None:
        return {i: pad.ncc(temps[i], anchors) >= thr for i in idxs}
    out = {}
    for j, i in enumerate(idxs):
        col = ap[:, j]
        keep = np.isfinite(col) & (col >= thr)
        unsure = ~np.isfinite(col) | (np.abs(col - thr) < EPS)
        if unsure.any():
            keep[unsure] = pad.ncc(temps[i], anchors[unsure]) >= thr
        out[i] = keep
    return out


def _anchors(t: dict, allowed: set, cols: int, rows: int) -> np.ndarray:
    out = []
    for r0 in range(rows - t['h'] + 1):
        for c0 in range(cols - t['w'] + 1):
            if all((c0 + x, r0 + y) in allowed for x, y in t['cells']):
                out.append((c0, r0))
    return np.array(out, dtype=int).reshape(-1, 2)


JOIN_TRUST = 0.3              # Anteil "verbunden" zwischen verschiedenfarbigen Zellen, ab dem Fugen nicht zaehlen


def reliable_joins(jn: dict, rar: dict) -> dict:
    """Fugen nur verwenden, wenn sie im Bild sichtbar sind: Zellen verschiedener Kachelfarbe gehoeren nie
    zu einem Item. Gelten zu viele davon als verbunden (kleine Zellen + Weichzeichnung), keine Fugenstrafe."""
    diff = [joined for (a, b), joined in jn.items() if rar.get(a) and rar.get(b) and rar[a][0] != rar[b][0]]
    if len(diff) >= 3 and sum(diff) / len(diff) > JOIN_TRUST:
        return {}
    return jn


def _neighbors(occupied: set, jn: dict) -> dict:
    nb = {c: [] for c in occupied}
    for (a, b), joined in jn.items():
        nb[a].append((b, joined))
        nb[b].append((a, joined))
    return nb


def _join_violations(cells: set, nb: dict) -> int:
    """Fugen, die nicht zur Form passen: getrennt innerhalb des Items, verbunden nach aussen."""
    bad = 0
    for c in cells:
        for n, joined in nb.get(c, ()):
            if n in cells:
                bad += 0 if joined else 1          # innen doppelt gezaehlt -> unten halbiert
            elif joined:
                bad += 2
    return bad // 2


def _kept_anchors(pad: Padded, occupied: set, rar: dict, index: dict, temps: list) -> dict:
    """Anker je Vorlage nach der Vorauswahl: {Vorlagenindex: Anker (m, 2)}."""
    rows, cols = pad.h // CELL, pad.w // CELL
    plan, bundles = _plan(index, temps)
    allowed_by_ladder, keep = {}, {}
    with _single_thread_product() as product:
        for key, idxs in plan.items():
            ladder = key[3]
            if ladder not in allowed_by_ladder:
                allowed_by_ladder[ladder] = {c for c in occupied if compatible(list(ladder), rar[c])}
            anchors = _anchors(temps[idxs[0]], allowed_by_ladder[ladder], cols, rows)
            if len(anchors) == 0:
                continue
            ap = _bundle(bundles, key, temps, idxs).approx(pad, anchors, product) if len(idxs) > 1 else None
            for i, m in _prefilter(pad, temps, idxs, anchors, ap).items():
                keep[i] = anchors[m]
    return keep


def match_candidates(S: np.ndarray, occupied: set, index: dict, temps: list) -> list:
    """Alle Kandidaten (Item, Drehung, Skala, Anker) mit Rohwert und bereinigtem Wert; Reihenfolge wie temps."""
    rar = {c: cell_rarities(S, *c) for c in occupied}
    nb = _neighbors(occupied, reliable_joins(joins(S, occupied), rar))
    pad = Padded(S)
    keep = _kept_anchors(pad, occupied, rar, index, temps)
    cands = []
    for i, t in enumerate(temps):
        anchors = keep.get(i)
        if anchors is None or len(anchors) == 0:
            continue
        best, offs = pad.best_offset(t, anchors)
        for (c0, r0), v, off in zip(anchors, best, offs):
            cells = frozenset((int(c0) + x, int(r0) + y) for x, y in t['cells'])
            adj = float(v) - (SCALE_PENALTY if t['scale'] != 1.0 else 0.0) \
                - JOIN_PENALTY * _join_violations(cells, nb)
            cands.append({'id': t['id'], 'k': t['k'], 'scale': t['scale'], 'anchor': (int(c0), int(r0)),
                          'cells_rel': t['cells'], 'cells': cells, 'raw': float(v), 'score': adj,
                          'alpha': t['alpha'], 'offset': (int(off[0]), int(off[1]))})
    return cands


def select(cands: list) -> list:
    """Gierige Auswahl ohne Ueberlappung, bester Wert zuerst; Abstand zum naechstbesten anderen Item."""
    cands = sorted(cands, key=lambda c: c['score'], reverse=True)
    taken, chosen = set(), []
    for c in cands:
        if c['score'] < MIN_SCORE or taken & c['cells']:
            continue
        rivals = [o['score'] for o in cands if o['id'] != c['id'] and o['cells'] == c['cells']]
        chosen.append(dict(c, margin=c['score'] - (max(rivals) if rivals else 0.0)))
        taken |= c['cells']
    return chosen


# ---------------------------------------------------------------- Lager (linke Spalte)

STASH_OFFSETS = np.array([(dx, dy) for dy in range(-2, 3) for dx in range(-2, 3)], dtype=int)
STASH_COARSE = 4              # Blockgroesse fuer die Kachelsuche (px)
STASH_MAX_CELLS = 4           # groesste Formbox-Kante eines Items


def tile_mask(a: np.ndarray) -> np.ndarray:
    """True = Pixel in irgendeiner Kachelfarbe."""
    hit = np.zeros(a.shape[:2], bool)
    for name in detect_grid.RARITY_COLORS:
        hit |= detect_grid.tile_distance(a, name) < detect_grid.NARROW_TOL.get(name, detect_grid.TILE_TOL)
    return hit


def _blobs(mask: np.ndarray, k: int) -> list:
    """Zusammenhaengende Kachelflaechen auf Bloecken k x k: Rahmen (x0, y0, x1, y1) in Pixeln."""
    h, w = mask.shape[0] // k, mask.shape[1] // k
    if h == 0 or w == 0:
        return []
    m = mask[:h * k, :w * k].reshape(h, k, w, k).mean(axis=(1, 3)) > 0.5
    seen, out = np.zeros_like(m), []
    for y, x in zip(*np.nonzero(m)):
        if seen[y, x]:
            continue
        seen[y, x] = True
        q, ys, xs = deque([(y, x)]), [], []
        while q:
            cy, cx = q.popleft()
            ys.append(cy)
            xs.append(cx)
            for ny, nx in ((cy + 1, cx), (cy - 1, cx), (cy, cx + 1), (cy, cx - 1)):
                if 0 <= ny < h and 0 <= nx < w and m[ny, nx] and not seen[ny, nx]:
                    seen[ny, nx] = True
                    q.append((ny, nx))
        out.append((min(xs) * k, min(ys) * k, (max(xs) + 1) * k, (max(ys) + 1) * k))
    return out


def _snap(mask: np.ndarray, box: tuple, pitch: float) -> tuple | None:
    """Kachelrahmen pixelgenau, Formbox in Zellen und belegte Zellen; None, wenn kein Item."""
    x0, y0, x1, y1 = box
    sub = mask[y0:y1, x0:x1]
    cols_on, rows_on = np.nonzero(sub.mean(axis=0) > 0.2)[0], np.nonzero(sub.mean(axis=1) > 0.2)[0]
    if len(cols_on) == 0 or len(rows_on) == 0:
        return None
    x0, x1, y0, y1 = x0 + cols_on[0], x0 + cols_on[-1] + 1, y0 + rows_on[0], y0 + rows_on[-1] + 1
    unit = pitch / detect_grid.UNITS
    cols, rows = int(round((x1 - x0 + unit) / pitch)), int(round((y1 - y0 + unit) / pitch))
    if not (1 <= cols <= STASH_MAX_CELLS and 1 <= rows <= STASH_MAX_CELLS):
        return None
    if abs((x1 - x0 + unit) - cols * pitch) > 0.25 * pitch or abs((y1 - y0 + unit) - rows * pitch) > 0.25 * pitch:
        return None
    cells = []
    for r in range(rows):
        for c in range(cols):
            cx, cy = int(x0 + c * pitch + unit), int(y0 + r * pitch + unit)
            span = int(19 * unit)                  # ganze Kachel ohne Aussenkante (Symbol deckt Mitte)
            if mask[cy:cy + span, cx:cx + span].mean() > 0.15:
                cells.append((c, r))
    if not cells:
        return None
    return (int(x0), int(y0)), cols, rows, sorted(cells)


def _match_stash_item(S: np.ndarray, cells: list, index: dict, temps: list) -> dict | None:
    """Bestes Item fuer eine einzelne Lager-Kachel (Formbox ab Anker 0,0)."""
    best = {}
    anchor = np.zeros((1, 2), dtype=int)
    for t in temps:
        if t['cells'] != cells:
            continue
        v, off = _best_offset(S, t, anchor, STASH_OFFSETS)
        sc = float(v[0]) - (SCALE_PENALTY if t['scale'] != 1.0 else 0.0)
        if sc > best.get(t['id'], {'score': -9})['score']:
            best[t['id']] = {'id': t['id'], 'score': sc, 'anchor': (0, 0), 'alpha': t['alpha'], 'cells': cells}
    if not best:
        return None
    ranked = sorted(best.values(), key=lambda c: c['score'], reverse=True)
    return dict(ranked[0], margin=ranked[0]['score'] - (ranked[1]['score'] if len(ranked) > 1 else 0.0))


def detect_stash(a: np.ndarray, grid: dict, index: dict, temps: list,
                 img8: Image.Image | None = None) -> tuple[list, int]:
    """Items in der Lager-Spalte links vom Feld (nur ganz sichtbare). Rueckgabe (Items, angeschnittene)."""
    pitch = grid['pitch']
    right = int(grid['x0'] - pitch)
    if right < pitch:
        return [], 0
    region = a[:, :right]
    mask = tile_mask(region)
    out, cut = [], 0
    for box in _blobs(mask, STASH_COARSE):
        if box[2] - box[0] < 0.6 * pitch or box[3] - box[1] < 0.6 * pitch:
            continue
        if box[1] <= 1 or box[3] >= region.shape[0] - STASH_COARSE:
            cut += 1                                   # vom Bildlauf angeschnitten
            continue
        snap = _snap(mask, box, pitch)
        if snap is None:
            continue
        (x0, y0), cols, rows, cells = snap
        if x0 + cols * pitch > a.shape[1] or y0 + rows * pitch > a.shape[0]:
            cut += 1
            continue
        if img8 is None:
            img8 = to_image8(a)
        S = resample_grid(a, {'x0': x0, 'y0': y0, 'pitch': pitch, 'cols': cols, 'rows': rows}, img8)
        out.append(_stash_entry(S, _match_stash_item(S, cells, index, temps), cells, index))
    return out, cut


def _stash_entry(S: np.ndarray, c: dict | None, cells: list, index: dict) -> dict:
    if c is None or c['score'] < MIN_SCORE:
        sc = rarity_votes(S[:CELL, :CELL])
        r = max(sc, key=sc.get) if sc else 'Common'
        return {'id': 'Unknown', 'r': r, 'conf': 0.0, 'unsure': True, 'note': 'kein Symbol erkannt'}
    r, r_sure, rnote = item_rarity(S, c, index[c['id']].get('ladder') or [])
    conf = float(np.clip(c['score'], 0.0, 1.0))
    e = {'id': c['id'], 'r': r, 'conf': round(conf, 3),
         'unsure': bool(conf < SURE_SCORE or c['margin'] < SURE_MARGIN or not r_sure)}
    if rnote:
        e['rarity_note'] = rnote
    return e


# ---------------------------------------------------------------- Gesamtablauf

def _sort_cells(cells) -> list:
    return [detect_grid.cell_name(c, r) for c, r in sorted(cells, key=lambda p: (p[1], p[0]))]


def _unknown_groups(rest: set, jn: dict) -> list:
    """Nicht zugeordnete belegte Zellen, gruppiert ueber verbundene Kacheln."""
    groups, seen = [], set()
    for start in sorted(rest):
        if start in seen:
            continue
        grp, stack = set(), [start]
        seen.add(start)
        while stack:
            a = stack.pop()
            grp.add(a)
            for (p, q), joined in jn.items():
                n = q if p == a else p if q == a else None
                if joined and n in rest and n not in seen:
                    seen.add(n)
                    stack.append(n)
        groups.append(grp)
    return groups


def _item_entry(S: np.ndarray, c: dict, index: dict) -> dict:
    ladder = index[c['id']].get('ladder') or []
    r, r_sure, rnote = item_rarity(S, dict(c, cells=c['cells_rel']), ladder)
    conf = float(np.clip(c['score'], 0.0, 1.0))
    unsure = conf < SURE_SCORE or c['margin'] < SURE_MARGIN or not r_sure
    e = {'id': c['id'], 'r': r, 'cells': _sort_cells(c['cells']), 'conf': round(conf, 3), 'unsure': bool(unsure),
         'rot': c['k']}
    if rnote:
        e['rarity_note'] = rnote
    return e


def _gray_template(t: dict) -> dict:
    v = t['vals'] @ LUM
    v = v - v.mean()
    v3 = np.repeat(v[:, None], 3, axis=1)
    return {**t, 'vals': v3, 'norm': float(np.sqrt((v3 ** 2).sum())) + 1e-6}


def _suspicious(e: dict) -> bool:
    """Kandidat fuer ein ausgegrautes Item: unbekannt oder unsicher mit einer Kachelfarbe ausserhalb seiner Stufen."""
    return e.get('unsure') and (e['id'] == 'Unknown' or bool(e.get('rarity_note')))


def _gray_cover(Sg: np.ndarray, comp: set, temps: list, gtemps: dict) -> list:
    """Verdaechtige Zellgruppe mit Vorlagen in Graustufen abdecken (gierig nach Korrelation, ohne Ueberlappung)."""
    cands = []
    for ti, t in enumerate(temps):
        tc = [tuple(c) for c in t['cells']]
        if len(tc) > len(comp):
            continue
        tx, ty = min(tc, key=lambda p: (p[1], p[0]))
        for cx, cy in comp:
            anc = (cx - tx, cy - ty)
            cells = frozenset((x + anc[0], y + anc[1]) for x, y in tc)
            if not cells <= comp:
                continue
            if ti not in gtemps:
                gtemps[ti] = _gray_template(t)
            sc = float(_ncc_at(Sg, gtemps[ti], np.array([anc]))[0])
            cands.append((sc, ti, cells))
    cands.sort(key=lambda c: -c[0])
    out, used = [], set()
    for sc, ti, cells in cands:
        if sc < GRAY_MIN or cells & used:
            continue
        rival = max((c[0] for c in cands if c[2] == cells and temps[c[1]]['id'] != temps[ti]['id']), default=0.0)
        if sc - rival < GRAY_LEAD:
            continue
        out.append((sc, temps[ti], cells))
        used |= cells
    return out


def gray_pass(S: np.ndarray, items: list, index: dict, temps: list) -> list:
    """Vom Spiel abgeschaltete Items (live 12.12.2026: zwei Magnete und die Teslaspule ausgegraut, rotes „−“):
    Kachel grau, Symbol entsaettigt. Der Farbabgleich findet sie nicht (unbekannt oder falsches Item in
    „Gewoehnlich“). Fuer alle Items: verdaechtige Zellen in Graustufen gegen jede Vorlage pruefen. Treffer bekommen
    disabled=True; die Seltenheit ist am Bild nicht ablesbar (unsure, der Server uebernimmt sie vom vorigen Stand)."""
    sus = [e for e in items if _suspicious(e)]
    if not sus:
        return items
    cells = {cell_index(c) for e in sus for c in e['cells']}
    comps, seen = [], set()
    for start in cells:                                  # zusammenhaengende Gruppen (4er-Nachbarschaft)
        if start in seen:
            continue
        comp, todo = set(), [start]
        seen.add(start)
        while todo:
            x, y = todo.pop()
            comp.add((x, y))
            for n in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                if n in cells and n not in seen:
                    seen.add(n)
                    todo.append(n)
        comps.append(comp)
    Sg = (S[..., :3] @ LUM)[..., None].repeat(3, axis=2)
    gtemps, found = {}, []
    for comp in comps:
        found += _gray_cover(Sg, comp, temps, gtemps)
    if not found:
        return items
    taken = set().union(*[f[2] for f in found])
    keep = [e for e in items if not ({cell_index(c) for c in e['cells']} & taken)]
    for sc, t, cells in found:
        ladder = index[t['id']].get('ladder') or ['Common']
        keep.append({'id': t['id'], 'r': ladder[0], 'cells': _sort_cells(cells), 'conf': round(min(sc, 1.0), 3),
                     'unsure': True, 'rot': t['k'], 'disabled': True,
                     'note': 'vom Spiel abgeschaltet (grau) – Seltenheit nicht sichtbar'})
    # Reste einer aufgeloesten Gruppe, die nicht abgedeckt wurden, bleiben unbekannt
    return keep


def _read_bag(a, g, img8, index, temps) -> list:
    """Items auf den belegten Feldern eines Rasters."""
    S = resample_grid(a, g['grid'], img8)
    occupied = {cell_index(n) for n in g['occupied']}
    chosen = select(match_candidates(S, occupied, index, temps))
    items = [_item_entry(S, c, index) for c in chosen]
    rest = occupied - set().union(*[c['cells'] for c in chosen]) if chosen else set(occupied)
    for grp in _unknown_groups(rest, joins(S, rest)):
        c0, r0 = min(grp)
        items.append({'id': 'Unknown', 'r': (cell_rarities(S, c0, r0) or ['Common'])[0], 'cells': _sort_cells(grp),
                      'conf': 0.0, 'unsure': True, 'note': 'kein Symbol erkannt'})
    items = gray_pass(S, items, index, temps)            # ausgegraute (abgeschaltete) Items, alle Vorlagen
    items.sort(key=lambda e: (cell_index(e['cells'][0])[1], cell_index(e['cells'][0])[0]))
    return items


def detect(img, icon_dir: str = ICON_DIR, strict: bool = True, coop: bool | None = None) -> dict | None:
    """Erkennt Raster und Items. Ohne sichtbares Inventar: None (server.py meldet dann "Inventar nicht
    sichtbar"). coop: Koop-Ansicht suchen (None = Schalter detect_grid.set_coop_detect, Standard aus)."""
    a = detect_grid.to_array(img)
    from .lager_count import header_ok
    panel = detect_grid.stash_panel_right(a)             # einmal je Bild (vorher bis zu 4x, gemessen)
    full = a.shape[1] >= 1600 and abs(a.shape[1] / a.shape[0] - 16 / 9) < 0.05
    if strict and full and not (panel and header_ok(a)):
        return None                                      # Spielbildschirm, aber nicht das Inventar (Kampf, Laden)
    g = detect_grid.detect_array(a, panel, coop)
    if g is None and not (strict and full):
        return None
    index, temps = load_templates(icon_dir)
    img8 = to_image8(a)

    def read(gr):
        return _read_bag(a, gr, img8, index, temps)
    items = read(g) if g is not None else None
    if strict and full and not (g or {}).get('coop'):        # echtes Inventar, aber das Raster passt nicht
        from . import rettung
        if rettung.poor(items):
            g, items = rettung.improve(a, panel, g, items, read)
    if g is None:
        return None
    from . import detect_stash as DS                    # spaet: detect_stash importiert dieses Modul
    sv = DS.detect(a, g['grid']['pitch'], panel, index, temps, img8=img8) if panel else None
    if sv is not None:                                   # Lagerspalte mit Bildlaufleiste (Spiel-Bildschirm)
        stash, cut = sv['items'], sv['cut']
    else:                                                # Ausschnitt ohne Leiste: alte Suche links vom Feld
        stash, cut = detect_stash(a, g['grid'], index, temps, img8)
    res = {'grid': g['grid'], 'outside': g['outside'], 'cells_usable': g['cells_usable'],
           'items': items, 'stash': stash}
    if sv is not None:                                   # echter Spielbildschirm: Rahmen fuer Erweiterungen
        from .frame import reframe
        res = reframe(res, a.shape[1], a.shape[0])
        from .lager_count import read as read_count
        res['lager_count'] = read_count(a)               # (Items im Lager, Plaetze) laut Spiel oder None
        from .scrap_count import read as read_scrap
        res['scrap_count'] = read_scrap(a)               # Schrott-Bestand oben rechts oder None (nie geraten)
        sb = sv['scroll']
        if not sb.get('no_bar'):                         # ohne Leiste ist alles sichtbar: kein Sichtfenster
            res['stash_view'] = {'offset': round(sb['offset'], 1), 'height': sb['track'][1] - sb['track'][0],
                                 'thumb': sb['thumb'][1] - sb['thumb'][0], 'pitch': g['grid']['pitch']}
    if cut:
        res['stash_note'] = f'{cut} Lager-Item(s) angeschnitten (Bildlauf), nicht erkannt'
    if g.get('coop'):                                    # Koop-Ansicht: Grenze in Rasterspalten (nach reframe)
        res['coop'] = detect_grid.coop_split({'coop': g['coop'], 'grid': res['grid']})
        if res['coop'] is None:
            res.pop('coop')
            res['coop_note'] = 'Koop-Ansicht erkannt, Grenze liegt nicht im Raster'
    return res


if __name__ == '__main__':
    import sys
    res = detect(Image.open(sys.argv[1]))
    sys.stdout.write(json.dumps(res, indent=1, ensure_ascii=False) + '\n')
