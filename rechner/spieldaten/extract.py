"""Erzeugt den Item-Datensatz des Rucksack-Rechners aus der Spielinstallation (alles im Speicher).

Aufruf: python -m rechner.spieldaten.extract --game SPIELORDNER --out ZIELORDNER
Ergebnis in ZIELORDNER: items.json, data.json, fd_values.json, weapons.json, selectors.json, icons/ und quelle.json.
"""
import argparse
import json
import os
import shutil
import struct
import sys
import time

from . import floatdata, weapons
from .content import Content
from .data import build_data
from .fehler import SpieldatenFehler
from .icons import build_icons
from .iostore import CHUNK_SCRIPT_OBJECTS, IoStore
from .items import build_items, build_selectors
from .locres import parse_locres
from .pak import PakFile
from .zen import parse_script_objects

PAKS_SUBDIR = ('DDSurvivors', 'Content', 'Paks')
CONTAINER = 'DDSurvivors-Windows'
REQUIRED = (CONTAINER + '.utoc', CONTAINER + '.ucas', CONTAINER + '.pak', 'global.utoc', 'global.ucas')
LOCRES = 'DDSurvivors/Content/Localization/Game/{}/Game.locres'
FINGERPRINT_FORMAT = 1
PAK_SUFFIXES = ('.pak', '.utoc', '.ucas')
NEW_MARKER = '.unvollstaendig'
SOURCE_FILE = 'quelle.json'
SCHEMA_ERRORS = (struct.error, ValueError, IndexError, KeyError, TypeError)


def paks_dir(game_root):
    """Paks-Ordner der Installation; SpieldatenFehler mit Hinweis, wenn er oder Pflichtdateien fehlen."""
    d = os.path.join(game_root, *PAKS_SUBDIR)
    if not os.path.isdir(d):
        raise SpieldatenFehler(f'Spielordner nicht erkannt: {d} fehlt (erwartet wird der Ordner "Deadly Days Roadtrip")')
    for name in REQUIRED:
        if not os.path.isfile(os.path.join(d, name)):
            raise SpieldatenFehler(f'Spieldatei fehlt: {os.path.join(d, name)}')
    return d


def fingerprint(game_root):
    """Groesse und Aenderungszeit der .pak/.utoc/.ucas-Dateien; aendert sich bei jedem Spiel-Update."""
    d = paks_dir(game_root)
    files = {}
    for name in sorted(os.listdir(d)):
        path = os.path.join(d, name)
        if name.lower().endswith(PAK_SUFFIXES) and os.path.isfile(path):
            st = os.stat(path)
            files[name] = {'size': st.st_size, 'mtime_ns': st.st_mtime_ns}
    return {'format': FINGERPRINT_FORMAT, 'dateien': files}


def _roundtrip(obj):
    """Wie Schreiben und Wiederlesen als JSON (Zahl-Schluessel -> Text, Tupel -> Listen), wie im alten Ablauf."""
    return json.loads(json.dumps(obj))


def _stage(name, fn, *args):
    """Stufe ausfuehren; unerwarteter Aufbau der Daten wird zu SpieldatenFehler."""
    try:
        return fn(*args)
    except SCHEMA_ERRORS as e:
        raise SpieldatenFehler(f'Unbekannter Aufbau der Spieldaten ({name}): {e!r}') from e


def _report(progress, text, share):
    if progress is not None:
        progress(text, share)


def _read_sources(d, progress):
    """Lokalisierung (Pak) und ScriptObjects (global.utoc) lesen."""
    _report(progress, 'Lokalisierung lesen', 0.02)
    pak = PakFile(os.path.join(d, CONTAINER + '.pak'))
    loc = {lang: _stage('Lokalisierung', parse_locres, pak.read(LOCRES.format(lang))) for lang in ('en', 'de')}
    _report(progress, 'Klassen lesen', 0.08)
    with IoStore(os.path.join(d, 'global.utoc')) as g:
        so = _stage('ScriptObjects', parse_script_objects, g.read_chunk(g.find_chunk(CHUNK_SCRIPT_OBJECTS)))
    return loc, so


def read_game(game_root, progress=None):
    """Alle Ausgaben im Speicher erzeugen -> dict."""
    d = paks_dir(game_root)
    loc, so = _read_sources(d, progress)
    with IoStore(os.path.join(d, CONTAINER + '.utoc')) as store:
        content = Content(store)
        _report(progress, 'Werte lesen', 0.15)
        fd_raw, fd_bad = _stage('FloatData', floatdata.load_all, content, so)
        fd = _roundtrip(fd_raw)
        _report(progress, 'Waffen lesen', 0.45)
        wpn = _roundtrip(_stage('Waffen', weapons.load_all, content, so))
        _report(progress, 'Items lesen', 0.5)
        items_raw, refs_by_id = _stage('Items', build_items, content, so, fd, loc)
        items = _roundtrip(items_raw)
        selectors, sel_missing = _stage('Markierungsformen', build_selectors, content)
        _report(progress, 'Symbole lesen', 0.7)
        images, index, icons_missing = _stage('Symbole', build_icons, content, items, refs_by_id)
    data = _roundtrip(_stage('Seitendaten', build_data, items, wpn, fd, loc['de']))
    return {'fd': fd, 'fd_bad': fd_bad, 'weapons': wpn, 'items': items, 'selectors': selectors,
            'selectors_missing': sel_missing, 'data': data, 'images': images, 'index': index,
            'icons_missing': icons_missing}


def _write_json(path, obj, **kw):
    with open(path, 'w', encoding='utf-8', newline='\n') as f:
        json.dump(obj, f, **kw)


def _is_ours(path):
    """Ordner ist leer oder stammt erkennbar von dieser Auslese (quelle.json oder Markierung)."""
    names = os.listdir(path)
    return not names or SOURCE_FILE in names or NEW_MARKER in names


def _check_replaceable(path):
    if os.path.lexists(path) and not (os.path.isdir(path) and not os.path.islink(path) and _is_ours(path)):
        raise SpieldatenFehler(f'Zielordner enthaelt fremde Dateien und wird nicht ersetzt: {path}')


def _prepare_new(out_dir):
    neu = out_dir + '.neu'
    _check_replaceable(neu)
    if os.path.isdir(neu):
        shutil.rmtree(neu)   # Rest eines abgebrochenen Laufs
    os.makedirs(os.path.join(neu, 'icons'))
    with open(os.path.join(neu, NEW_MARKER), 'w', encoding='utf-8') as f:
        f.write('Auslese laeuft oder wurde abgebrochen\n')
    return neu


def _write_all(neu, res, fp):
    _write_json(os.path.join(neu, 'items.json'), res['items'], indent=1, ensure_ascii=False)
    _write_json(os.path.join(neu, 'data.json'), res['data'], ensure_ascii=False, separators=(',', ':'))
    _write_json(os.path.join(neu, 'fd_values.json'), res['fd'], indent=1)
    _write_json(os.path.join(neu, 'weapons.json'), res['weapons'], indent=1)
    _write_json(os.path.join(neu, 'selectors.json'), res['selectors'])
    for item_id, im in res['images'].items():
        im.save(os.path.join(neu, 'icons', item_id + '.png'), format='PNG')
    _write_json(os.path.join(neu, 'icons', 'index.json'), res['index'], indent=1, sort_keys=True)
    _write_json(os.path.join(neu, SOURCE_FILE), fp, indent=1)
    os.remove(os.path.join(neu, NEW_MARKER))


def _swap(neu, out_dir):
    """Neuen Datensatz an die Zielstelle bringen; der alte bleibt bei einem Fehler erhalten. -> Hinweise."""
    if not os.path.exists(out_dir):
        os.replace(neu, out_dir)
        return []
    alt = out_dir + '.alt'
    _check_replaceable(alt)
    if os.path.isdir(alt):
        shutil.rmtree(alt)
    os.replace(out_dir, alt)
    try:
        os.replace(neu, out_dir)
    except OSError as e:
        os.replace(alt, out_dir)
        raise SpieldatenFehler(f'Neuer Datensatz konnte nicht nach {out_dir} verschoben werden: {e}') from e
    try:
        shutil.rmtree(alt)
    except OSError as e:
        return [f'Alter Datensatz {alt} konnte nicht entfernt werden: {e}']
    return []


def write_output(out_dir, res, fp):
    """Schreibt erst nach out_dir.neu und benennt am Ende um (kein halber Datensatz bei Abbruch)."""
    out_dir = os.path.normpath(os.path.abspath(out_dir))
    _check_replaceable(out_dir)
    parent = os.path.dirname(out_dir)
    try:
        os.makedirs(parent, exist_ok=True)
        neu = _prepare_new(out_dir)
        _write_all(neu, res, fp)
        return _swap(neu, out_dir)
    except OSError as e:
        raise SpieldatenFehler(f'Schreiben nach {out_dir} fehlgeschlagen: {e}') from e


def extract(game_root, out_dir, progress=None):
    """Liest die Spielinstallation game_root und schreibt den Datensatz nach out_dir. -> Zaehler und Laufzeit."""
    t0 = time.perf_counter()
    fp = fingerprint(game_root)
    res = read_game(game_root, progress)
    if not res['items'] or not res['images']:
        raise SpieldatenFehler('In den Spieldateien wurden keine Items oder Symbole gefunden')
    _report(progress, 'Schreiben', 0.9)
    notes = write_output(out_dir, res, fp)
    _report(progress, 'Fertig', 1.0)
    return {
        'items': len(res['items']), 'data': len(res['data']), 'floatdata': len(res['fd']),
        'floatdata_auffaellig': len(res['fd_bad']), 'waffen': len(res['weapons']),
        'selektoren': len(res['selectors']), 'selektoren_fehlend': res['selectors_missing'],
        'symbole': len(res['images']), 'symbole_fehlend': res['icons_missing'],
        'hinweise': notes, 'sekunden': round(time.perf_counter() - t0, 2), 'ziel': os.path.abspath(out_dir),
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description='Item-Datensatz aus der Spielinstallation erzeugen')
    ap.add_argument('--game', required=True, help='Spielordner "Deadly Days Roadtrip"')
    ap.add_argument('--out', required=True, help='Zielordner fuer den Datensatz')
    a = ap.parse_args(argv)
    try:
        stats = extract(a.game, a.out, lambda text, share: print(f'{share * 100:5.1f} % {text}', flush=True))
    except SpieldatenFehler as e:
        print(f'Fehler: {e}', file=sys.stderr)
        return 1
    print(json.dumps(stats, ensure_ascii=False, indent=1))
    return 0


if __name__ == '__main__':
    sys.exit(main())
