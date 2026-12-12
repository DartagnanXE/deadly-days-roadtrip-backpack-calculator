"""Top-Builds speichern und teilen: Vorher/Nachher-Werte sehen und gute Builds aufheben, um sie anderen zu zeigen.

Ein Build = Momentaufnahme von Vorher (Ansicht "jetzt") und Nachher (Plan oder umgebaut) mit Kennzahlen und Anordnung.
Ablage als JSON in BUILD_DIR; Export als eigenstaendige HTML-Datei (Symbole eingebettet, ohne Server/Netz teilbar).
"""
from __future__ import annotations

import base64
import html
import json
import os
import re
import time

from . import model as M

BUILD_DIR = os.path.join(M.DATA_DIR, 'builds')
ICON_DIR = M.ICON_DIR
ID_RE = re.compile(r'^[0-9]{8}_[0-9]{6}(_[0-9]+)?$')
MAX_NAME = 80
STAT_KEYS = ('score', 'wsum', 'thrown', 'speed', 'hands', 'moves')
# Kachelfarben wie im Spiel (Super gemessen 187,85,85; uebrige nach Spielbild)
TILE = {'Common': '#8a8a8a', 'Uncommon': '#6fb46f', 'Rare': '#5fa0d2', 'Epic': '#c878c8', 'Super': '#bb5555',
        'Legendary': '#d2aa3c', 'Mythic': '#dc8232', 'Character': '#8c6e46'}
STAT_LABEL = (('score', 'Gesamtwert'), ('wsum', 'Waffen-DPS'), ('thrown', 'Wurf-Items'), ('speed', 'Tempo %'))


def _slim(view: dict | None) -> dict | None:
    if not view:
        return None
    keep = ('id', 'n', 'r', 'c', 'rr')
    return {**{k: view.get(k) for k in STAT_KEYS},
            'items': [{k: i.get(k) for k in keep} for i in view.get('items') or []],
            'weapons': [{k: w.get(k) for k in ('id', 'n', 'r', 'dps', 'hands')} for w in view.get('weapons') or []],
            'stash': [{k: e.get(k) for k in ('id', 'n', 'r')} for e in view.get('stash') or []]}


def deltas(before: dict | None, after: dict | None) -> dict:
    """Vorher/Nachher je Kennzahl: (vorher, nachher, Faktor oder None)."""
    out = {}
    for k, _ in STAT_LABEL:
        a, b = (before or {}).get(k), (after or {}).get(k)
        f = round(b / a, 3) if isinstance(a, (int, float)) and isinstance(b, (int, float)) and a else None
        out[k] = dict(before=a, after=b, factor=f)
    return out


def save(name: str, views: dict, grid: dict | None, which: str = 'optimal') -> dict:
    """Build ablegen. which: 'optimal' (Plan) oder 'jetzt' (so wie er gerade im Rucksack liegt)."""
    if not views or not views.get('jetzt'):
        raise ValueError('Noch kein Build zum Speichern – erst scannen')
    if which not in ('optimal', 'jetzt'):
        raise ValueError('which muss optimal oder jetzt sein')
    name = str(name or '').strip()[:MAX_NAME] or time.strftime('Build %d.%m. %H:%M')
    os.makedirs(BUILD_DIR, exist_ok=True)
    bid = time.strftime('%Y%m%d_%H%M%S')
    n = 1
    while os.path.exists(_path(bid)):
        n += 1
        bid = f'{time.strftime("%Y%m%d_%H%M%S")}_{n}'
    after = views.get(which) or views['jetzt']
    rec = dict(id=bid, name=name, t=time.time(), which=which, grid=grid,
               before=_slim(views['jetzt']), after=_slim(after))
    rec['deltas'] = deltas(rec['before'], rec['after'])
    tmp = _path(bid) + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(rec, f, ensure_ascii=False)
    os.replace(tmp, _path(bid))
    return dict(id=bid, name=name)


def _path(bid: str) -> str:
    if not ID_RE.match(bid):
        raise ValueError('Ungueltige Build-ID')
    return os.path.join(BUILD_DIR, bid + '.json')


def get(bid: str) -> dict:
    try:
        with open(_path(bid), encoding='utf-8') as f:
            return json.load(f)
    except OSError as e:
        raise ValueError('Build nicht gefunden') from e


def listing() -> list:
    if not os.path.isdir(BUILD_DIR):
        return []
    out = []
    for fn in sorted(os.listdir(BUILD_DIR), reverse=True):
        if not fn.endswith('.json'):
            continue
        try:
            r = get(fn[:-5])
        except ValueError:
            continue
        out.append(dict(id=r['id'], name=r['name'], t=r['t'], score=(r.get('after') or {}).get('score'),
                        wsum=(r.get('after') or {}).get('wsum'), deltas=r.get('deltas')))
    return out


def _icon(item_id: str) -> str:
    p = os.path.join(ICON_DIR, re.sub(r'[^A-Za-z0-9_]', '', item_id) + '.png')
    try:
        with open(p, 'rb') as f:
            return 'data:image/png;base64,' + base64.b64encode(f.read()).decode('ascii')
    except OSError:
        return ''


def _board_svg(view: dict, grid: dict | None, px: int = 44) -> str:
    cells = [tuple(c) for c in (grid or {}).get('cells') or []]
    items = view.get('items') or []
    allc = cells + [tuple(c) for i in items for c in i.get('c') or []]
    if not allc:
        return '<p>(leer)</p>'
    x0, y0 = min(c[0] for c in allc), min(c[1] for c in allc)
    w, h = max(c[0] for c in allc) - x0 + 1, max(c[1] for c in allc) - y0 + 1
    out = [f'<svg viewBox="0 0 {w * px} {h * px}" width="{w * px}" height="{h * px}" xmlns="http://www.w3.org/2000/svg">']
    for x, y in cells:
        out.append(f'<rect x="{(x - x0) * px + 1}" y="{(y - y0) * px + 1}" width="{px - 2}" height="{px - 2}" rx="4" fill="#4a3226"/>')
    for i in items:
        cs = [tuple(c) for c in i.get('c') or []]
        if not cs:
            continue
        col = TILE.get(i.get('r'), '#777')
        for x, y in cs:
            out.append(f'<rect x="{(x - x0) * px + 1}" y="{(y - y0) * px + 1}" width="{px - 2}" height="{px - 2}" rx="4" fill="{col}"/>')
        ax, ay = min(c[0] for c in cs), min(c[1] for c in cs)
        bw, bh = max(c[0] for c in cs) - ax + 1, max(c[1] for c in cs) - ay + 1
        title = html.escape(f'{i.get("n")} ({i.get("r")})')
        src = _icon(str(i.get('id')))
        if src:
            out.append(f'<image href="{src}" x="{(ax - x0) * px + 3}" y="{(ay - y0) * px + 3}" width="{bw * px - 6}" '
                       f'height="{bh * px - 6}" preserveAspectRatio="xMidYMid meet" style="image-rendering:pixelated">'
                       f'<title>{title}</title></image>')
    out.append('</svg>')
    return ''.join(out)


def export_html(bid: str) -> str:
    """Eigenstaendige HTML-Seite zum Teilen (keine externen Quellen)."""
    r = get(bid)
    before, after = r.get('before') or {}, r.get('after') or {}
    rows = []
    for k, label in STAT_LABEL:
        d = (r.get('deltas') or {}).get(k) or {}
        f = d.get('factor')
        rows.append(f'<tr><td>{label}</td><td>{d.get("before", "–")}</td><td>{d.get("after", "–")}</td>'
                    f'<td class="f">{"×" + format(f, ".2f") if f else "–"}</td></tr>')
    weapons = ''.join(f'<li>{html.escape(str(w["n"]))} <span class="r r-{html.escape(str(w["r"]))}">{html.escape(str(w["r"]))}</span>'
                      f' – {w.get("dps")} DPS</li>' for w in after.get('weapons') or [])
    when = time.strftime('%d.%m.%Y %H:%M', time.localtime(r.get('t') or 0))
    name = html.escape(r.get('name') or 'Build')
    return f'''<!DOCTYPE html><html lang="de"><head><meta charset="utf-8"><title>{name} – Rucksack-Build</title>
<style>body{{background:#141a33;color:#e8e2d6;font:15px/1.45 system-ui,sans-serif;margin:32px}}
h1{{font-weight:600;margin:0 0 4px}} .sub{{color:#9aa0b8;margin-bottom:24px}}
.wrap{{display:flex;gap:40px;flex-wrap:wrap;align-items:flex-start}} .bag{{background:#2b1d16;padding:16px;border-radius:14px}}
table{{border-collapse:collapse}} td,th{{padding:6px 14px;text-align:right}} td:first-child,th:first-child{{text-align:left}}
th{{color:#9aa0b8;font-weight:500}} .f{{color:#8fd18f;font-weight:600}} h2{{font-size:15px;color:#9aa0b8;font-weight:500}}
.r{{padding:1px 6px;border-radius:4px;font-size:12px}} {''.join(f".r-{k}{{background:{v}}}" for k, v in TILE.items())}
</style></head><body><h1>{name}</h1><div class="sub">Deadly Days: Roadtrip · {when} · Rucksack-Rechner</div>
<div class="wrap"><div><h2>Nachher</h2><div class="bag">{_board_svg(after, r.get('grid'))}</div></div>
<div><h2>Vorher → Nachher</h2><table><tr><th></th><th>Vorher</th><th>Nachher</th><th>Faktor</th></tr>{''.join(rows)}</table>
<h2>Waffen</h2><ul>{weapons}</ul><h2>Vorher</h2><div class="bag">{_board_svg(before, r.get('grid'), 26)}</div></div></div>
</body></html>'''
