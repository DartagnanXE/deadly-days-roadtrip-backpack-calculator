"""Dekodiert die Waffendaten (Weapons/Data_*, Klasse WeaponData) nach dem aus den Daten abgeleiteten Feldschema."""
import struct

from .floatdata import header

WEAPON_CLASS = '/Script/DDSurvivors/WeaponData'
# Feldtyp je Property-Index: b=u8, i=int32, r=Objektverweis, v=Vektor (3 double), sonst float
FIELD_TYPES = {0: 'b', 6: 'f', 7: 'f', 9: 'f', 11: 'f', 14: 'f', 15: 'i', 18: 'r', 19: 'f', 20: 'i', 21: 'f',
               22: 'v', 23: 'f', 25: 'r', 26: 'r', 27: 'f', 28: 'f', 5: 'r'}


def _read_field(z, b, p, t):
    """Ein Feld lesen -> (Wert, neue Position)."""
    if t == 'b':
        return b[p], p + 1
    if t == 'i':
        return struct.unpack_from('<i', b, p)[0], p + 4
    if t == 'r':
        v, = struct.unpack_from('<i', b, p)
        return (z.import_target(v) or str(v)).rsplit('/', 1)[-1], p + 4
    if t == 'v':
        return tuple(round(x, 1) for x in struct.unpack_from('<ddd', b, p)), p + 24
    return round(struct.unpack_from('<f', b, p)[0], 3), p + 4


def decode(z):
    """Ein WeaponData-Paket -> ({Property-Index: Wert}, Rest als Hex)."""
    b = z.export_data(0)
    h, p = header(b, 0)
    out = {}
    for i, isz in h:
        if isz:
            out[i] = 0
            continue
        out[i], p = _read_field(z, b, p, FIELD_TYPES.get(i, 'f'))
    return out, b[p:].hex()


def load_all(content, scriptobjs):
    """Alle Weapons/Data_*-Pakete der Klasse WeaponData -> {Waffenname: Felder}."""
    res = {}
    for rel in content.list(('Weapons/Data_',)):
        if '/' in rel[len('Weapons/'):]:
            continue
        z = content.package(rel)
        if not z.exports or scriptobjs.get(z.exports[0]['cls']) != WEAPON_CLASS:
            continue
        res[z.name.rsplit('/', 1)[-1][5:]], _rest = decode(z)
    return res
