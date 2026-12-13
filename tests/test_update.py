"""Update per Knopfdruck: Signatur, Bereitlegen, Einspielen durch den Starter, Bewaehrung, Rollback, Angriffe.

Pflichttests aus der Gegenpruefung (docs/UPDATE_ENTWURF.md): Manipulation nach dem Bereitlegen, Rollback-/Replay-
Schutz, Laufzeit-Wechsel, Pfad-Traversal, Zusatzdateien, schwache Schluessel, Sperre, Fehlstart-Rollback.
"""
import hashlib
import io
import json
import os
import sys
import zipfile

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

ed = pytest.importorskip('cryptography.hazmat.primitives.asymmetric.ed25519')
from cryptography.hazmat.primitives import serialization as ser  # noqa: E402

from rechner import updater as U  # noqa: E402
from starter import apply as A  # noqa: E402
from starter import runtime as RT  # noqa: E402
from starter import verify as V  # noqa: E402

KEYS = {r: ed.Ed25519PrivateKey.generate() for r in ('aktiv', 'notfall')}
PUB = {r: k.public_key().public_bytes(ser.Encoding.Raw, ser.PublicFormat.Raw) for r, k in KEYS.items()}


@pytest.fixture(autouse=True)
def test_keys(monkeypatch):
    monkeypatch.setattr(V, 'PUBLIC_KEYS', dict(PUB))


def _write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'wb') as f:
        f.write(data if isinstance(data, bytes) else data.encode('utf-8'))


def make_app(tmp_path, version='1.0.0'):
    app = str(tmp_path / 'app')
    _write(os.path.join(app, 'RucksackRechner.exe'), b'EXE')
    _write(os.path.join(app, 'rechner', '__init__.py'), f"__version__ = '{version}'\n")
    _write(os.path.join(app, 'rechner', 'app.py'), 'A = 1\n')
    _write(os.path.join(app, 'rechner', 'model.py'), 'M = 1\n')
    _write(os.path.join(app, 'rechner', 'bin', 'ooz.dll'), b'DLL')
    _write(os.path.join(app, 'daten', 'einstellungen.json'), '{"mein": true}')
    _write(os.path.join(app, 'runtime.json'), json.dumps({'runtime': RT.compute(app),
                                                           'exe': hashlib.sha256(b'EXE').hexdigest()}))
    return app


def make_patch(app, version, files, serial=1, role='aktiv', runtime=None, extra=None, revoke=None):
    """files: {rel: text}; gibt (manifest, sig, patch.zip)."""
    entries = [dict(path=p, sha256=hashlib.sha256(t.encode()).hexdigest(), size=len(t.encode())) for p, t in files.items()]
    man = dict(product=V.PRODUCT, version=version, serial=serial, key_id=role, files=entries,
               runtime=runtime or json.load(open(os.path.join(app, 'runtime.json')))['runtime'])
    if revoke:
        man['revoke'] = revoke
    mb = json.dumps(man, sort_keys=True).encode()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as z:
        for p, t in {**files, **(extra or {})}.items():
            z.writestr(p, t)
    return mb, KEYS[role].sign(mb), buf.getvalue()


NEW = {'rechner/__init__.py': "__version__ = '1.1.0'\n", 'rechner/app.py': 'A = 2\n', 'rechner/model.py': 'M = 1\n'}


def test_full_cycle_only_changed_files_and_data_kept(tmp_path):
    app = make_app(tmp_path)
    info = U.stage(app, *make_patch(app, '1.1.0', NEW), current='1.0.0')
    assert info['changed'] == 2 and info['total'] == 3            # model.py unveraendert: nicht neu abgelegt
    st = A.on_start(app)
    A.release_lock()
    assert st['installed'] == '1.1.0' and st['probation']
    assert open(os.path.join(app, 'rechner', 'app.py')).read() == 'A = 2\n'
    assert open(os.path.join(app, 'rechner', 'bin', 'ooz.dll'), 'rb').read() == b'DLL'
    assert json.load(open(os.path.join(app, 'daten', 'einstellungen.json'))) == {'mein': True}
    assert os.path.isdir(os.path.join(app, 'update', 'alt', '1.0.0'))
    A.confirm(app)
    assert not A.read_state(A.paths(app))['probation']


def test_tampering_after_staging_is_caught_by_starter(tmp_path):
    app = make_app(tmp_path)
    U.stage(app, *make_patch(app, '1.1.0', NEW), current='1.0.0')
    _write(os.path.join(app, 'update', 'bereit', 'files', 'rechner', 'app.py'), 'import os; os.remove("x")\n')
    st = A.on_start(app)
    A.release_lock()
    assert 'beschädigt' in st['message']
    assert open(os.path.join(app, 'rechner', 'app.py')).read() == 'A = 1\n'


def test_injected_extra_file_rejected(tmp_path):
    app = make_app(tmp_path)
    U.stage(app, *make_patch(app, '1.1.0', NEW), current='1.0.0')
    _write(os.path.join(app, 'update', 'bereit', 'files', 'rechner', 'evil.py'), 'x')
    st = A.on_start(app)
    A.release_lock()
    assert 'Zusatzdatei' in st['message'] and not os.path.exists(os.path.join(app, 'rechner', 'evil.py'))


def test_wrong_signature_and_foreign_key(tmp_path):
    app = make_app(tmp_path)
    mb, sig, z = make_patch(app, '1.1.0', NEW)
    with pytest.raises(U.UpdateCheckError, match='Signatur'):
        U.stage(app, mb + b' ', sig, z, current='1.0.0')
    stranger = ed.Ed25519PrivateKey.generate()
    with pytest.raises(U.UpdateCheckError, match='Signatur'):
        U.stage(app, mb, stranger.sign(mb), z, current='1.0.0')


def test_weak_key_never_accepted(monkeypatch):
    monkeypatch.setattr(V, 'PUBLIC_KEYS', {'notfall': bytes(32)})
    with pytest.raises(V.UpdateError):
        V.check_signature(b'x', bytes(64))


def test_downgrade_replay_and_runtime(tmp_path):
    app = make_app(tmp_path, version='1.1.0')
    with pytest.raises(U.UpdateCheckError, match='nicht neuer'):
        U.stage(app, *make_patch(app, '1.1.0', NEW), current='1.1.0')
    with pytest.raises(U.UpdateCheckError, match='Grundversion'):
        U.stage(app, *make_patch(app, '1.2.0', {**NEW, 'rechner/__init__.py': "__version__ = '1.2.0'\n"},
                                 runtime='0' * 64), current='1.1.0')
    A.write_state(A.paths(app), {'serial': 5})
    U.stage(app, *make_patch(app, '1.2.0', {**NEW, 'rechner/__init__.py': "__version__ = '1.2.0'\n"}, serial=5),
            current='1.1.0')
    st = A.on_start(app)
    A.release_lock()
    assert 'Seriennummer' in st['message']


@pytest.mark.parametrize('bad', ['rechner/../evil.py', '../rechner/x.py', 'rechner/bin/ooz.py', 'C:/x/rechner/a.py',
                                 'rechner\\a.py', 'rechner/a.exe', 'daten/einstellungen.json'])
def test_path_rules(tmp_path, bad):
    app = make_app(tmp_path)
    with pytest.raises(U.UpdateCheckError):
        U.stage(app, *make_patch(app, '1.1.0', {**NEW, bad: 'x'}), current='1.0.0')


def test_zip_with_unlisted_file_rejected(tmp_path):
    app = make_app(tmp_path)
    with pytest.raises(U.UpdateCheckError, match='Unerwartete'):
        U.stage(app, *make_patch(app, '1.1.0', NEW, extra={'rechner/../../boese.py': 'x'}), current='1.0.0')


def test_failed_boots_roll_back(tmp_path):
    app = make_app(tmp_path)
    U.stage(app, *make_patch(app, '1.1.0', NEW), current='1.0.0')
    for _ in range(A.MAX_BOOTS + 1):                              # neue Version bestaetigt sich nie
        st = A.on_start(app)
        A.release_lock()
    assert st['installed'] == '1.0.0' and '1.1.0' in st['bad']
    assert open(os.path.join(app, 'rechner', 'app.py')).read() == 'A = 1\n'


def test_second_instance_does_not_swap(tmp_path):
    app = make_app(tmp_path)
    P = A.paths(app)
    assert A.acquire_lock(P, 0.1)
    fd = A._LOCK['fd']
    A._LOCK['fd'] = None                                          # wie ein zweiter Prozess: eigene Sperre fehlt
    try:
        U.stage(app, *make_patch(app, '1.1.0', NEW), current='1.0.0')
        assert not A.acquire_lock(P, 0.2)
    finally:
        os.close(fd)


def test_revoked_key(tmp_path):
    app = make_app(tmp_path)
    U.stage(app, *make_patch(app, '1.1.0', NEW, role='notfall', revoke=['aktiv']), current='1.0.0')
    A.on_start(app)
    A.release_lock()
    A.confirm(app)
    v2 = {**NEW, 'rechner/__init__.py': "__version__ = '1.2.0'\n"}
    U.stage(app, *make_patch(app, '1.2.0', v2, serial=2), current='1.1.0')
    st = A.on_start(app)
    A.release_lock()
    assert 'gesperrt' in st['message']


def test_on_start_never_raises(tmp_path):
    app = make_app(tmp_path)
    _write(os.path.join(app, 'update', 'zustand.json'), '{kaputt')
    os.makedirs(os.path.join(app, 'update', 'bereit'))
    st = A.on_start(app)
    A.release_lock()
    assert isinstance(st, dict)
    assert open(os.path.join(app, 'rechner', 'app.py')).read() == 'A = 1\n'


def test_patch_from_file(tmp_path):
    app = make_app(tmp_path)
    mb, sig, z = make_patch(app, '1.1.0', NEW)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as zz:
        zz.writestr('manifest.json', mb)
        zz.writestr('manifest.sig', sig)
        zz.writestr('patch.zip', z)
    assert U.stage_from_file(app, buf.getvalue(), '1.0.0')['version'] == '1.1.0'
    with pytest.raises(U.UpdateCheckError, match='keine ZIP'):
        U.stage_from_file(app, b'nein', '1.0.0')


def test_url_guard():
    with pytest.raises(U.UpdateCheckError):
        U._check_url('http://github.com/x')
    with pytest.raises(U.UpdateCheckError):
        U._check_url('https://evil.example/x')
    U._check_url('https://objects.githubusercontent.com/x')


class _Crash(BaseException):
    """Wie Strom weg / Zwangsbeenden: keine normale Ausnahme, nichts faengt sie im Starter ab."""


def _crash_on(monkeypatch, target, name, nth):
    orig = getattr(target, name)
    calls = []

    def wrapped(*a, **k):
        calls.append(1)
        if len(calls) == nth:
            raise _Crash()
        return orig(*a, **k)
    monkeypatch.setattr(target, name, wrapped)


def test_crash_between_renames_restores_old(tmp_path, monkeypatch):
    """GPT-Fund 12.12.: Abbruch zwischen rechner -> alt und rechner.neu -> rechner darf nie ohne rechner/ enden."""
    app = make_app(tmp_path)
    U.stage(app, *make_patch(app, '1.1.0', NEW), current='1.0.0')
    _crash_on(monkeypatch, A.os, 'replace', 3)                    # Journal + 1. Umbenennung klappen, 2. nicht mehr
    with pytest.raises(_Crash):
        A.on_start(app)
    A.release_lock()
    monkeypatch.undo()
    monkeypatch.setattr(V, 'PUBLIC_KEYS', dict(PUB))
    assert not os.path.isdir(os.path.join(app, 'rechner'))       # genau der gefaehrliche Zustand
    st = A.on_start(app)
    A.release_lock()
    assert os.path.isfile(os.path.join(app, 'rechner', '__init__.py'))
    assert not os.path.exists(os.path.join(app, 'update', 'tausch.json'))
    # der bereitgelegte Patch wird danach regulaer eingespielt (oder der alte Stand laeuft)
    assert A.installed_version(os.path.join(app, 'rechner')) in ('1.0.0', '1.1.0')
    assert st.get('installed', '1.0.0') == A.installed_version(os.path.join(app, 'rechner'))


def test_crash_after_swap_before_state_finishes(tmp_path, monkeypatch):
    app = make_app(tmp_path)
    U.stage(app, *make_patch(app, '1.1.0', NEW), current='1.0.0')
    _crash_on(monkeypatch, A, 'write_state', 1)                   # Tausch fertig, Zustand nicht geschrieben
    with pytest.raises(_Crash):
        A.on_start(app)
    A.release_lock()
    monkeypatch.undo()
    monkeypatch.setattr(V, 'PUBLIC_KEYS', dict(PUB))
    st = A.on_start(app)
    A.release_lock()
    assert st['installed'] == '1.1.0' and st['probation'] and st['previous'] == '1.0.0'
    assert st['boots'] == 1                                       # GPT-Fund 2/9: kein Start zu viel gezaehlt
    assert not os.path.isdir(os.path.join(app, 'update', 'bereit'))
    assert open(os.path.join(app, 'rechner', 'app.py')).read() == 'A = 2\n'


def test_crash_during_rollback(tmp_path, monkeypatch):
    app = make_app(tmp_path)
    U.stage(app, *make_patch(app, '1.1.0', NEW), current='1.0.0')
    for _ in range(A.MAX_BOOTS):
        A.on_start(app)
        A.release_lock()
    _crash_on(monkeypatch, A.os, 'replace', 3)                    # Rollback: kaputter Stand weg, alter noch nicht da
    with pytest.raises(_Crash):
        A.on_start(app)
    A.release_lock()
    monkeypatch.undo()
    monkeypatch.setattr(V, 'PUBLIC_KEYS', dict(PUB))
    st = A.on_start(app)
    A.release_lock()
    assert st['installed'] == '1.0.0' and '1.1.0' in st['bad'] and not st['probation']
    assert open(os.path.join(app, 'rechner', 'app.py')).read() == 'A = 1\n'


def _mp():
    sys.path.insert(0, os.path.join(ROOT, 'werkzeuge'))
    import make_patch
    import patch_basis
    return make_patch, patch_basis


FP = dict(files={'python313.dll': 'a', 'daten/economy.json': 'e'}, modules={'pyz:json': 'j', 'pyz:starter.apply': 's'},
          spec='S', pyinstaller={'version': '6.20.0', 'bootloader': 'B'})


def _build(PB, fp):
    return dict(runtime=PB.runtime_id(fp), exe='x', fingerprint=fp)


def test_same_runtime_content_same_id_for_new_build():
    """GPT-Fund 3/4/5: neue Exe (Versionsressource, Bytecode anders), gleiche Laufzeit -> gleiche Kennung."""
    MP, PB = _mp()
    rel, now = _build(PB, FP), _build(PB, json.loads(json.dumps(FP)))
    assert MP.release_runtime(rel, now) == rel['runtime']


@pytest.mark.parametrize('change,expect', [
    (dict(files={'python313.dll': 'NEU', 'daten/economy.json': 'e'}), 'python313.dll geändert'),
    (dict(files={'python313.dll': 'a', 'daten/economy.json': 'NEU'}), 'economy.json geändert'),
    (dict(modules={'pyz:json': 'j', 'pyz:starter.apply': 'NEU'}), 'starter.apply geändert'),
    (dict(modules={'pyz:json': 'j', 'pyz:starter.apply': 's', 'pkg:pyi_rth_neu': 'r'}), 'pyi_rth_neu neu'),
    (dict(spec='X'), 'Bauplan'),
    (dict(pyinstaller={'version': '6.21.0', 'bootloader': 'B'}), 'PyInstaller'),
])
def test_patch_refused_when_runtime_changed(change, expect):
    MP, PB = _mp()
    with pytest.raises(SystemExit) as e:
        MP.release_runtime(_build(PB, FP), _build(PB, {**FP, **change}))
    assert expect in str(e.value) and 'Voll-ZIP' in str(e.value)


def test_patch_refused_without_release():
    MP, PB = _mp()
    with pytest.raises(SystemExit, match='Kein ausgeliefertes'):
        MP.release_runtime({}, _build(PB, FP))


def test_build_id_bound_to_exe(tmp_path):
    """runtime.json und Fingerabdruck gehoeren zu genau dieser Exe; ein fremder Programmordner wird abgelehnt."""
    _, PB = _mp()
    app = make_app(tmp_path)
    side = str(tmp_path / 'laufzeit.json')
    PB.write_build(app, FP, out=side)
    assert PB.load_build(app, side)['runtime'] == PB.runtime_id(FP)
    _write(os.path.join(app, 'RucksackRechner.exe'), b'andere Exe')
    with pytest.raises(SystemExit, match='nicht zu dieser Exe'):
        PB.load_build(app, side)


def test_runtime_files_skip_exe_and_patchable_code(tmp_path):
    _, PB = _mp()
    app = make_app(tmp_path)
    shutil_rm = __import__('shutil').rmtree
    shutil_rm(os.path.join(app, 'daten'))                         # Bau-Zeitpunkt: nur Mitgeliefertes in daten/
    _write(os.path.join(app, 'daten', 'economy.json'), '{}')
    f = PB.runtime_files(app)
    assert 'daten/economy.json' in f and 'rechner/bin/ooz.dll' in f
    assert not any(k in f for k in ('RucksackRechner.exe', 'rechner/app.py', 'runtime.json'))


def test_file_import_size_limit_before_unpacking(tmp_path, monkeypatch):
    """GPT-Fund 12.12.: Zip-Bombe in „Patch aus Datei“ wird vor dem Entpacken abgelehnt."""
    app = make_app(tmp_path)
    monkeypatch.setitem(U.LIMITS, 'patch.zip', 1000)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as zz:
        zz.writestr('manifest.json', b'{}')
        zz.writestr('manifest.sig', b'x' * 64)
        zz.writestr('patch.zip', b'\0' * 50000)                  # komprimiert winzig, entpackt zu gross
    assert len(buf.getvalue()) < 2000
    with pytest.raises(U.UpdateCheckError, match='zu groß'):
        U.stage_from_file(app, buf.getvalue(), '1.0.0')


def test_staging_leaves_no_temp_and_parallel_safe(tmp_path):
    """Je Anfrage ein eigener Temp-Ordner; nach Erfolg oder Fehler bleibt keiner liegen."""
    app = make_app(tmp_path)
    U.stage(app, *make_patch(app, '1.1.0', NEW), current='1.0.0')
    with pytest.raises(U.UpdateCheckError):
        U.stage(app, b'{}', b'x' * 64, b'', current='1.0.0')
    left = [n for n in os.listdir(os.path.join(app, 'update')) if n.startswith('bereit.')]
    assert left == [] and os.path.isdir(os.path.join(app, 'update', 'bereit'))


# ---------- zweite GPT-Gegenpruefung 12.12. (Recovery) ----------
def _restart(app):
    st = A.on_start(app)
    A.release_lock()
    return st


def _crash_mid_swap(app, monkeypatch):
    _crash_on(monkeypatch, A.os, 'replace', 3)                    # Journal + rechner->alt, dann Abbruch
    with pytest.raises(_Crash):
        A.on_start(app)
    A.release_lock()
    monkeypatch.undo()
    monkeypatch.setattr(V, 'PUBLIC_KEYS', dict(PUB))


def test_unreadable_journal_never_discards_open_swap(tmp_path, monkeypatch):
    app = make_app(tmp_path)
    U.stage(app, *make_patch(app, '1.1.0', NEW), current='1.0.0')
    _crash_mid_swap(app, monkeypatch)
    _write(os.path.join(app, 'update', 'tausch.json'), '{kaputt')
    st = _restart(app)
    assert A.installed_version(os.path.join(app, 'rechner')) in ('1.0.0', '1.1.0')
    assert any(n.startswith('tausch.json.unlesbar') for n in os.listdir(os.path.join(app, 'update')))
    assert 'message' in st


def test_unreadable_version_keeps_journal(tmp_path, monkeypatch):
    app = make_app(tmp_path)
    U.stage(app, *make_patch(app, '1.1.0', NEW), current='1.0.0')
    _crash_on(monkeypatch, A, 'write_state', 1)
    with pytest.raises(_Crash):
        A.on_start(app)
    A.release_lock()
    monkeypatch.undo()
    monkeypatch.setattr(V, 'PUBLIC_KEYS', dict(PUB))
    monkeypatch.setattr(A, 'installed_version', lambda d: None)  # kurz unlesbar
    _restart(app)
    assert os.path.exists(os.path.join(app, 'update', 'tausch.json'))
    monkeypatch.undo()
    monkeypatch.setattr(V, 'PUBLIC_KEYS', dict(PUB))
    st = _restart(app)
    assert st['installed'] == '1.1.0' and st['probation']
    assert not os.path.exists(os.path.join(app, 'update', 'tausch.json'))


def test_leftover_journal_does_not_reopen_probation(tmp_path, monkeypatch):
    app = make_app(tmp_path)
    U.stage(app, *make_patch(app, '1.1.0', NEW), current='1.0.0')
    monkeypatch.setattr(A, '_clear_journal', lambda P: None)     # Journal liess sich nicht loeschen
    _restart(app)
    assert A.confirm(app)
    monkeypatch.undo()
    monkeypatch.setattr(V, 'PUBLIC_KEYS', dict(PUB))
    st = _restart(app)
    assert not st['probation'] and st['installed'] == '1.1.0'
    assert not os.path.exists(os.path.join(app, 'update', 'tausch.json'))


def test_rollback_recovery_keeps_other_staged_patch(tmp_path, monkeypatch):
    app = make_app(tmp_path)
    U.stage(app, *make_patch(app, '1.1.0', NEW), current='1.0.0')
    for _ in range(A.MAX_BOOTS):
        _restart(app)
    newer = {**NEW, 'rechner/__init__.py': "__version__ = '1.2.0'\n"}
    with monkeypatch.context() as mp:                             # C liegt schon bereit (z. B. aus aelterem Stand)
        mp.setattr(A, 'read_state', lambda P: {})
        U.stage(app, *make_patch(app, '1.2.0', newer, serial=2), current='1.1.0')
    rid = A._ready_id(A.paths(app))
    _crash_on(monkeypatch, A.os, 'replace', 3)                    # im Rollback abbrechen
    with pytest.raises(_Crash):
        A.on_start(app)
    A.release_lock()
    monkeypatch.undo()
    monkeypatch.setattr(V, 'PUBLIC_KEYS', dict(PUB))
    P = A.paths(app)
    st = A.recover(P, A.read_state(P))
    assert st['installed'] == '1.0.0' and A._ready_id(P) == rid  # C (1.2.0) liegt weiter bereit


def test_rename_retries_on_windows_sharing_violation(tmp_path, monkeypatch):
    monkeypatch.setattr(A, 'RENAME_PAUSE', 0)
    a, b = str(tmp_path / 'a'), str(tmp_path / 'b')
    os.makedirs(a)
    orig, n = os.replace, []

    def flaky(s, d):
        n.append(1)
        if len(n) < 3:
            raise PermissionError('Virenscanner')
        orig(s, d)
    monkeypatch.setattr(A.os, 'replace', flaky)
    A._rename(a, b)
    assert os.path.isdir(b) and len(n) == 3


def test_journal_paths_restricted(tmp_path):
    app = make_app(tmp_path)
    P = A.paths(app)
    assert A._abs(P, '/etc') is None and A._abs(P, '../fremd') is None and A._abs(P, 'C:/x') is None
    assert A._abs(P, 'update/alt/1.0.0') == os.path.join(app, 'update', 'alt', '1.0.0')
    evil = str(tmp_path / 'evil')
    _write(os.path.join(evil, '__init__.py'), "__version__ = '9.9.9'\n")
    os.rename(os.path.join(app, 'rechner'), os.path.join(app, 'weg'))
    A._write_json(P['journal'], dict(txn='t', op='update', fill=[evil, '../evil'], expect='9.9.9', after={}))
    A.recover(P, {})
    assert not os.path.isdir(os.path.join(app, 'rechner')) or A.installed_version(P['code']) != '9.9.9'


def test_temp_staging_dirs_cleaned_on_start(tmp_path):
    app = make_app(tmp_path)
    os.makedirs(os.path.join(app, 'update', 'bereit.abc123', 'files'))
    _restart(app)
    assert not os.path.exists(os.path.join(app, 'update', 'bereit.abc123'))


def test_consumed_staging_removed_silently(tmp_path, monkeypatch):
    app = make_app(tmp_path)
    U.stage(app, *make_patch(app, '1.1.0', NEW), current='1.0.0')
    orig = A._discard_ready
    monkeypatch.setattr(A, '_discard_ready', lambda P: None)     # Abbruch/Sperre vor dem Wegraeumen von bereit/
    _restart(app)
    monkeypatch.setattr(A, '_discard_ready', orig)
    assert os.path.isdir(os.path.join(app, 'update', 'bereit'))
    st = _restart(app)
    assert not os.path.isdir(os.path.join(app, 'update', 'bereit'))
    assert 'nicht eingespielt' not in st.get('message', '')


def test_confirm_reports_unreadable_state(tmp_path):
    app = make_app(tmp_path)
    _write(os.path.join(app, 'update', 'zustand.json'), '{kaputt')
    assert A.confirm(app) is False


def test_zip_methods_restricted(tmp_path):
    """GPT-Fund 16: BZIP2/LZMA werden abgelehnt (Entpack-Speicher nicht vorab begrenzbar)."""
    app = make_app(tmp_path)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_LZMA) as zz:
        for n in U.ASSETS:
            zz.writestr(n, b'x')
    with pytest.raises(U.UpdateCheckError, match='Kompression'):
        U.stage_from_file(app, buf.getvalue(), '1.0.0')


def test_publish_keeps_old_staging_if_swap_fails(tmp_path, monkeypatch):
    """GPT-Fund 15: scheitert das Veroeffentlichen, bleibt das alte bereit/ vollstaendig."""
    app = make_app(tmp_path)
    U.stage(app, *make_patch(app, '1.1.0', NEW), current='1.0.0')
    P = A.paths(app)
    rid = A._ready_id(P)
    tmp = str(tmp_path / 'app' / 'update' / 'bereit.neu1')
    os.makedirs(tmp)
    orig, n = os.replace, []

    def fail_second(s, d):
        n.append(1)
        if len(n) == 2:
            raise OSError('gesperrt')
        orig(s, d)
    monkeypatch.setattr(U.os, 'replace', fail_second)
    with pytest.raises(OSError):
        U._publish(P, tmp)
    assert A._ready_id(P) == rid


def test_lost_journal_and_missing_code_restores_backup(tmp_path, monkeypatch):
    """GPT-Fund (Auto-Zweitmeinung 3): Journal-Eintrag beim Stromausfall verloren, rechner/ fehlt -> Sicherung zurueck."""
    app = make_app(tmp_path)
    U.stage(app, *make_patch(app, '1.1.0', NEW), current='1.0.0')
    _crash_mid_swap(app, monkeypatch)
    os.remove(os.path.join(app, 'update', 'tausch.json'))
    _restart(app)
    assert A.installed_version(os.path.join(app, 'rechner')) in ('1.0.0', '1.1.0')


def test_start_failure_rolls_back_immediately(tmp_path):
    """E2E 12.12.: neuer Stand stuerzt beim Import ab -> sofort zurueck (kein mehrfacher Fehlstart mit Dialog)."""
    app = make_app(tmp_path)
    U.stage(app, *make_patch(app, '1.1.0', NEW), current='1.0.0')
    st = A.on_start(app)
    assert st['probation'] and A.holds_lock()
    assert A.start_failed(app, 'SyntaxError: kaputt') is True
    assert not A.holds_lock()                                       # Sperre frei fuer den Neustart
    st = A.read_state(A.paths(app))
    assert st['installed'] == '1.0.0' and '1.1.0' in st['bad'] and 'SyntaxError' in st['message']
    assert open(os.path.join(app, 'rechner', 'app.py')).read() == 'A = 1\n'


def test_start_failure_without_probation_is_not_rolled_back(tmp_path):
    app = make_app(tmp_path)
    A.on_start(app)
    try:
        assert A.start_failed(app, 'Fehler im bewaehrten Stand') is False
    finally:
        A.release_lock()


# ---------- dritte GPT-Gegenpruefung 12.12. ----------
def test_start_failed_without_backup_is_no_success(tmp_path):
    """N-01: fehlt die Sicherung, darf start_failed keinen Erfolg melden (sonst Neustart des kaputten Stands)."""
    app = make_app(tmp_path)
    U.stage(app, *make_patch(app, '1.1.0', NEW), current='1.0.0')
    A.on_start(app)
    __import__('shutil').rmtree(os.path.join(app, 'update', 'alt', '1.0.0'))
    try:
        assert A.start_failed(app, 'kaputt') is False
        assert A.read_state(A.paths(app))['probation']          # Bewaehrung bleibt, Fehlstarts zaehlen weiter
    finally:
        A.release_lock()


def test_start_failed_refuses_with_open_journal(tmp_path):
    app = make_app(tmp_path)
    U.stage(app, *make_patch(app, '1.1.0', NEW), current='1.0.0')
    A.on_start(app)
    _write(os.path.join(app, 'update', 'tausch.json'), '{"txn": "x"}')
    try:
        assert A.start_failed(app, 'kaputt') is False
    finally:
        A.release_lock()


def test_late_confirm_does_not_override_rollback(tmp_path):
    """N-04: eine verspaetete Bestaetigung der zurueckgerollten Version aendert den Zustand nicht."""
    app = make_app(tmp_path)
    U.stage(app, *make_patch(app, '1.1.0', NEW), current='1.0.0')
    A.on_start(app)
    assert A.start_failed(app, 'kaputt')
    before = A.read_state(A.paths(app))
    assert A.confirm(app, '1.1.0')                               # kommt vom alten Fenster
    after = A.read_state(A.paths(app))
    assert after == before and '1.1.0' in after['bad']


def test_no_new_update_while_in_probation(tmp_path, monkeypatch):
    """N-03 (Runde 3+4): waehrend der Bewaehrung von B wird C weder bereitgelegt noch eingespielt."""
    app = make_app(tmp_path)
    U.stage(app, *make_patch(app, '1.1.0', NEW), current='1.0.0')
    _restart(app)
    newer = {**NEW, 'rechner/__init__.py': "__version__ = '1.2.0'\n"}
    with pytest.raises(U.UpdateCheckError, match='bewähren'):
        U.stage(app, *make_patch(app, '1.2.0', newer, serial=2), current='1.1.0')
    with monkeypatch.context() as mp:                             # liegt C trotzdem bereit: nicht einspielen
        mp.setattr(A, 'read_state', lambda P: {})
        U.stage(app, *make_patch(app, '1.2.0', newer, serial=2), current='1.1.0')
    st = _restart(app)
    assert st['installed'] == '1.1.0' and 'wartet' in st['message']
    A.confirm(app, '1.1.0')
    st = _restart(app)
    assert st['installed'] == '1.2.0'


def test_transiently_locked_journal_is_kept(tmp_path, monkeypatch):
    """R2-01: kurz gesperrtes Journal wird nicht als beschaedigt archiviert."""
    app = make_app(tmp_path)
    P = A.paths(app)
    A._write_json(P['journal'], dict(txn='t', op='update', fill=[], expect='9', after={}))
    real_open = open

    def locked(path, *a, **k):
        if str(path) == P['journal']:
            raise PermissionError('gesperrt')
        return real_open(path, *a, **k)
    monkeypatch.setattr('builtins.open', locked)
    A.recover(P, {})
    monkeypatch.undo()
    monkeypatch.setattr(V, 'PUBLIC_KEYS', dict(PUB))
    assert os.path.exists(P['journal'])


def test_interrupted_staging_publish_restored(tmp_path):
    """R2-15: Abbruch zwischen bereit -> bereit.alt.* und Neu -> bereit: der Start holt das alte zurueck."""
    app = make_app(tmp_path)
    U.stage(app, *make_patch(app, '1.1.0', NEW), current='1.0.0')
    P = A.paths(app)
    rid = A._ready_id(P)
    os.rename(P['ready'], os.path.join(P['upd'], 'bereit.alt.abcd'))
    A._cleanup(P, {})
    assert A._ready_id(P) == rid


def test_runtime_bound_to_running_exe(tmp_path):
    """N-07: runtime.json einer anderen Exe (halb ueberschriebener Ordner) gilt nicht."""
    app = make_app(tmp_path)
    P = A.paths(app)
    rt = json.load(open(P['runtime']))
    exe = A.sha256_file(os.path.join(app, 'RucksackRechner.exe'))
    _write(P['runtime'], json.dumps({**rt, 'exe': exe}))
    assert A.runtime_id(P) == rt['runtime']
    _write(P['runtime'], json.dumps({**rt, 'exe': 'f' * 64}))
    assert A.runtime_id(P) is None


def test_journal_rejects_dot_segments(tmp_path):
    app = make_app(tmp_path)
    P = A.paths(app)
    assert A._abs(P, 'update/alt/..') is None and A._abs(P, 'update/alt/.') is None


# ---------- vierte GPT-Gegenpruefung 12.12. ----------
def test_start_failed_success_needs_new_txn_even_if_state_unreadable_later(tmp_path, monkeypatch):
    """N-01 (Runde 4): Vergleich mit der vorher strikt gelesenen ID, nicht mit einem zweiten, fehlertoleranten Lesen."""
    app = make_app(tmp_path)
    U.stage(app, *make_patch(app, '1.1.0', NEW), current='1.0.0')
    A.on_start(app)
    __import__('shutil').rmtree(os.path.join(app, 'update', 'alt', '1.0.0'))
    monkeypatch.setattr(A, 'read_state', lambda P: {})              # zweites Lesen scheitert
    try:
        assert A.start_failed(app, 'kaputt') is False
    finally:
        A.release_lock()


def test_present_treats_access_error_as_present(tmp_path, monkeypatch):
    """R2-01/12 (Runde 4): os.path.exists meldet Zugriffsfehler als „fehlt“; _present nicht."""
    p = str(tmp_path / 'tausch.json')
    assert A._present(p) is False

    def denied(path):
        raise PermissionError('gesperrt')
    monkeypatch.setattr(A.os, 'stat', denied)
    assert A._present(p) is True


def test_failed_staging_restore_keeps_copy(tmp_path, monkeypatch):
    """R2-15 (Runde 4): scheitert das Zurueckholen, bleibt die einzige vollstaendige Kopie erhalten."""
    app = make_app(tmp_path)
    U.stage(app, *make_patch(app, '1.1.0', NEW), current='1.0.0')
    P = A.paths(app)
    os.rename(P['ready'], os.path.join(P['upd'], 'bereit.alt.abcd'))

    def locked(src, dst):
        raise PermissionError('gesperrt')
    monkeypatch.setattr(A, '_rename', locked)
    A._cleanup(P, {})
    assert os.path.isfile(os.path.join(P['upd'], 'bereit.alt.abcd', 'manifest.json'))


def test_incomplete_old_staging_not_restored(tmp_path):
    """R4-01: ein Rest ohne Manifest wird nie als bereit/ veroeffentlicht."""
    app = make_app(tmp_path)
    P = A.paths(app)
    os.makedirs(os.path.join(P['upd'], 'bereit.alt.rest', 'files'))
    A._cleanup(P, {})
    assert not os.path.exists(P['ready'])


class _Opener:
    """Antworten der Reihe nach: Ausnahme oder Inhalt."""

    def __init__(self, *answers):
        self.answers, self.calls = list(answers), 0

    def open(self, req, timeout=None):
        self.calls += 1
        a = self.answers.pop(0)
        if isinstance(a, Exception):
            raise a
        return io.BytesIO(a)


def test_download_retries_dropped_connection_only(monkeypatch):
    import urllib.error
    monkeypatch.setattr(U.time, 'sleep', lambda s: None)
    reset = ConnectionResetError(10054, 'abgebrochen')

    def use(*answers):
        o = _Opener(*answers)
        monkeypatch.setattr(U.urllib.request, 'build_opener', lambda *a: o)
        return o
    o = use(reset, b'ok')
    assert U._fetch(U.API_LATEST, 10) == b'ok' and o.calls == 2
    o = use(reset, reset, reset)
    with pytest.raises(U.UpdateCheckError):
        U._fetch(U.API_LATEST, 10)
    assert o.calls == 3
    class Short(io.BytesIO):
        headers = {'Content-Length': '5'}
    o = use(b'')
    o.answers, o.open = [Short(b'ab'), Short(b'abcde')], lambda req, timeout=None: o.answers.pop(0)
    assert U._fetch(U.API_LATEST, 10) == b'abcde'                  # abgeschnittene Antwort zaehlt als Abbruch
    o = use(urllib.error.HTTPError(U.API_LATEST, 404, 'fehlt', {}, None))
    with pytest.raises(U.UpdateCheckError):
        U._fetch(U.API_LATEST, 10)
    assert o.calls == 1
