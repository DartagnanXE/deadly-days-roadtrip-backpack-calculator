"""Auto-Modus: alle INTERVAL Sekunden das Spielfenster sicher aufnehmen (autocap) und nur bei Aenderung erkennen.

Ablauf je Runde (alles im Speicher):
1. Aufnahme nur des Spielfensters, Fremdfenster geschwaerzt (autocap.capture). Kein Bild -> Runde vorbei.
2. Billiger Vergleich mit dem letzten Bild (verkleinert, Graustufen). Kaum Unterschied -> verwerfen.
3. Billige Vorpruefung "Inventar offen?" (Lagerholz links + Taschenbraun). Nein -> verwerfen.
4. Erkennung; ergibt sie nichts oder dasselbe wie zuletzt -> verwerfen.
5. Sonst: an den Server geben (Lager zusammensetzen, rechnen) und das Bild in SAVE_DIR ablegen,
   hoechstens KEEP_FILES Dateien (aelteste werden geloescht).
"""
from __future__ import annotations

import logging
import os
import sys
import threading
import time

import numpy as np

LOG = logging.getLogger('rechner.auto')
INTERVAL = 2.0              # s zwischen zwei Aufnahmen
DIFF_MIN = 1.5              # mittlere Grauwert-Aenderung (0-255) auf 240x135, ab der neu erkannt wird
KEEP_FILES = 30
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))     # rechner/ bzw. Exe-Ordner
# Exe: Bilder im Exe-Ordner (sonst landeten sie ausserhalb, z. B. Desktop\analyse); Quelltext: Projektordner
SAVE_DIR = os.path.join(_ROOT if getattr(sys, 'frozen', False) else os.path.dirname(_ROOT), 'analyse', 'auto')
WOOD = np.array([66, 49, 36], dtype=np.float32)
BAG = np.array([98, 69, 59], dtype=np.float32)
MIN_WOOD, MIN_BAG = 0.08, 0.01     # Anteile auf 240x135 (gemessen an 5 Inventarbildern: Holz 0,20-0,27, Braun 0,046-0,11)


def thumb(img) -> np.ndarray:
    return np.asarray(img.convert('RGB').resize((240, 135))).astype(np.float32)


BLOCK = (15, 20)            # Kacheln auf 240x135 (9 x 12 Bloecke), je etwa 2 x 2 Spielzellen
BLOCK_DIFF = 6.0            # mittlere Aenderung in EINEM Block: kleine lokale Aenderung (gedrehtes 1x1-Item ~8x8 px
                            # im Vorschaubild) faellt im Bildmittel unter DIFF_MIN


def changed(prev: np.ndarray | None, cur: np.ndarray) -> bool:
    """Neu erkennen, wenn sich das Bild im Mittel ODER in einem Block deutlich geaendert hat."""
    if prev is None:
        return True
    d = np.abs(prev.mean(axis=-1) - cur.mean(axis=-1))
    if float(d.mean()) >= DIFF_MIN:
        return True
    by, bx = BLOCK
    h, w = d.shape[0] // by * by, d.shape[1] // bx * bx
    blocks = d[:h, :w].reshape(h // by, by, w // bx, bx).mean(axis=(1, 3))
    return float(blocks.max()) >= BLOCK_DIFF


def inventory_open(small: np.ndarray) -> bool:
    """Grobe Vorpruefung auf dem verkleinerten Bild, damit beim normalen Spielen nichts erkannt wird."""
    left = small[:, :small.shape[1] // 4]
    wood = (np.abs(left - WOOD).sum(axis=-1) < 20).mean()
    bag = (np.abs(small - BAG).sum(axis=-1) < 20).mean()
    return bool(wood >= MIN_WOOD and bag >= MIN_BAG)


def save_rolling(img, save_dir: str = SAVE_DIR, keep: int = KEEP_FILES) -> str:
    """Bild ablegen und nur die neuesten `keep` Auto-Bilder behalten."""
    os.makedirs(save_dir, exist_ok=True)
    path = os.path.join(save_dir, time.strftime('scan_%Y%m%d_%H%M%S.png'))
    img.save(path)
    files = sorted(f for f in os.listdir(save_dir) if f.startswith('scan_') and f.endswith('.png'))
    for f in files[:-keep]:
        try:
            os.remove(os.path.join(save_dir, f))
        except OSError as e:
            LOG.warning('Altes Auto-Bild nicht geloescht: %s', e)
    return path


class AutoScanner:
    """Hintergrund-Thread. on_detect(result) -> True, wenn sich Feld oder Lager geaendert haben."""

    def __init__(self, capture, detect, on_detect, on_status, interval: float = INTERVAL, save: bool = True):
        self.capture, self.detect, self.on_detect, self.on_status = capture, detect, on_detect, on_status
        self.interval, self.save = interval, save
        self.enabled = threading.Event()
        self._quit = threading.Event()
        self._last = None
        self._thread = threading.Thread(target=self._loop, name='auto', daemon=True)

    def start(self, enabled: bool = True):
        if enabled:
            self.enabled.set()
        self._thread.start()

    def set_enabled(self, on: bool):
        (self.enabled.set if on else self.enabled.clear)()
        self._last = None

    def stop(self):
        self._quit.set()
        self.enabled.set()                                   # aus dem Warten holen
        self._thread.join(timeout=5)

    def _loop(self):
        while not self._quit.is_set():
            self.enabled.wait()
            if self._quit.is_set():
                return
            t0 = time.monotonic()
            try:
                self.step()
            except Exception:                                # eine kaputte Runde darf den Modus nicht beenden
                LOG.exception('Auto-Runde fehlgeschlagen')
            self._quit.wait(max(0.2, self.interval - (time.monotonic() - t0)))

    def step(self) -> str:
        """Eine Runde; Rueckgabe zum Testen: 'kein Bild', 'gleich', 'kein Inventar', 'nichts erkannt',
        'unveraendert' oder 'neu'."""
        img, why = self.capture()
        if img is None:
            self.on_status(f'Auto: {why}')
            return 'kein Bild'
        small = thumb(img)
        if not changed(self._last, small):
            return 'gleich'
        self._last = small
        if not inventory_open(small):
            self.on_status('Auto: Inventar nicht offen')
            return 'kein Inventar'
        res = self.detect(img)
        if res is None:
            return 'nichts erkannt'
        if not self.on_detect(res):
            return 'unveraendert'
        if self.save:
            save_rolling(img)
        return 'neu'
