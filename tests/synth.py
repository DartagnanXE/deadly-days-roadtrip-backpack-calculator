"""Synthetische Inventarbilder fuer die Erkennungstests, mit Wahrheits-JSON.

Nachbau nach analyse/spielfeld.png (gemessen 09.12.2026): Zelle = 22 Pixel-Art-Einheiten (21 Feld + 1 Fuge
in Taschenbraun). Leere Zelle: 1 Einheit dunkler Rahmen, innen Taschenbraun. Kachel: Grundfarbe der
Seltenheit, zur Mitte bis ~10 % heller, 1 Einheit heller Rand (x1,24); Kacheln eines Items sind ueber die
Fugen verbunden. Symbol mittig, 1 Symbolpixel = 1 Einheit. Weichzeichnung wie 80 % Aufloesungsskalierung:
auf 80 % verkleinern und wieder hochskalieren.

Nicht nachgebaut: Hand-Punkte, rotes X, Glanz-Effekte, verkleinerte Symbole (Flasche/Molotow).
Items mit Seltenheit "Special" sind ausgenommen (Kachelfarbe nicht gemessen, NEEDS_REVIEW).

Aufruf: python3 tests/synth.py <ausgabeordner> [seed]  -> schreibt PNG + JSON fuer alle Standardfaelle.
"""
from __future__ import annotations

import json
import os
import random
import sys

import numpy as np
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from rechner import detect_grid as G  # noqa: E402
from rechner import detect_items as D  # noqa: E402

ICON_DIR = os.path.join(ROOT, 'daten', 'spiel', 'icons')
BACKGROUND = (48, 30, 26)     # dunkler Hintergrund ausserhalb der Tasche
STASH_BG = (52, 40, 33)       # Holzwand hinter der Lager-Spalte
SCREEN = (1920, 1080)
BORDER_GAIN = 1.24            # heller Kachelrand
CENTER_GAIN = 0.10            # Aufhellung zur Kachelmitte
EDGE_GAIN = 0.97              # Kachel am Rand etwas dunkler als die Grundfarbe
# Standardfaelle: (Name, Zellabstand px, Spalten, Zeilen, Weichzeichnung)
CASES = (
    ('klein52', 52.0, 6, 5, True), ('klein66', 66.0, 6, 5, True), ('klein80', 80.0, 6, 5, True),
    ('gross52', 52.0, 14, 12, True), ('gross66', 66.0, 14, 12, True), ('gross66scharf', 66.0, 14, 12, False),
)


def load_index() -> dict:
    """Wie die Erkennung: Formen aus index.json, Ausnahmen aus detect_items.FULL_SHAPE (Schatzkiste volles 3x2)."""
    from rechner import detect_items as DI
    with open(os.path.join(ICON_DIR, 'index.json'), encoding='utf-8') as f:
        index = json.load(f)
    for iid, cells in DI.FULL_SHAPE.items():
        if iid in index:
            index[iid] = {**index[iid], 'cells': cells}
    return index


def usable_items(index: dict) -> list:
    """Items mit Form und gemessener Kachelfarbe (ohne Taschen und Special)."""
    out = []
    for iid, meta in sorted(index.items()):
        ladder = [r for r in (meta.get('ladder') or []) if r in G.RARITY_COLORS and r != 'Special']
        if meta.get('cells') and ladder and not iid.startswith('Backpack_'):
            out.append((iid, meta, sorted(set(ladder), key=list(G.RARITY_COLORS).index)))
    return out


def _px(origin: float, pitch: float, cell: int, units: float) -> int:
    return int(round(origin + cell * pitch + units * pitch / G.UNITS))


def _tile_mask(cells: list, w: int, h: int, pitch: float) -> np.ndarray:
    """Kachelflaeche einer Formbox (lokal, ab 0,0): Zellen 21 Einheiten, Fugen zwischen eigenen Zellen gefuellt."""
    m = np.zeros((h, w), bool)
    cs = set(cells)
    for c, r in cs:
        x1 = _px(0, pitch, c, 22 if (c + 1, r) in cs else 21)
        y1 = _px(0, pitch, r, 22 if (c, r + 1) in cs else 21)
        m[_px(0, pitch, r, 0):_px(0, pitch, r, 21), _px(0, pitch, c, 0):x1] = True
        m[_px(0, pitch, r, 0):y1, _px(0, pitch, c, 0):_px(0, pitch, c, 21)] = True
        if {(c + 1, r), (c, r + 1), (c + 1, r + 1)} <= cs:
            m[_px(0, pitch, r, 21):_px(0, pitch, r, 22), _px(0, pitch, c, 21):_px(0, pitch, c, 22)] = True
    return m


def _shade_tile(mask: np.ndarray, rarity: str, unit: float) -> np.ndarray:
    """Farbige Kachel: heller Rand (1 Einheit), Verlauf zur Mitte heller."""
    base = np.array(G.RARITY_COLORS[rarity], np.float32)
    h, w = mask.shape
    yy, xx = np.mgrid[0:h, 0:w]
    dist = np.minimum(np.minimum(xx, w - 1 - xx), np.minimum(yy, h - 1 - yy)) / max(min(h, w) / 2, 1)
    col = base[None, None] * (EDGE_GAIN + CENTER_GAIN * np.clip(dist, 0, 1))[..., None]
    b = max(1, int(round(unit)))
    pad = np.pad(mask, b, constant_values=False)
    inner = np.ones_like(mask)
    for dy in range(-b, b + 1):
        for dx in range(-b, b + 1):
            inner &= pad[b + dy:b + dy + h, b + dx:b + dx + w]
    col[mask & ~inner] = np.clip(base * BORDER_GAIN, 0, 255)
    return col


def render_item(icon: Image.Image, cells: list, k: int, rarity: str, pitch: float) -> tuple:
    """Gedrehte Kachel mit Symbol: (RGB-Bild, Maske, gedrehte Zellen)."""
    wc, hc = max(x for x, _ in cells) + 1, max(y for _, y in cells) + 1
    rcells, rw, rh = D._rot_cells(cells, wc, hc, k)
    bw, bh = _px(0, pitch, rw, 0), _px(0, pitch, rh, 0)
    mask = _tile_mask(rcells, bw, bh, pitch)
    rgb = _shade_tile(mask, rarity, pitch / G.UNITS)
    f = pitch / G.UNITS
    ic = icon.resize((max(1, round(icon.width * f)), max(1, round(icon.height * f))), Image.NEAREST)
    ic = np.rot90(np.asarray(ic).astype(np.float32), -k)
    th, tw = ic.shape[:2]
    gap = pitch / G.UNITS
    ox, oy = int(round((bw - gap - tw) / 2)), int(round((bh - gap - th) / 2))
    y0, x0, y1, x1 = max(0, oy), max(0, ox), min(bh, oy + th), min(bw, ox + tw)
    part = ic[y0 - oy:y1 - oy, x0 - ox:x1 - ox]
    a = part[..., 3:4] / 255.0
    rgb[y0:y1, x0:x1] = rgb[y0:y1, x0:x1] * (1 - a) + part[..., :3] * a
    return rgb, mask, rcells


def _field_shape(cols: int, rows: int, rng: random.Random) -> set:
    """Nutzbare Zellen: Rechteck ohne zwei Ecken (wie das echte Feld mit Kerbe)."""
    cells = {(c, r) for c in range(cols) for r in range(rows)}
    cut = rng.randint(1, max(1, cols // 3))
    cells -= {(c, 0) for c in range(cut)}
    cells -= {(c, rows - 1) for c in range(cols - rng.randint(1, max(1, cols // 3)), cols)}
    return cells


def _place_items(usable: set, items: list, rng: random.Random, fill: float) -> list:
    """Zufaellige Belegung ohne Ueberlappung, bis etwa `fill` der Zellen belegt ist."""
    free, placed = set(usable), []
    target = int(len(usable) * (1 - fill))
    for _ in range(4000):
        if len(free) <= target:
            break
        iid, meta, ladder = rng.choice(items)
        k = rng.randrange(4)
        cells = [tuple(c) for c in meta['cells']]
        wc, hc = max(x for x, _ in cells) + 1, max(y for _, y in cells) + 1
        rcells, _, _ = D._rot_cells(cells, wc, hc, k)
        c0, r0 = rng.choice(sorted(free))
        abs_cells = {(c0 + x, r0 + y) for x, y in rcells}
        if abs_cells <= free:
            free -= abs_cells
            placed.append({'id': iid, 'r': rng.choice(ladder), 'k': k, 'anchor': (c0, r0),
                           'cells': sorted(abs_cells, key=lambda p: (p[1], p[0]))})
    return placed


def _paste(canvas: np.ndarray, rgb: np.ndarray, mask: np.ndarray, x: int, y: int) -> None:
    h, w = mask.shape
    region = canvas[y:y + h, x:x + w]
    region[mask] = rgb[mask]


def _draw_field(canvas: np.ndarray, x0: float, y0: float, pitch: float, cols: int, rows: int,
                usable: set) -> None:
    """Taschenrand, Fugen, leere Zellen und Kerben ausserhalb des Felds."""
    m = int(round(pitch / 2))
    canvas[_px(y0, pitch, 0, 0) - m:_px(y0, pitch, rows, 0) + m,
           _px(x0, pitch, 0, 0) - m:_px(x0, pitch, cols, 0) + m] = G.FRAME
    for r in range(rows):
        for c in range(cols):
            xa, ya = _px(x0, pitch, c, 0), _px(y0, pitch, r, 0)
            xb, yb = _px(x0, pitch, c, 22), _px(y0, pitch, r, 22)
            if (c, r) not in usable:
                canvas[ya:yb, xa:xb] = BACKGROUND
                continue
            canvas[ya - 1 if r else ya:yb, xa - 1 if c else xa:xb] = G.BAG
            xe, ye = _px(x0, pitch, c, 21), _px(y0, pitch, r, 21)
            u = max(1, int(round(pitch / G.UNITS)))
            canvas[ya:ye, xa:xe] = G.OUTLINE
            canvas[ya + u:ye - u, xa + u:xe - u] = G.BAG


def _draw_stash(canvas: np.ndarray, stash: list, icons: dict, pitch: float) -> None:
    """Lager-Spalte links: Items untereinander, mittig in der Spalte."""
    canvas[:, :int(4.5 * pitch)] = STASH_BG
    y = int(pitch * 1.5)
    for e in stash:
        rgb, mask, _ = render_item(icons[e['id']], e['cells_rel'], e['k'], e['r'], pitch)
        h, w = mask.shape
        if y + h >= canvas.shape[0] - 2:
            break
        _paste(canvas, rgb, mask, int(2.25 * pitch - w / 2), y)
        e['shown'] = True
        y += h + int(pitch * 0.15)


def blur80(img: Image.Image) -> Image.Image:
    """Wie 80 % Aufloesungsskalierung: auf 80 % verkleinern, bilinear wieder hochskalieren."""
    small = img.resize((int(img.width * 0.8), int(img.height * 0.8)), Image.BILINEAR)
    return small.resize(img.size, Image.BILINEAR)


def _pick_stash(items: list, rng: random.Random, n: int) -> list:
    out = []
    for _ in range(n):
        iid, meta, ladder = rng.choice(items)
        out.append({'id': iid, 'r': rng.choice(ladder), 'k': rng.randrange(4),
                    'cells_rel': [tuple(c) for c in meta['cells']]})
    return out


def make_board(seed: int, pitch: float, cols: int, rows: int, blur: bool = True,
               fill: float = 0.7, stash: int = 4) -> tuple[Image.Image, dict]:
    """Ein synthetisches Inventarbild (Bildschirm 1920x1080) und die Wahrheit im Ausgabeformat."""
    rng = random.Random(seed)
    index = load_index()
    items = usable_items(index)
    icons = {iid: Image.open(os.path.join(ICON_DIR, meta['icon'])).convert('RGBA') for iid, meta, _ in items}
    usable = _field_shape(cols, rows, rng)
    placed = _place_items(usable, items, rng, fill)
    x0 = round(max(5 * pitch, (SCREEN[0] - cols * pitch) / 2) + rng.uniform(0, 1), 2)
    y0 = round((SCREEN[1] - rows * pitch) / 2 + rng.uniform(0, 1), 2)
    canvas = np.zeros((SCREEN[1], SCREEN[0], 3), np.float32)
    canvas[:] = BACKGROUND
    st = _pick_stash(items, rng, stash)
    _draw_stash(canvas, st, icons, pitch)
    _draw_field(canvas, x0, y0, pitch, cols, rows, usable)
    for p in placed:
        meta = index[p['id']]
        rgb, mask, _ = render_item(icons[p['id']], [tuple(c) for c in meta['cells']], p['k'], p['r'], pitch)
        _paste(canvas, rgb, mask, _px(x0, pitch, p['anchor'][0], 0), _px(y0, pitch, p['anchor'][1], 0))
    img = Image.fromarray(np.clip(canvas + 0.5, 0, 255).astype(np.uint8))
    if blur:
        img = blur80(img)
    names = lambda cs: [G.cell_name(c, r) for c, r in sorted(cs, key=lambda q: (q[1], q[0]))]  # noqa: E731
    truth = {
        'grid': {'x0': x0, 'y0': y0, 'pitch': pitch, 'cols': cols, 'rows': rows},
        'outside': names({(c, r) for c in range(cols) for r in range(rows)} - usable),
        'cells_usable': names(usable),
        'items': [{'id': p['id'], 'r': p['r'], 'cells': names(p['cells']), 'k': p['k']} for p in placed],
        'stash': [{'id': e['id'], 'r': e['r']} for e in st if e.get('shown')],
        'seed': seed, 'blur': blur,
    }
    return img, truth


def main(argv: list) -> int:
    if len(argv) < 2:
        sys.stderr.write('Aufruf: python3 tests/synth.py <ausgabeordner> [seed]\n')
        return 2
    out, seed = argv[1], int(argv[2]) if len(argv) > 2 else 1
    os.makedirs(out, exist_ok=True)
    for i, (name, pitch, cols, rows, blur) in enumerate(CASES):
        img, truth = make_board(seed + i, pitch, cols, rows, blur)
        img.save(os.path.join(out, f'synth_{name}.png'))
        with open(os.path.join(out, f'synth_{name}.json'), 'w', encoding='utf-8') as f:
            json.dump(truth, f, indent=1)
        sys.stdout.write(f'{name}: {len(truth["items"])} Items, {len(truth["stash"])} im Lager\n')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
