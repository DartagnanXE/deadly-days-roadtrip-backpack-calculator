"""Gemeinsame Ausnahme der Spieldaten-Auslese."""


class SpieldatenFehler(Exception):
    """Spieldateien fehlen, sind unbekannt aufgebaut oder lassen sich nicht lesen (Meldung auf Deutsch)."""
