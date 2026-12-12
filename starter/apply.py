"""Einspielen eines bereitgelegten Updates durch den festen Starter – vor dem ersten Import von `rechner`.

Ablauf (docs/UPDATE_ENTWURF.md, Auflagen A1–A4 der Gegenpruefung):
1. Sperre je Programmordner (update/instanz.lock) fuer die ganze Laufzeit des Hauptprozesses. Nur wer sie haelt,
   darf tauschen; ein noch laufender alter Prozess haelt sie bis zum Ende (Neustart wartet darauf).
2. Bereitgelegt liegt update/bereit/ mit manifest.json, manifest.sig und files/rechner/... (nur geaenderte Dateien).
   Der Starter prueft ALLES selbst erneut: Signatur, Produkt, Version > installiert, Seriennummer > hoechste gesehene,
   Laufzeit-Kennung, gesperrte Schluessel, Pfade, Groesse und SHA-256 jeder Datei, keine Zusatzdateien.
3. Vollstaendigen Kandidaten rechner.neu bauen (ungeaenderte Dateien aus dem Bestand, jede gegen das Manifest
   geprueft; rechner/bin bleibt), dann Ordnertausch: rechner -> update/alt/<version>, rechner.neu -> rechner.
4. Bewaehrung: der neue Stand gilt erst, wenn die Oberflaeche ihn bestaetigt (confirm). Zwei Starts ohne Bestaetigung
   -> Rollback auf update/alt/<vorher>, Version gesperrt.
Nutzerdaten (daten/, logs/, analyse/) werden nie beruehrt.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import time

from . import verify as V

LOCK_WAIT_S = 25.0
MAX_BOOTS = 2                     # so viele Starts ohne Bestaetigung, dann Rollback
_LOCK = {'fd': None}
LAST: dict = {}                    # Ergebnis von on_start (Anzeige in der Oberflaeche)


def paths(root: str) -> dict:
    u = os.path.join(root, 'update')
    return dict(root=root, code=os.path.join(root, 'rechner'), neu=os.path.join(root, 'rechner.neu'), upd=u,
                ready=os.path.join(u, 'bereit'), alt=os.path.join(u, 'alt'), broken=os.path.join(u, 'kaputt'),
                state=os.path.join(u, 'zustand.json'), lock=os.path.join(u, 'instanz.lock'),
                runtime=os.path.join(root, 'runtime.json'), log=os.path.join(u, 'update.log'))


def _log(P, text):
    try:
        os.makedirs(P['upd'], exist_ok=True)
        with open(P['log'], 'a', encoding='utf-8') as f:
            f.write(f'{time.strftime("%Y-%m-%d %H:%M:%S")} {text}\n')
    except OSError:
        pass


def read_state(P) -> dict:
    try:
        with open(P['state'], encoding='utf-8') as f:
            s = json.load(f)
        return s if isinstance(s, dict) else {}
    except (OSError, ValueError):
        return {}


def write_state(P, s: dict):
    os.makedirs(P['upd'], exist_ok=True)
    tmp = P['state'] + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(s, f, ensure_ascii=False, indent=1)
    os.replace(tmp, P['state'])


def installed_version(code_dir: str) -> str:
    """Version aus rechner/__init__.py lesen, ohne zu importieren."""
    try:
        with open(os.path.join(code_dir, '__init__.py'), encoding='utf-8') as f:
            m = re.search(r"__version__\s*=\s*['\"]([0-9.]+)['\"]", f.read())
        return m.group(1) if m else '0.0.0'
    except OSError:
        return '0.0.0'


def runtime_id(P) -> str | None:
    try:
        with open(P['runtime'], encoding='utf-8') as f:
            return json.load(f).get('runtime')
    except (OSError, ValueError, AttributeError):
        return None


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 16), b''):
            h.update(chunk)
    return h.hexdigest()


# ---------- Sperre ----------
def acquire_lock(P, wait_s: float = LOCK_WAIT_S) -> bool:
    """Exklusive Sperre fuer die Laufzeit des Prozesses (Windows: msvcrt; sonst fcntl). False = andere Instanz."""
    os.makedirs(P['upd'], exist_ok=True)
    fd = os.open(P['lock'], os.O_RDWR | os.O_CREAT, 0o600)
    deadline = time.monotonic() + wait_s
    while True:
        try:
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            _LOCK['fd'] = fd
            return True
        except OSError:
            if time.monotonic() >= deadline:
                os.close(fd)
                return False
            time.sleep(0.25)


def release_lock():
    fd = _LOCK['fd']
    if fd is not None:
        try:
            os.close(fd)
        finally:
            _LOCK['fd'] = None


# ---------- Pruefen ----------
def check_ready(P, state: dict) -> dict:
    """Bereitgelegtes Update vollstaendig pruefen; gibt das Manifest oder wirft UpdateError."""
    with open(os.path.join(P['ready'], 'manifest.json'), 'rb') as f:
        mb = f.read()
    with open(os.path.join(P['ready'], 'manifest.sig'), 'rb') as f:
        sig = f.read()
    m = V.load(mb, sig)
    if m['key_id'] in (state.get('revoked') or []):
        raise V.UpdateError(f'Schlüssel „{m["key_id"]}“ ist gesperrt')
    if V.version_tuple(m['version']) <= V.version_tuple(installed_version(P['code'])):
        raise V.UpdateError(f'Version {m["version"]} ist nicht neuer als die installierte')
    if m['serial'] <= int(state.get('serial') or 0):
        raise V.UpdateError('Update älter als ein bereits gesehenes (Seriennummer)')
    if m['version'] in (state.get('bad') or []):
        raise V.UpdateError(f'Version {m["version"]} ist nach einem Fehlstart gesperrt')
    rt = runtime_id(P)
    if rt is None or m['runtime'] != rt:
        raise V.UpdateError('Neue Grundversion nötig: dieses Update braucht das komplette ZIP')
    files_dir = os.path.join(P['ready'], 'files')
    want = {f['path']: f for f in m['files']}
    for dirpath, dirnames, filenames in os.walk(files_dir):
        for name in filenames:
            rel = os.path.relpath(os.path.join(dirpath, name), files_dir).replace(os.sep, '/')
            if rel not in want:
                raise V.UpdateError(f'Zusatzdatei im Update: {rel}')
            full = os.path.join(dirpath, name)
            if os.path.islink(full) or os.path.getsize(full) != want[rel]['size'] or sha256_file(full) != want[rel]['sha256']:
                raise V.UpdateError(f'Datei beschädigt oder verändert: {rel}')
    return m


def build_candidate(P, m: dict):
    """rechner.neu = Zielzustand laut Manifest (+ rechner/bin aus dem Bestand); jede Datei geprueft."""
    if os.path.exists(P['neu']):
        shutil.rmtree(P['neu'])
    files_dir = os.path.join(P['ready'], 'files')
    for f in m['files']:
        rel = f['path']
        src = os.path.join(files_dir, *rel.split('/'))
        if not os.path.exists(src):
            src = os.path.join(P['root'], *rel.split('/'))      # unveraendert: aus dem Bestand
        if not os.path.isfile(src) or sha256_file(src) != f['sha256']:
            raise V.UpdateError(f'Datei fehlt oder passt nicht: {rel}')
        dst = os.path.join(P['neu'], *rel.split('/')[1:])
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy2(src, dst)
    bin_dir = os.path.join(P['code'], 'bin')
    if os.path.isdir(bin_dir):
        shutil.copytree(bin_dir, os.path.join(P['neu'], 'bin'))


def swap(P, old_version: str):
    """Ordnertausch: alter Stand nach update/alt/<version>, Kandidat an seine Stelle (zwei Umbenennungen)."""
    os.makedirs(P['alt'], exist_ok=True)
    keep = os.path.join(P['alt'], old_version)
    if os.path.exists(keep):
        shutil.rmtree(keep)
    os.replace(P['code'], keep)
    try:
        os.replace(P['neu'], P['code'])
    except OSError:
        os.replace(keep, P['code'])                          # zweiter Schritt gescheitert: sofort zurueck
        raise


def rollback(P, state: dict) -> dict:
    prev = state.get('previous')
    src = os.path.join(P['alt'], prev) if prev else None
    if not src or not os.path.isdir(src):
        _log(P, f'Rollback unmöglich: Sicherung {prev} fehlt')
        return {**state, 'probation': False}
    os.makedirs(P['broken'], exist_ok=True)
    dead = os.path.join(P['broken'], f'{state.get("installed", "neu")}-{int(time.time())}')
    os.replace(P['code'], dead)
    os.replace(src, P['code'])
    _log(P, f'Rollback: {state.get("installed")} startete nicht, zurück auf {prev}')
    return {**state, 'installed': prev, 'probation': False, 'boots': 0,
            'bad': sorted(set(state.get('bad') or []) | {state.get('installed')}),
            'message': f'Update {state.get("installed")} startete nicht – automatisch zurück auf {prev}.'}


def on_start(root: str) -> dict:
    """Vom Starter vor `import rechner` aufgerufen. Gibt den Zustand zurueck (fuer die Anzeige). Nie eine Ausnahme."""
    P = paths(root)
    try:
        if not acquire_lock(P):
            return {'message': 'Zweite Instanz: Update-Prüfung übersprungen'}
        state = read_state(P)
        if os.path.isdir(P['neu']):                         # Rest eines abgebrochenen Tauschs
            shutil.rmtree(P['neu'], ignore_errors=True)
        if state.get('probation'):                           # neuer Stand noch nicht bestaetigt
            state['boots'] = int(state.get('boots') or 0) + 1
            if state['boots'] > MAX_BOOTS:
                state = rollback(P, state)
            write_state(P, state)
        if os.path.isdir(P['ready']):
            try:
                m = check_ready(P, state)
                old = installed_version(P['code'])
                build_candidate(P, m)
                swap(P, old)
                state = {**state, 'installed': m['version'], 'previous': old, 'serial': m['serial'],
                         'probation': True, 'boots': 1, 'message': f'Update auf {m["version"]} eingespielt.',
                         'revoked': sorted(set(state.get('revoked') or []) | set(m.get('revoke') or []))}
                write_state(P, state)
                _log(P, f'Update {old} -> {m["version"]} eingespielt')
            except (V.UpdateError, OSError, ValueError) as e:
                state = {**state, 'message': f'Update nicht eingespielt: {e}'}
                write_state(P, state)
                _log(P, f'Update abgelehnt: {e}')
            finally:
                shutil.rmtree(P['ready'], ignore_errors=True)
                shutil.rmtree(P['neu'], ignore_errors=True)
        return state
    except Exception as e:  # der Starter darf nie am Update scheitern: alter Stand laeuft weiter
        _log(P, f'Starterfehler: {type(e).__name__}: {e}')
        return {'message': f'Update-Prüfung fehlgeschlagen: {e}'}


def confirm(root: str):
    """Die laufende Oberflaeche bestaetigt den neuen Stand (Bewaehrung bestanden)."""
    P = paths(root)
    state = read_state(P)
    if state.get('probation'):
        write_state(P, {**state, 'probation': False, 'boots': 0})
        _log(P, f'Version {state.get("installed")} bestätigt')
