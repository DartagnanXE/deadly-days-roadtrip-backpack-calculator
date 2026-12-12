"""Exe-Bau: Nutzerdaten ueberstehen einen abgebrochenen Bau, und gebaut wird nicht, solange die Exe laeuft."""
import os
import sys
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'werkzeuge'))

import build_exe as B  # noqa: E402


def _write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8') as f:
        f.write(text)


def _read(path):
    with open(path, encoding='utf-8') as f:
        return f.read()


def test_restore_keeps_newer_file_and_backup(tmp_path, monkeypatch):
    app, keep = str(tmp_path / 'app'), str(tmp_path / 'keep')
    monkeypatch.setattr(B, 'APP_DIR', app)
    monkeypatch.setattr(B, 'KEEP_DIR', keep)
    _write(os.path.join(keep, 'daten', 'werkbank.json'), 'alt')
    _write(os.path.join(keep, 'daten', 'einstellungen.json'), 'einst')
    _write(os.path.join(app, 'daten', 'werkbank.json'), 'neu')
    B.restore_user_files()
    assert _read(os.path.join(app, 'daten', 'werkbank.json')) == 'neu'
    assert _read(os.path.join(keep, 'daten', 'werkbank.json')) == 'alt'
    assert _read(os.path.join(app, 'daten', 'einstellungen.json')) == 'einst'


def test_failed_save_restores_moved_files(tmp_path, monkeypatch):
    app, keep = str(tmp_path / 'app'), str(tmp_path / 'keep')
    monkeypatch.setattr(B, 'APP_DIR', app)
    monkeypatch.setattr(B, 'KEEP_DIR', keep)
    monkeypatch.setattr(B, 'KEEP', [os.path.join('daten', 'spiel'), 'logs'])
    _write(os.path.join(app, 'daten', 'spiel', 'items.json'), '[]')
    _write(os.path.join(app, 'logs', 'rechner.log'), 'x')
    real_move = B._move

    def move(src, dst):
        if src.endswith('logs'):
            raise OSError('gesperrt')
        real_move(src, dst)

    monkeypatch.setattr(B, '_move', move)
    monkeypatch.setattr(B.sys, 'platform', 'win32')
    monkeypatch.setattr(B, 'exe_running', lambda: False)
    monkeypatch.setattr(B, 'make_icon', lambda: None)
    fake_pyi = mock.MagicMock()
    with mock.patch.dict(sys.modules, {'PyInstaller': mock.MagicMock(__main__=fake_pyi),
                                       'PyInstaller.__main__': fake_pyi}):
        try:
            B.main()
        except OSError:
            pass
    assert os.path.exists(os.path.join(app, 'daten', 'spiel', 'items.json'))
    fake_pyi.run.assert_not_called()


def test_no_build_while_exe_runs(monkeypatch):
    monkeypatch.setattr(B.sys, 'platform', 'win32')
    monkeypatch.setattr(B, 'exe_running', lambda: True)
    saved = mock.MagicMock()
    monkeypatch.setattr(B, 'save_user_files', saved)
    fake_pyi = mock.MagicMock()
    with mock.patch.dict(sys.modules, {'PyInstaller': mock.MagicMock(__main__=fake_pyi),
                                       'PyInstaller.__main__': fake_pyi}):
        assert B.main() == 2
    saved.assert_not_called()


def test_exe_running_reads_tasklist():
    out = mock.Mock(stdout='RucksackRechner.exe   27724 Console   1   382.568 K\n')
    with mock.patch.object(B.subprocess, 'run', return_value=out):
        assert B.exe_running() is True
    with mock.patch.object(B.subprocess, 'run', return_value=mock.Mock(stdout='INFO: Keine Aufgaben\n')):
        assert B.exe_running() is False


def test_exe_running_survives_missing_output():
    with mock.patch.object(B.subprocess, 'run', return_value=mock.Mock(stdout=None)):
        assert B.exe_running() is False
