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
5. Abbruchsicherheit: Vor jedem Ordnertausch (Update, Rollback) schreibt der Starter ein Journal (update/tausch.json)
   mit Transaktions-ID, relativen Reserve-Pfaden und dem Zustand danach. recover() schliesst beim naechsten Start
   jeden unterbrochenen Tausch ab: Fehlt rechner/, kommt die Reserve zurueck; ein unlesbares Journal oder eine
   unlesbare Version wird nie als „nichts offen“ gewertet.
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
RENAME_TRIES, RENAME_PAUSE = 20, 0.25   # ~5 s: Virenscanner/Indexer halten frische Dateien kurz offen (Windows)
SAFE_REL = re.compile(r'^(?:rechner\.neu|update/(?:alt|kaputt)/[0-9A-Za-z][0-9A-Za-z.\-]*)$')   # kein ./..   # erlaubte Journal-Pfade
_LOCK = {'fd': None}
_STATE_LOCK = __import__('threading').Lock()   # Bestaetigung (HTTP-Thread) und Sofort-Rollback nie gleichzeitig
LAST: dict = {}                    # Ergebnis von on_start (Anzeige in der Oberflaeche)


def paths(root: str) -> dict:
    u = os.path.join(root, 'update')
    return dict(root=root, code=os.path.join(root, 'rechner'), neu=os.path.join(root, 'rechner.neu'), upd=u,
                ready=os.path.join(u, 'bereit'), alt=os.path.join(u, 'alt'), broken=os.path.join(u, 'kaputt'),
                state=os.path.join(u, 'zustand.json'), lock=os.path.join(u, 'instanz.lock'),
                runtime=os.path.join(root, 'runtime.json'), log=os.path.join(u, 'update.log'),
                journal=os.path.join(u, 'tausch.json'))


def _log(P, text):
    try:
        os.makedirs(P['upd'], exist_ok=True)
        with open(P['log'], 'a', encoding='utf-8') as f:
            f.write(f'{time.strftime("%Y-%m-%d %H:%M:%S")} {text}\n')
    except OSError:
        pass


def read_state(P) -> dict:
    try:
        return read_state_strict(P)
    except (OSError, ValueError):
        return {}


def read_state_strict(P) -> dict:
    """Wie read_state, aber Lesefehler werden gemeldet (fehlende Datei = leerer Zustand)."""
    try:
        with open(P['state'], encoding='utf-8') as f:
            s = json.load(f)
    except FileNotFoundError:
        return {}
    if not isinstance(s, dict):
        raise ValueError('Zustand ist kein Objekt')
    return s


def _write_json(path: str, data: dict):
    """Atomar und dauerhaft: Temp-Datei, fsync, Umbenennen."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def write_state(P, s: dict):
    _write_json(P['state'], s)


def installed_version(code_dir: str) -> str | None:
    """Version aus rechner/__init__.py lesen, ohne zu importieren. None = nicht lesbar (nie als 0.0.0 werten)."""
    try:
        with open(os.path.join(code_dir, '__init__.py'), encoding='utf-8') as f:
            m = re.search(r"__version__\s*=\s*['\"]([0-9.]+)['\"]", f.read())
        return m.group(1) if m else None
    except OSError:
        return None


def runtime_id(P) -> str | None:
    """Laufzeit-Kennung der Installation; None, wenn runtime.json fehlt oder nicht zur gestarteten Exe gehoert
    (z. B. Ordner von Hand halb ueberschrieben): dann nur das Voll-ZIP."""
    try:
        with open(P['runtime'], encoding='utf-8') as f:
            rt = json.load(f)
        exe = rt.get('exe')
        import sys
        running = sys.executable if getattr(sys, 'frozen', False) else os.path.join(P['root'], 'RucksackRechner.exe')
        if not exe or sha256_file(running) != exe:
            return None
        return rt.get('runtime')
    except (OSError, ValueError, AttributeError):
        return None


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 16), b''):
            h.update(chunk)
    return h.hexdigest()


def _rename(src: str, dst: str):
    """os.replace mit Wiederholung: Windows verweigert das Umbenennen eines Ordners, solange ein Virenscanner oder
    Indexer eine Datei darin offen haelt (PermissionError); kurz danach klappt es meist."""
    for i in range(RENAME_TRIES):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if i == RENAME_TRIES - 1:
                raise
            time.sleep(RENAME_PAUSE)


def _fsync_tree(top: str):
    """Kandidat dauerhaft auf die Platte bringen, bevor er an die Stelle des alten Stands tritt."""
    for dirpath, _dirs, files in os.walk(top):
        for name in files:
            try:
                fd = os.open(os.path.join(dirpath, name), os.O_RDWR | getattr(os, 'O_BINARY', 0))
            except OSError:
                continue
            try:
                os.fsync(fd)
            except OSError:
                pass
            finally:
                os.close(fd)


def _discard_ready(P):
    """bereit/ erst atomar beiseite (Umbenennen), dann loeschen: nie ein halb geloeschtes bereit/ zuruecklassen."""
    if not os.path.exists(P['ready']):
        return
    gone = os.path.join(P['upd'], f'bereit.weg.{os.urandom(4).hex()}')
    try:
        _rename(P['ready'], gone)
    except OSError:
        return                                               # gesperrt: naechster Start versucht es erneut
    shutil.rmtree(gone, ignore_errors=True)


def _present(path: str) -> bool:
    """Existiert die Datei? Zugriffsfehler zaehlen als vorhanden (os.path.exists meldet sie als False)."""
    try:
        os.stat(path)
        return True
    except FileNotFoundError:
        return False
    except OSError:
        return True


def _ready_id(P) -> str | None:
    """Kennung des bereitgelegten Updates (SHA-256 seines Manifests); None, wenn keins oder unlesbar."""
    try:
        return sha256_file(os.path.join(P['ready'], 'manifest.json'))
    except OSError:
        return None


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


def holds_lock() -> bool:
    """Haelt dieser Prozess die Installationssperre? Nur dann darf er Updates laden, bestaetigen, neu starten."""
    return _LOCK['fd'] is not None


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
    cur = installed_version(P['code'])
    if cur is None:
        raise V.UpdateError('Installierte Version nicht lesbar')
    if V.version_tuple(m['version']) <= V.version_tuple(cur):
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
    _fsync_tree(P['neu'])


# ---------- Journal: jeder Ordnertausch ist eine Transaktion ----------
def _rel(P, path: str) -> str:
    return os.path.relpath(path, P['root']).replace(os.sep, '/')


def _abs(P, rel) -> str | None:
    """Nur fest erlaubte Pfade im eigenen Programmordner (nie absolute oder fremde Pfade aus dem Journal)."""
    if not isinstance(rel, str) or not SAFE_REL.match(rel):
        return None
    return os.path.join(P['root'], *rel.split('/'))


def _write_journal(P, op: str, fill: list, expect: str, after: dict, ready_id: str | None = None) -> dict:
    """Vor dem Tausch festschreiben: Reserve-Ordner (Reihenfolge), erwartete Version, Zustand danach.
    Gibt den Zustand danach mit Transaktions-ID zurueck (die ID landet im Zustand: so erkennt recover(), ob der
    Zustand schon geschrieben wurde)."""
    txn = os.urandom(8).hex()
    after = {**after, 'txn': txn}
    _write_json(P['journal'], dict(txn=txn, op=op, fill=[_rel(P, f) for f in fill], expect=expect, after=after,
                                   ready_id=ready_id))
    return after


def _clear_journal(P):
    try:
        os.remove(P['journal'])
    except FileNotFoundError:
        pass


def _finish(P, j: dict):
    """Abschluss einer Transaktion: verbrauchtes Update (nur genau dieses) und Journal entfernen."""
    if j.get('op') == 'update' and j.get('ready_id') and _ready_id(P) == j['ready_id']:
        _discard_ready(P)
    _clear_journal(P)


def _restore_any(P) -> bool:
    """Notnagel ohne lesbares Journal: rechner/ fehlt -> juengste vollstaendige Sicherung aus update/alt/."""
    try:
        olds = sorted((os.path.join(P['alt'], n) for n in os.listdir(P['alt'])), key=os.path.getmtime, reverse=True)
    except OSError:
        olds = []
    for src in olds:
        if os.path.isdir(src) and installed_version(src):
            try:
                _rename(src, P['code'])
                _log(P, f'rechner/ fehlte: Sicherung {os.path.basename(src)} zurückgeholt')
                return True
            except OSError as e:
                _log(P, f'Sicherung {src} nicht zurückholbar: {e}')
    return False


def recover(P, state: dict) -> dict:
    """Unterbrochenen Tausch abschliessen. Gibt den gueltigen Zustand zurueck; laesst das Journal stehen, solange
    kein startbarer, eindeutig erkannter Stand da ist."""
    try:
        with open(P['journal'], encoding='utf-8') as f:
            j = json.load(f)
    except FileNotFoundError:
        if not os.path.isdir(P['code']) and _restore_any(P):   # Journal beim Stromausfall verloren, rechner/ fehlt
            state = {**state, 'message': 'Update wurde unterbrochen – vorheriger Stand läuft weiter.'}
            write_state(P, state)
        return state
    except OSError as e:                                     # voruebergehend gesperrt: stehen lassen, spaeter
        _log(P, f'Journal gerade nicht lesbar: {e}')
        return state
    except ValueError as e:                                  # beschaedigt
        _log(P, f'Journal beschädigt: {e}')
        j = None
    if not isinstance(j, dict) or not j.get('txn'):
        if not os.path.isdir(P['code']):
            _restore_any(P)
        if os.path.isdir(P['code']) and installed_version(P['code']):
            try:                                             # zur Analyse aufheben, nicht still verwerfen
                _rename(P['journal'], P['journal'] + f'.unlesbar-{int(time.time())}')
            except OSError:
                pass
            state = {**state, 'message': 'Update-Protokoll unlesbar – vorhandener Stand läuft weiter.'}
            write_state(P, state)
        return state
    if state.get('txn') == j['txn']:                         # Zustand schon geschrieben: nur Abschluss nachholen
        _finish(P, j)
        return state
    if not os.path.isdir(P['code']):
        for rel in j.get('fill') or []:
            src = _abs(P, rel)
            if src and os.path.isdir(src):
                try:
                    _rename(src, P['code'])
                    break
                except OSError as e:                         # gesperrt: naechste Reserve versuchen
                    _log(P, f'Reserve {rel} nicht verschiebbar: {e}')
    ver = installed_version(P['code']) if os.path.isdir(P['code']) else None
    if ver is None:
        _log(P, 'Unterbrochener Tausch: kein lesbarer Stand – Journal bleibt für den nächsten Start')
        return state
    if ver == j.get('expect') and isinstance(j.get('after'), dict):
        state = j['after']
        _log(P, f'Unterbrochener Tausch abgeschlossen: {ver}')
    else:
        state = {**state, 'message': 'Update wurde unterbrochen – vorheriger Stand läuft weiter.'}
        _log(P, f'Unterbrochener Tausch zurückgedreht: {ver} läuft')
    write_state(P, state)
    _finish(P, j)
    return state


def swap(P, old_version: str, expect: str, after: dict, ready_id: str | None = None) -> dict:
    """Ordnertausch rechner -> update/alt/<alt>, rechner.neu -> rechner. Gibt den Zustand danach (mit txn)."""
    os.makedirs(P['alt'], exist_ok=True)
    keep = os.path.join(P['alt'], old_version)
    if os.path.exists(keep):
        shutil.rmtree(keep)
    after = _write_journal(P, 'update', [keep, P['neu']], expect, after, ready_id)
    _rename(P['code'], keep)
    try:
        _rename(P['neu'], P['code'])
    except OSError:
        _rename(keep, P['code'])                             # sofort zurueck; scheitert auch das: recover()
        raise
    return after


def rollback(P, state: dict) -> dict:
    prev = state.get('previous')
    src = os.path.join(P['alt'], prev) if prev else None
    expect = installed_version(src) if src and os.path.isdir(src) else None
    if expect is None:
        _log(P, f'Rollback unmöglich: Sicherung {prev} fehlt oder ist unlesbar')
        return {**state, 'probation': False}
    os.makedirs(P['broken'], exist_ok=True)
    dead = os.path.join(P['broken'], f'{state.get("installed", "neu")}-{int(time.time())}')
    after = {**state, 'installed': prev, 'probation': False, 'boots': 0,
             'bad': sorted(set(state.get('bad') or []) | {state.get('installed')}),
             'message': f'Update {state.get("installed")} startete nicht – automatisch zurück auf {prev}.'}
    after = _write_journal(P, 'rollback', [src, dead], expect, after)
    _rename(P['code'], dead)
    try:
        _rename(src, P['code'])
    except OSError:
        _rename(dead, P['code'])                             # neuer Stand bleibt vorerst; naechster Start versucht es
        raise
    _log(P, f'Rollback: {state.get("installed")} startete nicht, zurück auf {prev}')
    return after


# ---------- Start ----------
def _cleanup(P, state: dict):
    """Reste: Kandidat (nur wenn rechner/ da ist), Temp-Ordner des Bereitlegens, schon eingespieltes Update."""
    if os.path.isdir(P['code']) and os.path.isdir(P['neu']):
        shutil.rmtree(P['neu'], ignore_errors=True)
    try:
        names = os.listdir(P['upd'])
    except OSError:
        names = []
    olds = sorted((n for n in names if n.startswith('bereit.alt.')
                   and os.path.isfile(os.path.join(P['upd'], n, 'manifest.json'))),   # nur vollstaendige Kopien
                  key=lambda n: os.path.getmtime(os.path.join(P['upd'], n)), reverse=True)
    keep = None
    if olds and not os.path.exists(P['ready']):              # Veroeffentlichen eines Patches unterbrochen
        try:
            _rename(os.path.join(P['upd'], olds[0]), P['ready'])
        except OSError:
            keep = olds[0]                                   # gesperrt: Kopie behalten, naechster Start versucht es
    for name in names:
        full = os.path.join(P['upd'], name)
        if name.startswith('bereit.') and name != keep and os.path.exists(full):
            shutil.rmtree(full, ignore_errors=True)
    rid = _ready_id(P)
    if rid and rid == state.get('applied'):
        _discard_ready(P)


def _apply_ready(P, state: dict) -> dict:
    rid, swapped = _ready_id(P), False
    try:
        m = check_ready(P, state)
        old = installed_version(P['code'])
        build_candidate(P, m)
        after = {**state, 'installed': m['version'], 'previous': old, 'serial': m['serial'], 'applied': rid,
                 'probation': True, 'boots': 0, 'message': f'Update auf {m["version"]} eingespielt.',
                 'revoked': sorted(set(state.get('revoked') or []) | set(m.get('revoke') or []))}
        after = swap(P, old, m['version'], after, rid)
        swapped = True
        state = {**after, 'boots': 1}                        # dieser Start ist der erste des neuen Stands
        write_state(P, state)
        _clear_journal(P)
        _log(P, f'Update {old} -> {m["version"]} eingespielt')
    except (V.UpdateError, OSError, ValueError) as e:
        _log(P, f'Update abgelehnt: {e}')
        if not swapped:
            state = {**state, 'message': f'Update nicht eingespielt: {e}'}
            try:
                write_state(P, state)
            except OSError:
                pass
            if os.path.isdir(P['code']):                     # Tausch nie begonnen oder sauber zurueckgenommen
                _clear_journal(P)
    finally:
        if os.path.isdir(P['code']) and not _present(P['journal']):   # sonst Reserve fuer recover()
            _discard_ready(P)
            shutil.rmtree(P['neu'], ignore_errors=True)
    return state


def on_start(root: str) -> dict:
    """Vom Starter vor `import rechner` aufgerufen. Gibt den Zustand zurueck (fuer die Anzeige). Nie eine Ausnahme."""
    P = paths(root)
    try:
        if not acquire_lock(P):
            return {'message': 'Zweite Instanz: Update-Funktionen nur im ersten Fenster', 'second': True}
        try:
            state = read_state_strict(P)
        except (OSError, ValueError) as e:                   # Zustand unlesbar: nichts einspielen (Serie, Sperren)
            _log(P, f'Zustand nicht lesbar: {e}')
            return {'message': 'Update-Zustand gerade nicht lesbar – Updates erst beim nächsten Start.'}
        state = recover(P, state)
        if _present(P['journal']):                           # Tausch noch offen: nichts weiter anfassen
            return {**state, 'message': 'Unterbrochenes Update wird beim nächsten Start abgeschlossen.'}
        _cleanup(P, state)
        if state.get('probation'):                           # neuer Stand noch nicht bestaetigt
            state = {**state, 'boots': int(state.get('boots') or 0) + 1}
            if state['boots'] > MAX_BOOTS:
                state = rollback(P, state)
            write_state(P, state)
            _clear_journal(P)
        if os.path.isdir(P['ready']):
            if state.get('probation'):                       # erst muss sich der jetzige Stand bewaehren
                return {**state, 'message': 'Neues Update wartet, bis die aktuelle Version bestätigt ist.'}
            state = _apply_ready(P, state)
        return state
    except Exception as e:  # der Starter darf nie am Update scheitern: alter Stand laeuft weiter
        _log(P, f'Starterfehler: {type(e).__name__}: {e}')
        return {'message': f'Update-Prüfung fehlgeschlagen: {e}'}


def confirm(root: str, version: str | None = None) -> bool:
    """Die laufende Oberflaeche bestaetigt den neuen Stand (Bewaehrung bestanden). False = nicht gespeichert
    (Lesefehler o. Ae.): die Oberflaeche versucht es erneut. version = die tatsaechlich laufende Version: eine
    verspaetete Bestaetigung nach einem Rollback bestaetigt nie den zurueckgerollten Stand."""
    P = paths(root)
    with _STATE_LOCK:
        try:
            state = read_state_strict(P)
            if version is not None and state.get('installed') not in (None, version):
                return True                                  # Zustand gehoert zu einem anderen Stand: nichts tun
            if state.get('probation'):
                write_state(P, {**state, 'probation': False, 'boots': 0})
                _log(P, f'Version {state.get("installed")} bestätigt')
            return True
        except (OSError, ValueError) as e:
            _log(P, f'Bestätigung nicht gespeichert: {e}')
            return False


def start_failed(root: str, err: str = '') -> bool:
    """Der neue Stand scheitert schon beim Start (Import, Syntaxfehler, Absturz vor dem Fenster): sofort zurueck
    auf den vorigen Stand, statt den Nutzer mehrere Fehlstarts mit Fehlerdialog erleben zu lassen.
    True = zurueckgerollt und Sperre frei: der Aufrufer startet die Exe neu."""
    if not holds_lock():
        return False
    P = paths(root)
    with _STATE_LOCK:
        return _start_failed_locked(P, err)


def _start_failed_locked(P, err: str) -> bool:
    if _present(P['journal']):                               # offener Tausch: nie eine zweite Transaktion beginnen
        return False
    try:
        state = read_state_strict(P)
    except (OSError, ValueError):
        return False
    if not state.get('probation'):
        return False
    txn0 = state.get('txn')
    try:
        state = rollback(P, {**state, 'message': ''})
        if not state.get('txn') or state.get('txn') == txn0:
            return False                                     # Rollback unmoeglich (Sicherung fehlt): kein Tausch
        state = {**state, 'message': f'Update {state["bad"][-1] if state.get("bad") else ""} startete nicht '
                 f'({err[:120]}) – automatisch zurück auf {state.get("installed")}.'}
        write_state(P, state)
        _clear_journal(P)
    except Exception as e:  # dann greift die Zaehlung der Fehlstarts beim naechsten Start
        _log(P, f'Sofort-Rollback gescheitert: {type(e).__name__}: {e}')
        return False
    _log(P, f'Startfehler im neuen Stand ({err[:200]}): sofort zurückgerollt')
    release_lock()
    return True
