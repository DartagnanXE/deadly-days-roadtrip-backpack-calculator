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
    _write(os.path.join(app, 'runtime.json'), json.dumps({'runtime': RT.compute(app)}))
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
