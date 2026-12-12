"""Gemeinsame Test-Einstellungen.

Die meisten Tests brauchen die Spieldaten, die der Rechner beim ersten Start aus der eigenen Spielinstallation
ausliest (daten/spiel/). Sie liegen nie im Repository; fehlen sie, laufen nur die Tests, die ohne sie auskommen.
"""
import os

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GAME_DATA = os.path.join(ROOT, 'daten', 'spiel', 'items.json')
OHNE_SPIEL = frozenset((
    'test_auto.py', 'test_capture_window.py', 'test_detect_numeric.py', 'test_hotkey.py', 'test_make_package.py',
    'test_spieldaten.py', 'test_spielort.py', 'test_build_exe.py', 'test_diagnose.py', 'test_runlog.py', 'test_phase.py', 'test_update.py', 'test_plan_dom.py', 'test_stash.py', 'test_sweep_bp_slots.py', 'test_sweep_register.py',
))


def _have_game_data() -> bool:
    return os.path.exists(GAME_DATA)


def pytest_ignore_collect(collection_path, config):
    name = collection_path.name
    if _have_game_data() or not (name.startswith('test_') and name.endswith('.py')):
        return None
    return name not in OHNE_SPIEL


def pytest_report_header(config):
    if _have_game_data():
        return None
    return ('Spieldaten fehlen (daten/spiel/): nur Tests ohne Spieldaten laufen. '
            'Einmal den Rechner starten, dann liest er sie aus der Spielinstallation aus.')


@pytest.fixture(autouse=True)
def _werkbank_unbegrenzt(monkeypatch):
    """Aeltere Tests pruefen die Leiter ohne Grundstufen-Grenze; Tests der Grundstufe setzen BASIS_MAX selbst."""
    if not _have_game_data():
        return
    from rechner import upgrade as UP
    monkeypatch.setattr(UP, 'BASIS_MAX', None)
