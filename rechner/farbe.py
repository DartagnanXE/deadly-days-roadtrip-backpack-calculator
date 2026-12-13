"""Helligkeit des Spielbilds auf die Referenz bringen.

Alle Farbschwellen der Erkennung sind an Bildern mit einer Helligkeitseinstellung gemessen. Live 13.12.2026 (Kollege,
2560x1440): dunkler eingestelltes Spiel, Schild (47,47,62) statt (55,55,70) -> Lagerkopf „nicht lesbar“, 0 Items. Die
Abweichung ist eine Gammakurve (Restfehler gemessen <= 1,5 Stufen). Bestimmt wird sie an den vier flaechigen Farben
des Lagerkopfs (Schild und Bretter), die auf jedem Inventarbild an derselben Stelle liegen.
"""
from __future__ import annotations

import numpy as np

HEAD_COLORS = np.array([(55, 55, 70), (168, 144, 115), (140, 117, 99), (180, 164, 134)], dtype=np.float32)
HEAD_AREA = (20 / 1920, 5 / 1080, 380 / 1920, 90 / 1080)      # Lagerkopf (Anteil des 16:9-Bilds)
MATCH = 3.0                                                   # groesste Kanalabweichung „ist diese Farbe“
MIN_SHARE = 0.6                                               # gemessen: 0,94-0,95 auf Inventarbildern
MIN_EACH = 0.08                                               # jede der vier Farben muss vorkommen (gemessen >= 0,20)
GAMMAS = np.round(np.arange(0.60, 1.661, 0.004), 3)


def lut(gamma: float) -> np.ndarray:
    return np.round(255 * (np.arange(256) / 255) ** gamma).astype(np.uint8)


def _shares(colors: np.ndarray, weight: np.ndarray) -> np.ndarray:
    """Anteil der Pixel je Referenzfarbe."""
    near = np.abs(colors[:, None, :].astype(np.float32) - HEAD_COLORS[None]).max(axis=-1) <= MATCH
    return (near * weight[:, None]).sum(axis=0)


def estimate(arr: np.ndarray) -> float | None:
    """Gamma, das den Lagerkopf auf die Referenzfarben bringt. 1.0 = passt schon; None = kein Lagerkopf im Bild."""
    h, w = arr.shape[:2]
    x0, y0, x1, y1 = HEAD_AREA
    px = arr[int(y0 * h):int(y1 * h), int(x0 * w):int(x1 * w), :3].reshape(-1, 3).astype(np.uint32)
    if not len(px):
        return None
    code, count = np.unique(px[:, 0] << 16 | px[:, 1] << 8 | px[:, 2], return_counts=True)
    top = np.argsort(-count)[:48]                             # flaechige Farben genuegen
    colors = np.stack([code[top] >> 16, code[top] >> 8 & 255, code[top] & 255], axis=-1)
    weight = count[top] / len(px)

    def good(s):
        return s.sum() >= MIN_SHARE and s.min() >= MIN_EACH
    if good(_shares(colors, weight)):
        return 1.0                                            # Referenz-Helligkeit: Bild bleibt unveraendert
    best, best_err = None, None
    for g in GAMMAS:
        mapped = 255 * (colors / 255) ** g
        if not good(_shares(mapped, weight)):
            continue
        dist = np.abs(mapped[:, None, :] - HEAD_COLORS[None]).max(axis=-1).min(axis=1)
        err = float((np.minimum(dist, MATCH) * weight).sum())
        if best_err is None or err < best_err:
            best, best_err = float(g), err
    return best


class Ausgleich:
    """Merkt sich das zuletzt bestimmte Gamma: verdeckt ein Item am Zeiger den Kopf, gilt der alte Wert weiter."""

    def __init__(self):
        self.gamma = 1.0

    def apply(self, arr: np.ndarray, crop: tuple[int, int, int, int]) -> np.ndarray:
        """arr: Aufnahme; crop: 16:9-Ausschnitt (x, y, Breite, Hoehe). Bei Gamma 1 dasselbe Array."""
        x, y, w, h = crop
        g = estimate(arr[y:y + h, x:x + w])
        if g is not None:
            self.gamma = g
        return arr if self.gamma == 1.0 else lut(self.gamma)[arr]
