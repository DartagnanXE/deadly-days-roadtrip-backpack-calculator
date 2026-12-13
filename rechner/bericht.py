"""Problem-Bericht: eine einzelne HTML-Datei mit allem, was zur Fehlersuche noetig ist.

Inhalt: Kommentar des Spielers, vermutete Ursache, Spielbild jetzt (mit eingezeichneter Erkennung und unveraendert),
Ansicht des Programms, letzte Aufnahmen, letzte F9-Laeufe, erkannte Items, Technik, Protokoll und die Rohdaten als JSON.
Alles liegt in der Datei selbst (keine Verweise nach aussen, keine Skripte). Sie wird nur auf dem PC gespeichert;
verschickt wird sie ausschliesslich vom Spieler. Benutzer- und Rechnername werden ersetzt. Bilder zeigen nur das
Spielfenster (eigene Aufnahme) und die Seite des Rechners, nie den Bildschirm.
"""
from __future__ import annotations

import base64
import html
import io
import json
import os
import platform
import re
import threading
import time
from collections import deque

from PIL import Image

KEEP_SHOTS, MIN_GAP_S = 8, 1.5          # so viele Aufnahmen bleiben im Speicher; dichtere ersetzen die letzte
LOG_LINES = 700
COMMENT_MAX = 5000
CSP = "default-src 'none'; img-src data:; style-src 'unsafe-inline'"


class Aufnahmen:
    """Die letzten Aufnahmen des Spielfensters (Referenzbild, nur im Arbeitsspeicher)."""

    def __init__(self):
        self._lock = threading.Lock()
        self._shots = deque(maxlen=KEEP_SHOTS)

    def note(self, img, why: str):
        if img is None:
            return
        now = time.time()
        with self._lock:
            if self._shots and now - self._shots[-1][0] < MIN_GAP_S:
                self._shots.pop()
            self._shots.append((now, img, why))

    def all(self) -> list:
        with self._lock:
            return list(self._shots)


SHOTS = Aufnahmen()


# ---------- Hilfen ----------
def scrub(text: str) -> str:
    """Benutzername und Rechnername entfernen (Pfade wie C:\\Users\\name\\..., auch in JSON doppelt maskiert)."""
    text = re.sub(r'(?i)([a-z]:(?:\\+|/)users(?:\\+|/))[^\\/"\'<>|\r\n]+', r'\1NUTZER', text)
    for key in ('USERNAME', 'COMPUTERNAME', 'USERDOMAIN'):
        val = os.environ.get(key) or ''
        if len(val) >= 3:
            text = re.sub(r'(?i)(?<!\w)' + re.escape(val) + r'(?!\w)', 'NUTZER' if key == 'USERNAME' else 'RECHNER', text)
    return text


def clean(x):
    """scrub fuer verschachtelte Daten: nur Texte, damit Zahlen und true/false gueltiges JSON bleiben."""
    if isinstance(x, dict):
        return {scrub(str(k)): clean(v) for k, v in x.items()}
    if isinstance(x, (list, tuple, set)):
        return [clean(v) for v in x]
    return x if x is None or isinstance(x, (bool, int, float)) else scrub(str(x))


def _uri(img: Image.Image, fmt: str = 'PNG', **kw) -> str:
    buf = io.BytesIO()
    img.convert('RGB').save(buf, fmt, **kw)
    return f'data:image/{fmt.lower()};base64,' + base64.b64encode(buf.getvalue()).decode('ascii')


def _e(x) -> str:
    return html.escape(scrub(str(x)), quote=True)


def tail(path: str, lines: int = LOG_LINES) -> str:
    try:
        with open(path, 'rb') as f:
            f.seek(0, os.SEEK_END)
            f.seek(max(0, f.tell() - 400_000))
            data = f.read().decode('utf-8', 'replace')
    except OSError as e:
        return f'(Protokoll nicht lesbar: {e})'
    return '\n'.join(data.splitlines()[-lines:])


# ---------- Wo haengt es? ----------
def findings(d: dict) -> list[tuple[str, str]]:
    """Vermutete Ursachen, wichtigste zuerst: (Ueberschrift, Einzelheit)."""
    out = []

    def add(head, detail=''):
        if head and all(head != h for h, _ in out):
            out.append((str(head), str(detail or '')))
    if d.get('crash'):
        add('Aufnahme oder Erkennung ist abgestürzt', d['crash'])
    if d.get('capture_error'):
        add('Keine Aufnahme des Spiels', d['capture_error'])
    for row in (d.get('diag') or {}).get('rows') or []:
        if row.get('ok') is False:
            add('Items im Rucksack nicht sicher erkannt' if row.get('key') == 'items' else row.get('label'), row.get('detail'))
    st = d.get('state') or {}
    add(st.get('doubt') and 'F9 ist gesperrt', st.get('doubt'))
    add(st.get('error') and 'Fehler in der Rechnung', st.get('error'))
    add(d.get('sweep_error') and 'F8 ist gescheitert', d.get('sweep_error'))
    items = ((st.get('board') or {}).get('items')) or []
    unknown = [' '.join(map(str, i.get('cells') or [])) for i in items if i.get('id') == 'Unknown']
    unsure = [f'{i.get("id")} ({" ".join(map(str, i.get("cells") or []))})' for i in items
              if i.get('unsure') and i.get('id') != 'Unknown']
    add(unknown and f'{len(unknown)} unbekannte Stelle(n) im Rucksack', '; '.join(unknown))
    add(unsure and f'{len(unsure)} Item(s) unsicher erkannt', '; '.join(unsure))
    runs = d.get('runs') or []
    if runs:
        last = runs[0].splitlines()
        res = next((x for x in reversed(last) if x.startswith('Ergebnis')), '')
        if not res:
            add('Der letzte F9-Lauf hat kein Ergebnis', 'abgebrochen oder noch unterwegs: ' + (last[-1] if last else ''))
        elif not res.startswith('Ergebnis: fertig'):
            add('Der letzte F9-Lauf ist nicht fertig geworden', res)
    errors = [x for x in (d.get('log') or '').splitlines() if ' ERROR ' in x or ' CRITICAL ' in x]
    if errors:
        add('Fehler im Protokoll', errors[-1])
    return out


# ---------- Bausteine ----------
def annotated(img: Image.Image, res: dict | None) -> str:
    """Spielbild mit eingezeichnetem Raster und erkannten Items (SVG ueber dem Bild)."""
    w, h = img.size
    parts = [f'<svg viewBox="0 0 {w} {h}" role="img" aria-label="Spielbild mit eingezeichneter Erkennung">',
             f'<image href="{_uri(img, "JPEG", quality=88)}" width="{w}" height="{h}"/>']
    g = (res or {}).get('grid')
    if g and g.get('pitch'):
        p = g['pitch']

        def pos(cell):
            return g['x0'] + (ord(cell[0]) - 65) * p, g['y0'] + (int(cell[1:]) - 1) * p
        for c in res.get('cells_usable') or []:
            x, y = pos(str(c))
            parts.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{p:.1f}" height="{p:.1f}" class="cell"/>')
        for it in res.get('items') or []:
            cs = [pos(str(c)) for c in it.get('cells') or []]
            if not cs:
                continue
            bad = it.get('id') == 'Unknown' or it.get('unsure')
            for x, y in cs:
                parts.append(f'<rect x="{x + 2:.1f}" y="{y + 2:.1f}" width="{p - 4:.1f}" height="{p - 4:.1f}" '
                             f'class="{"bad" if bad else "ok"}"/>')
            x, y = min(cs, key=lambda q: (q[1], q[0]))
            parts.append(f'<text x="{x + 4:.1f}" y="{y + 14:.1f}">{_e(it.get("id"))} {round(100 * float(it.get("conf") or 0))}%</text>')
    return ''.join(parts) + '</svg>'


def _table(rows: list, head: tuple) -> str:
    th = ''.join(f'<th scope="col">{_e(x)}</th>' for x in head)
    body = ''.join('<tr' + (' class="warn"' if warn else '') + '>' + ''.join(f'<td>{_e(x)}</td>' for x in r) + '</tr>'
                   for r, warn in rows)
    return f'<div class="scroll"><table><thead><tr>{th}</tr></thead><tbody>{body}</tbody></table></div>'


def _log(text: str) -> str:
    out = []
    for line in scrub(text).splitlines():
        cls = 'er' if (' ERROR ' in line or 'Traceback' in line or line.startswith('Ergebnis: fehler')) else \
            'wa' if (' WARNING ' in line or '  ! ' in line) else ''
        t = html.escape(line)
        out.append(f'<span class="{cls}">{t}</span>' if cls else t)
    return '<pre>' + '\n'.join(out) + '</pre>'


STYLE = '''
:root{color-scheme:light dark;--bg:#f6f6fa;--card:#fff;--ink:#1b1b29;--mute:#5b5b70;--line:#d8d8e4;--bad:#b3261e;--warn:#8a5a00;--ok:#1b7f4b}
@media(prefers-color-scheme:dark){:root{--bg:#12122b;--card:#1b1b3a;--ink:#eeeefa;--mute:#b0b5dc;--line:#3a3a66;--bad:#ff8a80;--warn:#ffc857;--ok:#7ef0b0}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.5 system-ui,"Segoe UI",sans-serif}
main{max-width:1480px;margin:0 auto;padding:20px 16px 60px}h1{font-size:24px;margin:0 0 4px}h2{font-size:18px;margin:0 0 10px}
p{margin:0 0 10px}.mute{color:var(--mute)}section,details{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:14px 16px;margin:14px 0}
summary{cursor:pointer;font-weight:650;font-size:18px}details[open]>summary{margin-bottom:10px}
.comment{white-space:pre-wrap;font-size:17px}.why li{margin:0 0 8px}.why b{color:var(--bad)}.fine{color:var(--ok);font-weight:650}
svg,img{max-width:100%;height:auto;display:block;border-radius:8px}svg .cell{fill:none;stroke:#fff;stroke-opacity:.35}svg .ok{fill:none;stroke:#37ff9a;stroke-width:2}
svg .bad{fill:#ff3b3022;stroke:#ff5a4f;stroke-width:3}svg text{font:700 12px sans-serif;fill:#fff;stroke:#000;stroke-width:3;paint-order:stroke}
.shots{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:12px}figure{margin:0}figcaption{font-size:13px;color:var(--mute);margin-top:4px}
.scroll{overflow:auto}table{border-collapse:collapse;width:100%;font-size:14px}th,td{text-align:left;padding:5px 10px;border-bottom:1px solid var(--line);vertical-align:top}
tr.warn td{color:var(--bad)}pre{white-space:pre-wrap;overflow-wrap:anywhere;font:12.5px/1.45 ui-monospace,Consolas,monospace;margin:0;max-height:560px;overflow:auto}
pre .er{color:var(--bad);font-weight:700}pre .wa{color:var(--warn)}iframe{width:100%;border:1px solid var(--line);border-radius:8px;background:#111237}
'''


def render(d: dict) -> str:
    """Daten (siehe server.make_report) -> vollstaendige HTML-Seite."""
    why = findings(d)
    res, img = d.get('detect'), d.get('image')
    head = (f'<h1>Problem-Bericht</h1><p class="mute">Rucksack-Rechner {_e(d.get("version"))} · {_e(d.get("time"))}</p>')
    comment = (d.get('comment') or '').strip()
    out = [head, '<section><h2>Was der Spieler schreibt</h2><p class="comment">'
           + (_e(comment) if comment else '<span class="mute">Kein Kommentar</span>') + '</p></section>']
    out.append('<section class="why"><h2>Wo hängt es?</h2>' + (
        '<ul>' + ''.join(f'<li><b>{_e(h)}</b>{"<br>" + _e(t) if t else ""}</li>' for h, t in why) + '</ul>' if why else
        '<p class="fine">Die automatische Prüfung findet nichts Auffälliges.</p>')
        + f'<p class="mute">Status im Programm: {_e((d.get("state") or {}).get("status") or "–")}</p></section>')
    if img is not None:
        out.append('<section><h2>Spielbild beim Erstellen, mit Erkennung</h2>' + annotated(img, res)
                   + '<p class="mute">Grün: sicher erkannt. Rot: unsicher oder unbekannt.</p></section>')
    if d.get('no_pictures'):
        out.append('<section><h2>Ohne Bilder</h2><p>Windows gab kein direktes Bild des Spielfensters her, nur den Bildschirm. Damit '
                   'nichts Privates in den Bericht gerät, bleiben solche Bilder draußen. Hilfreich: ein eigener Screenshot vom Inventar.'
                   '</p></section>')
    if d.get('page'):
        w, h = d.get('page_size') or (1400, 800)
        out.append(f'<section><h2>So sah das Programm aus</h2><div class="scroll"><iframe sandbox="" title="Ansicht des Programms" '
                   f'style="min-width:{int(w)}px;height:{int(h)}px" srcdoc="{html.escape(scrub(d["page"]), quote=True)}"></iframe></div></section>')
    runs = d.get('runs') or []
    out.append('<section><h2>Letzte F9-Läufe</h2>' + (''.join(_log(r) + '<br>' for r in runs) if runs else
                                                      '<p class="mute">Noch kein F9-Lauf.</p>') + '</section>')
    shots = d.get('shots') or []
    if shots:
        out.append('<details open><summary>Letzte Aufnahmen des Spiels</summary><div class="shots">' + ''.join(
            f'<figure><img alt="Aufnahme {_e(t)}" src="{_uri(i, "JPEG", quality=72)}"><figcaption>{_e(t)}'
            f'{" · " + _e(note) if note and note != "ok" else ""}</figcaption></figure>' for t, i, note in reversed(shots)) + '</div></details>')
    items = (((d.get('state') or {}).get('board') or {}).get('items')) or []
    stash = (((d.get('state') or {}).get('board') or {}).get('stash')) or []
    rows = [((i.get('id'), i.get('r'), ' '.join(map(str, i.get('cells') or [])), f'{round(100 * float(i.get("conf") or 0))} %',
              'unsicher' if i.get('unsure') else ''), bool(i.get('unsure'))) for i in items]
    rows += [((i.get('id'), i.get('r'), 'Lager', f'{round(100 * float(i.get("conf") or 0))} %', 'unsicher' if i.get('unsure') else ''),
              bool(i.get('unsure'))) for i in stash]
    out.append('<details><summary>Erkannte Items (' + str(len(rows)) + ')</summary>'
               + _table(rows, ('Item', 'Seltenheit', 'Felder', 'Sicherheit', '')) + '</details>')
    out.append('<details><summary>Technik und Einstellungen</summary>'
               + _table([((k, v), False) for k, v in (d.get('tech') or {}).items()], ('Was', 'Wert')) + '</details>')
    if d.get('raw') is not None:
        out.append('<details><summary>Spielbild unverändert (Original)</summary><img alt="Unveränderte Aufnahme des Spielfensters" '
                   f'id="original" src="{_uri(d["raw"])}"></details>')
    out.append('<details><summary>Protokoll</summary>' + _log(d.get('log') or '') + '</details>')
    data = {k: d.get(k) for k in ('version', 'time', 'comment', 'tech', 'diag', 'detect', 'state', 'capture_error', 'crash')}
    blob = json.dumps(clean(data), ensure_ascii=False, default=str).replace('<', '\\u003c')
    return ('<!DOCTYPE html>\n<html lang="de"><head><meta charset="utf-8">'
            f'<meta http-equiv="Content-Security-Policy" content="{CSP}">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>Problem-Bericht {_e(d.get("time"))}</title><style>{STYLE}</style></head><body><main>' + '\n'.join(out)
            + f'</main><script type="application/json" id="daten">{blob}</script></body></html>\n')


def system() -> dict:
    return {'Windows': f'{platform.system()} {platform.release()} ({platform.version()})', 'Python': platform.python_version(),
            'Prozessorkerne': os.cpu_count()}


def save(folder: str, text: str) -> str:
    os.makedirs(folder, exist_ok=True)
    base = os.path.join(folder, time.strftime('Problem_%Y-%m-%d_%H-%M-%S'))
    path, n = base + '.html', 2
    while os.path.exists(path):
        path, n = f'{base}_{n}.html', n + 1
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        f.write(text)
    os.replace(tmp, path)
    return path
