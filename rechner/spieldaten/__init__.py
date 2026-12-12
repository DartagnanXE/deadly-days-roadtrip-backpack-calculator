"""Auslese des Item-Datensatzes aus der Spielinstallation von Deadly Days: Roadtrip (UE5 Pak/IoStore).

Einstieg: extract(game_root, out_dir, progress=None) und fingerprint(game_root) aus rechner.spieldaten.extract.
"""
from .fehler import SpieldatenFehler

__all__ = ['SpieldatenFehler']
