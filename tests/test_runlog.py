"""Lauf-Protokoll: nur die letzten 3 F9-Laeufe, lesbar auf Deutsch."""
import logging
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from rechner import runlog as RL  # noqa: E402


def test_keeps_last_three(tmp_path):
    p = str(tmp_path / 'logs' / 'letzte_laeufe.txt')
    for n in range(5):
        RL.write(p, f'Lauf {n}')
    assert RL.read_runs(p) == ['Lauf 4', 'Lauf 3', 'Lauf 2']


def test_actions_become_sentences(tmp_path):
    p = str(tmp_path / 'l.txt')
    h = RL.RunLog(p, 'Automatisch')
    log = logging.getLogger('rechner.build')
    log.addHandler(h)
    log.setLevel(logging.INFO)
    try:
        log.info("Aktion 1/2: {'op': 'sell', 'id': 'Pistol', 'r': 'Rare'}")
        log.warning('Aktion 2 uebersprungen (nicht gefunden)')
        logging.getLogger('rechner.optimizer').info('fremd')
    finally:
        log.removeHandler(h)
    h.finish('fertig, 2 Aktionen')
    text = RL.read_runs(p)[0]
    assert 'Modus: Automatisch' in text and '1/2 verkauft:' in text and '! Aktion 2 uebersprungen' in text
    assert 'fremd' not in text and text.endswith('Ergebnis: fertig, 2 Aktionen')
