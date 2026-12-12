"""Baut dist/RucksackRechner/RucksackRechner.exe (PyInstaller, onedir) aus werkzeuge/RucksackRechner.spec.

Aufruf (Windows-Python, aus dem Ordner rechner/):  C:\\Python313\\python.exe werkzeuge\\build_exe.py
Voraussetzung (gepinnt): pip install --user pyinstaller==6.20.0 pywebview==6.2.1
Schreibbare Dateien einer frueheren Exe (Sperrliste, Werkbank-Grenze, Anbau-Sperren, Builds, Einstellungen,
Zielwaffen, abgewaehlte Items, Logs, Bilder in analyse/) bleiben erhalten:
sie werden vor dem Bau gesichert und danach zurueckgelegt.
Weitergabe-ZIP ohne diese Dateien: werkzeuge/make_package.py."""
from __future__ import annotations

import logging
import os
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SPEC = os.path.join(ROOT, 'werkzeuge', 'RucksackRechner.spec')
DIST = os.path.join(ROOT, 'dist')
WORK = os.path.join(ROOT, 'build')
APP_DIR = os.path.join(DIST, 'RucksackRechner')
KEEP_DIR = os.path.join(WORK, 'behalten')
KEEP = [os.path.join('daten', n) for n in ('nie_verkaufen.json', 'werkbank.json', 'anbau_verboten.json', 'builds',
                                           'einstellungen.json', 'zielwaffen.json', 'items_aus.json',
                                           'spiel', 'spielort.json', 'leere.json')]   # spiel/ = beim Spieler ausgelesene Spieldaten
KEEP += ['logs', 'analyse', 'update']          # analyse/ = Bilder des letzten Lagerdurchlaufs (rechner/auto.py SAVE_DIR)
# Eigenes Symbol (kein Spielbild): 16x16-Pixel-Rucksack, Zeichen -> Farbe
ICON_PIXELS = (
    '................',
    '.....oooooo.....',
    '....o......o....',
    '....o......o....',
    '..oooooooooooo..',
    '.oBBBBBBBBBBBBo.',
    '.oBBBBBBBBBBBBo.',
    '.oBBYYYYYYYYBBo.',
    '.oBBYyyyyyyYBBo.',
    '.oBBYYYYYYYYBBo.',
    '.oBBBBBBBBBBBBo.',
    '.oBBBBBBBBBBBBo.',
    '.oBbbbbbbbbbbBo.',
    '.oBBBBBBBBBBBBo.',
    '..oooooooooooo..',
    '................',
)
ICON_COLORS = {'o': (17, 18, 55, 255), 'B': (196, 120, 52, 255), 'b': (150, 86, 34, 255), 'Y': (240, 196, 64, 255),
               'y': (255, 232, 140, 255)}
ICON_OUT = os.path.join(WORK, 'rucksack.ico')
LOG = logging.getLogger('build_exe')


def make_icon():
    """Exe-Symbol aus ICON_PIXELS (eigene Pixel-Art, ohne Glaetten vergroessert)."""
    try:
        from PIL import Image
    except ImportError:
        LOG.warning('Pillow fehlt: Exe ohne eigenes Symbol')
        return
    os.makedirs(WORK, exist_ok=True)
    sq = Image.new('RGBA', (16, 16), (0, 0, 0, 0))
    for y, row in enumerate(ICON_PIXELS):
        for x, ch in enumerate(row):
            if ch in ICON_COLORS:
                sq.putpixel((x, y), ICON_COLORS[ch])
    sq.resize((256, 256), Image.NEAREST).save(ICON_OUT, sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (256, 256)])


def _move(src, dst):
    if os.path.exists(src):
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        if os.path.exists(dst):
            shutil.rmtree(dst) if os.path.isdir(dst) else os.remove(dst)
        shutil.move(src, dst)


def save_user_files():
    for rel in KEEP:
        _move(os.path.join(APP_DIR, rel), os.path.join(KEEP_DIR, rel))


def restore_user_files():
    """Zurueck in den Exe-Ordner; was dort inzwischen neu entstanden ist, bleibt, die Sicherung dann in KEEP_DIR."""
    for rel in KEEP:
        src, dst = os.path.join(KEEP_DIR, rel), os.path.join(APP_DIR, rel)
        if os.path.exists(src) and os.path.exists(dst):
            LOG.warning('%s gibt es schon neu, die gesicherte Fassung bleibt in %s', rel, KEEP_DIR)
            continue
        _move(src, dst)


def exe_running() -> bool:
    """Laeuft RucksackRechner.exe? Dann sind Dateien im Exe-Ordner gesperrt und der Bau darf nicht beginnen."""
    try:
        out = subprocess.run(['tasklist', '/FI', 'IMAGENAME eq RucksackRechner.exe', '/NH'], capture_output=True,
                             text=True, encoding='oem' if sys.platform == 'win32' else None, errors='replace',
                             timeout=20, check=False).stdout or ''
    except (OSError, subprocess.SubprocessError) as exc:
        LOG.warning('Prozessliste nicht lesbar (%s)', exc)
        return False
    return 'RucksackRechner.exe' in out


def main() -> int:
    logging.basicConfig(level=logging.INFO, format='%(levelname)s %(message)s')
    if sys.platform != 'win32':
        LOG.error('Bitte mit der Windows-Python bauen: C:\\Python313\\python.exe werkzeuge\\build_exe.py')
        return 2
    try:
        import PyInstaller.__main__ as pyi
    except ImportError:
        LOG.error('PyInstaller fehlt: pip install --user pyinstaller==6.20.0 pywebview==6.2.1')
        return 2
    if exe_running():
        LOG.error('RucksackRechner.exe laeuft noch: bitte erst beenden, dann bauen')
        return 2
    make_icon()
    exe = os.path.join(APP_DIR, 'RucksackRechner.exe')
    sys.path.insert(0, os.path.join(ROOT, 'werkzeuge'))
    import patch_basis                                   # Laufzeit-Kennung (werkzeuge/patch_basis.py)
    fp = None
    try:
        save_user_files()
        pyi.run([SPEC, '--noconfirm', '--clean', '--distpath', DIST, '--workpath', os.path.join(WORK, 'pyi')])
        if os.path.exists(exe):                          # vor dem Zurueckholen: daten/ = nur Mitgeliefertes
            fp = patch_basis.fingerprint(APP_DIR)
    finally:
        restore_user_files()
    if not os.path.exists(exe):
        LOG.error('Bau fehlgeschlagen: %s fehlt', exe)
        return 1
    patch_basis.write_build(APP_DIR, fp)                 # runtime.json: Kennung + Exe-Hash dieses Baus
    LOG.info('Fertig: %s', exe)
    return 0


if __name__ == '__main__':
    sys.exit(main())
