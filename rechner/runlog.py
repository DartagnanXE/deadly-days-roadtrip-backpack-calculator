"""Lauf-Protokoll: die letzten RUNS F9-Laeufe als kleine Textdatei (logs/letzte_laeufe.txt), neuester oben.

Sammelt waehrend eines Laufs die Log-Meldungen von rechner.build und rechner.server (Aktionen, Uebersprungenes,
Ergebnis) ueber einen Logging-Handler und schreibt sie am Ende lesbar auf Deutsch. Aeltere Laeufe fallen heraus.
"""
from __future__ import annotations

import ast
import logging
import os
import re
import time

RUNS = 3
SEP = '=' * 60
MAX_LINES = 400                     # je Lauf hoechstens so viele Zeilen (Datei bleibt klein)
ACTION = re.compile(r'Aktion (\d+)/(\d+): (\{.*\})$')


def _name(item_id) -> str:
    try:
        from . import model as M
        return M.item_name(item_id)
    except Exception:  # Protokoll darf nie stoeren: dann die ID
        return str(item_id)


def action_text(a: dict) -> str:
    """Eine F9-Aktion als kurzer deutscher Satz."""
    op, n, r = a.get('op'), _name(a.get('id')), a.get('r')
    rr = f' ({r})' if r else ''
    cells = ' '.join(a.get('cells') or [])
    return {
        'sell': f'verkauft: {n}{rr}',
        'merge': f'aufgewertet: {n}{rr}',
        'to_lager': f'ins Lager: {n}' + (f' (von {cells})' if cells else ''),
        'place': f'eingesetzt: {n}{rr} auf {cells}',
        'move_bag': f'verschoben: {n}{rr} nach {cells}',
        'expansion': f'Erweiterung angebaut: {n} auf {cells}',
        'repair': f'repariert: {n}{rr}',
    }.get(op, f'{op}: {n}{rr} {cells}'.strip())


class RunLog(logging.Handler):
    """Waehrend eines F9-Laufs am Logger 'rechner' haengen; finish() schreibt die Datei."""

    def __init__(self, path: str, mode: str):
        super().__init__(logging.INFO)
        self.path = path
        self.lines = [f'F9-Lauf {time.strftime("%d.%m.%Y %H:%M:%S")} · Modus: {mode}']

    def emit(self, record):
        if len(self.lines) >= MAX_LINES or record.name not in ('rechner.build', 'rechner.server'):
            return
        try:
            msg = record.getMessage()
            m = ACTION.search(msg)
            if m:
                text = f'  {m.group(1)}/{m.group(2)} ' + action_text(ast.literal_eval(m.group(3)))
            elif record.levelno >= logging.WARNING or msg.startswith(('F9', 'Aufwerten', 'F8-Durchlauf')):
                text = ('  ! ' if record.levelno >= logging.WARNING else '  ') + msg
            else:
                return
            self.lines.append(f'{time.strftime("%H:%M:%S", time.localtime(record.created))} {text}')
        except Exception:  # Protokoll darf den Lauf nie stoeren
            return

    def finish(self, summary: str = ''):
        if summary:
            self.lines.append(f'Ergebnis: {summary}')
        try:
            write(self.path, '\n'.join(self.lines))
        except (OSError, ValueError) as e:
            logging.getLogger('rechner.runlog').warning('Lauf-Protokoll nicht schreibbar: %s', e)


def read_runs(path: str) -> list[str]:
    try:
        with open(path, encoding='utf-8', errors='replace') as f:
            text = f.read()
    except OSError:
        return []
    return [r.strip() for r in text.split(SEP) if r.strip()]


def write(path: str, run: str):
    """Neuen Lauf oben einfuegen, nur die letzten RUNS behalten."""
    runs = [run] + read_runs(path)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        f.write(f'\n{SEP}\n'.join(runs[:RUNS]) + '\n')
    os.replace(tmp, path)
