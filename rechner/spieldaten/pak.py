"""Leser fuer unverschluesselte UE5-Pak-Dateien (Version 11/12, Oodle)."""
import os

from . import ooz
from .binaer import Reader, check_range, unpack
from .fehler import SpieldatenFehler

PAK_MAGIC = 0x5A6F12E1
SUPPORTED_VERSIONS = (11, 12)   # gemessen: 12
FOOTER_SIZE = 16 + 1 + 4 + 4 + 8 + 8 + 20 + 5 * 32
MAX_INDEX = 256 * 1024 * 1024
MAX_FILES = 10_000_000


def parse_footer(t):
    """Letzte FOOTER_SIZE Bytes der Pak-Datei -> dict (Index-Offset, -Groesse, Verfahren)."""
    if len(t) != FOOTER_SIZE:
        raise SpieldatenFehler('Pak-Datei ist zu kurz')
    encrypted = t[16]
    magic, version, off, size = unpack('<IIQQ', t, 17, 'Pak-Fussdaten')
    if magic != PAK_MAGIC:
        raise SpieldatenFehler('Keine Pak-Datei: falsche Kennung in den Fussdaten')
    if version not in SUPPORTED_VERSIONS:
        raise SpieldatenFehler(f'Pak-Version {version} wird nicht unterstuetzt')
    if encrypted:
        raise SpieldatenFehler('Der Pak-Index ist verschluesselt; das wird nicht unterstuetzt')
    methods = [t[61 + 32 * i:61 + 32 * (i + 1)].rstrip(b'\0').decode('ascii', 'replace') for i in range(5)]
    return {'version': version, 'index_offset': off, 'index_size': size, 'methods': methods}


def decode_entry(enc, o):
    """Kodierter Pak-Eintrag (FPakEntry, Bitfeld-Format) ab Offset o -> dict."""
    r = Reader(enc, o, 'Pak-Eintrag')
    v = r.u32()
    bsz_bits = v & 0x3f
    bsz = r.u32() if bsz_bits == 0x3f else bsz_bits << 11
    nblk, encr, meth = (v >> 6) & 0xffff, (v >> 22) & 1, (v >> 23) & 0x3f
    off = r.u32() if v & (1 << 31) else r.u64()
    usz = r.u32() if v & (1 << 30) else r.u64()
    sz = (r.u32() if v & (1 << 29) else r.u64()) if meth else usz
    if nblk > 1 or (nblk == 1 and encr):
        blocks = [r.u32() for _ in range(nblk)]
    elif nblk == 1:
        blocks = [sz]
    else:
        blocks = []
    return {'off': off, 'usz': usz, 'sz': sz, 'meth': meth, 'encrypted': bool(encr), 'bsz': bsz, 'blocks': blocks}


def _parse_index(idx):
    """Primaerindex -> (Offset/Groesse des vollen Verzeichnisindex, kodierte Eintraege)."""
    r = Reader(idx, 0, 'Pak-Index')
    r.fstring()
    r.i32()
    r.u64()
    if r.u32():
        r.take(16 + 20)
    if not r.u32():
        raise SpieldatenFehler('Pak-Index ohne Verzeichnisindex wird nicht unterstuetzt')
    fdi = (r.u64(), r.u64())
    r.take(20)
    enc_size = r.i32()
    if enc_size < 0:
        raise SpieldatenFehler('Pak-Index: unplausible Groesse der Eintraege')
    return fdi, r.take(enc_size)


def _parse_dirindex(data):
    """Voller Verzeichnisindex -> {Pfad: Offset im kodierten Eintragsblock}."""
    r = Reader(data, 0, 'Pak-Verzeichnisindex')
    files = {}
    for _ in range(r.count(MAX_FILES)):
        dn = r.fstring()
        for _ in range(r.count(MAX_FILES)):
            fn = r.fstring()
            files[dn + fn] = r.i32()
    return files


class PakFile:
    """Geoeffnete Pak-Datei; read(pfad) liefert den entpackten Dateiinhalt."""

    def __init__(self, path):
        if not os.path.isfile(path):
            raise SpieldatenFehler(f'Pak-Datei fehlt: {path}')
        self.path = path
        try:
            with open(path, 'rb') as f:
                f.seek(0, 2)
                self.size = f.tell()
                if self.size < FOOTER_SIZE:
                    raise SpieldatenFehler(f'Pak-Datei ist zu kurz: {path}')
                self.footer = parse_footer(self._read(f, self.size - FOOTER_SIZE, FOOTER_SIZE))
                idx = self._read(f, self.footer['index_offset'], self.footer['index_size'], MAX_INDEX)
                fdi, self.encoded = _parse_index(idx)
                self.files = _parse_dirindex(self._read(f, fdi[0], fdi[1], MAX_INDEX))
        except OSError as e:
            raise SpieldatenFehler(f'Pak-Datei nicht lesbar: {path} ({e})') from e

    def _read(self, f, off, size, limit=None):
        check_range(off, size, self.size, 'Pak-Datei')
        if limit is not None and size > limit:
            raise SpieldatenFehler('Pak-Datei: unplausible Indexgroesse')
        f.seek(off)
        return f.read(size)

    def read(self, name):
        o = self.files.get(name)
        if o is None:
            raise SpieldatenFehler(f'Datei nicht in der Pak-Datei: {name}')
        if o < 0:
            raise SpieldatenFehler(f'Pak-Eintrag im Altformat wird nicht unterstuetzt: {name}')
        e = decode_entry(self.encoded, o)
        if e['encrypted']:
            raise SpieldatenFehler(f'Datei in der Pak-Datei ist verschluesselt: {name}')
        try:
            with open(self.path, 'rb') as f:
                return self._extract(f, e, name)
        except OSError as err:
            raise SpieldatenFehler(f'Pak-Datei nicht lesbar: {self.path} ({err})') from err

    def _extract(self, f, e, name):
        if not e['meth']:
            return self._read(f, e['off'] + 53, e['usz'], MAX_INDEX)
        methods = self.footer['methods']
        if e['meth'] > len(methods) or methods[e['meth'] - 1].lower() != 'oodle':
            raise SpieldatenFehler(f'Pak: Kompressionsverfahren {e["meth"]} wird nicht unterstuetzt ({name})')
        if not 0 < e['bsz'] <= ooz.MAX_RAW or e['usz'] > MAX_INDEX:
            raise SpieldatenFehler(f'Pak: unplausible Blockgroesse ({name})')
        pos, rem, parts = e['off'] + 57 + 16 * len(e['blocks']), e['usz'], []
        for bs in e['blocks']:
            n = min(e['bsz'], rem)
            parts.append(ooz.decompress(self._read(f, pos, bs, ooz.MAX_RAW), n, f'Pak-Block in {name}'))
            pos += bs
            rem -= n
        if rem != 0:
            raise SpieldatenFehler(f'Pak: Datei {name} ist unvollstaendig')
        return b''.join(parts)
