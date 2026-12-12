"""Dekodiert FloatData-Pakete (FD_* und andere FloatData-Klassen) nach dem aus den Daten abgeleiteten Schema.

Schema (abgeleitet, Unterklasse zuerst, dann Oberklasse FloatData):
  FloatData:              0 Value(f) 1 ?(u8) 2 bPercent(u8) 3 ?(i32) 4 ?(?) 5 Min?(f)
  RarityScalingFloatData: 0 RarityEntries(Array) 1 ?(u8) 2 ?(?) 3 Struct 4 PerLevelRef(obj) 5 ?(u8) 6,7 ?;
                          danach FloatData ab Index 8
  RarityEntry-Struct:     0 Rarity(obj) 1 ScalingType(u8: 0=Faktor auf Basis, 1=absoluter Wert) 2 Value(f)
"""
import struct

from .fehler import SpieldatenFehler

RARITY_ORDER = ['Common', 'Uncommon', 'Rare', 'Epic', 'Super', 'Legendary', 'Mythic', 'Ultimate']
FLOATDATA_T = {0: 'f', 1: 'b', 2: 'b', 3: 'i', 5: 'f'}
SCAN_PREFIXES = ('Inventory/', 'Weapons/')
DECODE_ERRORS = (SpieldatenFehler, ValueError, IndexError, KeyError, struct.error)


def rarity_label(path):
    n = (path or '?').rsplit('/', 1)[-1]
    return n.split('_', 2)[-1] if n.startswith('Rarity_') else n


def header(b, p):
    """Unversioned-Property-Kopf -> ([(Property-Index, ist_null)], neue Position)."""
    frags, cur = [], 0
    while True:
        v, = struct.unpack_from('<H', b, p)
        p += 2
        skip, zero, last, num = v & 0x7f, bool(v & 0x80), bool(v & 0x100), v >> 9
        cur += skip
        frags.append((cur, num, zero))
        cur += num
        if last:
            break
    mask = []
    nz = sum(f[1] for f in frags if f[2])
    if nz:
        nbytes = 1 if nz <= 8 else (2 if nz <= 16 else ((nz + 31) // 32) * 4)
        if p + nbytes > len(b):
            raise SpieldatenFehler('Property-Kopf: Null-Maske ragt ueber das Datenende')
        m = int.from_bytes(b[p:p + nbytes], 'little')
        p += nbytes
        mask = [(m >> i) & 1 for i in range(nz)]
    out, zi = [], 0
    for start, num, zero in frags:
        for k in range(num):
            isz = False
            if zero:
                isz = bool(mask[zi])
                zi += 1
            out.append((start + k, isz))
    return out, p


def _read_floatdata_prop(b, p, idx, out, offset):
    t = FLOATDATA_T.get(idx - offset)
    if t is None:
        raise ValueError(f'unbekanntes FloatData-Feld {idx}')
    key = f'fd{idx - offset}'
    if t == 'f':
        out[key], = struct.unpack_from('<f', b, p)
        return p + 4
    if t == 'b':
        out[key] = b[p]
        return p + 1
    out[key], = struct.unpack_from('<i', b, p)
    return p + 4


def _read_entries(z, b, p):
    """RarityEntries-Array -> (Liste, neue Position)."""
    n, = struct.unpack_from('<i', b, p)
    p += 4
    if not 0 <= n <= 64:
        raise ValueError(f'unplausible Anzahl Seltenheits-Eintraege {n}')
    out = []
    for _ in range(n):
        sub, p = header(b, p)
        e = {'rarity': None, 'type': 0, 'value': 0.0}
        for si, sz in sub:
            if sz:
                continue
            if si == 0:
                v, = struct.unpack_from('<i', b, p)
                p += 4
                e['rarity'] = rarity_label(z.import_target(v))
            elif si == 1:
                e['type'] = b[p]
                p += 1
            elif si == 2:
                e['value'], = struct.unpack_from('<f', b, p)
                p += 4
            else:
                raise ValueError(f'unbekanntes Entry-Feld {si}')
        out.append(e)
    return out, p


def _read_scaling_prop(z, b, p, idx, r):
    """Eigenes Feld (0-7) von RarityScalingFloatData lesen; neue Position."""
    if idx == 0:
        entries, p = _read_entries(z, b, p)
        r['entries'].extend(entries)
    elif idx in (1, 5, 6):
        r['raw'][idx] = b[p]
        p += 1
    elif idx == 7:
        v, = struct.unpack_from('<i', b, p)
        p += 4
        r['ref7'] = (z.import_target(v) or '').rsplit('/', 1)[-1]
    elif idx == 3:
        sub, p = header(b, p)
        sv = {}
        for si, sz in sub:
            if sz:
                continue
            sv[si], = struct.unpack_from('<f', b, p)
            p += 4
        r['raw'][3] = sv
    elif idx == 4:
        v, = struct.unpack_from('<i', b, p)
        p += 4
        r['per_level_ref'] = (z.import_target(v) or '').rsplit('/', 1)[-1]
    else:
        raise ValueError(f'unbekanntes RarityScaling-Feld {idx}')
    return p


def decode(z, cls):
    """Ein FloatData-Paket -> dict (Basiswert, Seltenheits-Eintraege, Rohfelder)."""
    b = z.export_data(0)
    props, p = header(b, 0)
    r = {'class': cls.rsplit('/', 1)[-1], 'entries': [], 'raw': {}}
    offset = 8 if r['class'] == 'RarityScalingFloatData' else 0
    if r['class'] not in ('RarityScalingFloatData', 'FloatData'):
        r['dynamic'] = True
        # eigene Felder unbekannt: nur die referenzierten Basis-Parameter festhalten
        r['raw_hex'] = b.hex()
        r['refs'] = [x.rsplit('/', 1)[-1] for x in z.imp_pkgs]
        return r
    for idx, isz in props:
        if isz:
            r['raw'][idx] = 0
        elif offset and idx < 8:
            p = _read_scaling_prop(z, b, p, idx, r)
        else:
            p = _read_floatdata_prop(b, p, idx, r['raw'], offset)
    r['base'] = r['raw'].get('fd0', 0.0)
    r['percent'] = bool(r['raw'].get('fd2', 0))
    r['rest'] = b[p:].hex()
    return r


def load_all(content, scriptobjs):
    """Alle FloatData-Pakete unter Inventory/ und Weapons/ -> ({Kurzname: dict}, [(Kurzname, Problem)])."""
    out, bad = {}, []
    for rel in content.list(SCAN_PREFIXES):
        z = content.package(rel)
        if not z.exports:
            continue
        cls = scriptobjs.get(z.exports[0]['cls'], '')
        if 'FloatData' not in cls:
            continue
        short = z.name.rsplit('/', 1)[-1]
        try:
            r = decode(z, cls)
        except DECODE_ERRORS as e:
            bad.append((short, repr(e)[:120]))
            continue
        if not r.get('dynamic') and r['rest'] != '00000000':
            bad.append((short, 'rest ' + r['rest'][:30]))
        out[short] = r
    return out, bad
