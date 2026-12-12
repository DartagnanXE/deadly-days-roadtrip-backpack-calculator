"""Lesen von Binaerdaten mit Grenzpruefung (Eingaben aus Spieldateien werden nicht vertraut)."""
import struct

from .fehler import SpieldatenFehler


def unpack(fmt, data, off, what):
    """struct.unpack_from mit verstaendlicher Meldung, wenn die Daten zu kurz sind."""
    size = struct.calcsize(fmt)
    if off < 0 or off + size > len(data):
        raise SpieldatenFehler(f'{what}: Daten zu kurz (Offset {off}, benoetigt {size} Bytes, vorhanden {len(data)})')
    return struct.unpack_from(fmt, data, off)


def check_range(off, size, total, what):
    """Prueft, dass [off, off+size) innerhalb von total liegt."""
    if off < 0 or size < 0 or off + size > total:
        raise SpieldatenFehler(f'{what}: Bereich {off}+{size} liegt ausserhalb der Daten ({total} Bytes)')


class Reader:
    """Fortlaufender Leser ueber einem bytes-Puffer."""

    def __init__(self, data, pos=0, what='Daten'):
        self.data = data
        self.pos = pos
        self.what = what

    def take(self, n):
        check_range(self.pos, n, len(self.data), self.what)
        out = self.data[self.pos:self.pos + n]
        self.pos += n
        return out

    def _unpack(self, fmt):
        vals = unpack(fmt, self.data, self.pos, self.what)
        self.pos += struct.calcsize(fmt)
        return vals[0]

    def u8(self):
        return self._unpack('<B')

    def u32(self):
        return self._unpack('<I')

    def i32(self):
        return self._unpack('<i')

    def u64(self):
        return self._unpack('<Q')

    def i64(self):
        return self._unpack('<q')

    def fstring(self, latin1=False):
        """FString: Laenge int32 (negativ = UTF-16), Text mit Nullbyte am Ende."""
        n = self.i32()
        if n == 0:
            return ''
        if n < 0:
            if n < -(1 << 24):
                raise SpieldatenFehler(f'{self.what}: unplausible Textlaenge {n}')
            return self.take(-n * 2).decode('utf-16le', 'replace').rstrip('\0')
        if n > (1 << 24):
            raise SpieldatenFehler(f'{self.what}: unplausible Textlaenge {n}')
        raw = self.take(n)
        return (raw.decode('latin-1') if latin1 else raw.decode('utf-8', 'replace')).rstrip('\0')

    def count(self, limit):
        """int32-Anzahl, gegen eine Obergrenze geprueft."""
        n = self.i32()
        if n < 0 or n > limit:
            raise SpieldatenFehler(f'{self.what}: unplausible Anzahl {n}')
        return n
