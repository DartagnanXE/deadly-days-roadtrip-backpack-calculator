"""Update per Knopfdruck: nach neuer Version suchen, Patch laden, pruefen und fuer den Starter bereitlegen.

Netz nur auf Knopfdruck (nie automatisch): GitHub Releases ueber HTTPS, nur erlaubte Hosts, Groessen- und Zeitlimits.
Alternativ ganz ohne Netz: „Patch aus Datei“ (dieselbe Pruefung). Geprueft wird hier UND noch einmal im festen
Starter unmittelbar vor dem Tausch (starter.apply.check_ready); eingespielt wird nur beim Neustart.
"""
from __future__ import annotations

import hashlib
import io
import json
import logging
import os
import shutil
import ssl
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile

LOG = logging.getLogger('rechner.updater')
REPO = 'DartagnanXE/deadly-days-roadtrip-backpack-calculator'
API_LATEST = f'https://api.github.com/repos/{REPO}/releases/latest'
RELEASES_PAGE = f'https://github.com/{REPO}/releases/latest'
ALLOWED_HOSTS = {'api.github.com', 'github.com', 'objects.githubusercontent.com',
                 'release-assets.githubusercontent.com'}
ASSETS = ('manifest.json', 'manifest.sig', 'patch.zip')
ZIP_METHODS = (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)   # BZIP2/LZMA: Entpack-Speicher nicht vorab begrenzt
LIMITS = {'manifest.json': 512 * 1024, 'manifest.sig': 64, 'patch.zip': 24 * 1024 * 1024, 'api': 512 * 1024}
TIMEOUT = 20
RETRY_S = (1.0, 3.0)         # Verbindung abgebrochen (live 13.12.2026, kurz nach dem Hochladen): zwei weitere Versuche


class _Guard(urllib.request.HTTPRedirectHandler):
    """Weiterleitungen nur auf HTTPS und erlaubte Hosts."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _check_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _check_url(url: str):
    u = urllib.parse.urlsplit(url)
    if u.scheme != 'https' or (u.hostname or '') not in ALLOWED_HOSTS:
        raise UpdateCheckError(f'Unerwartete Adresse beim Update: {u.hostname or url}')


class UpdateCheckError(Exception):
    """Klartext fuer die Oberflaeche."""


def _fetch(url: str, limit: int) -> bytes:
    _check_url(url)
    opener = urllib.request.build_opener(_Guard(), urllib.request.HTTPSHandler(context=ssl.create_default_context()))
    req = urllib.request.Request(url, headers={'User-Agent': 'RucksackRechner-Updater',
                                               'Accept': 'application/octet-stream, application/vnd.github+json'})
    for pause in (*RETRY_S, None):
        try:
            with opener.open(req, timeout=TIMEOUT) as r:
                data = r.read(limit + 1)
                size = (getattr(r, 'headers', None) or {}).get('Content-Length')
            if size and size.isdigit() and len(data) < min(int(size), limit + 1):   # read(n) meldet das nicht selbst
                raise ConnectionError(f'nur {len(data)} von {size} Bytes erhalten')
            break
        except UpdateCheckError:
            raise
        except Exception as e:  # Netz, TLS, HTTP: verstaendlich melden
            if pause is None or isinstance(e, urllib.error.HTTPError):   # Antwort von GitHub (404, 403): nicht wiederholen
                raise UpdateCheckError(f'Keine Verbindung zu GitHub ({type(e).__name__}: {e})') from e
            LOG.info('GitHub: %s – neuer Versuch in %.0f s', e, pause)
            time.sleep(pause)
    if len(data) > limit:
        raise UpdateCheckError('Antwort zu groß – abgebrochen')
    return data


def app_root() -> str | None:
    """Programmordner der Exe; None im Quelltextbetrieb (dort kein Selbst-Update)."""
    return os.path.dirname(os.path.abspath(sys.executable)) if getattr(sys, 'frozen', False) else None


def _verify(manifest: bytes, sig: bytes) -> dict:
    from starter import verify as V                       # fester Teil der Exe
    try:
        return V.load(manifest, sig)
    except V.UpdateError as e:
        raise UpdateCheckError(str(e)) from e


def _newer(a: str, b: str) -> bool:
    from starter.verify import version_tuple
    return version_tuple(a) > version_tuple(b)


def check(current: str) -> dict:
    """Neueste Version bei GitHub erfragen (nur Metadaten, kein Code)."""
    data = json.loads(_fetch(API_LATEST, LIMITS['api']).decode('utf-8'))
    assets = {a.get('name'): a.get('browser_download_url') for a in data.get('assets') or [] if isinstance(a, dict)}
    tag = str(data.get('tag_name') or '').lstrip('v')
    out = dict(current=current, latest=tag, page=RELEASES_PAGE, patchable=all(n in assets for n in ASSETS))
    try:
        out['newer'] = _newer(tag, current)
    except Exception:  # unbekanntes Tag-Format: nicht anbieten
        out['newer'] = False
    out['_assets'] = assets
    return out


def stage(root: str, manifest: bytes, sig: bytes, patch: bytes, current: str) -> dict:
    """Pruefen und nach update/bereit/ legen (nur Dateien, die sich vom Bestand unterscheiden)."""
    from starter import apply as A
    m = _verify(manifest, sig)
    if not _newer(m['version'], current):
        raise UpdateCheckError(f'Version {m["version"]} ist nicht neuer als {current}')
    P = A.paths(root)
    if A.read_state(P).get('probation'):
        raise UpdateCheckError('Erst muss sich die gerade eingespielte Version bewähren (einmal normal starten)')
    if A.runtime_id(P) != m['runtime']:
        raise UpdateCheckError('Dieses Update braucht eine neue Grundversion: bitte das komplette ZIP laden')
    want = {f['path']: f for f in m['files']}
    os.makedirs(P['upd'], exist_ok=True)
    tmp = tempfile.mkdtemp(prefix='bereit.', dir=P['upd'])     # je Anfrage ein eigener Ordner
    changed = 0
    try:
        os.makedirs(os.path.join(tmp, 'files'))
        with zipfile.ZipFile(io.BytesIO(patch)) as z:
            for info in z.infolist():
                name = info.filename
                if info.is_dir():
                    continue
                if name not in want:
                    raise UpdateCheckError(f'Unerwartete Datei im Patch: {name}')
                if info.compress_type not in ZIP_METHODS:
                    raise UpdateCheckError(f'Unerwartete Kompression im Patch: {name}')
                f = want[name]
                if info.file_size != f['size']:
                    raise UpdateCheckError(f'Größe passt nicht: {name}')
                cur = os.path.join(root, *name.split('/'))
                if os.path.isfile(cur) and A.sha256_file(cur) == f['sha256']:
                    continue                                 # unveraendert: nicht neu ablegen
                data = z.read(info)
                if hashlib.sha256(data).hexdigest() != f['sha256']:
                    raise UpdateCheckError(f'Prüfsumme passt nicht: {name}')
                dst = os.path.join(tmp, 'files', *name.split('/'))
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                with open(dst, 'wb') as out:
                    out.write(data)
                changed += 1
        missing = [p for p in want if not os.path.isfile(os.path.join(tmp, 'files', *p.split('/')))
                   and not (os.path.isfile(os.path.join(root, *p.split('/')))
                            and A.sha256_file(os.path.join(root, *p.split('/'))) == want[p]['sha256'])]
        if missing:
            raise UpdateCheckError(f'Patch unvollständig: {missing[0]}')
        with open(os.path.join(tmp, 'manifest.json'), 'wb') as f:
            f.write(manifest)
        with open(os.path.join(tmp, 'manifest.sig'), 'wb') as f:
            f.write(sig)
        _publish(P, tmp)
    except (zipfile.BadZipFile, KeyError) as e:
        shutil.rmtree(tmp, ignore_errors=True)
        raise UpdateCheckError(f'Patch-Datei beschädigt: {e}') from e
    except Exception:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    LOG.info('Update %s bereitgelegt: %d geänderte Dateien', m['version'], changed)
    return dict(version=m['version'], changed=changed, total=len(want))


def _publish(P, tmp: str):
    """Neues Staging an die Stelle von bereit/: altes erst beiseite (Umbenennen), dann tauschen, dann loeschen.
    Scheitert der Tausch, kommt das alte zurueck; nie ein halb geloeschtes bereit/."""
    old = None
    if os.path.exists(P['ready']):
        old = tempfile.mkdtemp(prefix='bereit.alt.', dir=P['upd'])
        os.rmdir(old)
        os.replace(P['ready'], old)
    try:
        os.replace(tmp, P['ready'])
    except OSError:
        if old:
            os.replace(old, P['ready'])
        raise
    if old:
        shutil.rmtree(old, ignore_errors=True)


def download_and_stage(root: str, current: str) -> dict:
    info = check(current)
    if not info['newer']:
        raise UpdateCheckError(f'Kein neueres Update (installiert {current}, neueste {info["latest"]})')
    if not info['patchable']:
        raise UpdateCheckError('Für diese Version gibt es nur das komplette ZIP')
    parts = {n: _fetch(info['_assets'][n], LIMITS[n]) for n in ASSETS}
    return stage(root, parts['manifest.json'], parts['manifest.sig'], parts['patch.zip'], current)


def stage_from_file(root: str, blob: bytes, current: str) -> dict:
    """„Patch aus Datei“: eine ZIP mit manifest.json, manifest.sig und patch.zip (ohne Netz)."""
    try:
        with zipfile.ZipFile(io.BytesIO(blob)) as z:
            names = set(z.namelist())
            if not set(ASSETS) <= names:
                raise UpdateCheckError('Datei ist kein Rucksack-Rechner-Patch (manifest.json/manifest.sig/patch.zip fehlen)')
            parts = {}
            for n in ASSETS:                                 # dieselben Grenzen wie beim Download, vor dem Entpacken
                if z.getinfo(n).compress_type not in ZIP_METHODS:
                    raise UpdateCheckError(f'{n}: unerwartete Kompression')
                if z.getinfo(n).file_size > LIMITS[n]:
                    raise UpdateCheckError(f'{n} ist zu groß für einen Patch')
                with z.open(n) as f:
                    data = f.read(LIMITS[n] + 1)
                if len(data) > LIMITS[n]:
                    raise UpdateCheckError(f'{n} ist zu groß für einen Patch')
                parts[n] = data
    except zipfile.BadZipFile as e:
        raise UpdateCheckError('Datei ist keine ZIP-Datei') from e
    return stage(root, parts['manifest.json'], parts['manifest.sig'], parts['patch.zip'], current)
