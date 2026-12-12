"""Spielphase erkennen: Umbauen geht nur im Bus zwischen den Phasen, nicht mitten im Spiel.

Mitten im Spiel (z. B. „Nimm 1 von 3 Items“) steht zwischen Lager und Rucksack ein roter Belohnungs-Kasten,
der Lagerkopf zeigt nur „LAGER“ ohne Zahl und das Spiel sperrt Lager-Items. Gemessen live 12.12.2026
(1920x1080): Kastenfarbe (212, 116, 115) auf 12,1 % der Flaeche x = 21–40 % der Bildbreite, auf 75 Bus- und
Testbildern hoechstens 0,8 %.
"""
from __future__ import annotations

import logging

import numpy as np

REWARD = np.array([212, 116, 115], np.float32)   # roter Rahmen des Belohnungs-Kastens
REWARD_TOL = 24.0
REWARD_X, REWARD_Y = (0.21, 0.40), (0.01, 0.97)   # Anteil der Bildbreite/-hoehe zwischen Lager und Rucksack
REWARD_MIN = 0.05                                  # Anteil Kastenfarbe, ab dem die Belohnungs-Phase gilt
ST_LIVE = 'Spielphase läuft – Umbau nur zwischen den Phasen im Bus'


def reward_share(a: np.ndarray) -> float:
    h, w = a.shape[:2]
    s = a[int(REWARD_Y[0] * h):int(REWARD_Y[1] * h):2, int(REWARD_X[0] * w):int(REWARD_X[1] * w):2]
    if s.size == 0:
        return 0.0
    return float((np.sqrt(((s.astype(np.float32) - REWARD) ** 2).sum(axis=-1)) < REWARD_TOL).mean())


def live_phase(img) -> str | None:
    """Name der laufenden Spielphase oder None (Bus/Inventar oder unbekannt)."""
    from .detect_grid import to_array
    a = to_array(img)
    if reward_share(a) >= REWARD_MIN:
        return 'Belohnung wählen, Nimm 1 von 3 Items'
    return None


def no_inventory_reason(img) -> str:
    """Klartext, warum kein Inventar erkannt wurde: laufende Spielphase oder schlicht nicht sichtbar."""
    try:
        ph = live_phase(img) if img is not None else None
    except Exception:  # Phasenpruefung ist Zusatz: nie den Scan stoeren
        logging.getLogger('rechner.phase').exception('Phasenpruefung fehlgeschlagen')
        ph = None
    if ph:
        return (f'{ST_LIVE}: gerade „{ph}“. Der Rechner macht nichts. Erst wählen bzw. weiterspielen, '
                'dann im Bus F8.')
    return 'Inventar nicht sichtbar'
