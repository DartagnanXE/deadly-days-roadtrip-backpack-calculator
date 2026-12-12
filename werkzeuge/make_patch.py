"""Signierten Patch fuer das Update per Knopfdruck bauen (beim Herausgeber, nach build_exe.py).

Aufruf (WSL oder Windows-Python mit `cryptography`, aus rechner/):  python3 werkzeuge/make_patch.py
Liest dist/RucksackRechner (runtime.json, an die Exe gebunden) und werkzeuge/laufzeit_release.json (Laufzeit des
ausgelieferten Voll-ZIPs; muss gleich sein, sonst kann niemand den Patch einspielen), schreibt nach dist/patch/:
  manifest.json  Zielzustand von rechner/ (ohne bin): Pfad, SHA-256, Groesse; Version, Seriennummer, Laufzeit-Kennung
  manifest.sig   Ed25519-Signatur mit dem aktiven Schluessel (~/.config/rucksack-rechner/signatur_aktiv.pem)
  patch.zip      alle Dateien aus manifest.json
  RucksackRechner_patch_<version>.zip   die drei zusammen („Patch aus Datei“ ohne Internet)
Der private Schluessel verlaesst den Rechner des Herausgebers nie.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
import sys
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP = os.path.join(ROOT, 'dist', 'RucksackRechner')
OUT = os.path.join(ROOT, 'dist', 'patch')
SERIAL_FILE = os.path.join(ROOT, 'werkzeuge', 'patch_serial.txt')
KEY_DIR = os.path.expanduser(os.environ.get('RR_KEY_DIR', '~/.config/rucksack-rechner'))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'werkzeuge'))

import patch_basis as PB  # noqa: E402
from starter import verify as V  # noqa: E402


def collect(app: str) -> list[dict]:
    files = []
    base = os.path.join(app, 'rechner')
    for dirpath, dirnames, filenames in os.walk(base):
        dirnames[:] = sorted(d for d in dirnames if d not in ('__pycache__', 'bin'))
        for name in sorted(filenames):
            if name.endswith('.pyc'):
                continue
            full = os.path.join(dirpath, name)
            rel = os.path.relpath(full, app).replace(os.sep, '/')
            if not V.PATH_RE.match(rel):
                raise SystemExit(f'Datei passt nicht ins Patch-Schema: {rel}')
            with open(full, 'rb') as f:
                data = f.read()
            files.append(dict(path=rel, sha256=hashlib.sha256(data).hexdigest(), size=len(data)))
    return files


def release_runtime(release: dict | None = None, now: dict | None = None) -> str:
    """Kennung dieses Baus (an seine Exe gebunden). Weicht sie von der des ausgelieferten Voll-ZIPs ab, koennte
    niemand den Patch einspielen: dann verweigern und die Unterschiede nennen (Voll-ZIP noetig)."""
    now = now if now is not None else PB.load_build(APP)
    release = release if release is not None else PB.read_release()
    if not release:
        raise SystemExit('Kein ausgeliefertes Voll-ZIP erfasst (werkzeuge/laufzeit_release.json): erst make_package.py')
    if release['runtime'] != now['runtime']:
        diff = PB.differences(release['fingerprint'], now['fingerprint']) or ['Kennung verschieden']
        raise SystemExit('Laufzeit weicht vom ausgelieferten Voll-ZIP ab – Voll-ZIP nötig, kein Patch:\n  '
                         + '\n  '.join(diff[:20]))
    return now['runtime']


def main() -> int:
    from cryptography.hazmat.primitives import serialization as ser
    with open(os.path.join(APP, 'rechner', '__init__.py'), encoding='utf-8') as f:
        version = re.search(r"__version__\s*=\s*'([0-9.]+)'", f.read()).group(1)
    runtime = release_runtime()
    serial = int(open(SERIAL_FILE).read().strip() or 0) + 1 if os.path.exists(SERIAL_FILE) else 1
    files = collect(APP)
    manifest = dict(product=V.PRODUCT, version=version, serial=serial, runtime=runtime, key_id='aktiv', files=files)
    mb = json.dumps(manifest, ensure_ascii=False, indent=1, sort_keys=True).encode('utf-8')
    with open(os.path.join(KEY_DIR, 'signatur_aktiv.pem'), 'rb') as f:
        key = ser.load_pem_private_key(f.read(), os.environ.get('RR_SIGN_PASS', '').encode() or None)
    sig = key.sign(mb)
    V.load(mb, sig)                                      # Gegenprobe mit dem eingebauten oeffentlichen Schluessel
    os.makedirs(OUT, exist_ok=True)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as z:
        for f in files:
            z.write(os.path.join(APP, *f['path'].split('/')), f['path'])
    parts = {'manifest.json': mb, 'manifest.sig': sig, 'patch.zip': buf.getvalue()}
    for name, data in parts.items():
        with open(os.path.join(OUT, name), 'wb') as f:
            f.write(data)
    bundle = os.path.join(OUT, f'RucksackRechner_patch_{version}.zip')
    with zipfile.ZipFile(bundle, 'w', zipfile.ZIP_STORED) as z:
        for name, data in parts.items():
            z.writestr(name, data)
    with open(SERIAL_FILE, 'w') as f:
        f.write(str(serial))
    print(f'Patch {version} (Serie {serial}): {len(files)} Dateien, patch.zip {len(buf.getvalue()) // 1024} KB -> {OUT}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
