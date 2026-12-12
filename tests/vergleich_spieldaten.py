"""Vergleicht einen erzeugten Spieldaten-Ordner mit der Referenz (JSON nach json.load, PNGs pixelgenau).

Aufruf: python tests/vergleich_spieldaten.py ERZEUGT [REFERENZ]   (Rueckgabe 0 = gleich)
"""
import json
import math
import os
import sys

from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
REFERENZ = os.path.join(HERE, 'out', 'referenz_spieldaten')
JSON_FILES = ('items.json', 'data.json', 'fd_values.json', 'weapons.json', 'selectors.json',
              os.path.join('icons', 'index.json'))


def same(a, b):
    """Tiefer Vergleich; NaN gilt als gleich NaN (weapons.json enthaelt NaN)."""
    if isinstance(a, float) and isinstance(b, float):
        return a == b or (math.isnan(a) and math.isnan(b))
    if type(a) is not type(b):
        return False
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(same(a[k], b[k]) for k in a)
    if isinstance(a, list):
        return len(a) == len(b) and all(same(x, y) for x, y in zip(a, b))
    return a == b


def _load(path):
    with open(path, encoding='utf-8') as f:
        return json.load(f)


def _png_equal(p1, p2):
    with Image.open(p1) as a, Image.open(p2) as b:
        return a.size == b.size and a.convert('RGBA').tobytes() == b.convert('RGBA').tobytes()


def compare(out_dir, ref_dir=REFERENZ):
    """-> Liste der Abweichungen (leer = gleich)."""
    diffs = []
    for name in JSON_FILES:
        p = os.path.join(out_dir, name)
        if not os.path.isfile(p):
            diffs.append(f'fehlt: {name}')
        elif not same(_load(p), _load(os.path.join(ref_dir, name))):
            diffs.append(f'JSON verschieden: {name}')
    ref_png = sorted(f for f in os.listdir(os.path.join(ref_dir, 'icons')) if f.endswith('.png'))
    out_png = sorted(f for f in os.listdir(os.path.join(out_dir, 'icons')) if f.endswith('.png'))
    if ref_png != out_png:
        diffs.append(f'PNG-Menge verschieden: fehlend {sorted(set(ref_png) - set(out_png))}, '
                     f'zusaetzlich {sorted(set(out_png) - set(ref_png))}')
    for f in sorted(set(ref_png) & set(out_png)):
        if not _png_equal(os.path.join(out_dir, 'icons', f), os.path.join(ref_dir, 'icons', f)):
            diffs.append(f'PNG verschieden: {f}')
    return diffs


if __name__ == '__main__':
    found = compare(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else REFERENZ)
    for d in found:
        print(d)
    print('GLEICH' if not found else f'{len(found)} Abweichungen')
    sys.exit(1 if found else 0)
