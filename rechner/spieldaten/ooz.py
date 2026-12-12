"""ctypes-Lader fuer den Oodle-Entpacker ooz (GPLv3, Quelltext in ooz/, gebaut nach rechner/bin/)."""
import ctypes
import os
import sys

from .fehler import SpieldatenFehler

# Hoechste zulaessige Zielgroesse eines Blocks; UE-Bloecke sind 64 KiB, Pak-Bloecke ebenso.
MAX_RAW = 4 * 1024 * 1024
# ooz schreibt bis zu 64 Bytes ueber das Pufferende hinaus (SAFE_SPACE in kraken_lib.cpp).
SAFE_SPACE = 64

_lib = None


def lib_name():
    return 'ooz.dll' if sys.platform == 'win32' else 'libooz.so'


def lib_candidates():
    """Moegliche Orte der Bibliothek: PyInstaller-Bundle, dann rechner/bin neben dem Paket."""
    out = []
    base = getattr(sys, '_MEIPASS', None)
    if base:
        out.append(os.path.join(base, 'rechner', 'bin', lib_name()))
    here = os.path.dirname(os.path.abspath(__file__))
    out.append(os.path.join(os.path.dirname(here), 'bin', lib_name()))
    return out


def load():
    """Laedt die Bibliothek einmalig; SpieldatenFehler, wenn sie fehlt oder unbrauchbar ist."""
    global _lib
    if _lib is not None:
        return _lib
    paths = [p for p in lib_candidates() if os.path.isfile(p)]
    if not paths:
        raise SpieldatenFehler('Entpacker nicht gefunden: ' + ', '.join(lib_candidates()))
    try:
        lib = ctypes.CDLL(paths[0])
        fn = lib.Kraken_Decompress
    except (OSError, AttributeError) as e:
        raise SpieldatenFehler(f'Entpacker {paths[0]} laesst sich nicht laden: {e}') from e
    fn.argtypes = [ctypes.c_char_p, ctypes.c_size_t, ctypes.c_char_p, ctypes.c_size_t]
    fn.restype = ctypes.c_int
    _lib = lib
    return lib


def decompress(src, raw_size, what='Block'):
    """Entpackt einen Oodle-Block auf genau raw_size Bytes."""
    if raw_size <= 0 or raw_size > MAX_RAW:
        raise SpieldatenFehler(f'{what}: unplausible Zielgroesse {raw_size}')
    if not src:
        raise SpieldatenFehler(f'{what}: leere gepackte Daten')
    lib = load()
    dst = ctypes.create_string_buffer(raw_size + SAFE_SPACE)
    got = lib.Kraken_Decompress(bytes(src), len(src), dst, raw_size)
    if got != raw_size:
        raise SpieldatenFehler(f'{what}: Entpacken lieferte {got} statt {raw_size} Bytes')
    return dst.raw[:raw_size]
