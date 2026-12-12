"""Laufzeit-Kennung: SHA-256 ueber alle nicht patchbaren Programmdateien (Exe, DLLs, Bibliotheken, rechner/bin).

Ein Patch tauscht nur rechner/ (ohne bin). Braucht er eine andere Laufzeit (neue Bibliothek, anderes Python), passt
die Kennung nicht und der Starter verlangt das Voll-ZIP (Gegenpruefung A5). Berechnet beim Bau (build_exe.py) und
beim Patch-Bau (make_patch.py) mit derselben Funktion.
"""
from __future__ import annotations

import hashlib
import os

SKIP_TOP = {'daten', 'logs', 'analyse', 'update', 'runtime.json', 'rechner.neu', 'CHANGELOG.md'}


def included(rel: str) -> bool:
    """Gehoert die Datei (Pfad relativ zum Programmordner, mit /) zur Laufzeit?"""
    parts = rel.split('/')
    if parts[0] in SKIP_TOP or '__pycache__' in parts or rel.endswith('.pyc'):
        return False
    return parts[0] != 'rechner' or rel.startswith('rechner/bin/')


def compute(app_dir: str) -> str:
    rels = []
    for dirpath, _dirs, filenames in os.walk(app_dir):
        for name in filenames:
            rel = os.path.relpath(os.path.join(dirpath, name), app_dir).replace(os.sep, '/')
            if included(rel):
                rels.append(rel)
    h = hashlib.sha256()
    for rel in sorted(rels):
        with open(os.path.join(app_dir, *rel.split('/')), 'rb') as f:
            h.update(f'{rel}\0{hashlib.sha256(f.read()).hexdigest()}\n'.encode('utf-8'))
    return h.hexdigest()
