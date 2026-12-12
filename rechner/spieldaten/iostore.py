"""Leser fuer unverschluesselte UE5-IoStore-Container (.utoc/.ucas)."""
import os

from . import ooz
from .binaer import Reader, check_range
from .fehler import SpieldatenFehler

TOC_MAGIC = b'-==--==--==--==-'
SUPPORTED_VERSIONS = range(6, 10)   # gemessen: 8 (UE 5.5); 6-9 haben denselben Kopf und Verzeichnisindex
FLAG_COMPRESSED, FLAG_ENCRYPTED, FLAG_SIGNED, FLAG_INDEXED = 1, 2, 4, 8
CHUNK_SCRIPT_OBJECTS = 5
NONE = 0xffffffff
MAX_COUNT = 10_000_000
CACHE_BLOCKS = 256


def _read_file(path, what):
    if not os.path.isfile(path):
        raise SpieldatenFehler(f'{what} fehlt: {path}')
    try:
        with open(path, 'rb') as f:
            return f.read()
    except OSError as e:
        raise SpieldatenFehler(f'{what} nicht lesbar: {path} ({e})') from e


def parse_header(t):
    """Kopf der .utoc-Datei -> dict; prueft Magic, Version und Verschluesselung."""
    if t[:16] != TOC_MAGIC:
        raise SpieldatenFehler('Keine IoStore-Inhaltsdatei (.utoc): falsche Kennung am Dateianfang')
    r = Reader(t, 16, 'utoc-Kopf')
    h = {'version': r.u8()}
    if h['version'] not in SUPPORTED_VERSIONS:
        raise SpieldatenFehler(f'IoStore-Version {h["version"]} wird nicht unterstuetzt')
    r.pos = 20
    for key in ('header_size', 'n_entries', 'n_blocks', 'block_entry_size', 'n_methods', 'method_len',
                'block_size', 'dir_size', 'n_partitions'):
        h[key] = r.u32()
    r.pos = 80
    h['flags'] = r.u8()
    r.pos = 84
    h['n_seeds'] = r.u32()
    r.pos = 96
    h['n_nohash'] = r.u32()
    if h['flags'] & FLAG_ENCRYPTED:
        raise SpieldatenFehler('Die Spieldateien sind verschluesselt; das wird nicht unterstuetzt')
    if h['n_partitions'] > 1:
        raise SpieldatenFehler('Geteilte IoStore-Container (mehrere .ucas) werden nicht unterstuetzt')
    if h['block_entry_size'] != 12 or not 0 < h['block_size'] <= ooz.MAX_RAW:
        raise SpieldatenFehler('Unbekannter Aufbau der IoStore-Blocktabelle')
    for key in ('n_entries', 'n_blocks', 'n_methods', 'n_seeds', 'n_nohash'):
        if h[key] > MAX_COUNT:
            raise SpieldatenFehler(f'utoc-Kopf: unplausible Anzahl {key}={h[key]}')
    return h


def _parse_tables(t, h):
    """Chunk-IDs, Offset/Laenge je Chunk, Bloecke und Kompressionsverfahren."""
    r = Reader(t, h['header_size'], 'utoc-Tabellen')
    n = h['n_entries']
    ids = r.take(12 * n)
    chunk_types = [ids[12 * i + 11] for i in range(n)]
    raw = r.take(10 * n)
    offlen = [(int.from_bytes(raw[10 * i:10 * i + 5], 'big'), int.from_bytes(raw[10 * i + 5:10 * i + 10], 'big'))
              for i in range(n)]
    r.take(4 * h['n_seeds'] + 4 * h['n_nohash'])
    raw = r.take(12 * h['n_blocks'])
    blocks = [(int.from_bytes(raw[12 * i:12 * i + 5], 'little'), int.from_bytes(raw[12 * i + 5:12 * i + 8], 'little'),
               int.from_bytes(raw[12 * i + 8:12 * i + 11], 'little'), raw[12 * i + 11]) for i in range(h['n_blocks'])]
    methods = [r.take(h['method_len']).rstrip(b'\0').decode('ascii', 'replace') for _ in range(h['n_methods'])]
    if h['flags'] & FLAG_SIGNED:
        hs = r.i32()
        if hs < 0:
            raise SpieldatenFehler('utoc: unplausible Signaturgroesse')
        r.take(2 * hs + 20 * h['n_blocks'])
    return chunk_types, offlen, blocks, methods, r.pos


def _parse_directory(data):
    """Verzeichnisindex -> {Pfad: Chunk-Index}."""
    r = Reader(data, 0, 'utoc-Verzeichnisindex')
    mount = r.fstring()
    dirs = [(r.u32(), r.u32(), r.u32(), r.u32()) for _ in range(r.count(MAX_COUNT))]
    files = [(r.u32(), r.u32(), r.u32()) for _ in range(r.count(MAX_COUNT))]
    strings = [r.fstring() for _ in range(r.count(MAX_COUNT))]
    paths = {}
    stack = [(0, mount)] if dirs else []
    seen = set()
    while stack:
        di, prefix = stack.pop()
        if di >= len(dirs) or di in seen:
            raise SpieldatenFehler('utoc-Verzeichnisindex: fehlerhafter Verweis')
        seen.add(di)
        name, child, _sib, f = dirs[di]
        path = prefix + (_string(strings, name) + '/' if name != NONE else '')
        while f != NONE:
            if f >= len(files):
                raise SpieldatenFehler('utoc-Verzeichnisindex: fehlerhafter Dateiverweis')
            fn, f, entry = files[f]
            paths[path + _string(strings, fn)] = entry
        c = child
        while c != NONE:
            if c >= len(dirs) or len(stack) > len(dirs):
                raise SpieldatenFehler('utoc-Verzeichnisindex: fehlerhafter Verweis')
            stack.append((c, path))
            c = dirs[c][2]
    return paths


def _string(strings, i):
    if i >= len(strings):
        raise SpieldatenFehler('utoc-Verzeichnisindex: fehlerhafter Namensverweis')
    return strings[i]


class IoStore:
    """Ein geoeffneter Container; read_chunk liefert entpackte Chunk-Daten."""

    def __init__(self, utoc_path):
        t = _read_file(utoc_path, 'IoStore-Inhaltsdatei')
        self.header = h = parse_header(t)
        self.chunk_types, self.offlen, self.blocks, self.methods, pos = _parse_tables(t, h)
        check_range(pos, h['dir_size'], len(t), 'utoc-Verzeichnisindex')
        self.paths = _parse_directory(t[pos:pos + h['dir_size']]) if h['dir_size'] else {}
        self.ucas_path = utoc_path[:-5] + '.ucas'
        if not os.path.isfile(self.ucas_path):
            raise SpieldatenFehler(f'IoStore-Datencontainer fehlt: {self.ucas_path}')
        self._ucas = None
        self._cache = {}

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self):
        if self._ucas is not None:
            self._ucas.close()
            self._ucas = None

    def find_chunk(self, chunk_type):
        """Index des ersten Chunks des Typs oder SpieldatenFehler."""
        for i, t in enumerate(self.chunk_types):
            if t == chunk_type:
                return i
        raise SpieldatenFehler(f'IoStore: kein Chunk vom Typ {chunk_type} gefunden')

    def read_chunk(self, i):
        if not 0 <= i < len(self.offlen):
            raise SpieldatenFehler(f'IoStore: Chunk {i} existiert nicht')
        off, ln = self.offlen[i]
        if ln == 0:
            return b''
        bs = self.header['block_size']
        first, last = off // bs, (off + ln - 1) // bs
        if last >= len(self.blocks):
            raise SpieldatenFehler(f'IoStore: Chunk {i} verweist auf fehlende Bloecke')
        out = b''.join(self._block(bi) for bi in range(first, last + 1))
        s = off - first * bs
        check_range(s, ln, len(out), f'IoStore-Chunk {i}')
        return out[s:s + ln]

    def _block(self, bi):
        hit = self._cache.get(bi)
        if hit is not None:
            return hit
        coff, csz, usz, m = self.blocks[bi]
        if usz > self.header['block_size'] or csz > ooz.MAX_RAW:
            raise SpieldatenFehler(f'IoStore: Block {bi} hat unplausible Groesse')
        src = self._read_ucas(coff, csz)
        if m == 0:
            if csz < usz:
                raise SpieldatenFehler(f'IoStore: ungepackter Block {bi} ist zu kurz')
            data = src[:usz]
        else:
            if m > len(self.methods) or self.methods[m - 1].lower() != 'oodle':
                raise SpieldatenFehler(f'IoStore: Kompressionsverfahren {m} wird nicht unterstuetzt')
            data = ooz.decompress(src, usz, f'IoStore-Block {bi}')
        if len(self._cache) >= CACHE_BLOCKS:
            self._cache.pop(next(iter(self._cache)))
        self._cache[bi] = data
        return data

    def _read_ucas(self, off, size):
        try:
            if self._ucas is None:
                self._ucas = open(self.ucas_path, 'rb')
            self._ucas.seek(off)
            src = self._ucas.read(size)
        except OSError as e:
            raise SpieldatenFehler(f'IoStore-Datencontainer nicht lesbar: {e}') from e
        if len(src) != size:
            raise SpieldatenFehler('IoStore-Datencontainer ist kuerzer als erwartet (Datei beschaedigt?)')
        return src
