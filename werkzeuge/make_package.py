"""Baut das Weitergabe-ZIP RucksackRechner_<version>.zip aus dist/RucksackRechner, ohne persoenliche Daten.

Aufruf (aus dem Ordner rechner/):  python3 werkzeuge/make_package.py  [--app-dir ...] [--out-dir ...] [--force]
Ablage: Ordner oberhalb von rechner/. Aufbau des ZIP:
  LIESMICH.txt, CHANGELOG.md   Wurzel; UTF-8 mit BOM und CRLF, damit auch aeltere Windows-Editoren Umlaute zeigen
  LIZENZ.txt                   GNU GPL v3 (gilt fuer das ganze Programm)
  Quelltext/...                vollstaendiger Quelltext (GPL: Quelltext liegt dem Programm bei), ohne Tests/Bilder
  RucksackRechner/...          Programmordner ohne Nutzerdaten (Liste PERSONAL_*, passt zu WRITABLE in
                               RucksackRechner.spec und KEEP in build_exe.py; tests/test_make_package.py prueft das)
                               und ohne Spieldaten: Item-Daten und -Bilder liest der Rechner beim Spieler aus dessen
                               Spielinstallation (daten/spiel/, GAME_ASSETS)
Deterministisch: sortierte Eintraege, Zeitstempel = Datum des Versionseintrags in CHANGELOG.md, feste Attribute.
Bricht ab, wenn die Exe fehlt, die Versionsangaben nicht zusammenpassen, das ZIP schon existiert (ohne --force)
oder ein verbotener Pfad im ZIP landen wuerde."""
from __future__ import annotations

import argparse
import codecs
import json
import logging
import os
import re
import sys
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP_NAME = 'RucksackRechner'
EXE = APP_NAME + '.exe'
APP_DIR = os.path.join(ROOT, 'dist', APP_NAME)
OUT_DIR = os.path.dirname(ROOT)
LIESMICH = os.path.join(ROOT, 'werkzeuge', 'paket', 'LIESMICH.txt')
CHANGELOG = os.path.join(ROOT, 'CHANGELOG.md')
NOTICES = os.path.join(ROOT, 'werkzeuge', 'paket', 'DRITTANBIETER.txt')   # werkzeuge/make_notices.py
INIT = os.path.join(ROOT, 'rechner', '__init__.py')
VERSION_INFO = os.path.join(ROOT, 'werkzeuge', 'version_info.txt')

PERSONAL_FILES = ('nie_verkaufen.json', 'werkbank.json', 'anbau_verboten.json', 'einstellungen.json',
                  'zielwaffen.json', 'items_aus.json', 'spielort.json', 'leere.json')   # in daten/, entstehen zur Laufzeit
PERSONAL_DIRS = ('logs', 'analyse', 'daten/builds', 'daten/spiel', 'update')         # daten/spiel: beim Spieler ausgelesen
GAME_FILES = ('items.json', 'data.json', 'fd_values.json', 'weapons.json', 'selectors.json')  # alte Lage in daten/
FORBIDDEN_FILES = frozenset('daten/' + n for n in PERSONAL_FILES + GAME_FILES)
GAME_DIRS = ('daten/icons',)
LEARNED = ('daten/ziffern.json', 'daten/schrott_ziffern.json')    # gelernte Zeichen: unbestaetigte raus
PENDING = '_pending'
TEXTS = ('LIESMICH.txt', 'CHANGELOG.md', 'DRITTANBIETER.txt', 'LIZENZ.txt')
LICENSE = os.path.join(ROOT, 'LICENSE')
SOURCE_DIR = 'Quelltext'
SOURCE_SPEC = (('rechner', ('.py', '.html')), ('starter', ('.py',)), ('ooz', ('.cpp', '.h', '.md', '')), ('werkzeuge', ('.py', '.spec', '.bat',
               '.sh', '.txt')))                                   # (Ordner, Endungen); '' = ohne Endung (COPYING)
SOURCE_FILES = ('CHANGELOG.md', 'LICENSE', 'start.bat')
LOG = logging.getLogger('make_package')


class PackageError(Exception):
    """Das Paket laesst sich nicht sauber bauen; die Meldung nennt den Grund."""


def is_forbidden(rel: str) -> bool:
    """rel: Pfad im Programmordner mit '/'. Gross/klein egal (Windows)."""
    rel = rel.lower()
    return (rel in FORBIDDEN_FILES or rel.endswith('.tmp')
            or (rel.startswith('daten/') and rel.endswith('.png'))
            or any(rel == d or rel.startswith(d + '/') for d in PERSONAL_DIRS + GAME_DIRS))


def _read(path: str) -> str:
    try:
        with open(path, encoding='utf-8-sig') as f:
            return f.read()
    except OSError as e:
        raise PackageError(f'{path} nicht lesbar: {e}') from e


def read_version(init_path: str = INIT) -> str:
    m = re.search(r"^__version__\s*=\s*'(\d+\.\d+\.\d+)'", _read(init_path), re.M)
    if not m:
        raise PackageError(f'Keine Version (x.y.z) in {init_path}')
    return m.group(1)


def check_version_info(path: str, version: str) -> None:
    """version_info.txt muss dieselbe Version tragen (Explorer > Eigenschaften > Details)."""
    text = _read(path)
    tup = '(' + ', '.join(version.split('.') + ['0']) + ')'
    want = [f'filevers={tup}', f'prodvers={tup}', f"'FileVersion', '{version}'", f"'ProductVersion', '{version}'"]
    missing = [w for w in want if w not in text]
    if missing:
        raise PackageError(f'{path} passt nicht zu Version {version}: fehlt {", ".join(missing)}')


def changelog_date(path: str, version: str) -> tuple:
    """Datum des Eintrags '## <version> – TT.MM.JJJJ' als ZIP-Zeitstempel (macht das ZIP reproduzierbar)."""
    m = re.search(rf'^## {re.escape(version)} [–-] (\d\d)\.(\d\d)\.(\d{{4}})', _read(path), re.M)
    if not m:
        raise PackageError(f'{path}: kein Eintrag „## {version} – TT.MM.JJJJ“')
    day, month, year = (int(x) for x in m.groups())
    return (year, month, day, 0, 0, 0)


def windows_text(path: str) -> bytes:
    """Text als UTF-8 mit BOM und CRLF (Editor von Windows 10 vor Version 1903 erkennt UTF-8 nur mit BOM)."""
    text = _read(path).replace('\r\n', '\n').replace('\n', '\r\n')
    return codecs.BOM_UTF8 + text.encode('utf-8')


def clean_learned(path: str) -> tuple[bytes, int]:
    """Gelernte Zeichentabelle ohne '_pending' (unbestaetigte Sichtungen). Rueckgabe: Inhalt, Zahl entfernter."""
    try:
        data = json.loads(_read(path))
    except ValueError as e:
        raise PackageError(f'{path} ist kein gueltiges JSON: {e}') from e
    if not isinstance(data, dict):
        raise PackageError(f'{path}: Objekt erwartet')
    dropped = len(data.get(PENDING) or {})
    clean = {k: v for k, v in data.items() if k != PENDING}
    return json.dumps(clean, indent=1, sort_keys=True).encode('utf-8'), dropped


def collect(app_dir: str) -> tuple[dict, list]:
    """Dateien des Programmordners: {Name im ZIP: Quellpfad}, dazu die weggelassenen persoenlichen Pfade."""
    entries, skipped = {}, []
    for cur, dirs, files in os.walk(app_dir):
        rel_dir = os.path.relpath(cur, app_dir).replace(os.sep, '/')
        rel_dir = '' if rel_dir == '.' else rel_dir + '/'
        for d in sorted(dirs):
            if is_forbidden(rel_dir + d):
                skipped.append(rel_dir + d + '/')
        dirs[:] = sorted(d for d in dirs if not is_forbidden(rel_dir + d))
        for name in sorted(files):
            rel = rel_dir + name
            if is_forbidden(rel):
                skipped.append(rel)
            else:
                entries[f'{APP_NAME}/{rel}'] = os.path.join(cur, name)
    return entries, sorted(skipped)


def collect_source(root: str = ROOT) -> dict:
    """Quelltext fuer Quelltext/ (GPL): Programmcode, Entpacker, Bauskripte; nie Tests, Bilder, Daten, Caches."""
    out = {}
    for top, exts in SOURCE_SPEC:
        for cur, dirs, files in os.walk(os.path.join(root, top)):
            dirs[:] = sorted(d for d in dirs if d not in ('__pycache__', 'bin'))
            for name in sorted(files):
                if os.path.splitext(name)[1] in exts:
                    rel = os.path.relpath(os.path.join(cur, name), root).replace(os.sep, '/')
                    out[f'{SOURCE_DIR}/{rel}'] = os.path.join(cur, name)
    for name in SOURCE_FILES:
        if os.path.isfile(os.path.join(root, name)):
            out[f'{SOURCE_DIR}/{name}'] = os.path.join(root, name)
    return out


def check_entries(entries: dict) -> list:
    """Probleme des geplanten ZIP-Inhalts (leer = in Ordnung). Werte: Quellpfad (str) oder Inhalt (bytes)."""
    problems = [f'fehlt: {n}' for n in (*TEXTS, f'{APP_NAME}/{EXE}') if n not in entries]
    prefix = APP_NAME + '/'
    for name in sorted(entries):
        if name in TEXTS:
            continue
        if name.startswith(SOURCE_DIR + '/'):
            if name.lower().endswith(('.png', '.json', '.log', '.jpg')) or '/tests/' in name:
                problems.append(f'unerwartet im Quelltext: {name}')
            continue
        if not name.startswith(prefix):
            problems.append(f'unerwartet in der Wurzel: {name}')
        elif is_forbidden(name[len(prefix):]):
            problems.append(f'verboten (persoenlich): {name}')
    for rel in LEARNED:
        data = entries.get(prefix + rel)
        if data is not None and (not isinstance(data, bytes) or PENDING in json.loads(data)):
            problems.append(f'{rel}: unbestaetigte Zeichen ({PENDING}) nicht entfernt')
    return problems


def plan_entries(app_dir: str, liesmich: str, changelog: str) -> tuple[dict, list, dict]:
    """ZIP-Inhalt planen: Programmordner ohne Nutzerdaten, bereinigte Zeichentabellen, Texte in der Wurzel."""
    if not os.path.isfile(os.path.join(app_dir, EXE)):
        raise PackageError(f'{EXE} fehlt in {app_dir} (erst werkzeuge/build_exe.py ausfuehren)')
    entries, skipped = collect(app_dir)
    dropped = {}
    for rel in LEARNED:
        name = f'{APP_NAME}/{rel}'
        if name in entries:
            entries[name], dropped[rel] = clean_learned(entries[name])
    entries['LIESMICH.txt'] = windows_text(liesmich)
    entries['CHANGELOG.md'] = windows_text(changelog)
    if os.path.isfile(NOTICES):                          # Lizenzen der Fremdbibliotheken (Pflicht beim Weitergeben)
        with open(NOTICES, 'rb') as f:
            entries['DRITTANBIETER.txt'] = f.read()
    if os.path.isfile(LICENSE):
        entries['LIZENZ.txt'] = windows_text(LICENSE)
    entries.update(collect_source())
    return entries, skipped, dropped


def write_zip(path: str, entries: dict, date_time: tuple) -> None:
    """Feste Reihenfolge, fester Zeitstempel, feste Attribute -> gleicher Inhalt ergibt gleiche Bytes."""
    with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as zf:
        for name in sorted(entries):
            data = entries[name]
            if isinstance(data, str):
                with open(data, 'rb') as f:
                    data = f.read()
            info = zipfile.ZipInfo(name, date_time)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.create_system = 0
            info.external_attr = 0
            zf.writestr(info, data, compresslevel=9)


def verify_zip(path: str) -> list:
    """Fertiges ZIP erneut pruefen (Namen und Zeichentabellen aus dem Archiv selbst)."""
    with zipfile.ZipFile(path) as zf:
        names = zf.namelist()
        found = {n: (zf.read(n) if n.split('/', 1)[-1] in LEARNED else '') for n in names}
    return check_entries(found)


def checklist(path: str, entries: dict, skipped: list, dropped: dict) -> list:
    """Inhaltspruefliste fuer die Ausgabe."""
    tops = sorted({n.split('/')[1] + ('/' if n.count('/') > 1 else '') for n in entries
                   if n.startswith(APP_NAME + '/')})
    daten = sorted({n.split('/')[2] for n in entries if n.startswith(f'{APP_NAME}/daten/')})
    lines = [f'Paket: {path} ({len(entries)} Dateien, {os.path.getsize(path) / 1e6:.1f} MB)',
             f'Wurzel: {", ".join(TEXTS)}, {SOURCE_DIR}/, {APP_NAME}/',
             f'{APP_NAME}/: {", ".join(tops)}',
             f'{APP_NAME}/daten/: {", ".join(daten)}',
             'Weggelassen (persoenlich): ' + (', '.join(skipped) or 'nichts vorhanden')]
    lines += [f'{rel}: {n} unbestaetigte Zeichen entfernt' for rel, n in sorted(dropped.items())]
    lines.append('Pruefung: keine persoenlichen Pfade, LIESMICH.txt und CHANGELOG.md dabei - OK')
    return lines


def build_package(app_dir: str = APP_DIR, out_dir: str = OUT_DIR, *, liesmich: str = LIESMICH,
                  changelog: str = CHANGELOG, init: str = INIT, version_info: str = VERSION_INFO,
                  force: bool = False) -> tuple[str, list]:
    """ZIP bauen und pruefen. Rueckgabe: Pfad, Pruefliste. PackageError bei jedem Problem (dann kein ZIP)."""
    version = read_version(init)
    check_version_info(version_info, version)
    date_time = changelog_date(changelog, version)
    target = os.path.join(out_dir, f'{APP_NAME}_{version}.zip')
    if os.path.exists(target) and not force:
        raise PackageError(f'{target} gibt es schon (ueberschreiben mit --force)')
    entries, skipped, dropped = plan_entries(app_dir, liesmich, changelog)
    problems = check_entries(entries)
    if problems:
        raise PackageError('Paket abgebrochen: ' + '; '.join(problems))
    tmp = target + '.tmp'
    try:
        write_zip(tmp, entries, date_time)
        problems = verify_zip(tmp)
    except (OSError, zipfile.BadZipFile) as e:
        problems = [f'Schreiben fehlgeschlagen: {e}']
    if problems:
        if os.path.exists(tmp):
            os.remove(tmp)                              # eigene Zwischendatei, nie ausliefern
        raise PackageError('Fertiges ZIP fehlerhaft: ' + '; '.join(problems))
    os.replace(tmp, target)
    return target, checklist(target, entries, skipped, dropped)


def main(argv: list | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format='%(levelname)s %(message)s')
    ap = argparse.ArgumentParser(description='Weitergabe-ZIP ohne persoenliche Daten bauen')
    ap.add_argument('--app-dir', default=APP_DIR, help='Programmordner (Standard: dist/RucksackRechner)')
    ap.add_argument('--out-dir', default=OUT_DIR, help='Ablage des ZIP (Standard: Ordner oberhalb von rechner/)')
    ap.add_argument('--force', action='store_true', help='vorhandenes ZIP gleicher Version ersetzen')
    ap.add_argument('--release', action='store_true',
                    help='dieses ZIP wird veröffentlicht: seine Laufzeit als Bezug für Patches festhalten')
    args = ap.parse_args(argv)
    try:
        _, lines = build_package(args.app_dir, args.out_dir, force=args.force)
    except (PackageError, OSError) as e:
        LOG.error('%s', e)
        return 1
    for line in lines:
        LOG.info('%s', line)
    if args.release and os.path.abspath(args.app_dir) != os.path.abspath(APP_DIR):
        LOG.error('--release nur für den gebauten Programmordner (dist/RucksackRechner)')
        return 1
    if args.release:                                     # Bezug fuer Patches
        try:
            sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
            import patch_basis
            fp = patch_basis.write_release(args.app_dir)
            LOG.info('Laufzeit %s… festgehalten (werkzeuge/laufzeit_release.json)', fp['runtime'][:12])
        except (OSError, ValueError, SystemExit) as e:
            LOG.error('Laufzeit nicht festgehalten – dieses ZIP NICHT veröffentlichen: %s', e)
            return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
