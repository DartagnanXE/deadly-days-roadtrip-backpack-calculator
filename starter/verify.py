"""Pruefung eines Update-Manifests: Signatur (Ed25519, Bibliothek `cryptography`), Form, Pfade, Version.

Alles, was hier nicht passt, fuehrt zu UpdateError mit deutschem Klartext. Nichts wird ausgefuehrt.
"""
from __future__ import annotations

import json
import re

from .keys import PUBLIC_KEYS

PRODUCT = 'rucksack-rechner'
PATH_RE = re.compile(r'^rechner/(?:[A-Za-z0-9_\-]+/)*[A-Za-z0-9_\-]+\.(?:py|html|md|json)$')
FORBIDDEN_DIRS = ('rechner/bin/', 'rechner/__pycache__/')
MAX_FILES, MAX_FILE = 400, 8 * 1024 * 1024
VERSION_RE = re.compile(r'^(\d+)\.(\d+)\.(\d+)$')
SHA_RE = re.compile(r'^[0-9a-f]{64}$')


class UpdateError(Exception):
    """Update abgelehnt (Klartext fuer die Oberflaeche)."""


def version_tuple(v: str) -> tuple[int, int, int]:
    m = VERSION_RE.match(v or '')
    if not m:
        raise UpdateError(f'Ungültige Versionsangabe: {v!r}')
    return tuple(int(x) for x in m.groups())


def _weak(key: bytes) -> bool:
    """Schluessel kleiner Ordnung (z. B. Nullbytes, Identitaet) sind nie gueltig (Zweitmeinung F11)."""
    return len(key) != 32 or key in (bytes(32), b'\x01' + bytes(31)) or len(set(key)) < 4


def check_signature(manifest_bytes: bytes, sig_bytes: bytes, keys: dict | None = None) -> str:
    """Gibt die Schluessel-Rolle zurueck, deren Signatur passt; sonst UpdateError."""
    try:
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    except ImportError as e:
        raise UpdateError('Signaturprüfung nicht verfügbar (Baustein „cryptography“ fehlt) – Update nicht möglich') from e
    if not isinstance(sig_bytes, bytes) or len(sig_bytes) != 64:
        raise UpdateError('Signatur hat die falsche Länge')
    for role, key in (keys or PUBLIC_KEYS).items():
        if _weak(key):
            continue
        try:
            Ed25519PublicKey.from_public_bytes(key).verify(sig_bytes, manifest_bytes)
            return role
        except InvalidSignature:
            continue
    raise UpdateError('Signatur ungültig – das Update stammt nicht vom Herausgeber und wird verworfen')


def parse_manifest(manifest_bytes: bytes, role: str) -> dict:
    try:
        m = json.loads(manifest_bytes.decode('utf-8'))
    except (UnicodeDecodeError, ValueError) as e:
        raise UpdateError('Manifest ist kein gültiges JSON') from e
    if not isinstance(m, dict) or m.get('product') != PRODUCT:
        raise UpdateError('Manifest gehört nicht zum Rucksack-Rechner')
    version_tuple(m.get('version'))
    if not isinstance(m.get('serial'), int) or m['serial'] < 1:
        raise UpdateError('Manifest ohne gültige Seriennummer')
    if not isinstance(m.get('runtime'), str) or not SHA_RE.match(m['runtime']):
        raise UpdateError('Manifest ohne gültige Laufzeit-Kennung')
    if m.get('key_id') != role:
        raise UpdateError('Manifest nennt einen anderen Schlüssel als den, der signiert hat')
    if 'aktiv' in (m.get('revoke') or []) and role != 'notfall':
        raise UpdateError('Nur der Notfallschlüssel darf den aktiven Schlüssel sperren')
    files = m.get('files')
    if not isinstance(files, list) or not files or len(files) > MAX_FILES:
        raise UpdateError('Manifest ohne gültige Dateiliste')
    seen = set()
    for f in files:
        if not isinstance(f, dict):
            raise UpdateError('Dateieintrag ungültig')
        p, h, n = f.get('path'), f.get('sha256'), f.get('size')
        if not isinstance(p, str) or not PATH_RE.match(p) or p.startswith(FORBIDDEN_DIRS) or '..' in p:
            raise UpdateError(f'Unerlaubter Dateipfad im Update: {p!r}')
        if p.lower() in seen:
            raise UpdateError(f'Datei doppelt im Update: {p}')
        seen.add(p.lower())
        if not isinstance(h, str) or not SHA_RE.match(h) or not isinstance(n, int) or not 0 <= n <= MAX_FILE:
            raise UpdateError(f'Prüfsumme oder Größe ungültig: {p}')
    if 'rechner/__init__.py' not in seen or 'rechner/app.py' not in seen:
        raise UpdateError('Update unvollständig (Kerndateien fehlen)')
    return m


def load(manifest_bytes: bytes, sig_bytes: bytes, keys: dict | None = None) -> dict:
    """Signatur pruefen, dann Form; gibt das Manifest zurueck."""
    role = check_signature(manifest_bytes, sig_bytes, keys)
    return parse_manifest(manifest_bytes, role)
