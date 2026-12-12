"""Zugriff auf die Pakete unter DDSurvivors/Content eines IoStore-Containers ueber inhaltsrelative Pfade."""
from .fehler import SpieldatenFehler
from .zen import Zen

CONTENT_PREFIX = 'DDSurvivors/Content/'


def content_relative(path):
    """'../../../DDSurvivors/Content/Inventory/x.uasset' -> 'Inventory/x.uasset' (sonst None)."""
    p = path
    while p.startswith('../'):
        p = p[3:]
    return p[len(CONTENT_PREFIX):] if p.startswith(CONTENT_PREFIX) else None


class Content:
    """Pakete nach inhaltsrelativem Pfad; Zen-Objekte werden zwischengespeichert."""

    def __init__(self, store):
        self.store = store
        self.entries = {}
        self.full_paths = {}
        for full, entry in store.paths.items():
            rel = content_relative(full)
            if rel is not None:
                self.entries[rel] = entry
                self.full_paths[rel] = full
        self._zen = {}

    def list(self, prefixes, suffix='.uasset'):
        """Sortierte Pfade, die mit einem der Praefixe beginnen und auf suffix enden."""
        return sorted(p for p in self.entries if p.startswith(prefixes) and p.endswith(suffix))

    def exists(self, rel):
        return rel in self.entries

    def package(self, rel):
        """Zen-Paket zum Pfad; SpieldatenFehler, wenn es fehlt oder unlesbar ist."""
        z = self._zen.get(rel)
        if z is None:
            entry = self.entries.get(rel)
            if entry is None:
                raise SpieldatenFehler(f'Paket fehlt in den Spieldateien: {rel}')
            z = Zen(self.store.read_chunk(entry), rel)
            self._zen[rel] = z
        return z
