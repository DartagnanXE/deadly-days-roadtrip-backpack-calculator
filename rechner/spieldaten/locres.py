"""Leser fuer UE-Lokalisierungsdateien (.locres) -> {'Namespace::Key': Text}."""
from .binaer import Reader
from .fehler import SpieldatenFehler

LOCRES_MAGIC = bytes.fromhex('0e147475674a03fc4a15909dc3377f1b')
MAX_COUNT = 10_000_000


def parse_locres(data):
    """Unterstuetzt die Versionen 1-3 mit Kennung (Optimized/CityHash-Format)."""
    if data[:16] != LOCRES_MAGIC:
        raise SpieldatenFehler('Keine Lokalisierungsdatei (.locres): falsche Kennung')
    r = Reader(data, 16, 'Lokalisierung')
    ver = r.u8()
    if not 1 <= ver <= 3:
        raise SpieldatenFehler(f'Lokalisierungs-Version {ver} wird nicht unterstuetzt')
    stroff = r.i64()
    if ver >= 2:
        r.u32()
    pos = r.pos
    r.pos = stroff
    strs = []
    for _ in range(r.count(MAX_COUNT)):
        strs.append(r.fstring(latin1=True))
        if ver >= 2:
            r.i32()
    r.pos = pos
    out = {}
    for _ in range(_u32_count(r)):
        if ver >= 2:
            r.u32()
        ns = r.fstring(latin1=True)
        for _ in range(_u32_count(r)):
            if ver >= 2:
                r.u32()
            key = r.fstring(latin1=True)
            r.u32()
            idx = r.i32()
            if not 0 <= idx < len(strs):
                raise SpieldatenFehler('Lokalisierung: Textverweis ausserhalb der Tabelle')
            out[f'{ns}::{key}'] = strs[idx]
    return out


def _u32_count(r):
    n = r.u32()
    if n > MAX_COUNT:
        raise SpieldatenFehler(f'Lokalisierung: unplausible Anzahl {n}')
    return n
