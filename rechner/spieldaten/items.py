"""Baut items.json (Name, Form, Markierung, Seltenheit, Tags, Werte, Waffe) und selectors.json aus den Paketen."""
import re
import struct

import numpy as np

from .floatdata import RARITY_ORDER, header

ITEM_DIR = 'Inventory/Item_Datas/'
ITEM_CLASS = 'InventoryItemData'
# Auswahl aus dem bisherigen Ablauf (prototyp/optimize.py): die damals gebrauchten Markierungsformen
# einschliesslich der Seltenheits-Varianten von Hantel, Gabel, Bohrer und Feuerzeug. Werte kommen aus dem Spiel.
SELECTOR_NAMES = (
    'Dumbell_Small', 'Dumbell_Large', 'BalloonPump_1x2', 'Row_OneSide_1x1', 'Row_OneSide_1x3_Holes',
    'FoMagazine_1x2', 'Battery', 'Adjacent_1x1', 'OnlyDown_1x2', 'OnlyDownDouble_1x2', 'Up_1x1',
    'UpAndLeft_1x1', 'DoubleAdjacent_1x1', 'RubberBall_1x1', 'Snake', 'UpAndLeftAndDown_1x1', 'OnlyDown_1x1',
    'Row_TwoSide_2x2', 'Row_TwoSide_1x1', 'Star_1x1', 'Adjacent_1x2')


def short(p):
    return (p or '').rsplit('/', 1)[-1]


def cells_of(content, path_short, folder):
    """Zellen einer Form (Inventory/<folder>/<name>, Schreibweise exakt) als Tupel-Liste oder None."""
    rel = f'Inventory/{folder}/{path_short}.uasset'
    if not content.exists(rel):
        return None
    b = content.package(rel).export_data(0)
    h, p = header(b, 0)
    if not h or h[0][0] != 0 or h[0][1]:
        return None
    n, = struct.unpack_from('<i', b, p)
    p += 4
    if not 0 <= n <= 4096:
        raise ValueError(f'unplausible Zellenzahl {n} in {rel}')
    return [struct.unpack_from('<ii', b, p + 8 * i) for i in range(n)]


def refs_in_order(z, b):
    """Alle Paket-Verweise (FPackageIndex < 0) in Reihenfolge ihres Auftretens (jeder Byte-Offset)."""
    lo = -len(z.imports)
    hits = []
    for k in range(4):
        cnt = (len(b) - k) // 4
        if cnt <= 0:
            continue
        arr = np.frombuffer(b, dtype='<i4', count=cnt, offset=k)
        idx = np.nonzero((arr >= lo) & (arr < 0))[0]
        hits.extend(zip((k + 4 * idx).tolist(), arr[idx].tolist()))
    hits.sort()
    out = []
    for _o, v in hits:
        t = z.import_target(v)
        if t and not t.startswith('script:') and not t.startswith('pkg#'):
            out.append(t)
    return out


def ladder(lo, hi):
    """Seltenheits-Stufen von lo bis hi (Legendary ist eine eigene Stufe neben Super)."""
    if lo not in RARITY_ORDER or hi not in RARITY_ORDER:
        return [x for x in (lo, hi) if x]
    a, b = RARITY_ORDER.index(lo), RARITY_ORDER.index(hi)
    lad = RARITY_ORDER[a:b + 1]
    if 'Legendary' in lad and lo != 'Legendary' and hi != 'Legendary':
        lad.remove('Legendary')
    if 'Super' in lad and (lo == 'Legendary' or hi == 'Legendary'):
        lad.remove('Super')
    return lad


def fmt(v, pct):
    if v is None:
        return '?'
    if pct:
        v = v * 100
    s = f'{v:.2f}'.rstrip('0').rstrip('.')
    return s + ('%' if pct else '')


def values_for(fd, fdname, lad):
    """Wert je Seltenheit -> (Liste[(Seltenheit, Wert, sicher)] oder None, Prozent, Info)."""
    d = fd.get(fdname)
    if d is None:
        return None, False, 'unbekannt'
    if d.get('dynamic'):
        refs = d.get('refs', [])
        pct = any(fd.get(r, {}).get('percent') for r in refs)
        return None, pct, f"dynamisch ({d['class']}) aus {', '.join(refs)}"
    base = d['base']
    ent = {e['rarity']: e for e in d['entries']}
    res, cur = [], base
    for i, r in enumerate(lad):
        if r in ent:
            e = ent[r]
            cur = e['value'] if e['type'] == 1 else base * e['value']
            res.append((r, cur, True))
        else:
            # erste Stufe = Basis (sicher); fehlende hoehere Stufen: Vorwert uebernommen (Annahme)
            res.append((r, cur, i == 0 or not ent))
    info = ''
    if d.get('per_level_ref'):
        pl = fd.get(d['per_level_ref'], {})
        info = f"+{fmt(pl.get('base', 0), d['percent'])} je Level"
    return res, d['percent'], info


def render(text, params):
    """Beschreibungstext mit Parametern fuellen, Plural aufloesen, Markup entfernen."""
    if not text:
        return ''

    def plural(m):
        i = int(m.group(1))
        forms = dict(x.split('=', 1) for x in m.group(2).split(','))
        v = params[i][1] if i < len(params) else None
        return forms.get('one' if v == 1 else 'other', forms.get('other', ''))
    t = re.sub(r'\{(\d+)\}\|plural\(([^)]*)\)', plural, text)
    t = re.sub(r'\{(\d+)\}', lambda m: params[int(m.group(1))][0] if int(m.group(1)) < len(params) else '{?}', t)
    t = re.sub(r'<[a-zA-Z]+>|</>', '', t)
    t = re.sub(r'\{ref:[^}]*\}', '', t)
    return t.strip()


def item_files(content):
    """Pfade aller ItemData_*-Pakete unter Inventory/Item_Datas (beliebige Tiefe), sortiert."""
    return [p for p in content.list((ITEM_DIR,)) if short(p).startswith('ItemData_')]


def item_export(z, scriptobjs):
    """Index des InventoryItemData-Exports oder None."""
    for k, e in enumerate(z.exports):
        if scriptobjs.get(e['cls'], '').rsplit('/', 1)[-1] == ITEM_CLASS:
            return k
    return None


def _texts(it, b, loc):
    keys = re.findall(rb'([A-Za-z0-9_]+)_name\x00', b)
    key = keys[0].decode() if keys else None
    desc_keys = [k.decode() for k in re.findall(rb'([A-Za-z0-9_]+_description[A-Za-z0-9_]*)\x00', b)]
    it['key'] = key
    for lang in ('en', 'de'):
        it[f'name_{lang}'] = loc[lang].get(f'Items::{key}_name', '')
        dk = desc_keys[0] if desc_keys else f'{key}_description'
        it[f'desc_{lang}_raw'] = loc[lang].get(f'Items::{dk}', '')
        it[f'flavour_{lang}'] = loc[lang].get(f'Items::{key}_flavour', '')


def _shape_and_rarity(it, refs, content):
    shapes = [short(r) for r in refs if '/Inventory/Shapes/' in r]
    it['shape'] = shapes[0] if shapes else None
    it['cells'] = cells_of(content, it['shape'], 'Shapes') if it['shape'] else None
    sel = [short(r) for r in refs if '/Selector_Shapes/' in r]
    it['selector'] = sel[0] if sel else None
    it['marks'] = cells_of(content, sel[0], 'Selector_Shapes') if sel else None
    rar = [short(r).split('_', 2)[-1] for r in refs if '/Inventory/Rarities/' in r][:2]
    rar = sorted(rar, key=lambda x: RARITY_ORDER.index(x) if x in RARITY_ORDER else -1)
    it['rarity_min'] = rar[0] if rar else None
    it['rarity_max'] = rar[1] if len(rar) > 1 else (rar[0] if rar else None)
    it['tags'] = sorted({short(r)[len('BP_Tag_'):] for r in refs if '/Tags/BP_Tag_' in r} - {'Item'})
    it['effects'] = [short(r) for r in refs if '/Effects/' in r or '/Testing/BP_Effect' in r]


def _params(it, refs, fd):
    # Beschreibungs-Parameter: FloatData-Verweise vor dem ersten UI-Grafik-Verweis
    params = []
    for r in refs:
        if '/UI_Graphics/' in r:
            break
        if short(r) in fd:
            params.append(short(r))
    it['params'] = params
    lad = ladder(it['rarity_min'], it['rarity_max'])
    it['ladder'] = lad
    pvals = []
    for pn in params:
        vals, pct, info = values_for(fd, pn, lad)
        pvals.append({'fd': pn, 'values': vals, 'percent': pct, 'info': info})
    it['param_values'] = pvals
    # Haende: FloatData direkt nach einem Occupy_Hands-Effekt
    hands = None
    for i, r in enumerate(refs):
        if 'Occupy_Hands' in r:
            for r2 in refs[i + 1:i + 3]:
                if short(r2) in fd:
                    hands = fd[short(r2)]['base']
                    break
    it['hands'] = hands


def build_items(content, scriptobjs, fd, loc):
    """-> (Item-Liste wie items.json, {Item-ID: Verweisliste}); fd und loc wie aus den JSON-Dateien geladen."""
    items, refs_by_id = [], {}
    for rel in item_files(content):
        z = content.package(rel)
        ei = item_export(z, scriptobjs)
        if ei is None:
            continue
        b = z.export_data(ei)
        refs = refs_in_order(z, b)
        it = {'id': short(z.name)}
        _texts(it, b, loc)
        _shape_and_rarity(it, refs, content)
        _params(it, refs, fd)
        wd = [short(r) for r in refs if '/Weapons/Data_' in r]
        it['weapon'] = wd[0][5:] if wd else None
        items.append(it)
        refs_by_id[it['id']] = refs
    return items, refs_by_id


def build_selectors(content):
    """Markierungsformen aus SELECTOR_NAMES -> ({Name: Zellen}, [fehlende Namen])."""
    out, missing = {}, []
    for n in SELECTOR_NAMES:
        cells = cells_of(content, 'SelectorShape_' + n, 'Selector_Shapes')
        if cells is None:
            missing.append(n)
        else:
            out['SelectorShape_' + n] = [list(c) for c in cells]
    return out, missing
