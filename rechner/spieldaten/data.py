"""Baut die kompakten Seitendaten (data.json) aus items, weapons, fd_values und der deutschen Lokalisierung."""
import re

from .items import fmt, render, values_for

TAG_KEY = {'Weapon': 'weapon', 'Inflatable': 'inflatable', 'Ranged': 'ranged', 'Triggerable': 'triggerable',
           'Melee': 'melee', 'StatusEffect': 'status_effect', 'Food': 'food', 'Electric': 'electric', 'Bag': 'bag',
           'Thrown': 'thrown', 'Explosive': 'explosive', 'Ability': 'ability', 'Footwear': 'footwear',
           'Present': 'present', 'Armor': 'armor', 'Orbiter': 'orbiter', 'Lightning': 'lightning_bolt',
           'NoBounce': 'not_bounce', 'NoPierce': 'not_piercing', 'Gem': 'gem'}
TAG_EXTRA = {'CharacterItem': 'Charakter-Item', 'ProxyWeapon_Melee': 'Zählt als Nahkampfwaffe',
             'ProxyWeapon_Ranged': 'Zählt als Fernkampfwaffe', 'Hammer': 'Hammer'}
# Waffenfelder: aus dem Vergleich aller 31 Waffen abgeleitet (keine Feldnamen im Spiel lesbar)
WFIELDS = [('2', 'Angriffe/s'), ('8', 'Reichweite'), ('15', 'Magazin'), ('16', 'Nachladen (s)'),
           ('20', 'Kugeln/Schuss'), ('11', 'Durchschlag'), ('17', 'Laufgeschw.')]
CAT_ORDER = {'Waffe': 0, 'Item': 1, 'Spezial': 2, 'Charakter': 3, 'Tasche': 4}
MARK_START, MARK_SEP, MARK_END = '\u0002', '\u0001', '\u0003'


def tag_de(de, t):
    return de.get(f'ItemTags::{TAG_KEY[t]}', t) if t in TAG_KEY else TAG_EXTRA.get(t, t)


def category(i):
    t = set(i['tags'])
    if 'Bag' in t:
        return 'Tasche'
    if 'CharacterItem' in t or i['rarity_min'] == 'Character':
        return 'Charakter'
    if 'Weapon' in t:
        return 'Waffe'
    if i['rarity_min'] == 'Special':
        return 'Spezial'
    return 'Item'


def resolve_refs(de, t, depth=0):
    """{ref:Namespace.Key} rekursiv (hoechstens 3 Ebenen) durch den deutschen Text ersetzen."""
    if not t or depth > 3:
        return t
    return re.sub(r'\{ref:([A-Za-z0-9_]+)\.([A-Za-z0-9_]+)\}',
                  lambda m: resolve_refs(de, de.get(f'{m.group(1)}::{m.group(2)}', ''), depth + 1), t)


def param_strings(i, mark=False):
    """Parameter-Texte je Beschreibungs-Platzhalter -> [(Text, erster Wert)]."""
    ps = []
    for pv in i['param_values']:
        if pv['values']:
            vs = [fmt(v, pv['percent']) for _, v, _ in pv['values']]
            uniq = list(dict.fromkeys(vs))
            if len(uniq) > 1:
                s = (MARK_START + MARK_SEP.join(vs) + MARK_END) if mark else ' / '.join(vs)
            else:
                s = uniq[0]
            if pv['info']:
                s += f" ({pv['info']})"
            ps.append((s, pv['values'][0][1]))
        else:
            ps.append(('[' + pv['info'] + ']', None))
    return ps


def _weapon_value(k, v):
    if k == '17':
        return f'{round(v * 100):+d}%'
    if k == '8':
        return f'{round(v / 100, 1):g} m'
    return f'{v:g}' if isinstance(v, float) else str(v)


def weapon_info(i, weapons, fd):
    """Waffenwerte eines Items (Schaden je Stufe und Kennzahlen) oder None."""
    if not i['weapon'] or i['weapon'] not in weapons:
        return None
    wv, w = weapons[i['weapon']], {}
    dmg_fd = wv.get('5')
    if isinstance(dmg_fd, str) and dmg_fd in fd:
        vals, pct, info = values_for(fd, dmg_fd, i['ladder'])
        if vals:
            if len(vals) > 1:
                w['Schaden'] = MARK_START + MARK_SEP.join(fmt(v, pct) for _, v, _ in vals) + MARK_END
            else:
                w['Schaden'] = fmt(vals[0][1], pct)
        elif info:
            w['Schaden'] = 'dynamisch'
    melee = wv.get('0') == 1
    for k, lab in WFIELDS:
        if melee and k in ('15', '16'):
            continue  # Bedeutung bei Nahkampf unklar
        v = wv.get(k)
        if v in (None, 0) or (isinstance(v, float) and v != v):
            continue
        w[lab] = _weapon_value(k, v)
    return w


def build_data(items, weapons, fd, de):
    """-> Liste wie data.json (sortiert nach Kategorie und deutschem Namen)."""
    out = []
    for i in items:
        desc = resolve_refs(de, i['desc_de_raw'])
        out.append({
            'id': i['id'][9:], 'n': i['name_de'], 'en': i['name_en'], 'cat': category(i),
            'd': render(desc, param_strings(i, True)),
            'f': render(i['flavour_de'], []),
            'c': i['cells'], 'm': i['marks'] or [], 'dm': bool(i['selector'] and i['marks'] is None),
            'r0': i['rarity_min'], 'r1': i['rarity_max'], 'lad': i['ladder'],
            't': [tag_de(de, t) for t in i['tags'] if t not in ('Bag',)], 'h': i['hands'],
            'w': weapon_info(i, weapons, fd),
        })
    out.sort(key=lambda x: (CAT_ORDER[x['cat']], x['n'].lower()))
    return out
