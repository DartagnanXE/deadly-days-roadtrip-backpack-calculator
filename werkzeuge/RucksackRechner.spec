# PyInstaller-Bauplan (onedir) fuer RucksackRechner.exe. Aufruf ueber werkzeuge/build_exe.py.
# contents_directory='.': alles liegt direkt im Exe-Ordner (daten/, rechner/web/, logs/), damit die von __file__
# abgeleiteten Pfade in model.py/server.py ohne Aenderung neben der Exe landen.
import os

ROOT = os.path.abspath(os.path.join(SPECPATH, '..'))
WRITABLE = {'nie_verkaufen.json', 'werkbank.json', 'anbau_verboten.json', 'builds', 'einstellungen.json',
            'zielwaffen.json', 'items_aus.json', 'spielort.json', 'leere.json'}   # entstehen zur Laufzeit, nicht einpacken
# Spieldaten nie einpacken: der Rechner liest sie beim Spieler aus (daten/spiel/); alte Lage direkt in daten/
GAME_DATA = {'spiel', 'icons', 'items.json', 'data.json', 'fd_values.json', 'weapons.json', 'selectors.json'}
datas = [(os.path.join(ROOT, 'rechner', 'web', 'plan.html'), os.path.join('rechner', 'web')),
         (os.path.join(ROOT, 'CHANGELOG.md'), 'rechner')]   # „Was ist neu“ in der App (patchbar)
for name in sorted(os.listdir(os.path.join(ROOT, 'daten'))):
    src = os.path.join(ROOT, 'daten', name)
    if name in WRITABLE or name in GAME_DATA or name.endswith('.tmp'):
        continue
    datas.append((src, os.path.join('daten', name) if os.path.isdir(src) else 'daten'))
ICON = os.path.join(ROOT, 'build', 'rucksack.ico')
SD_DIR = os.path.join(ROOT, 'rechner', 'spieldaten')      # Auslesen der Spieldaten beim Spieler (Unterpaket)

a = Analysis(
    [os.path.join(SPECPATH, 'rucksack_start.py')],
    pathex=[ROOT],
    datas=datas,
    binaries=[(os.path.join(ROOT, 'rechner', 'bin', 'ooz.dll'), os.path.join('rechner', 'bin'))],   # GPLv3, ooz/
    # collect_submodules('rechner') lieferte [] (Exe 11.12.2026: 'No module named rechner.build/sweep'), die
    # Server-Module werden per importlib geladen -> alle Module des Pakets fest aus dem Ordner eintragen
    hiddenimports=['rechner.' + f[:-3] for f in sorted(os.listdir(os.path.join(ROOT, 'rechner')))
                   if f.endswith('.py') and f != '__init__.py']
    + ['rechner.spieldaten'] + ['rechner.spieldaten.' + f[:-3] for f in sorted(os.listdir(SD_DIR))
                                if f.endswith('.py') and f != '__init__.py']
    + ['webview.platforms.edgechromium', 'webview.platforms.winforms']
    + ['starter', 'starter.apply', 'starter.verify', 'starter.keys', 'starter.runtime'],
    # schlank: keine Testwerkzeuge, keine Mail-/FTP-Module.
    # ssl bleibt drin: pywebview laedt es beim Import (ohne ssl kein Fenster, 11.12.2026); Netzzugriffe gibt es keine
    # (gemessen: nur 127.0.0.1)
    excludes=['tkinter', 'pytest', 'cv2', 'matplotlib', 'IPython', 'pydantic', 'starlette', 'httpx',
              'ftplib', 'smtplib', 'imaplib', 'poplib', 'xmlrpc'],
    noarchive=False,
    # eigener Code als .py-Dateien im Programmordner: per signiertem Patch austauschbar (docs/UPDATE_ENTWURF.md)
    module_collection_mode={'rechner': 'py'},
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name='RucksackRechner',
    console=False,
    icon=ICON if os.path.exists(ICON) else None,
    contents_directory='.',
    upx=False,                      # nicht packen: UPX-gepackte Exes loesen haeufig Virenscanner-Heuristiken aus
    version=os.path.join(SPECPATH, 'version_info.txt'),
)
coll = COLLECT(exe, a.binaries, a.datas, upx=False, name='RucksackRechner')
