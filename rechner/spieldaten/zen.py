"""Minimaler Leser fuer UE5-Zen-Pakete (unversioned) und die ScriptObjects-Tabelle aus global.utoc."""
import struct

from .binaer import check_range, unpack
from .fehler import SpieldatenFehler

HEADER_FMT = '<IIIIIIiiiiiiiii'
HEADER_SIZE = struct.calcsize(HEADER_FMT)
EXPORT_ENTRY = 72
MAX_NAMES = 1_000_000


def read_names(d, p, what='Namenstabelle'):
    """FNameBatch ab p -> (Namen, Position danach)."""
    n, _nbytes = unpack('<iI', d, p, what)
    p += 8
    if n == 0:
        return [], p
    if not 0 < n <= MAX_NAMES:
        raise SpieldatenFehler(f'{what}: unplausible Anzahl {n}')
    p += 8 + 8 * n
    check_range(p, 2 * n, len(d), what)
    lens = struct.unpack_from(f'>{n}H', d, p)
    p += 2 * n
    out = []
    for v in lens:
        ln = v & 0x7fff
        if v & 0x8000:
            if p % 2:
                p += 1
            check_range(p, 2 * ln, len(d), what)
            out.append(d[p:p + 2 * ln].decode('utf-16le', 'replace'))
            p += 2 * ln
        else:
            check_range(p, ln, len(d), what)
            out.append(d[p:p + ln].decode('latin-1'))
            p += ln
    return out, p


def _name(names, idx, what):
    i = idx & 0x3fffffff
    if i >= len(names):
        raise SpieldatenFehler(f'{what}: Namensverweis {i} ausserhalb der Tabelle')
    return names[i]


class Zen:
    """Kopf, Namen, Importe und Exporte eines Pakets; export_data liefert die Rohdaten eines Exports."""

    def __init__(self, data, what='Paket'):
        self.d = d = data
        self.what = what
        (has_ver, self.header_size, n_idx, _n_num, _flags, _cooked, _hashes, o_imports, o_exports, o_bundles,
         _dephdr, _depent, o_impnames, _cellimp, _cellexp) = unpack(HEADER_FMT, d, 0, what)
        if has_ver != 0:
            raise SpieldatenFehler(f'{what}: Pakete mit Versionsinfo werden nicht unterstuetzt')
        if not HEADER_SIZE <= self.header_size <= len(d):
            raise SpieldatenFehler(f'{what}: unplausible Kopfgroesse {self.header_size}')
        self.names, _ = read_names(d, HEADER_SIZE, what)
        self.name = _name(self.names, n_idx, what)
        if not HEADER_SIZE <= o_imports <= o_exports <= o_bundles <= self.header_size:
            raise SpieldatenFehler(f'{what}: unbekannter Aufbau der Import-/Exporttabellen')
        self.imports = list(struct.unpack_from(f'<{(o_exports - o_imports) // 8}Q', d, o_imports))
        self.imp_pkgs = self._imp_names(o_impnames)
        self.exports = [self._export(o) for o in range(o_exports, o_bundles - EXPORT_ENTRY + 1, EXPORT_ENTRY)]

    def _export(self, o):
        off, size, obj_name = struct.unpack_from('<QQI', self.d, o)
        cls, = struct.unpack_from('<Q', self.d, o + 32)
        return {'off': off, 'size': size, 'name': _name(self.names, obj_name, self.what), 'cls': cls}

    def _imp_names(self, p):
        if p < HEADER_SIZE or p >= self.header_size:
            return []
        n, _ = unpack('<iI', self.d, p, self.what)
        if n <= 0:
            return []
        return read_names(self.d, p, self.what)[0]

    def import_target(self, pkg_index):
        """FPackageIndex (negativ) -> Name des importierten Pakets bzw. 'script:<hash>'; sonst None."""
        if pkg_index >= 0 or -pkg_index > len(self.imports):
            return None
        v = self.imports[-pkg_index - 1]
        typ = v >> 62
        if typ == 2:
            pi = (v >> 32) & 0x3fffffff
            return self.imp_pkgs[pi] if pi < len(self.imp_pkgs) else f'pkg#{pi}'
        if typ == 1:
            return f'script:{v & 0x3fffffffffffffff:016x}'
        return None

    def export_data(self, i=0):
        if not 0 <= i < len(self.exports):
            raise SpieldatenFehler(f'{self.what}: Export {i} existiert nicht')
        e = self.exports[i]
        s = self.header_size + e['off']
        check_range(s, e['size'], len(self.d), f'{self.what}: Export {i}')
        return self.d[s:s + e['size']]


def parse_script_objects(d):
    """ScriptObjects-Chunk aus global.utoc -> {GlobalIndex: '/Script/Modul/Klasse'}."""
    names, p = read_names(d, 0, 'ScriptObjects')
    n, = unpack('<i', d, p, 'ScriptObjects')
    p += 4
    if n < 0:
        raise SpieldatenFehler('ScriptObjects: unplausible Anzahl')
    check_range(p, 32 * n, len(d), 'ScriptObjects')
    objs = {}
    for i in range(n):
        ni, nn, glob, outer, _cdo = struct.unpack_from('<IIQQQ', d, p + 32 * i)
        objs[glob] = (_name(names, ni, 'ScriptObjects') + (f'_{nn - 1}' if nn else ''), outer)
    return {k: _full_name(objs, k) for k in objs}


def _full_name(objs, h):
    parts = []
    while h in objs and len(parts) < 64:
        nm, h = objs[h]
        parts.append(nm)
    return '/'.join(reversed(parts))
