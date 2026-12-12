"""Laufzeit-Kennung aus einem normalisierten Fingerabdruck (beim Bau berechnet, in runtime.json abgelegt).

Ein Patch tauscht nur rechner/ (ohne bin). Der Starter nimmt ihn nur an, wenn seine Laufzeit-Kennung zur
installierten passt. Frueher war die Kennung ein Hash ueber die Bytes aller Laufzeit-Dateien. Das scheiterte aus
zwei Gruenden (GPT-Gegenpruefung 12.12., gemessen an drei Bauten):
  - Jeder Bau schreibt die neue Versionsnummer in die Versionsressource der Exe.
  - Python-Bytecode (marshal) ist nicht byte-reproduzierbar: base_library.zip und das Modularchiv in der Exe
    unterscheiden sich bei jedem Bau, auch bei identischem Quelltext.
Die Kennung beschreibt deshalb den INHALT der Laufzeit:
  files     jede Laufzeit-Datei ausser Exe und base_library.zip byte-genau (DLLs, .pyd, rechner/bin) und die
            mitgelieferten Daten unter daten/ (economy.json u. a.; ein Patch liefert sie nicht mit)
  modules   Quelltext-Hash jedes in die Exe oder base_library.zip gepackten Moduls und jedes Start-Skripts
            (Bootstrap, Runtime-Hooks, rucksack_start.py, starter/); rechner.* zaehlt nicht, das ist patchbar
  spec      der Bauplan (Optionen, versteckte Importe)
  pyinstaller  Version und Bootloader (runw.exe) byte-genau
Zwei Bauten mit gleicher Laufzeit haben so dieselbe Kennung, auch ein spaeteres Voll-ZIP: Patches gelten fuer alle
Installationen dieser Laufzeit, ohne getrennte Kanaele. Aendert sich etwas davon, braucht es das Voll-ZIP.
Berechnet in build_exe.py direkt nach PyInstaller (daten/ enthaelt dann nur das Mitgelieferte), auf derselben Python,
die gebaut hat; runtime.json bindet die Kennung an den SHA-256 der Exe dieses Baus.
"""
from __future__ import annotations

import ast
import hashlib
import json
import os
import re
import sys
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from starter import runtime as RT  # noqa: E402

PYI_DIR = os.path.join(ROOT, 'build', 'pyi', 'RucksackRechner')
SPEC = os.path.join(ROOT, 'werkzeuge', 'RucksackRechner.spec')
FINGERPRINT_FILE = os.path.join(ROOT, 'build', 'pyi', 'laufzeit.json')        # dieser Bau (Diagnose)
RELEASE_FILE = os.path.join(ROOT, 'werkzeuge', 'laufzeit_release.json')        # zuletzt ausgeliefertes Voll-ZIP
EXE = 'RucksackRechner.exe'
BASE_LIB = 'base_library.zip'
NOT_FILES = {EXE, BASE_LIB, 'runtime.json',
             'daten/ziffern.json', 'daten/schrott_ziffern.json'}   # gelernt beim Spieler, beim Paketieren bereinigt


def _sha(path: str) -> str:
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 16), b''):
            h.update(chunk)
    return h.hexdigest()


def _local(src: str) -> str:
    """Pfade in den TOC-Dateien stammen vom Windows-Bau; unter WSL C:\\x -> /mnt/c/x."""
    m = re.match(r'^([A-Za-z]):[\\/](.*)$', src or '')
    if m and os.sep == '/':
        return f'/mnt/{m.group(1).lower()}/' + m.group(2).replace('\\', '/')
    return src


def _toc(path: str):
    with open(path, encoding='utf-8') as f:
        return ast.literal_eval(f.read())


def runtime_files(app_dir: str) -> dict:
    """{Pfad: SHA-256}: Laufzeit-Dateien ohne Exe/base_library.zip plus mitgelieferte daten/ (Aufruf vor dem
    Zurueckholen der Nutzerdaten, sonst landen persoenliche Dateien im Fingerabdruck)."""
    out = {}
    for dirpath, _dirs, files in os.walk(app_dir):
        for name in files:
            rel = os.path.relpath(os.path.join(dirpath, name), app_dir).replace(os.sep, '/')
            if rel in NOT_FILES:
                continue
            if RT.included(rel) or rel.startswith('daten/'):
                out[rel] = _sha(os.path.join(app_dir, *rel.split('/')))
    return out


def _src_hash(src: str) -> str:
    src = _local(src or '')
    return _sha(src) if src and os.path.isfile(src) else 'ohne-quelle'


def module_hashes(app_dir: str, pyi_dir: str = PYI_DIR) -> dict:
    """{Name: Quelltext-Hash} aller gepackten Module und Start-Skripte ausser rechner.*."""
    out = {}
    _archive, pyz = _toc(os.path.join(pyi_dir, 'PYZ-00.toc'))
    for name, src, _kind in pyz:
        if name != 'rechner' and not name.startswith('rechner.'):
            out['pyz:' + name] = _src_hash(src)
    pkg = next(x for x in _toc(os.path.join(pyi_dir, 'PKG-00.toc')) if isinstance(x, list))
    for name, src, kind in pkg:
        if kind == 'PYSOURCE':                               # Bootstrap, Runtime-Hooks, Einstieg
            out['pkg:' + name] = _src_hash(src)
        elif kind == 'PYMODULE':                             # PyInstaller-Lader (localpycs): an dessen Version gebunden
            out['pkg:' + name] = 'pyinstaller'
    with open(os.path.join(pyi_dir, 'Analysis-00.toc'), encoding='utf-8') as f:
        srcs = dict(re.findall(r"\('([A-Za-z0-9_.]+)',\s*'([^']+)',\s*'PYMODULE'\)", f.read()))
    with zipfile.ZipFile(os.path.join(app_dir, BASE_LIB)) as z:
        for entry in z.namelist():
            if entry.endswith('.pyc'):
                mod = entry[:-4].replace('/', '.').removesuffix('.__init__')
                out['base:' + mod] = _src_hash(srcs.get(mod, '').replace('\\\\', '\\'))
    return out


def pyinstaller_info() -> dict:
    try:
        import PyInstaller
    except ImportError:
        return {'version': 'fehlt', 'bootloader': 'fehlt'}
    boot = os.path.join(os.path.dirname(PyInstaller.__file__), 'bootloader', 'Windows-64bit-intel', 'runw.exe')
    return {'version': PyInstaller.__version__, 'bootloader': _sha(boot) if os.path.isfile(boot) else 'fehlt'}


def fingerprint(app_dir: str, pyi_dir: str = PYI_DIR, spec: str = SPEC, pyi: dict | None = None) -> dict:
    return dict(files=runtime_files(app_dir), modules=module_hashes(app_dir, pyi_dir), spec=_sha(spec),
                pyinstaller=pyi if pyi is not None else pyinstaller_info())


def runtime_id(fp: dict) -> str:
    return hashlib.sha256(json.dumps(fp, sort_keys=True, ensure_ascii=True).encode('ascii')).hexdigest()


def write_build(app_dir: str, fp: dict, out: str = FINGERPRINT_FILE) -> str:
    """Nach dem Bau: runtime.json (Kennung + Exe-Hash) und den Fingerabdruck zur Diagnose schreiben."""
    rid, exe = runtime_id(fp), _sha(os.path.join(app_dir, EXE))
    with open(os.path.join(app_dir, 'runtime.json'), 'w', encoding='utf-8') as f:
        json.dump({'runtime': rid, 'exe': exe}, f)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, 'w', encoding='utf-8') as f:
        json.dump({'runtime': rid, 'exe': exe, 'fingerprint': fp}, f, sort_keys=True)
    return rid


def load_build(app_dir: str, path: str = FINGERPRINT_FILE) -> dict:
    """Kennung des Baus in app_dir; verweigert, wenn runtime.json oder der Fingerabdruck zu einer anderen Exe gehoert."""
    try:
        with open(os.path.join(app_dir, 'runtime.json'), encoding='utf-8') as f:
            rt = json.load(f)
        with open(path, encoding='utf-8') as f:
            fp = json.load(f)
    except (OSError, ValueError) as e:
        raise SystemExit(f'Bau-Kennung fehlt ({e}) – erst build_exe.py laufen lassen') from e
    exe = _sha(os.path.join(app_dir, EXE))
    if rt.get('exe') != exe or fp.get('exe') != exe or rt.get('runtime') != fp.get('runtime'):
        raise SystemExit('runtime.json/laufzeit.json gehören nicht zu dieser Exe – erst build_exe.py laufen lassen')
    if runtime_id(fp['fingerprint']) != fp['runtime']:
        raise SystemExit('Fingerabdruck passt nicht zur Kennung')
    return fp


def differences(old: dict, new: dict) -> list[str]:
    """Was zwei Fingerabdruecke unterscheidet (leer = gleiche Laufzeit)."""
    diff = []
    for key, label in (('files', 'Datei'), ('modules', 'Modul')):
        a, b = old.get(key) or {}, new.get(key) or {}
        for name in sorted(set(a) | set(b)):
            if a.get(name) != b.get(name):
                diff.append(f'{label} {name} ' + ('neu' if name not in a else 'entfernt' if name not in b else 'geändert'))
    if old.get('spec') != new.get('spec'):
        diff.append('Bauplan RucksackRechner.spec geändert')
    if old.get('pyinstaller') != new.get('pyinstaller'):
        diff.append('PyInstaller/Bootloader geändert')
    return diff


def write_release(app_dir: str, path: str = RELEASE_FILE) -> dict:
    """Von make_package.py --release: Fingerabdruck des ausgelieferten Voll-ZIPs festhalten (Vergleich in
    make_patch.py). Prueft vorher, dass die Laufzeit-Dateien im Programmordner noch die des Baus sind."""
    fp = load_build(app_dir)
    built = fp['fingerprint']['files']
    now = runtime_files(app_dir)
    bad = sorted(k for k in set(now) | set(built)
                 if now.get(k) != built.get(k) and (k in built or not k.startswith('daten/')))   # pers. daten/ zaehlen nicht
    if bad:
        raise SystemExit('Programmordner seit dem Bau verändert: ' + ', '.join(bad[:10]) + ' – neu bauen')
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(fp, f, sort_keys=True, indent=0)
    return fp


def read_release(path: str = RELEASE_FILE) -> dict | None:
    try:
        with open(path, encoding='utf-8') as f:
            return json.load(f)
    except FileNotFoundError:
        return None
