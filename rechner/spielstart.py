"""Sorgt beim App-Start dafür, dass die Spieldaten (daten/spiel/) zur Spielinstallation des Spielers passen.

Ablauf: Spiel finden (rechner/spielort.py) -> Fingerabdruck der Spieldateien mit dem gespeicherten vergleichen
-> fehlt der Datensatz oder hat sich das Spiel geändert, neu auslesen (rechner/spieldaten). Die Spieldateien werden
nur gelesen. Schlägt das Auslesen fehl, bleibt ein vorhandener alter Datensatz in Gebrauch.

Muss vor dem ersten Import von rechner.model laufen, weil model die Daten beim Import lädt."""
from __future__ import annotations

import importlib
import json
import logging
import os
import sys
from dataclasses import dataclass

from . import spielort

LOG = logging.getLogger('rechner.spielstart')
SOURCE_FILE = 'quelle.json'
REQUIRED = ('items.json', 'data.json', 'fd_values.json', 'weapons.json', 'selectors.json',
            os.path.join('icons', 'index.json'))
NOT_FOUND_TEXT = ('Deadly Days: Roadtrip wurde auf diesem PC nicht gefunden.\n\n'
                  'Der Rucksack-Rechner liest Item-Daten und -Bilder aus deiner eigenen Spielinstallation. '
                  'Bitte wähle im nächsten Fenster den Ordner „Deadly Days Roadtrip“ aus '
                  '(in Steam: Rechtsklick auf das Spiel > Verwalten > Lokale Dateien durchsuchen).')


@dataclass(frozen=True)
class Result:
    ok: bool               # True: daten/spiel/ ist vollständig und benutzbar
    action: str            # 'aktuell' | 'ausgelesen' | 'alt behalten' | 'fehlt'
    game_root: str | None
    message: str


def dataset_complete(game_dir: str) -> bool:
    return all(os.path.isfile(os.path.join(game_dir, n)) for n in REQUIRED)


def stored_fingerprint(game_dir: str):
    """Fingerabdruck vom letzten Auslesen (quelle.json enthält genau fingerprint(game_root)) oder None."""
    try:
        with open(os.path.join(game_dir, SOURCE_FILE), encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _message_box(text: str, title: str = 'Rucksack-Rechner', error: bool = False) -> None:
    if sys.platform != 'win32':
        LOG.warning('%s: %s', title, text)
        return
    import ctypes
    ctypes.windll.user32.MessageBoxW(None, text, title, 0x10 if error else 0x40)


def locate(data_dir: str, ask: bool) -> tuple[str | None, str]:
    """Spielordner suchen; ohne Fund und mit ask einmal den Ordnerdialog zeigen. Fund wird gemerkt."""
    path_file = os.path.join(data_dir, 'spielort.json')
    root, source = spielort.find(path_file)
    if root is None and ask:
        _message_box(NOT_FOUND_TEXT)
        root, source = spielort.ask_folder(), 'ausgewählt'
    if root is not None and source != 'gemerkt':
        spielort.save(path_file, root, source)
    return root, source


def ensure(data_dir: str, game_dir: str, ask: bool = True, progress=None) -> Result:
    """Datensatz prüfen und bei Bedarf auslesen. Wirft nicht; das Ergebnis sagt, ob die App starten kann."""
    have = dataset_complete(game_dir)
    root, source = locate(data_dir, ask=ask and not have)
    if root is None:
        if have:
            return Result(True, 'alt behalten', None, 'Spiel nicht gefunden, vorhandene Spieldaten werden benutzt.')
        return Result(False, 'fehlt', None, 'Spiel nicht gefunden.')
    try:
        SD = importlib.import_module('rechner.spieldaten.extract')
        fp = SD.fingerprint(root)
        if have and stored_fingerprint(game_dir) == fp:
            return Result(True, 'aktuell', root, f'Spieldaten aktuell ({source}).')
        LOG.info('Spieldaten werden ausgelesen aus %s (%s)', root, 'Spiel geändert' if have else 'erster Start')
        info = SD.extract(root, game_dir, progress=progress)
        LOG.info('Spieldaten ausgelesen: %s', info)
        return Result(True, 'ausgelesen', root, 'Spieldaten aus dem Spiel ausgelesen.')
    except Exception as exc:  # noqa: BLE001 - jeder Fehler beim Auslesen darf den Start mit alten Daten nicht verhindern
        LOG.exception('Auslesen der Spieldaten fehlgeschlagen')
        if have:
            return Result(True, 'alt behalten', root, f'Auslesen fehlgeschlagen ({exc}); alte Spieldaten bleiben.')
        return Result(False, 'fehlt', root, f'Auslesen fehlgeschlagen: {exc}')


def fail_text(res: Result) -> str:
    """Meldung für den Fall, dass die App ohne Spieldaten nicht starten kann."""
    if res.game_root is None:
        return ('Ohne Spielinstallation kann der Rucksack-Rechner nicht starten.\n\n'
                'Bitte Deadly Days: Roadtrip über Steam installieren und den Rechner neu starten.')
    return ('Die Item-Daten konnten nicht aus dem Spiel gelesen werden.\n\n'
            f'{res.message}\n\nDetails stehen in logs\\rechner.log.')
