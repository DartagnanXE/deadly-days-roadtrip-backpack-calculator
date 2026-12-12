"""Erzeugt werkzeuge/paket/DRITTANBIETER.txt: Lizenzen der in der Exe gebuendelten Fremdbibliotheken.

Aufruf (Windows-Python, aus rechner/):  C:\\Python313\\python.exe werkzeuge\\make_notices.py
Quelle: die installierten Pakete (importlib.metadata) – dieselben, die PyInstaller einpackt."""
from __future__ import annotations

import importlib.metadata as md
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, 'werkzeuge', 'paket', 'DRITTANBIETER.txt')
PACKAGES = ('pywebview', 'numpy', 'pillow', 'mss', 'pythonnet', 'clr_loader', 'proxy_tools', 'bottle', 'cffi',
            'pycparser', 'typing_extensions', 'pywin32', 'pyinstaller')
HEAD = ('Rucksack-Rechner – Lizenzen der mitgelieferten Fremdsoftware\r\n'
        'Die Exe enthaelt Python und die unten genannten Bibliotheken. Jede steht unter ihrer eigenen Lizenz.\r\n'
        'PyInstaller: GPL mit Ausnahme fuer erzeugte Programme (Bootloader), siehe unten.\r\n\r\n')


def license_texts(dist) -> list[str]:
    out = []
    for f in dist.files or []:
        name = str(f).upper()
        if ('LICEN' in name or 'COPYING' in name or 'NOTICE' in name) and not name.endswith(('.PY', '.PYC')):
            try:
                out.append(f'--- {f} ---\r\n' + open(f.locate(), encoding='utf-8', errors='replace').read().replace('\n', '\r\n'))
            except (OSError, ValueError):
                continue
    return out


OOZ_NOTICE = ('=== ooz (Kraken-Entpacker) – GPL-3.0-or-later ===\r\n'
              'Copyright (C) 2016, Powzix. https://github.com/powzix/ooz (Commit 0503806).\r\n'
              'Als rechner\\bin\\ooz.dll mitgeliefert; Quelltext, Änderungen und Lizenztext in Quelltext\\ooz '
              '(COPYING = GNU GPL v3, siehe auch LIZENZ.txt).\r\n\r\n')


def main() -> int:
    parts = [HEAD, f'=== Python {sys.version.split()[0]} (PSF License) ===\r\n']
    lic = os.path.join(sys.base_prefix, 'LICENSE.txt')
    if os.path.exists(lic):
        parts.append(open(lic, encoding='utf-8', errors='replace').read().replace('\n', '\r\n') + '\r\n')
    found = {d.metadata['Name'].lower(): d for d in md.distributions() if d.metadata.get('Name')}
    for name in PACKAGES:
        d = found.get(name)
        if d is None:
            parts.append(f'=== {name}: nicht installiert ===\r\n\r\n')
            continue
        meta = d.metadata.get('License-Expression') or (d.metadata.get('License') or '').splitlines()[0:1]
        parts.append(f'=== {d.metadata["Name"]} {d.version} – {meta if isinstance(meta, str) else " ".join(meta)} ===\r\n')
        texts = license_texts(d)
        parts.append('\r\n'.join(texts) if texts else '(kein Lizenztext im Paket; siehe Paketseite)\r\n')
        parts.append('\r\n')
    parts.append(OOZ_NOTICE)
    with open(OUT, 'w', encoding='utf-8-sig', newline='') as f:
        f.write(''.join(parts))
    print(OUT, os.path.getsize(OUT))
    return 0


if __name__ == '__main__':
    sys.exit(main())
