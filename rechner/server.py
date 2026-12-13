"""Lokaler Server fuer die Plan-Seite: http://127.0.0.1:8765 (nur Standard-Bibliothek).

GET  /            Plan-Seite (web/plan.html)
GET  /icons/X.png Item-Symbol aus daten/spiel/icons (fehlt es: 404, die Seite zeigt eine Farbkachel)
GET  /state       JSON: Board, Plan (Jetzt/Optimal), Kennzahlen, Fortschritt, Status
GET  /catalog     JSON: alle Items fuer die Korrektur-Auswahl
GET  /lexicon     JSON: Item-Lexikon (Bild, Form, Art, Stufen mit Effekttext, Markierung, Schrott-Preise)
POST /scan        Bildschirm aufnehmen, erkennen, rechnen
POST /board       Board-JSON setzen (Schnittstellen-Format aus DESIGN.md), rechnen
POST /settings    Gewichte w_thrown, w_speed, explosion_targets, range_exp, w_util setzen, neu rechnen
POST /coop        Koop (experimentell, Standard aus) {mode: 'aus'|'auto'|'an', cross: true|false}, gespeichert, neu rechnen
POST /scale       Skalier-Modus {mode: 'aus'|'auto'} (andere Aufloesungen als 1920x1080), gespeichert
POST /targets     Zielwaffe {id, on} sammeln: nie verkaufen, immer zusammenfuehren, Lagerplatz zuerst; gespeichert
POST /excluded    Item {id, on} abwaehlen: nie einplanen, immer verkaufen (Zielwaffen haben Vorrang); gespeichert
POST /build       F9 wie die Taste: Autopilot; im Modus „Nur planen“ nur Nachbau-Liste + Endbild (state.preview)
POST /build/auto  „Ab hier automatisch“ {done: erledigte Schritte}: Autopilot, bei done > 0 mit frischem Scan
POST /plan_only   Modus „Nur planen“ {on: true|false}, gespeichert (Standard aus)

Rechnung laeuft im Hintergrund-Thread: erst schnelle Runde, dann Vertiefung; ein neuer Auftrag bricht den alten ab.
Der Plan wird nur ersetzt, wenn die neue Anordnung besser ist (Wert mit Umzugsstrafe)."""
import functools
import importlib
import json
import logging
import os
import re
import sys
import threading
import time
import types
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import __version__
from . import budget as BU
from . import builds as BL
from . import model as M
from . import optimizer as O
from . import stash_merge as SM
from . import runlog as RL
from . import updater as UPD
from . import upgrade as UP
from .anpassung import untested_screen
from .hotkey import start_hotkey

HOST, PORT = '127.0.0.1', 8765
PKG_DIR = os.path.dirname(os.path.abspath(__file__))
WEB_DIR = os.path.join(PKG_DIR, 'web')
ICON_DIR = M.ICON_DIR
NEVER_FILE = os.path.join(M.DATA_DIR, 'nie_verkaufen.json')   # Sperrliste des Spielers (Item-IDs)
TARGETS_FILE = os.path.join(M.DATA_DIR, 'zielwaffen.json')    # Zielwaffen sammeln (Waffen-IDs)
EXCLUDED_FILE = os.path.join(M.DATA_DIR, 'items_aus.json')    # abgewaehlte Items (nie einplanen, immer verkaufen)
ECON_FILE = os.path.join(M.DATA_DIR, 'economy.json')          # Schrott-Preise aus den Spieldaten
PREFS_FILE = os.path.join(M.DATA_DIR, 'einstellungen.json')     # dauerhafte Einstellungen (Skalier-Modus)
REPORT_DIR = os.path.join(os.path.dirname(M.DATA_DIR), 'analyse', 'berichte')        # „Problem melden“
REPORT_HINT = 'analyse\\berichte'
RUNLOG_FILE = os.path.join(os.path.dirname(M.DATA_DIR), 'logs', 'letzte_laeufe.txt')   # letzte 3 F9-Laeufe
VOID_FILE = os.path.join(M.DATA_DIR, 'leere.json')            # Pflicht im Rucksack: Item-ID -> ja/nein
SCALE_DEFAULT = 'auto'   # andere Aufloesungen umrechnen; bei 1920x1080 bitgleich (Identitaet), live 12.12.2026: 2560x1440 ging nur so
COOP_MODES, COOP_DEFAULT = ('aus', 'auto', 'an'), 'aus'      # Koop experimentell, ungetestet: Standard aus
LAGER_CAP_DEFAULT, LAGER_CAP_MAX = 5, 50
BUILD_TRIES = 3                 # F9: Anlaeufe mit Neu-Erfassen/Neu-Planen nach Abweichung
PLAN_WAIT_S = 90                # F9: hoechstens so lange auf den Plan warten
FRESH_S = 300                   # F9: ein vollstaendiger F8-Scan, der juenger ist (und seitdem nichts umgebaut), gilt
GAME_CHECK_S = 2.0              # Spielfenster-Suche fuer die Anzeige hoechstens so oft
MIN_GAIN = 0.02                 # F9: umbauen nur, wenn der Plan mindestens 2 % besser ist
# F9 baut schon waehrend des Rechnens um (nach 15-20 s steht meist eine Tendenz): los, sobald der Plan
# TREND_CALM_S lang nicht besser wurde (fruehestens TREND_MIN_S, spaetestens TREND_MAX_S nach Rechenbeginn).
# Danach bis REFINE_PASSES Nachbesserungs-Durchgaenge: frisch erfassen, neu rechnen, umbauen, solange >= MIN_GAIN.
TREND_MIN_S, TREND_CALM_S, TREND_MAX_S = 8.0, 4.0, 20.0
REFINE_PASSES = 2
# Nachbessern (Vollscan + Planwarten, je ~35 s) nur, wenn die waehrend des Umbaus weiterlaufende Rechnung
# mindestens so viel besser ist als der ausgefuehrte Plan; sonst nur ein Kontrollscan
REFINE_MIN_GAIN = 0.05
SWEEP_WAIT_S = 60.0             # F9 wartet hoechstens so lange auf einen laufenden F8-Durchlauf (gemeinsame Maus)
RESCUE_CANDS = 3                # so viele Waffen hoechstens suchen, wenn der Rucksack ohne Waffe bleibt
BUDGET_TRIES = 8                # F9: so oft Aufwertungen/kaputte Items weglassen und neu rechnen, wenn Schrott fehlt


class ScrapShort(ValueError):
    """Plan kostet mehr Schrott, als da ist. deficit = fehlender Betrag, merge_cost = Reparaturen fuers Aufwerten,
    budget = Schrott + Verkaufserloes (fuer die Auswahl, worauf F9 verzichtet)."""

    def __init__(self, text, deficit, merge_cost, budget):
        super().__init__(text)
        self.deficit, self.merge_cost, self.budget = deficit, merge_cost, budget
BUILD_RE = re.compile(r'^/builds/([0-9]{8}_[0-9]{6}(?:_[0-9]+)?)(\.html)?$')
ICON_RE = re.compile(r'^/icons/([A-Za-z0-9_]{1,80})\.png$')
CROP_RE = re.compile(r'^/crop/((?:[A-Z][0-9]{1,2})(?:-[A-Z][0-9]{1,2}){0,11})\.png$')   # Felder des Rucksacks
CROP_ZOOM = 2                   # Ausschnitt in der Pruefkarte: doppelte Groesse (Pixel-Optik bleibt scharf)
MAX_BODY = 1_000_000
REPORT_PAGE_MAX = 20_000_000                   # Ansicht des Programms im Problem-Bericht
UPDATE_FILE_MAX = 40_000_000                   # „Patch aus Datei“ (base64 in JSON)
QUICK_S, DEEP_S, PROCS = 15.0, 105.0, 8   # 15 s schnelle Runde + 105 s Vertiefung = 2 min
LOG = logging.getLogger('rechner.server')

ST_IDLE = 'Bereit. Im Spiel das Inventar öffnen und F8 drücken.'
ITEM_STATES = ('auto', 'sell', 'keep', 'collect')   # „Meine Items“: genau ein Zustand je Item
ST_NO_DETECT = 'Erkennung nicht verfügbar'
ST_NO_INV = 'Inventar nicht sichtbar'
LEVEL_RELOAD, LEVEL_MAX = 0.005, 1000   # Sheriffstern: -0,5 % Nachladedauer je Charakterlevel (Spieldaten)
STASH_MISS_MAX = 3         # so viele Lager-Teile darf F8 hoechstens verpassen (sonst kein Umbau, erst neu lesen)
RESTART_EXIT_S = 8.0       # s: spaetestens dann endet der alte Prozess beim Update-Neustart
DIAG_TRIGGERS = ('nicht sichtbar', 'Keine Aufnahme', 'Spiel nicht gefunden', 'Spielfenster zu klein', 'Spielphase läuft')
BR_RUN, BR_DONE, BR_HALT, BR_FAIL = 'läuft', 'fertig', 'angehalten', 'fehler'   # build_result['status'] (F9)


def _load_economy():
    """Preisfaktoren je Seltenheit (nur gemessene Zahlen; NEEDS_REVIEW-Eintraege fehlen dann)."""
    try:
        with open(ECON_FILE, encoding='utf-8') as f:
            data = json.load(f)
    except (OSError, ValueError) as e:
        LOG.warning('Schrott-Preise nicht lesbar (%s)', e)
        return None
    mult = {k: v for k, v in (data.get('rarity_price_multiplier') or {}).items() if isinstance(v, (int, float))}
    return dict(mult=mult, repair_base=12, sell_base=8, sell_intact=1.5)


def _load_ids(fp, what):
    try:
        with open(fp, encoding='utf-8') as f:
            data = json.load(f)
        return {x for x in data if isinstance(x, str)} if isinstance(data, list) else set()
    except FileNotFoundError:
        return set()
    except (OSError, ValueError) as e:  # kaputte Datei: melden, mit leerer Liste weiter
        LOG.warning('%s nicht lesbar (%s), starte leer', what, e)
        return set()


def _load_never():
    return _load_ids(NEVER_FILE, 'Sperrliste')


WEAPON_MODE_DEFAULT = 'fern'
PRIO_ITEMS = frozenset({"RobotArm"})   # Roboterarm essentiell fuers Lategame -> nie verkaufen
DEFAULT_TARGETS = frozenset({"SMG", "TommyGun", "LMG"})   # MP und LMG standardmaessig sammeln


def _load_targets():
    """Gespeicherte Zielwaffen; ohne Datei (erster Start) die Standardliste."""
    if not os.path.exists(TARGETS_FILE):
        return set(DEFAULT_TARGETS)
    return _load_ids(TARGETS_FILE, 'Zielwaffen-Liste')


DEFAULT_EXCLUDED = frozenset({"Pistol", "Revolver", "DesertEagle"})   # Pistolen standardmaessig aus


HANDS = 2                                    # Haende ohne Roboterarm


def other_weapons_fill_hands(board, banned) -> bool:
    """Belegen die uebrigen einplanbaren Waffen (Rucksack und Lager) beide Haende? banned: Items, die nicht zaehlen."""
    need = 0
    for it in [*(board.get('items') or []), *(board.get('stash') or [])]:
        iid = it.get('id') if isinstance(it, dict) else None
        if iid not in M.ITEMS or iid in banned or not is_weapon(iid) or M.is_banned(iid, {'only': board.get('only')}):
            continue
        base = M.weapon_base(iid, str(it.get('r') or 'Common'))
        need += int(round(base['hands'])) if base else 0
    return need >= HANDS


def _load_excluded():
    """Abgewaehlte Items; ohne Datei (erster Start) die Standardliste, eine gespeicherte leere Liste bleibt leer."""
    if not os.path.exists(EXCLUDED_FILE):
        return set(DEFAULT_EXCLUDED)
    return _load_ids(EXCLUDED_FILE, 'Abwahl-Liste')


def _load_prefs() -> dict:
    try:
        with open(PREFS_FILE, encoding='utf-8') as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as e:  # kaputte Datei: melden, mit Standardwerten weiter
        LOG.warning('Einstellungen nicht lesbar (%s), nehme Standardwerte', e)
        return {}


def _save_prefs(prefs: dict):
    if not os.path.exists(PREFS_FILE):   # erstes Schreiben (Erststart): F9 „Nur Anleitung“ mitspeichern
        prefs = {'plan_only': True, **prefs}
    tmp = PREFS_FILE + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(prefs, f, ensure_ascii=False, indent=1)
    os.replace(tmp, PREFS_FILE)


_PREFS_LOCK = threading.Lock()


def _update_prefs(changes: dict):
    """Einzelne Einstellungen aendern: Lesen und Schreiben in einer Sperre, sonst schreibt z. B. die
    Reparaturmessung von F9 einen aelteren Stand ueber ein gerade eingetragenes Level."""
    with _PREFS_LOCK:
        _save_prefs({**_load_prefs(), **changes})


def _save_ids(fp, ids):
    tmp = fp + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(sorted(ids), f, ensure_ascii=False, indent=1)
    os.replace(tmp, fp)


def _save_never(ids):
    _save_ids(NEVER_FILE, ids)


def _save_targets(ids):
    _save_ids(TARGETS_FILE, ids)


def _save_excluded(ids):
    _save_ids(EXCLUDED_FILE, ids)


def _load_void_keep() -> dict:
    """Pflicht im Rucksack: {Item-ID: True/False}; fehlt ein Item, gilt must_default."""
    try:
        with open(VOID_FILE, encoding='utf-8') as f:
            data = json.load(f)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as e:  # kaputte Datei: melden, mit Standard weiter
        LOG.warning('Auswahl zur Leeren nicht lesbar (%s), nehme Standard', e)
        return {}
    return {k: bool(v) for k, v in data.items() if isinstance(k, str)} if isinstance(data, dict) else {}


def _save_void_keep(keep: dict):
    tmp = VOID_FILE + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(dict(sorted(keep.items())), f, ensure_ascii=False, indent=1)
    os.replace(tmp, VOID_FILE)


def has_void(board: dict | None) -> bool:
    if not board:
        return False
    return any(i.get('id') == M.VOID for i in (board.get('items') or []) + (board.get('stash') or []))


def _plannable(item_id) -> bool:
    return item_id in M.ITEMS and not M.is_expansion(item_id) and not M.is_character(item_id)


def must_default(item_id, in_bag: bool, void: bool) -> bool:
    """Ohne Auswahl des Spielers: Items, mit denen der Rechner nicht rechnen kann, bleiben im Rucksack; liegt die
    Leere im Spiel, alles, was schon im Rucksack ist (sonst raeumte er fuer +5 % je leerem Feld aus). Lager: nein.
    Die Leere selbst bleibt frei: sie kommt nur rein, wenn sie neben den Pflicht-Items passt."""
    if not in_bag or item_id == M.VOID:
        return False
    return void or not M.has_model_effect(item_id)


def must_of(item_id, in_bag: bool, void: bool, keep: dict) -> bool:
    if not _plannable(item_id):
        return False
    return keep.get(item_id, must_default(item_id, in_bag, void))


def with_must(board: dict, keep: dict) -> dict:
    """Pflicht-Markierung 'must' fuer die Rechnung: Pflicht-Items muessen im Rucksack liegen (bewegen erlaubt).
    Je Pflicht-ID ohne Exemplar im Rucksack muss genau ein Lager-Exemplar hinein."""
    void = has_void(board)
    items = [{**i, 'must': True} if must_of(i.get('id'), True, void, keep) else i for i in board.get('items') or []]
    in_bag = {i.get('id') for i in board.get('items') or []}
    stash, taken = [], set()
    for e in board.get('stash') or []:
        iid = e.get('id')
        if iid not in in_bag and iid not in taken and not e.get('skip') and must_of(iid, False, void, keep):
            taken.add(iid)
            e = {**e, 'must': True}
        stash.append(e)
    if not any(i.get('must') for i in items) and not taken:
        return board
    return {**board, 'items': items, 'stash': stash}


CHANGELOG_FILES = (os.path.join(PKG_DIR, 'CHANGELOG.md'), os.path.join(os.path.dirname(PKG_DIR), 'CHANGELOG.md'))


def changelog_text(limit: int = 12000) -> str:
    """CHANGELOG fuer „Was ist neu“ (Exe: rechner/CHANGELOG.md, patchbar; Quelltext: Projektordner)."""
    for path in CHANGELOG_FILES:
        try:
            with open(path, encoding='utf-8') as f:
                return f.read(limit)
        except OSError:
            continue
    return 'Änderungsliste nicht gefunden (CHANGELOG.md liegt im ZIP neben dem Programmordner).'


def must_ids(board: dict | None, keep: dict) -> set:
    """IDs mit Pflicht-Haken (Rucksack oder Lager) - F9 verkauft sie nie."""
    if not board:
        return set()
    void = has_void(board)
    return ({i.get('id') for i in board.get('items') or [] if must_of(i.get('id'), True, void, keep)}
            | {e.get('id') for e in board.get('stash') or [] if must_of(e.get('id'), False, void, keep)})


def must_view(board: dict | None, keep: dict) -> dict | None:
    """Karte „Pflicht im Rucksack“: je Item-ID einmal, mit Ort, Pflicht-Haken und ob der Rechner damit rechnet."""
    if not board or not (board.get('items') or board.get('stash')):
        return None
    void, rows, seen = has_void(board), [], set()
    for where, lst in (('bag', board.get('items') or []), ('lager', board.get('stash') or [])):
        for it in lst:
            iid = it.get('id')
            if iid in seen or not _plannable(iid):
                continue
            seen.add(iid)
            rows.append(dict(id=iid, n=M.item_name(iid), where=where, must=must_of(iid, where == 'bag', void, keep),
                             model=M.has_model_effect(iid)))
    return dict(items=rows, void=void, void_in_bag=any(i.get('id') == M.VOID for i in board.get('items') or []))


def is_weapon(item_id):
    return item_id in M.ITEMS and 'Weapon' in M.TAGS.get(item_id, ())


def is_excludable(item_id):
    """Abwaehlbar: bekanntes Item, keine Erweiterung (Rucksack) und kein Charakter-Item/keine Faehigkeit."""
    return item_id in M.ITEMS and not M.is_expansion(item_id) and not M.is_character(item_id)


# Lexikon (GET /lexicon): je Item Bild, Form, Art, Stufen mit Effekttext, Waffenwerte und Schrott-Preise.
# Nur Werte aus den Spieldaten (items.json/data.json/economy.json); NEEDS_REVIEW-Preise kommen als null.
LEX_KIND_NAMES = dict(fern='Fernkampfwaffe', nah='Nahkampfwaffe', wpn='Waffe', thrown='Wurf-Item', buff='Verstärker',
                      shoe='Schuh', armor='Rüstung', food='Essen', heal='Heilung', hand='Extra-Hand', bag='Rucksack',
                      char='Charakter-Item', ability='Fähigkeit', misc='Sonstiges')
_TPL_RE = re.compile('\u0002([^\u0003]*)\u0003')


def _pick(text, i):
    """Stufenwert aus einem Spieltext waehlen (Platzhalter \\x02a\\x01b\\x03 wie in model.desc_at)."""
    def one(m):
        parts = m.group(1).split('\u0001')
        return parts[min(i, len(parts) - 1)]
    return _TPL_RE.sub(one, str(text or '')).replace('\r', '').strip()


def _lex_kinds(item_id):
    """Arten eines Items (Schluessel aus LEX_KIND_NAMES), wichtigste zuerst; mindestens eine."""
    t = M.TAGS.get(item_id, ())
    wc = M.weapon_class(item_id)
    checks = (('fern', wc == 'fern'), ('nah', wc == 'nah'), ('wpn', 'Weapon' in t and wc is None),
              ('thrown', 'Thrown' in t), ('shoe', 'Footwear' in t), ('armor', 'Armor' in t),
              ('food', 'Food' in t), ('heal', item_id in M.HEAL_IDS),
              ('hand', 'GE_IncreaseHands' in (M.ITEMS[item_id].get('effects') or ())), ('buff', M.is_buff(item_id)),
              ('bag', M.is_expansion(item_id)), ('char', 'CharacterItem' in t), ('ability', 'Ability' in t))
    return [k for k, ok in checks if ok] or ['misc']


def _econ_num(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


@functools.lru_cache(maxsize=1)
def _econ_tables():
    """Verkaufs- und Reparaturtabellen je Seltenheit aus economy.json; fehlt die Datei: leer."""
    try:
        with open(ECON_FILE, encoding='utf-8') as f:
            data = json.load(f)
    except (OSError, ValueError) as e:
        LOG.warning('Schrott-Preise fuer das Lexikon nicht lesbar (%s)', e)
        return {}, {}, {}
    sell = data.get('sell_value') or {}
    return sell.get('intact') or {}, sell.get('broken_or_bag') or {}, data.get('repair_cost') or {}


def _lex_rung(item_id, r, i, bag):
    """Eine Stufe: Effekttext, Markierung, Waffenwerte, Schrott-Preise (Basis, Tag 1-8)."""
    intact, broken, repair = _econ_tables()
    w = (M.DATA.get(item_id) or {}).get('w') or {}
    return dict(r=r, d=M.desc_at(item_id, r), marks=[list(p) for p in M.selector_for(item_id, r)],
                stats=[[k, _pick(v, i)] for k, v in w.items()],
                sell=_econ_num(broken.get(r)) if bag else _econ_num(intact.get(r)),
                sell_broken=None if bag else _econ_num(broken.get(r)),
                repair=None if bag else _econ_num(repair.get(r)))


def _lex_marks_note(item_id):
    it = M.ITEMS[item_id]
    if item_id == M.CHEST:
        return ('Markiert ihre ganzen Zeilen und Spalten bis zum Rand (im Spiel gesehen). Liegt eine zweite '
                'Schatzkiste in einer davon, verlieren beide ihren Effekt – nie zwei Kisten in gleicher Zeile/Spalte.')
    if item_id == 'Magnet':
        return ('Markiert dynamisch – die Spieldaten enthalten kein festes Muster. Der Rechner nimmt vorsichtig Strahlen '
                'in alle 8 Richtungen an: Liegt ein zweiter Magnet darauf, schaltet das Spiel ihn ab – nie zwei '
                'Magnete in einer Linie (die Markierung wirkt auf nichts sonst).')
    if item_id == M.GEAR:
        return ('Markiert die beiden diagonalen Eckfelder. Rechner: die markierten AUSLÖSBAREN Items lösen gemeinsam '
                'aus – jedes so oft wie alle der Kette zusammen; Zahnräder mit gemeinsamem Item verbinden ihre Ketten.')
    if it.get('selector') and not any(M.selector_for(item_id, r) for r in it.get('ladder') or ['Common']):
        return 'Markiert dynamisch – die Spieldaten enthalten kein festes Muster.'
    return ''


def _lex_entry(item_id):
    it, x = M.ITEMS[item_id], M.DATA.get(item_id) or {}
    cells = [list(c) for c in it['cells']]
    plan = [list(c) for c in M.shape_for(item_id)]
    bag = M.is_expansion(item_id) or 'Bag' in M.TAGS.get(item_id, ())
    lad = x.get('lad') or it.get('ladder') or ['Common']
    return dict(id=item_id, n=M.item_name(item_id), en=x.get('en') or it.get('name_en') or '',
                icon=f'/icons/{item_id}.png', has_icon=os.path.isfile(os.path.join(ICON_DIR, item_id + '.png')),
                cells=cells, size=[max(c[0] for c in cells) + 1, max(c[1] for c in cells) + 1],
                plan_cells=plan if sorted(plan) != sorted(cells) else None,
                kinds=_lex_kinds(item_id), tags=list(x.get('t') or []), hands=x.get('h'),
                flavour=x.get('f') or '', marks_note=_lex_marks_note(item_id),
                excludable=is_excludable(item_id), weapon=is_weapon(item_id), prio=item_id in PRIO_ITEMS,
                ladder=[_lex_rung(item_id, r, i, bag) for i, r in enumerate(lad)])


@functools.lru_cache(maxsize=1)
def lexicon():
    """Alle Items fuer das Lexikon, nach deutschem Namen sortiert (einmal berechnet, Spieldaten aendern sich nicht)."""
    out = [_lex_entry(k) for k in M.ITEMS]
    return dict(kinds=LEX_KIND_NAMES, items=sorted(out, key=lambda e: e['n'].lower()))


BOARD_DERIVED = ('only', 'excluded')    # setzt set_board aus den Einstellungen; vor dem Neu-Setzen entfernen


class StaleBoard(ValueError):
    """Der Rucksack hat sich geaendert, waehrend gerechnet wurde."""


def _raw_board(board):
    return {k: v for k, v in board.items() if k not in BOARD_DERIVED}


def _has_chest(board):
    """Schatzkiste im Rucksack oder Lager: nur dann aendert der Schrott-Bestand die Bewertung."""
    if not isinstance(board, dict):
        return False
    return any(isinstance(e, dict) and e.get('id') == M.CHEST
               for e in list(board.get('items') or []) + list(board.get('stash') or []))


def target_warning(stash, targets, cap):
    """Lager nur durch Zielwaffen uebervoll: Text fuer State und Seite (verkauft wird trotzdem keine)."""
    n = sum(1 for s in stash or [] if s.get('id') in targets)
    if n <= cap:
        return None
    return (f'Lager übervoll durch Zielwaffen: {n} im Lager, aber nur {cap} Lagerplätze. Sie werden nicht verkauft – '
            'Lagerplätze erhöhen oder Zielwaffen abwählen.')


def merge_board(board, targets):
    """Board fuer UP.plan: Zielwaffen der ausgeschlossenen Waffenart trotzdem zusammenfuehren (upgrade.plan laesst
    ausgeschlossene Waffen sonst aus); alle anderen ausgeschlossenen bleiben ueber no_merge gesperrt."""
    lists = [board.get('items') or [], board.get('stash') or []]
    if not targets or not all(isinstance(v, list) for v in lists):
        return board                                    # kaputtes Format: Fehlermeldung kommt aus UP.plan/load_board
    ids = {str(x.get('id')) for v in lists for x in v if isinstance(x, dict)}
    if not any(M.is_banned(i, board) for i in ids & set(targets)):
        return board
    block = [[i, r] for i in sorted(ids - set(targets)) if M.is_banned(i, board) for r in UP.UP_ORDER]
    return {**board, 'only': None, 'no_merge': list(board.get('no_merge') or []) + block}


RANK = ['Common', 'Uncommon', 'Rare', 'Epic', 'Super', 'Legendary', 'Mythic', 'Ultimate']


def _skey(e):
    return f"{e.get('id')}@{round(e.get('y') or 0)}"


def _forced(rest, targets, never, keep, unsure):
    """Was nie verkauft wird, Zielwaffen zuerst (Lagerplatz vor allem anderen)."""
    other = [s for s in rest if s['id'] not in targets and (s['id'] in never or _skey(s) in keep
             or M.is_character(s['id']) or (unsure and s.get('unsure')))]   # Faehigkeiten nie; unsicher erkannt: nie automatisch
    return [s for s in rest if s['id'] in targets] + other


is_buff, buff_class = M.is_buff, M.buff_class   # nach model.py verschoben (is_banned braucht sie)


def _keep_key(V, J, only=None):
    """Sortierschluessel 'wie wertvoll zu behalten' fuer Lager-Items (hoeher = zuletzt verkaufen):
    0 nicht gebrauchte Waffe, 1 Nutz-Item ohne Verstaerkung, das es schon gibt (doppelt), 2 sonstiges,
    3 Waffe gleicher Art wie im Rucksack (Aufwert-Material), 4 Verstaerker; innerhalb nach Seltenheit."""
    bag = [i['id'] for i in V.get('items') or []] + [i['id'] for i in J.get('items') or []]
    weapons_used = {i['id'] for i in V.get('items') or [] if M.is_weapon(i['id'])}
    seen = set(bag)

    def key(s):
        iid = s['id']
        if is_buff(iid) and only and buff_class(iid) not in (None, only):
            tier = 0                                    # Verstaerker nur fuer die abgeschaltete Waffenart (Boxhandschuh)
        elif iid in PRIO_ITEMS:
            tier = 5                                    # Roboterarm: Lategame-Prio, vor allem anderen behalten
        elif is_buff(iid):
            tier = 4
        elif M.is_weapon(iid):
            tier = 3 if iid in weapons_used else 0
        elif iid in seen:
            tier = 1
        else:
            tier = 2
        return (tier, RANK.index(s['r']) if s['r'] in RANK else -1)
    return key


UNSURE_MAX = 2   # mehr unsicher erkannte Rucksack-Items: Erkennung gilt als gestoert, F9 baut nicht


def _unknown(it: dict) -> bool:
    iid = it.get('id')
    return iid == 'Unknown' or not (iid in M.ITEMS or M.is_expansion(iid))


def scan_doubt(board: dict | None) -> str | None:
    """Klartext, warum F9 gerade nicht bauen darf (unbekannte oder viele unsicher erkannte Items), sonst None.
    Live 12.12.2026: falsches Raster, 2 unbekannte und 7 unsichere Items, der Plan haette den Build zerlegt."""
    if not board:
        return None
    items, stash = board.get('items') or [], board.get('stash') or []
    bag_unknown = sum(1 for i in items if _unknown(i))
    lager_unknown = sum(1 for e in stash if _unknown(e))
    # Ausgegraute (vom Spiel abgeschaltete) Items: Item und Platz sicher, nur die Seltenheit ist nicht sichtbar und
    # wirkt nicht (abgeschaltet) -> sperren F9 nicht (live 12.12.: 2 graue Magnete + 1 unsicher = gesperrt)
    unsure = sum(1 for i in items if i.get('unsure') and not _unknown(i) and not i.get('disabled'))
    fix = 'Inventar im Bus ganz öffnen, Overlays aus, dann F8. Oder unter „Prüfen“ von Hand berichtigen.'
    if bag_unknown:
        what = 'ein unbekanntes Item' if bag_unknown == 1 else f'{bag_unknown} unbekannte Items'
        what += ' im Rucksack'
    elif unsure > UNSURE_MAX:
        what = f'{unsure} unsicher erkannte Items im Rucksack'
    elif lager_unknown:
        what = 'ein Lager-Item nicht erkannt' if lager_unknown == 1 else f'{lager_unknown} Lager-Items nicht erkannt'
        fix = 'Inventar ganz öffnen, Overlays aus und F8 drücken, damit der Rechner das Lager neu durchscrollt.'
    else:
        return None
    return f'F9 gesperrt: {what} – die Erkennung passt gerade nicht. {fix}'


def shape_fits(item_id, cells) -> bool:
    """Passen die Felder exakt zur Form des Items (irgendeine Drehung)? Unbekannte Items/Formen: True.
    Live 12.12.: eine falsch zugeordnete Berichtigung machte einen 2x2-Erste-Hilfe-Kasten zum 1x1-Magneten."""
    if item_id not in M.ITEMS:
        return True
    try:
        cs = [M.parse(c) for c in cells]
        shape = M.shape_for(item_id)
    except (KeyError, ValueError, TypeError):
        return True
    def norm(pts):
        mx, my = min(x for x, _ in pts), min(y for _, y in pts)
        return frozenset((x - mx, y - my) for x, y in pts)
    return bool(cs) and any(norm(M.rot(shape, k)) == norm(cs) for k in range(4))


def place_over(item_id, cells, rarity, board) -> tuple:
    """Felder fuer ein von Hand zugewiesenes Item: Form (jede Drehung) so legen, dass sie die angeklickten Felder
    enthaelt. Dazu duerfen nur Felder kommen, die selbst unbekannt oder unsicher erkannt sind. ValueError mit Klartext,
    wenn es nicht oder nicht eindeutig passt (nie raten)."""
    if not isinstance(item_id, str) or item_id not in M.ITEMS:
        raise ValueError('Unbekanntes Item')
    want = {M.parse(c) for c in cells}
    open_, seen = set(), {}                              # ungeklaerte Felder; Seltenheit je Feld
    for it in board.get('items') or []:
        cs = {M.parse(c) for c in it.get('cells') or []}
        for c in cs:
            seen[c] = None if it.get('disabled') else it.get('r')       # ausgegraut: Farbe nicht sichtbar
        if it.get('id') == 'Unknown' or it.get('unsure') or cs == want:
            open_ |= cs
    if not want or not want <= open_:
        raise ValueError('Diese Felder sind schon sicher erkannt oder leer – F8 drücken, dann erneut prüfen')
    # Ein Item hat nur eine Kachelfarbe: Nachbarn muessen zur erkannten oder zur selbst gewaehlten Seltenheit passen
    tone = ({seen.get(c) for c in want} | {rarity}) - {None}
    open_ = {c for c in open_ if c in want or not tone or seen.get(c) is None or seen.get(c) in tone}
    found = set()
    for k in range(4):
        shape = M.rot(M.shape_for(item_id), k)
        for ax, ay in shape:                             # jede Zelle der Form einmal auf das erste angeklickte Feld
            x, y = min(want)
            p = frozenset((x - ax + u, y - ay + v) for u, v in shape)
            if want <= p <= open_:
                found.add(p)
    if not found:
        raise ValueError(f'{M.item_name(item_id)} passt hier nicht: Form und angrenzende unsichere Felder stimmen nicht '
                         'überein. F8 drücken oder ein anderes Item wählen')
    same = {p: sum(1 for c in p if seen.get(c) == rarity) for p in found}
    best = [p for p in found if same[p] == max(same.values())]
    if len(best) > 1:
        raise ValueError(f'{M.item_name(item_id)} könnte hier mehrfach liegen. Bitte zuerst die Nachbarfelder bestätigen')
    return tuple(sorted(best[0]))


def hidden_stash(info: dict) -> int:
    """Lager-Teile, die das Spiel zaehlt (Kopf "LAGER n/m"), die Erkennung aber nicht gefunden hat. F9 baut trotzdem:
    diese Teile bleiben liegen und belegen weiter einen Lagerplatz, darum zieht build_plan sie vom Platz ab."""
    game, seen = info.get('game_count'), info.get('count')
    if not isinstance(game, int) or not isinstance(seen, int):
        return 0
    return max(0, game - seen)


def make_build_plan(J, V, never, keep, cap, econ, scrap, only=None, targets=frozenset(), excluded=frozenset()):
    """Arbeitsliste aus Jetzt- und Optimal-Ansicht (Format wie export_view). Gleiche Regeln wie die Seite:
    behalten = Zielwaffen + nie verkaufen + fest behalten + die seltensten bis zum Lagerplatz; Rest verkaufen.
    Ausgeschlossen (andere Waffenart, Verstaerker nur dafuer, abgewaehlte Items): immer verkaufen."""
    never = set(never) | PRIO_ITEMS                      # Prio-Items (Roboterarm) nie verkaufen, immer behalten
    ban_board = {'only': only, 'excluded': sorted(set(excluded) - set(targets))}
    banned = [s for s in V['stash'] if M.is_banned(s['id'], ban_board) and s['id'] not in never
              and s['id'] not in targets and not M.is_character(s['id'])]
    rest = [s for s in V['stash'] if s not in banned]   # ausgeschlossene Items: immer verkaufen (ausser nie verkaufen/Ziel)
    forced = _forced(rest, targets, never, keep, unsure=True)
    keep_rank = _keep_key(V, J, only)                              # behalten-Rang: Verstaerker zuletzt verkaufen
    free = sorted((s for s in rest if s not in forced), key=keep_rank, reverse=True)
    room = max(0, cap - len(forced))
    sell = [s for s in free[room:] if not s.get('from_bag')] + [s for s in free[room:] if s.get('from_bag')]
    jk = {i['k']: i for i in J['items']}
    banned_bag = any(M.is_banned(i['id'], ban_board) for i in J['items'])
    worth = V['score'] >= J['score'] * (1 + MIN_GAIN) or banned_bag   # sonst nur Lager-Ueberlauf verkaufen
    cn = lambda c: M.name(tuple(c))                    # noqa: E731
    moved = [i for i in V['items'] if i['k'] in jk and (sorted(map(cn, jk[i['k']]['c'])) != sorted(map(cn, i['c'])) or i['rot'])]
    # nur was den Rucksack verlaesst, kommt ins Lager; alles andere wird direkt umsortiert (build.actions)
    clear = [dict(id=s['id'], cells=sorted(map(cn, jk[s['k']]['c']), key=_cell_order)) for s in V['stash'] if s.get('from_bag') and s['k'] in jk]
    place_items = [i for i in V['items'] if i.get('from_stash')] + moved
    order = lambda i: (0 if M.is_character(i['id']) and not i.get('from_stash')   # noqa: E731  erst verschieben,
                       else 1 if i['id'] == 'RobotArm'                              # dann Haende (Arm, Hantel), Waffen, Rest
                       else 2 if i['id'] == 'Dumbell'
                       else 3 if any(w['k'] == i['k'] for w in V['weapons']) else 4)
    place = [(i['id'], i['r'], sorted(map(cn, i['c']), key=_cell_order), i['rr'], bool(i.get('from_stash')),
              sorted(map(cn, jk[i['k']]['c']), key=_cell_order) if i['k'] in jk else None,   # Ausgangsfelder im Rucksack
              jk[i['k']].get('rr') if i['k'] in jk else None)                               # Ausgangsdrehung
             for i in sorted(place_items, key=order)]
    bag = [dict(id=i['id'], cells=sorted(map(cn, i['c']), key=_cell_order)) for i in J['items']]
    exps = [(e['id'], sorted(map(cn, e['c']), key=_cell_order)) for e in V.get('exp_placed') or []]
    if not worth:
        clear, exps, place, bag = [], [], [], []
        rest = [s for s in J['stash'] if s not in banned]   # Lager wie jetzt: nur ueber den Platz hinaus verkaufen
        forced = _forced(rest, targets, never, keep, unsure=False)
        free = sorted((s for s in rest if s not in forced), key=keep_rank, reverse=True)
        sell = free[max(0, cap - len(forced)):]
    # Erweiterungen, die nirgends mehr passen (Rucksack am Rahmen voll ausgebaut): nutzlos, belegen nur Lagerplatz ->
    # verkaufen. V['expansions'] enthaelt nur nicht setzbare; gesetzt wird immer, was passt.
    dead = [(e['id'], e.get('r') or 'Common') for e in V.get('expansions') or [] if e['id'] not in never]
    plan = dict(sell=dead + [(s['id'], s['r']) for s in sell if not s.get('from_bag')] + [(s['id'], s['r']) for s in banned if not s.get('from_bag')],
                # erst ausraeumen, dann verkaufen: ausgeschlossene Items und was ueber den Lagerplatz hinausgeht
                sell_after=[(s['id'], s['r']) for s in banned if s.get('from_bag')]
                + [(s['id'], s['r']) for s in sell if s.get('from_bag') and s not in banned],
                clear=clear, expansions=exps, place=place, bag=bag)
    if econ and scrap is not None:                      # Schrott hart pruefen
        m = econ['mult']
        gain = sum(round(econ['sell_base'] * m.get(s['r'], 0)) for s in sell if not s.get('from_bag'))
        cost = sum(round(econ['repair_base'] * m.get(i['r'], 0)) for i in V['items'] if i.get('from_stash') and i.get('new'))
        if scrap + gain - cost < 0:
            raise ValueError(f'Schrott reicht nicht: {scrap} + {gain} − {cost} < 0')
    return plan


def _act_view(a):
    """Aktion fuer die Oberflaeche: op, id, Name, r, von (Zellen) und nach (Zellen)."""
    src, dst = a.get('src') or {}, a.get('dst') or {}
    frm = a.get('origin') or src.get('cells') or (a.get('cells') if a['op'] == 'to_lager' else None)
    to = None if a['op'] in ('to_lager', 'sell') else (dst.get('cells') or a.get('cells'))
    return dict(op=a['op'], id=a['id'], name=M.item_name(a['id']) if not M.is_expansion(a['id']) else a['id'],
                r=a.get('r'), frm=list(frm or []), to=list(to or []), where=dst.get('where'))


def useful_merges(merges, sell, V, targets=frozenset()):
    """Aufwerten im Lager (Werkbank) nur, wenn das Ergebnis gebraucht wird; sonst die beiden Teile verkaufen.
    Ketten werden von oben aufgeloest: faellt eine Stufe weg, entfallen auch die Vorstufen dafuer.
    Zielwaffen werden immer zusammengefuehrt (gesammelt, nie verkauft)."""
    sell = list(sell)
    out = list(merges)
    changed = True
    while changed:
        changed = False
        for mg in reversed(out):
            if mg['dst']['where'] != 'tmp' or mg['id'] in targets:
                continue
            res_r = UP.next_rarity(mg['id'], mg['r'])
            if (mg['id'], res_r) in sell:              # Ergebnis wuerde verkauft: lieber die Teile verkaufen
                sell.remove((mg['id'], res_r))
                sell += [(mg['id'], mg['r'])] * 2
                out.remove(mg)
                changed = True
                break
    # Lager->Rucksack-Aufwertung, deren Quelle verkauft wird, gibt es nicht (Quelle ist Teil des Plans)
    return out, sell


def drop_sold_bag_merges(merges, plan, targets=frozenset()):
    """Rucksack-Aufwertung, deren Ergebnis gleich ausgeraeumt und verkauft wird (sell_after + clear): weglassen und
    die Teile verkaufen (Fehlerfall: Erste-Hilfe-Kit erst aufgewertet 6,8 s, dann ins Lager und verkauft).
    Mehr Schrott (2x Preis der Stufe > Preis der naechsten), keine Aufwert-Zeit. Ketten von oben: faellt die obere
    Stufe weg, prueft die Schleife die naechste; Werkbank-Vorstufen loest danach useful_merges auf.
    Rueckgabe (merges, neue Arbeitsliste); plan bleibt unveraendert."""
    sell, after, clear = list(plan['sell']), list(plan.get('sell_after') or []), list(plan.get('clear') or [])
    out = list(merges)

    def cells(cs):
        return sorted(cs, key=_cell_order)

    def drop_one():
        for n in range(len(out) - 1, -1, -1):
            mg = out[n]
            if mg['dst']['where'] != 'bag' or mg['id'] in targets:
                continue
            dst, res_r = cells(mg['dst']['cells']), UP.next_rarity(mg['id'], mg['r'])
            if any(m['dst']['where'] == 'bag' and m['id'] == mg['id'] and cells(m['dst']['cells']) == dst
                   for m in out[n + 1:]):
                continue                                # obere Stufe derselben Kette folgt noch
            if (mg['id'], res_r) not in after or not any(c['id'] == mg['id'] and cells(c['cells']) == dst
                                                         for c in clear):
                continue
            after.remove((mg['id'], res_r))
            after.append((mg['id'], mg['r']))           # Ziel bleibt in der alten Stufe: ausraeumen, verkaufen
            if mg['src']['where'] == 'lager':
                sell.append((mg['id'], mg['r']))        # Quelle direkt aus dem Lager verkaufen
            else:
                clear.append(dict(id=mg['id'], cells=cells(mg['src']['cells'])))
                after.append((mg['id'], mg['r']))
            del out[n]
            return True
        return False
    while drop_one():
        pass
    return out, {**plan, 'sell': sell, 'sell_after': after, 'clear': clear}


def _cell_order(n):
    c, r = M.parse(n)
    return (r, c)


def carry_unsure(cur_items: list, new_items: list) -> list:
    """Unsicher-Markierung des neuen Scans auf die gleiche Anordnung uebertragen (sonst prueft F9 den alten Stand);
    von Hand berichtigte Items bleiben sicher."""
    def key(i):
        return str(i.get('id')), str(i.get('r')), tuple(sorted(map(str, i.get('cells') or []))), str(i.get('rot'))
    fresh = {key(i): bool(i.get('unsure')) for i in new_items}
    return [i if i.get('corrected_from') or key(i) not in fresh else {**i, 'unsure': fresh[key(i)]} for i in cur_items]


def _is_level(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= LEVEL_MAX


def _saved_level(key):
    """Gespeichertes Level aus den Einstellungen; None = nie eingetragen (die Pruefkarte fragt dann)."""
    v = _load_prefs().get(key)
    return v if _is_level(v) else None


def _disabled_cells(board) -> set:
    """Felder der vom Spiel abgeschalteten (grauen) Items, unabhaengig von der Reihenfolge der Liste."""
    return {tuple(sorted(map(str, i.get('cells') or []))) for i in board.get('items') or [] if i.get('disabled')}


def _signature(board):
    """Was die Rechnung beeinflusst: Feld-Items mit Zellen, Lager-Items, Feldform."""
    # Drehung gehoert dazu: gleiche Zellen, andere Markierungsrichtung = anderer Wert
    items = sorted((str(i.get('id')), str(i.get('r')), tuple(sorted(map(str, i.get('cells') or []))), str(i.get('rot')))
                   for i in board.get('items') or [])
    stash = sorted((str(e.get('id')), str(e.get('r'))) for e in board.get('stash') or [])
    return items, stash, tuple(sorted(map(str, board.get('cells_usable') or [])))


# ---------- F9 transparent: Fortschritt (state['run']) und „Nur planen“ (state['preview']) ----------
# Richtwerte je Aktion (s) fuer die Restzeit: Verkaufen, Aufwerten, ins Lager im Spiel gemessen;
# Setzen, Verschieben, Erweiterung sind Schaetzungen. Im Lauf durch gemessene Dauern ersetzt.
RUN_EST_S = dict(sell=4.0, merge=6.0, to_lager=1.5, place=2.5, move_bag=1.5, expansion=3.0)
RUN_EST_DEFAULT = 3.0
RUN_PHASES = ('scannen', 'rechnen', 'umbauen', 'kontrolle')
RUN_DEV_RE = re.compile(r'Abweichung|plane neu|[Üü]berspr|weggelassen|nicht gefunden', re.IGNORECASE)
RUN_MAX_DEVS = 20
RARITY_DE = dict(Common='Gewöhnlich', Uncommon='Ungewöhnlich', Rare='Selten', Epic='Episch', Super='Super',
                 Legendary='Legendär', Mythic='Mythisch', Ultimate='Ultimativ')


def _rar_de(r):
    return RARITY_DE.get(r, r or '')


def act_text(v):
    """Klartext einer Aktion (aus _act_view) fuer Spieler: 'Verkaufe Revolver (Selten)'."""
    op, name, r = v.get('op'), v.get('name') or v.get('id') or '?', v.get('r')
    rar = f' ({_rar_de(r)})' if r else ''
    if op == 'sell':
        return f'Verkaufe {name}{rar}'
    if op == 'to_lager':
        return f'Lege {name} ins Lager'
    if op == 'expansion':
        return f'Lege {M.EXPANSION_NAMES.get(v.get("id"), "Erweiterung")} an'
    if op == 'place':
        return f'Setze {name}{rar} aus dem Lager ein'
    if op == 'move_bag':
        return f'Verschiebe {name}{rar}'
    if op == 'merge':
        nxt = M.ORDER[M.ORDER.index(r) + 1] if r in M.ORDER[:-1] else None
        where = ' im Rucksack' if v.get('where') == 'bag' else ' an der Werkbank'
        return f'Werte {name} auf ({_rar_de(r)} → {_rar_de(nxt)}){where}' if nxt else f'Werte {name} auf{where}'
    return f'{op} {name}'


def run_step_view(a):
    """Rohe Aktion -> Anzeige mit Klartext (op, id, name, r, frm, to, where, rr, text)."""
    v = _act_view(a)
    return {**v, 'rr': a.get('rr') or 0, 'text': act_text(v)}


def _run_phase_of(text):
    """F9-Statustext -> 'dev' (Abweichung) | 'umgebaut' | Phase | None (unbekannt: Phase bleibt)."""
    t = re.sub(r'^\d\d:\d\d:\d\d\s*', '', text or '')
    low = t.lower()
    if RUN_DEV_RE.search(t):
        return 'dev'
    if 'umgebaut' in low:
        return 'umgebaut'
    if 'plan' in low or 'rechn' in low:
        return 'rechnen'
    if 'erfass' in low or low.startswith('läuft') or 'scan' in low:
        return 'scannen'
    if 'aktion' in low:
        return 'umbauen'
    return None


def _run_reason(text):
    """Abweichungs-Grund aus dem Statustext: Zeit, 'F9 …:'-Praefix und '– erfasse und plane neu' weg."""
    t = re.sub(r'^\d\d:\d\d:\d\d\s*', '', text or '')
    t = re.sub(r'^F9(?: Anlauf \d+)?:\s*', '', t)
    if t.startswith(RUN_SKIP_PREFIX):                    # 'Übersprungen: Name – Grund' -> 'übersprungen: Grund'
        t = 'übersprungen: ' + t.split(' – ', 1)[-1]
    return re.sub(r'\s*[–-]\s*erfasse und plane neu\s*$', '', t).strip() or 'Abweichung'


def run_eta(steps, cur, step_age, durs):
    """Restzeit (s): offene Schritte nach Richtwert bzw. gemessener Dauer, plus Rest des laufenden Schritts."""
    def est(op):
        got = durs.get(op) or []
        return sum(got) / len(got) if got else RUN_EST_S.get(op, RUN_EST_DEFAULT)
    rest = sum(est(s['op']) for s in steps if s['state'] == 'open')
    if cur is not None and 0 <= cur < len(steps):
        rest += max(0.0, est(steps[cur]['op']) - step_age)
    return round(rest, 1)


RUN_SKIP_PREFIX = 'Übersprungen:'


def _run_skip_step(T, step, text):
    """'Übersprungen: Name – Grund' (Builder): Schritt ueber den Namen ab dem laufenden Schritt suchen, weil
    abhaengige Schritte ohne eigenen on_step uebersprungen werden. Sonst bleibt der laufende Schritt."""
    m = re.match(r'^' + RUN_SKIP_PREFIX + r'\s*(.+?)\s+–\s', text or '')
    if not m:
        return step
    name, start = m.group(1), max(step or 0, 0)
    hits = [j for j, a in enumerate(T['acts']) if j >= start and j not in T['fails'] and name in (a['name'], a['id'])]
    return hits[0] if hits else step


def _new_run_track(rid, now):
    return dict(rid=rid, t0=now, phase='scannen', attempt=0, acts=[], cur=-1, step_t=now, durs={}, devs=[],
                history=[], base=0, done_prev=0, checked=False, fails={}, end=None, outcome=None, wall=time.time())


def _show_file(path):
    """Ordner mit markierter Datei oeffnen (nur Windows; der Spieler hat gerade auf „Bericht erstellen“ gedrueckt)."""
    if sys.platform != 'win32':
        return
    try:
        import subprocess
        subprocess.Popen(['explorer.exe', '/select,', path])
    except OSError as e:
        LOG.info('Ordner nicht zu oeffnen: %s', e)


class App:
    """Zustand und Rechen-Steuerung; alle Zugriffe ueber self.lock."""
    assigned = ()
    sell_fixed = frozenset()         # Items, die der Spieler selbst auf „Verkaufen“ gestellt hat

    def __init__(self, quick_s=QUICK_S, deep_s=DEEP_S, procs=PROCS):
        self.quick_s, self.deep_s, self.procs = quick_s, deep_s, procs
        self.lock = threading.Lock()
        self.board, self.loaded, self.ref = None, None, None
        self.board_up, self.merges = None, []          # Board nach dem Aufwerten (Grundlage der Rechnung) + Schritte
        self.last_sweep = None                         # Zeitpunkt des letzten vollstaendigen F8-Scans (F9 nutzt ihn)
        # Charakterlevel (Sheriffstern: Nachladedauer -0,5 % je Level); None = noch nie eingetragen -> Pruefkarte fragt
        self.level_lock = threading.Lock()
        self.plan_only_lock = threading.Lock()
        self.char_level, self.threat_level = _saved_level('char_level'), _saved_level('threat_level')   # None = nie
        self.weights = {} if self.char_level is None else {'sheriff_reload': self.char_level * LEVEL_RELOAD}
        if self.threat_level is not None:
            self.weights['threat'] = self.threat_level
        self.corrections = {}
        self.assigned = []               # von Hand zugewiesene Items ueber mehrere Felder (assign_item)
        self.plan = None                  # dict(place, lval, score, t = Zeitpunkt der letzten Verbesserung)
        self.job_t0 = time.monotonic()    # Beginn der laufenden Rechnung (F9: Tendenz abwarten)
        self.views = None                 # Cache fuer export_view, None = neu bauen
        self.rev = 0                      # steigt bei jeder Aenderung von Board oder Plan
        self.status, self.error = ST_IDLE, None
        self.progress = dict(phase='', pct=0.0, elapsed=0.0, iterations=0, busy=False)
        self.job_id, self.stop, self.thread = 0, None, None
        self.stash_state = None           # Lager aus mehreren Scans (stash_merge)
        self.auto = None                  # AutoScanner, in main() gestartet
        self.auto_status = ''
        self._sweep_lock = threading.Lock()
        self._build_lock = threading.Lock()
        self._update_lock = threading.Lock()             # Update laden/einlesen/Neustart nie gleichzeitig
        self.boot = os.urandom(8).hex()                  # Kennung dieses Starts (steht in der ausgelieferten Seite)
        self._restarting = False
        self.halt = threading.Event()      # Stopp-Knopf / F10: bricht F8 und F9 ab
        self.never_sell = _load_never()
        self.targets = _load_targets()    # Zielwaffen sammeln (dauerhaft)
        self.sell_fixed = {i for i in _load_prefs().get('sell_fixed') or [] if isinstance(i, str)}   # selbst gewaehlt
        self.excluded = _load_excluded()  # abgewaehlte Items: nie einplanen, immer verkaufen (dauerhaft)
        self.keep_once = set()            # 'id@list_y' je Scan behalten (Knopf auf der Seite)
        self.lager_cap = LAGER_CAP_DEFAULT
        self.holds = self._init_holds()  # Haltezeiten Maus (s); im Spiel einstellbar 0,1-3 s; gespeichert
        # 'alle' | 'nah' | 'fern' (nur diese Waffenart planen, andere verkaufen); gespeichert, Standard Fernkampf
        self.weapon_mode = _load_prefs().get('weapon_mode', WEAPON_MODE_DEFAULT)
        self.void_keep = _load_void_keep()
        self.coop_mode, self.coop_cross = self._init_coop()   # Koop experimentell: 'aus' (Standard) | 'auto' | 'an'
        self.scrap = None                 # Schrott-Bestand (vom Spieler eingetragen oder beim Scan abgelesen)
        self.scrap_manual = False         # True: der eingetragene Wert gilt, der Scan ueberschreibt ihn nicht
        self.sweep_status = ''
        self._report_lock, self.last_report, self.started = threading.Lock(), None, time.monotonic()
        self.sweep_error = None           # letzter F8-Durchlauf: None = ok, sonst Abbruchgrund (F9 endet dann)
        self.build_info = dict(active=False)   # F9 live: laufender Schritt, Zellen, ganze Arbeitsliste (Oberflaeche)
        self.build_result = None          # F9: Vorher/Nachher des letzten Umbaus (bleibt bis zum naechsten Umbau)
        self.detect_seq = 0               # zaehlt uebernommene Erkennungen (F9: 'nachher' nur aus einem Scan nach dem Umbau)
        self.economy = _load_economy()
        # Reparatur-Faktor des Spiels (alle 8 Tage +1, live 12.12.: Tag >= 9, Rechner rechnete x1 -> F9 lief ohne
        # Schrott in gescheiterte Aufwertungen). Gemessen von F9 an der echten Schrottanzeige oder aus dem Spieltag.
        _rm = _load_prefs().get('repair_mult') or {}
        self.repair_mult = int(_rm.get('n') or 1) if isinstance(_rm, dict) else 1
        self.repair_mult_src = (_rm.get('src') if isinstance(_rm, dict) else None) or 'Standard'
        self.scale_mode = self._init_scale_mode()
        # F9 transparent: Fortschritt (run_track -> state['run']), „Nur planen“ (gespeichert) und Nachbau-Liste.
        # Frische Installation (keine einstellungen.json) -> Erststart-Karte und F9 zeigt nur die Anleitung;
        # eine vorhandene Datei bleibt, wie sie ist (fehlt dort 'plan_only', gilt weiter „Automatisch“).
        self.first_run = not os.path.exists(PREFS_FILE)
        self.plan_only = _load_prefs().get('plan_only', self.first_run) is True
        self.run_track, self.preview = None, None

    # ---------- Eingaben ----------
    def _soft_excluded(self) -> set:
        """Pistolen der Standardliste, die der Spieler nicht selbst auf „Verkaufen“ gestellt hat."""
        return (set(self.excluded) & DEFAULT_EXCLUDED) - self.sell_fixed

    def _excluded_now(self, board) -> set:
        """Abgewaehlte Items fuer dieses Board. Standard-Pistolen fallen nur weg, wenn andere Waffen beide Haende
        fuellen (live 13.12.2026: F9 verkaufte einem Anfaenger die Pistole bei freier Hand)."""
        soft = self._soft_excluded()
        if soft and not other_weapons_fill_hands({**board, 'only': self.weapon_mode if self.weapon_mode in ('nah', 'fern')
                                                  else None}, self.excluded - self.targets):
            return set(self.excluded) - soft
        return set(self.excluded)

    def _fix_sell(self, item_id, on):
        """Der Spieler hat selbst entschieden: merken, ob „Verkaufen“ fest gilt."""
        fixed = self.sell_fixed | {item_id} if on else self.sell_fixed - {item_id}
        if fixed != self.sell_fixed:
            self.sell_fixed = fixed
            _update_prefs({'sell_fixed': sorted(fixed)})

    def set_board(self, board, source='board', base=None):
        """Board pruefen, Korrekturen merken/anwenden und Rechnung starten. ValueError bei kaputtem Format."""
        if not isinstance(board, dict):
            raise ValueError('Board muss ein JSON-Objekt sein')
        board = self._apply_corrections(board) if source == 'scan' else board
        targets = self.targets            # nie mutiert, nur ersetzt: Lesen ohne Lock (Aufrufer koennen ihn halten)
        board = {**board, 'only': self.weapon_mode if self.weapon_mode in ('nah', 'fern') else None,
                 'excluded': sorted(self._excluded_now(board) - targets)}   # Zielwaffen haben Vorrang
        skips = getattr(self, 'run_skips', None)
        if skips:                                        # in diesem F9-Lauf gescheiterte Aufwertungen bleiben weggelassen,
            old = {tuple(x) for x in board.get('no_merge') or []}   # auch nach einem neuen Scan (live 11.12.2026: 3x MP)
            board = {**board, 'no_merge': [list(x) for x in sorted(old | skips)]}
        up_board, merges = UP.plan(merge_board(self._with_coop(board), targets))
        up_board = {**{k: v for k, v in up_board.items() if k != 'no_merge'}, 'only': board['only'],
                    'excluded': board['excluded'],
                    **({'no_merge': board['no_merge']} if 'no_merge' in board else {})}   # Koop-Einstellung wirkt nur auf die Rechnung                 # erst aufwerten (2 gleiche -> 1 hoehere Stufe), dann planen
        up_board = with_must(up_board, getattr(self, 'void_keep', {}))
        try:
            loaded = M.load_board(up_board)
        except (TypeError, AttributeError, KeyError) as e:  # falsche Typen in Feldern -> wie Formatfehler behandeln
            raise ValueError(f'Board-Format ungueltig: {e}') from e
        wg = M.make_weights(self._eval_overrides(), coop=M.coop_config(up_board))
        ref = M.resolve_ambiguous(loaded['insts'], loaded['place'], loaded['cellset'], wg, M.known_rot(up_board))
        with self.lock:
            if base is not None and self.board is not base:  # ein Scan kam dazwischen: nichts Neueres ueberschreiben
                raise StaleBoard('Der Rucksack wurde inzwischen neu erfasst – bitte die Karte noch einmal ansehen')
            if source == 'board':
                self._remember_corrections(board)
            self.board, self.loaded, self.ref = board, loaded, ref
            self.board_up, self.merges = up_board, merges
            self.plan, self.views, self.error = None, None, None
            self.rev += 1
            # unter der Sperre starten: der naechste Auftrag wartet mit join() auf diesen, das geht nur nach dem Start
            self._new_job_locked().start()

    def _replan(self, board):
        """Nach einer Einstellungsaenderung neu rechnen. Kam inzwischen ein Scan oder „Neu beginnen“ dazwischen, gilt
        der neue Stand: nie einen alten Rucksack zurueckholen."""
        while board is not None:
            try:
                return self.set_board(_raw_board(board), source='settings', base=board)
            except StaleBoard:
                with self.lock:
                    board = self.board

    @staticmethod
    def _init_scale_mode() -> str:
        """Gespeicherten Skalier-Modus laden und an autocap geben; ungueltig oder fehlend -> aus."""
        mode = _load_prefs().get('scale_mode', SCALE_DEFAULT)
        if mode not in ('aus', 'auto'):
            LOG.warning('Skalier-Modus %r unbekannt, nehme %s', mode, SCALE_DEFAULT)
            mode = SCALE_DEFAULT
        try:
            importlib.import_module(__package__ + '.autocap').set_scale_mode(mode)
        except ImportError as e:  # ohne Bildaufnahme: Modus nur merken
            LOG.info('autocap nicht importierbar (%s), Skalier-Modus nur gespeichert', e)
        return mode

    def set_scale_mode(self, mode):
        """POST /scale: Skalier-Modus 'aus'|'auto' setzen und dauerhaft speichern (ValueError bei anderem Wert)."""
        if mode not in ('aus', 'auto'):
            raise ValueError("Skalier-Modus muss 'aus' oder 'auto' sein")
        importlib.import_module(__package__ + '.autocap').set_scale_mode(mode)
        _update_prefs({'scale_mode': mode})
        with self.lock:
            self.scale_mode = mode
            self.rev += 1
        LOG.info('Skalier-Modus: %s', mode)

    def scale_state(self, game: dict) -> dict:
        """Aufloesung des Spiels (Fenster, sonst letzte Aufnahme), Faktor und Hinweis fuer die Oberflaeche."""
        try:
            autocap = importlib.import_module(__package__ + '.autocap')
        except ImportError:
            return dict(mode=self.scale_mode, width=None, height=None, hint='', warning='')
        size = tuple(game['size']) if game.get('size') else None
        return autocap.scale_info(size, self.scale_mode, autocap.last_bars())

    def game_state(self) -> dict:
        """Laeuft das Spiel (Fenster von Deadly Days gefunden)? Fuer die Anzeige 'scharf'; hoechstens alle 2 s
        gesucht. available=False: keine Windows-Bildschirmerfassung (z. B. Tests unter WSL)."""
        now = time.monotonic()
        cache = getattr(self, '_game_cache', None)
        if cache and now - cache[0] < GAME_CHECK_S:
            return dict(cache[1])
        try:
            autocap = importlib.import_module(__package__ + '.autocap')
            hwnd = autocap.find_game()
            st = dict(available=True, running=hwnd is not None, size=autocap.client_size(hwnd) if hwnd else None)
        except Exception as e:  # ohne Windows/ctypes: Anzeige ohne Spielstatus, Grund im Log
            LOG.debug('Spielsuche nicht moeglich: %s', e)
            st = dict(available=False, running=False)
        self._game_cache = (now, st)
        return dict(st)

    def skip_merge(self, item):
        """Aufwerten (id, Seltenheit) fuer diesen Lauf weglassen und neu rechnen (UP.plan beachtet board['no_merge'])."""
        with self.lock:
            board = self.board
        if board is None:
            return
        self.run_skips = set(getattr(self, 'run_skips', None) or ()) | {tuple(item)}
        skip = sorted({tuple(x) for x in board.get('no_merge') or []} | {tuple(item)})
        LOG.info('Aufwerten weggelassen: %s', skip)
        self.set_board({**_raw_board(board), 'no_merge': [list(x) for x in skip]},
                       source='replan')

    def replan(self):
        """Mit dem letzten Board neu rechnen (z. B. nach geaenderter Werkbank-Grenze)."""
        with self.lock:
            board = self.board
        if board is not None:
            self.set_board(_raw_board(board), source='replan')

    def save_build(self, name, which='optimal'):
        """Top-Build ablegen (Vorher = jetzt, Nachher = Plan oder jetzt)."""
        with self.lock:
            if self.views is None and self.loaded is not None:
                self.views = self._build_views()
            views, loaded = self.views, self.loaded
        grid = dict(cells=sorted([x, y] for x, y in loaded['cellset'])) if loaded else None
        return BL.save(name, views, grid, which)

    def set_werkbank(self, data):
        """POST /werkbank {max: Seltenheit|null, reset_learned: bool}: Aufwert-Obergrenze von Hand."""
        if not isinstance(data, dict):
            raise ValueError('Werkbank: JSON-Objekt erwartet')
        if 'plus' in data:                               # Werkbank-Upgrade (ueber Lila) einmalig bestaetigt
            UP.set_plus(data['plus'])
        if 'max' in data or data.get('reset_learned'):
            UP.set_max(data.get('max') or None, bool(data.get('reset_learned')))
        self.replan()

    def set_settings(self, overrides):
        """Gewichte uebernehmen (ValueError bei ungueltigen Werten) und neu rechnen, falls ein Feld da ist."""
        if not isinstance(overrides, dict):
            raise ValueError('Einstellungen muessen ein Objekt sein')
        with self.lock:                                  # lesen und schreiben zusammen: sonst gewinnt ein alter Stand
            merged = {**self.weights, **overrides}
            M.make_weights(merged)                       # wirft bei ungueltigen Werten, bevor etwas gilt
            self.weights = merged
            board = self.board
        if board is not None:
            self._replan(board)
        else:
            with self.lock:
                self.rev += 1

    def scan(self):
        """Spielfenster sicher aufnehmen (autocap) und erkennen. Gibt den Status-Text zurueck."""
        try:
            autocap = importlib.import_module(__package__ + '.autocap')
            detect_items = importlib.import_module(__package__ + '.detect_items')
        except ImportError as e:
            LOG.warning('Erkennung nicht importierbar: %s', e)
            return self._set_status(ST_NO_DETECT)
        img, res, why = None, None, ''
        try:
            img, why = autocap.capture()
            if img is None:
                return self._set_status(f'Keine Aufnahme: {why}')
            res = detect_items.detect(img)
            self._keep_shot(img, res)                    # fuer die Pruefkarte: echter Ausschnitt je Item
        except Exception as e:  # Erkennung ist fremder Code; Fehler sichtbar machen, Server laeuft weiter
            LOG.exception('Erkennung fehlgeschlagen')
            return self._set_status(f'Erkennung fehlgeschlagen: {e}')
        finally:
            self._store_diag(autocap, img, res, why)
        if res is None:
            return self._set_status(importlib.import_module(__package__ + '.phase').no_inventory_reason(img))
        try:
            self.apply_detection(res, keep_diag=True)    # Diagnose gehoert zu genau diesem Bild: behalten
        except ValueError as e:
            return self._set_status(f'Erkanntes Feld unbrauchbar: {e}')
        return self.status

    @staticmethod
    def _keep_problem(autocap, diag, res, size):
        """Inventar nicht erkannt oder ein Item „Unknown“: unveraenderte Aufnahme des Spielfensters zur Fehlersuche ablegen (nur lokal, eine
        Datei, wird ueberschrieben). Nicht im Kampf oder bei schwarzem Bild."""
        raw = getattr(autocap, '_STATE', {}).get('raw')
        unknown = any(i.get('id') == 'Unknown' for i in (res or {}).get('items') or [])
        if (res is not None and not unknown) or raw is None or {'phase', 'black'} & {r['key'] for r in diag['rows']}:
            return
        from PIL import Image

        from .auto import SAVE_DIR
        path = os.path.join(os.path.dirname(SAVE_DIR), 'problembild.png')
        os.makedirs(os.path.dirname(path), exist_ok=True)
        Image.fromarray(raw).save(path)
        LOG.warning('Aufnahme gespeichert: %s (Spielbild %s, Farben %s)', path, size, autocap.ADAPT.model.name)

    def _store_diag(self, autocap, img, res, why):
        """Diagnose zur letzten Aufnahme merken (state['diag']); Fehler hier stoeren den Scan nie."""
        try:
            win = autocap.window_info()
            size = tuple(win['client']) if win else None
            diag = importlib.import_module(__package__ + '.diagnose').report(
                win, autocap.scale_info(size, self.scale_mode, autocap.last_bars()), img, res, why)
            if not diag['ok']:
                LOG.warning('Diagnose: %s – %s', diag['cause'], diag['fix'])
                self._keep_problem(autocap, diag, res, size)
        except Exception:  # Diagnose ist Zusatz: nur ins Log; eine alte Diagnose gilt fuer dieses Bild nicht
            LOG.exception('Diagnose fehlgeschlagen')
            with self.lock:
                self.diag = None
                self.rev += 1
            return
        with self.lock:
            self.diag, self.diag_t = diag, time.monotonic()
            self.rev += 1

    # ---------- Update per Knopfdruck (rechner/updater.py; eingespielt vom festen Starter beim Neustart) ----------
    def update_state(self) -> dict:
        root = UPD.app_root()
        out = dict(version=__version__, available=root is not None, ready=False, message='', probation=False)
        if root is None:
            out['message'] = 'Update nur in der Exe (Quelltextbetrieb: git pull)'
            return out
        try:
            from starter import apply as A
            P = A.paths(root)
            st = A.read_state(P)
            out.update(ready=os.path.isfile(os.path.join(P['ready'], 'manifest.json')), probation=bool(st.get('probation')),
                       message=(A.LAST or {}).get('message') or st.get('message') or '')
        except ImportError:
            out.update(available=False, message='Starter ohne Update-Funktion (altes Voll-ZIP)')
        return out

    def update_action(self, action: str, body: dict) -> dict:
        """POST /update/<check|download|file|restart|confirm>; Fehler als Klartext (ValueError -> 400)."""
        root = UPD.app_root()
        if root is None and action != 'check':
            raise ValueError('Update nur in der Exe möglich')
        try:
            if action == 'check':
                info = UPD.check(__version__)
                return {k: v for k, v in info.items() if not k.startswith('_')}
            from starter import apply as A
            if action != 'check' and not A.holds_lock():
                raise ValueError('Update nur im zuerst gestarteten Fenster des Rechners möglich')
            if action in ('download', 'file'):
                if not self._update_lock.acquire(blocking=False):
                    raise ValueError('Ein Update wird gerade schon geladen')
                try:
                    if action == 'download':
                        return UPD.download_and_stage(root, __version__)
                    import base64
                    blob = base64.b64decode(str(body.get('data') or ''), validate=True)
                    return UPD.stage_from_file(root, blob, __version__)
                finally:
                    self._update_lock.release()
            if action == 'confirm':
                if body.get('boot') != self.boot:            # alter Browsertab einer frueheren Version
                    raise ValueError('Seite stammt von einem früheren Start – neu laden')
                if not A.confirm(root, __version__):
                    raise ValueError('Bestätigung nicht gespeichert – wird wiederholt')
                return self.update_state()
            if action == 'restart':
                return self._update_restart(root)
        except UPD.UpdateCheckError as e:
            raise ValueError(str(e)) from e
        raise ValueError(f'Unbekannte Update-Aktion: {action}')

    def _update_restart(self, root):
        """Neu starten, damit der Starter das bereitgelegte Update einspielt. Nicht waehrend F8/F9."""
        # Dieselben Sperren wie F8/F9 reservieren und behalten (der Prozess endet gleich): danach startet kein
        # F8/F9 mehr, das os._exit mitten im Lauf treffen koennte.
        held = []
        for lock in (self._update_lock, self._build_lock, self._sweep_lock):
            if not lock.acquire(blocking=False):
                for h in held:
                    h.release()
                raise ValueError('Gerade läuft F8, F9 oder ein Update-Download – erst danach neu starten')
            held.append(lock)
        import subprocess
        flags = getattr(subprocess, 'DETACHED_PROCESS', 0) | getattr(subprocess, 'CREATE_NEW_PROCESS_GROUP', 0)
        self._restarting = True                          # vor allem anderen: gehaltene Sperre ist kein F9-Lauf
        # Harter Ausstieg unabhaengig vom Fenster und von allem, was danach blockieren koennte (Fenster, Logging):
        # der Prozess endet sicher, die Sperre wird frei, der neue Prozess spielt das Update ein.
        killer = threading.Timer(RESTART_EXIT_S, os._exit, args=(0,))
        killer.daemon = True
        try:
            subprocess.Popen([sys.executable], cwd=root, creationflags=flags, close_fds=True)   # wartet auf unsere Sperre
        except OSError as e:
            self._restarting = False
            for h in held:
                h.release()
            raise ValueError(f'Neustart nicht möglich: {e}') from e
        try:
            killer.start()
        except RuntimeError:                             # kein Thread moeglich: sofort gehen, Kind wartet auf Sperre
            os._exit(0)
        LOG.info('Neustart fuer Update angestossen')

        def leave():
            time.sleep(0.8)
            try:
                import webview
                for w in list(webview.windows):
                    w.destroy()
            except Exception:  # Browserbetrieb: kein Fenster
                LOG.debug('kein Fenster zu schliessen')
            time.sleep(4)
            os._exit(0)
        try:
            threading.Thread(target=leave, daemon=True).start()
        except RuntimeError:                             # Fenster bleibt; der Notausstieg-Timer beendet den Prozess
            LOG.warning('Schliess-Thread nicht startbar, Notausstieg folgt')
        return dict(restarting=True)

    def make_report(self, comment, page=None, size=None) -> dict:
        """POST /report („Problem melden“): alles zur Fehlersuche in EINE HTML-Datei (bericht.py), nur auf diesem PC.
        Nimmt einmal das Spielfenster auf (ohne Maus). Rueckgabe dict(file, folder, mb, why)."""
        from . import bericht as BR
        if not isinstance(comment, str) or len(comment) > BR.COMMENT_MAX:
            raise ValueError(f'Der Kommentar darf höchstens {BR.COMMENT_MAX} Zeichen haben')
        if page is not None and (not isinstance(page, str) or len(page) > REPORT_PAGE_MAX):
            page = None                                  # zu gross: Bericht ohne Programmansicht
        ok = isinstance(size, list) and len(size) == 2 and all(isinstance(v, int) and 200 <= v <= 8000 for v in size)
        if not self._report_lock.acquire(blocking=False):
            raise ValueError('Ein Bericht wird gerade schon erstellt')
        try:
            d = dict(version=__version__, time=time.strftime('%d.%m.%Y %H:%M:%S'), comment=comment, page=page,
                     page_size=size if ok else None, runs=RL.read_runs(RUNLOG_FILE), sweep_error=self.sweep_error)
            tech = {'Version': __version__, **BR.system(), 'Läuft seit (min)': round((time.monotonic() - self.started) / 60)}
            try:
                autocap = importlib.import_module(__package__ + '.autocap')
                img, why, raw, direct = autocap.capture_for_report()
                d['capture_error'] = '' if img is not None else why
                if direct:
                    d.update(image=img, raw=raw)
                elif img is not None or autocap.screen_used():
                    d['no_pictures'] = True
                if autocap.screen_used():                # die Seite zeigt Ausschnitte aus solchen Aufnahmen
                    d['page'] = None
                if img is not None:
                    d['detect'] = importlib.import_module(__package__ + '.detect_items').detect(img)
                self._store_diag(autocap, img, d.get('detect'), why)
                win = autocap.window_info() or {}
                tech.update({'Spielbild': win.get('client'), 'Fenstermodus': win.get('mode'), 'Monitor': win.get('monitor'),
                             'Windows-Skalierung (%)': win.get('dpi_scale'), 'Ausschnitt': autocap.ADAPT.box,
                             'Farbanpassung': autocap.ADAPT.model.name, 'Gamma': round(autocap.ADAPT.model.gamma, 3),
                             'Lagerkopf gefunden': autocap.ADAPT.found})
            except Exception as e:  # gerade wenn etwas kaputt ist, muss der Bericht trotzdem entstehen
                LOG.exception('Bericht: Aufnahme oder Erkennung fehlgeschlagen')
                d['crash'] = f'{type(e).__name__}: {e}'
            d['shots'] = [(time.strftime('%H:%M:%S', time.localtime(t)), i, w) for t, i, w in BR.SHOTS.all()]
            try:
                d['state'] = {k: v for k, v in self.state().items() if k not in ('tunable', 'economy', 'update')}
            except Exception as e:
                LOG.exception('Bericht: Zustand nicht lesbar')
                d['state'] = dict(error=f'Zustand nicht lesbar: {e}')
            d['diag'] = getattr(self, 'diag', None)
            d['log'] = BR.tail(os.path.join(os.path.dirname(RUNLOG_FILE), 'rechner.log'))   # zuletzt: mit allem von eben
            tech.update({f'Einstellung {k}': json.dumps(v, ensure_ascii=False) for k, v in _load_prefs().items()})
            d['tech'] = tech
            why = [h for h, _ in BR.findings(d)]
            try:
                path = BR.save(REPORT_DIR, BR.render(d))
            except OSError as e:
                LOG.exception('Bericht nicht gespeichert')
                raise ValueError(f'Datei nicht speicherbar unter {REPORT_HINT}: {e.strerror or e}') from e
        finally:
            self._report_lock.release()
        self.last_report = path
        LOG.info('Problem-Bericht erstellt: %s', os.path.basename(path))
        _show_file(path)
        return dict(file=os.path.basename(path), folder=REPORT_HINT, mb=round(os.path.getsize(path) / 1e6, 1), why=why)

    def diagnose_now(self):
        """Einmal nur das Spielfenster aufnehmen und pruefen (ohne Maus, ohne neuen Plan)."""
        try:
            autocap = importlib.import_module(__package__ + '.autocap')
            detect_items = importlib.import_module(__package__ + '.detect_items')
        except ImportError as e:
            LOG.warning('Diagnose nicht moeglich: %s', e)
            return
        img, res, why = None, None, ''
        try:
            img, why = autocap.capture()
            res = detect_items.detect(img) if img is not None else None
        except Exception as e:  # Erkennung fehlgeschlagen: trotzdem Fenster-Diagnose zeigen
            LOG.exception('Diagnose-Aufnahme fehlgeschlagen')
            why = str(e)
        self._store_diag(autocap, img, res, why)

    def build_plan(self):
        """Arbeitsliste fuer F9 aus dem besten Plan: verkaufen, ins Lager, Erweiterungen, einsetzen."""
        with self.lock:
            if self.views is None and self.loaded is not None:
                self.views = self._build_views()
            views = self.views
            never, keep, cap, econ, scrap = set(self.never_sell), set(self.keep_once), self.lager_cap, self.econ_eff(), self.scrap
            never |= must_ids(self.board, getattr(self, "void_keep", {}))   # Pflicht-Items nie verkaufen, auch wenn sie nicht passen
            # Wert unbekannt (unsicher erkannt, ausgegraut mit geratener Seltenheit): nie verkaufen (unumkehrbar;
            # live 12.12.: ausgegraute Teslaspule verkauft)
            never |= {i.get('id') for i in (self.board or {}).get('items') or [] if i.get('unsure') or i.get('disabled')}
            targets, excluded = set(self.targets), self._excluded_now(self.board or {})
            merges, info = list(self.merges), (self.board or {}).get('stash_info') or {}
            doubt = scan_doubt(self.board)
        if doubt:
            raise ValueError(doubt)
        if not views or not views.get('optimal'):
            raise ValueError('Noch kein Plan – erst F8, dann warten, bis der Plan steht')
        soft = self._soft_excluded() & excluded
        if soft:                                         # die anderen Waffen passen doch nicht hinein: Pistole behalten
            hands = sum(int(round((M.weapon_base(i['id'], i['r']) or {'hands': 0})['hands']))
                        for i in views['optimal']['items'] if is_weapon(i['id']))
            if hands < HANDS:
                excluded, never = excluded - soft, never | soft
        if info.get('scrolling') and not info.get('complete'):
            raise ValueError(f'Lager nur teilweise erfasst ({info.get("count")} Items) – erst F8, bis „Alle erfasst“ steht')
        hidden = hidden_stash(info)
        if hidden > STASH_MISS_MAX:                      # live 12.12.: 9 von 26 erkannt (Item hing am Zeiger, Leiste
            raise ValueError(                            # verdeckt) -> Plan zerlegte den Build. Nie mit grosser Luecke
                f'Lager nicht vollständig gelesen: {info.get("count")} erkannt, Spiel zeigt {info.get("game_count")}. '
                'Hängt ein Item am Mauszeiger? Ablegen, dann F8.')
        if hidden:                                       # nicht erkannte Teile bleiben liegen, belegen aber Platz
            LOG.warning('F9: Lager %s erkannt, Spiel zeigt %s – %d Teil(e) bleiben liegen, Platz freigehalten',
                        info.get('count'), info.get('game_count'), hidden)
        elif info.get('game_count') is not None and info['game_count'] != info.get('count'):
            LOG.warning('F9: Lager %s erkannt, Spiel zeigt %s – baue trotzdem', info.get('count'), info['game_count'])
        plan = make_build_plan(views['jetzt'], views['optimal'], never, keep, max(0, cap - hidden), econ, None,
                               only=self.weapon_mode if self.weapon_mode in ('nah', 'fern') else None, targets=targets,
                               excluded=excluded)
        merges, plan = drop_sold_bag_merges(merges, plan, targets)
        merges, plan['sell'] = useful_merges(merges, plan['sell'], views['optimal'], targets)
        warn = target_warning(views['optimal']['stash'], targets, cap)
        if warn:
            LOG.warning('F9: %s', warn)
        if econ and scrap is not None:                   # Schrott hart pruefen, inkl. Reparaturen fuers Aufwerten
            m = econ['mult']
            val = lambda lst: sum(round(econ['sell_base'] * m.get(r, 0)) for _, r in lst)   # noqa: E731
            first, late = val(plan['sell']), val(plan['sell_after'])
            bag_rep = UP.repair_cost([g for g in merges if g['dst']['where'] == 'bag'], econ) or 0
            cost = (sum(round(econ['repair_base'] * m.get(i['r'], 0)) for i in views['optimal']['items']
                        if i.get('from_stash') and i.get('new')) + (UP.repair_cost(merges, econ) or 0))
            # Reihenfolge wie build.actions: Verkaeufe -> Aufwerten im Rucksack -> Raeumen + spaete Verkaeufe -> Rest
            merge_cost = UP.repair_cost(merges, econ) or 0
            if scrap + first - bag_rep < 0:
                raise ScrapShort(f'Schrott reicht nicht für die ersten Aufwertungen: {scrap} + {first} − {bag_rep} < 0',
                                 bag_rep - scrap - first, merge_cost, scrap + first)
            if scrap + first + late - cost < 0:
                raise ScrapShort(f'Schrott reicht nicht: {scrap} + {first + late} − {cost} < 0',
                                 cost - scrap - first - late, merge_cost, scrap + first + late)
        plan['merges'] = merges
        return plan

    def run_build(self):
        """F9 = Autopilot: erfassen (F8), Plan abwarten, umbauen mit Kontrolle je Aktion; bei Abweichung neu
        erfassen und neu planen (hoechstens BUILD_TRIES Anlaeufe). Halt nur, wenn der Spieler eingreift.
        Vorher/Nachher steht in self.build_result (Status 'läuft' bis zum Ende)."""
        try:
            build = importlib.import_module(__package__ + '.build')
            autocap = importlib.import_module(__package__ + '.autocap')
        except ImportError as e:
            return self._set_status(f'Umbau nicht verfuegbar: {e}')
        why = untested_screen(self.game_state().get('size'))
        if why:
            self._set_sweep(why)
            return self._set_status(why)
        if not self._build_lock.acquire(blocking=False):
            return self.status                           # laeuft schon
        # F9 besitzt die Maus fuer den ganzen Lauf; F8 (sweep_scan) wird solange abgewiesen, die eigenen
        # Scans geben den Besitz kurz ab (_f9_sweep). Laeuft gerade ein F8-Durchlauf, erst dessen Ende abwarten.
        if not self._sweep_lock.acquire(timeout=SWEEP_WAIT_S):
            self._build_lock.release()
            return self._set_status('F9 nicht gestartet: F8-Durchlauf läuft noch')
        self.halt.clear()
        self.run_skips = set()                           # Weglassen gilt je F9-Lauf
        tr = self._build_begin()
        runlog = RL.RunLog(RUNLOG_FILE, 'Automatisch')   # run_build ist immer der Autopilot (auch /build/auto)
        logging.getLogger('rechner').addHandler(runlog)
        adapt = getattr(autocap, 'ADAPT', None)          # einmal frisch messen, dann fuer den ganzen Lauf fest
        try:
            if adapt is not None:
                adapt.begin_run()
            return self._build_loop(build, autocap, tr)
        except Exception as e:  # Windows-API/Erkennung: sichtbar machen
            LOG.exception('F9 fehlgeschlagen')
            tr.update(outcome=BR_FAIL, note=str(e))
            self._set_sweep(f'F9 Fehler: {e}')
            return self._set_status(f'Umbau fehlgeschlagen: {e}')
        finally:
            if adapt is not None:
                adapt.end_run()
            try:
                self._build_end(tr)
            except Exception as e:  # Ergebnis ist nur Anzeige: Lauf trotzdem sauber beenden
                LOG.exception('F9-Ergebnis nicht berechenbar')
                self._build_set(status=tr['outcome'], note=f'Ergebnis nicht berechenbar: {e}')
            with self.lock:
                self.build_info = {**self.build_info, 'active': False}
            try:
                logging.getLogger('rechner').removeHandler(runlog)
                r = self.build_result or {}
                sc = (r.get('deltas') or {}).get('score') or {}
                runlog.finish(f'{tr["outcome"]}, {tr["actions"]} Aktionen, {r.get("seconds", "?")} s'
                              + (f', Bewertung {sc.get("before")} → {sc.get("after")}' if sc else '')
                              + (f' – {tr["note"]}' if tr.get('note') else ''))
            except Exception:  # Protokoll ist Zusatz: Sperren unten immer freigeben
                LOG.exception('Lauf-Protokoll nicht geschrieben')
            finally:
                self._sweep_lock.release()
                self._build_lock.release()

    def _plan_within_budget(self):
        """build_plan; reicht der Schrott nicht (Reparaturen beim Einsetzen und Aufwerten), bleiben die kaputten
        Lager-Items mit dem geringsten Wert je Reparatur im Lager, dann wird neu gerechnet (live 11.12.2026:
        62 Schrott, Plan wollte 72 ausgeben). Hoechstens BUDGET_TRIES Runden."""
        for attempt in range(BUDGET_TRIES + 1):
            try:
                return self.build_plan()
            except ScrapShort as e:
                if attempt == BUDGET_TRIES:
                    raise
                # Nie „unmoeglich“ melden: erst Aufwertungen weglassen, deren Reparaturen allein schon zu teuer sind,
                # dann kaputte Lager-Items im Lager lassen; neu rechnen. Ohne jede Reparatur ist jeder Plan machbar.
                skips = [] if e.merge_cost > e.budget else self._scrap_skips()
                if not skips:
                    mskips = self._merge_skips(e.deficit)
                    if not mskips:
                        raise
                    names = [f'{M.item_name(i)} ({r})' for i, r in mskips]
                    LOG.info('Schrott-Budget: %s – lasse Aufwerten weg: %s', e, names)
                    self._set_sweep(f'F9: Schrott reicht nicht – lasse Aufwerten weg: {", ".join(names)}; rechne neu …')
                    self._skip_merges(mskips)
                    if not self._wait_plan(PLAN_WAIT_S):
                        raise ValueError('kein Plan zustande gekommen') from e
                    continue
                with self.lock:
                    names = [M.item_name(self.board['stash'][n]['id']) for n in skips]
                LOG.info('Schrott-Budget: %s – bleiben im Lager: %s', e, names)
                self._set_sweep(f'F9: Schrott reicht nicht – lasse {", ".join(names)} im Lager, rechne neu …')
                self.set_board(BU.apply_skips(self.board, skips), source='replan')
                if not self._wait_plan(PLAN_WAIT_S):
                    raise ValueError('kein Plan zustande gekommen') from e

    def _merge_skips(self, deficit):
        """Aufwertungen (id, Seltenheit), auf die F9 verzichtet, bis deficit Schrott frei ist. Zuerst Werkbank-
        Aufwertungen ohne Zielwaffe, dann solche im Rucksack; Zielwaffen und Prioritaets-Items zuletzt. Innerhalb:
        teuerste Reparatur zuerst (wenige, grosse Einsparungen statt vieler kleiner)."""
        with self.lock:
            merges, econ, targets = list(self.merges), self.econ_eff(), set(self.targets)
        cost = lambda mg: UP.repair_cost([mg], econ) or 0  # noqa: E731
        cand = [mg for mg in merges if mg.get('repair') and cost(mg) > 0]
        cand.sort(key=lambda mg: (mg['id'] in targets or mg['id'] in PRIO_ITEMS, mg['dst']['where'] == 'bag', -cost(mg)))
        out, freed = [], 0
        for mg in cand:
            if freed >= deficit:
                break
            out.append((mg['id'], mg['r']))
            freed += cost(mg)
        return out

    def _skip_merges(self, items):
        """Mehrere Aufwertungen fuer diesen Lauf weglassen und einmal neu rechnen (wie skip_merge)."""
        with self.lock:
            board = self.board
        if board is None:
            return
        self.run_skips = set(getattr(self, 'run_skips', None) or ()) | {tuple(x) for x in items}
        skip = sorted({tuple(x) for x in board.get('no_merge') or []} | {tuple(x) for x in items})
        self.set_board({**_raw_board(board), 'no_merge': [list(x) for x in skip]}, source='replan')

    def _scrap_skips(self):
        """Lager-Indizes in self.board (roh), die laut Schrott-Budget im Lager bleiben (Abbildung ueber list_y)."""
        with self.lock:
            up, loaded, plan = self.board_up['stash'], self.loaded, self.plan
            econ, scrap, merges, weights = self.econ_eff(), self.scrap or 0, list(self.merges), self._eval_overrides()
            board, targets = self.board, set(self.targets)
        if not (econ and loaded and plan):
            return []
        si = BU.choose_skips(loaded['insts'], plan['place'], loaded['cellset'], M.make_weights(weights), up, econ,
                             scrap, 0, extra=UP.repair_cost(merges, econ) or 0, protect=set(targets) | PRIO_ITEMS)
        ys = {up[n].get('list_y') for n in si}
        return [n for n, e in enumerate(board.get('stash') or []) if e.get('list_y') in ys]

    def _build_loop(self, build, autocap, tr):
        """Anlaeufe von F9; tr (lokal) sammelt Ausgang, Aktionen, Durchgaenge fuer build_result."""
        attempt, fails = 0, 0
        while fails < BUILD_TRIES and tr['passes'] <= REFINE_PASSES:
            attempt += 1
            if self.halt.is_set():
                return self._build_halted(tr)
            failed = self._build_scan(attempt)
            if failed:                                   # ohne Erfassung kein Plan: sofort enden statt 90 s warten
                user = failed.startswith(('Maus wurde bewegt', 'Gestoppt'))
                tr.update(outcome=BR_HALT if user else BR_FAIL, note=f'Erfassung abgebrochen: {failed}')
                self._set_sweep(f'F9 beendet – Erfassung abgebrochen: {failed}')
                return self._set_status(f'F9 beendet: {failed}')
            if attempt == 1:
                self._build_set(before=self._build_figs())
            self._set_sweep(f'F9 Anlauf {attempt}: Plan rechnen (Tendenz abwarten) …')
            if not self._wait_plan(PLAN_WAIT_S):
                if self.halt.is_set():                   # F10 waehrend des Planwartens
                    return self._build_halted(tr)
                tr.update(outcome=BR_FAIL, note='kein Plan zustande gekommen')
                self._set_sweep('F9: kein Plan zustande gekommen')
                return self.status
            try:
                plan = self._plan_within_budget()
                ref = self._plan_ref()
                self.build_ref = ref                     # fuer die Anzeige: Tiefenrechnung gegen den Plan im Bau
            except ValueError as e:
                tr.update(outcome=BR_FAIL, note=str(e))
                self._set_sweep(f'F9: {e}')
                return self._set_status(str(e))
            acts = build.actions(plan)
            if not acts:
                self._set_sweep('F9 fertig: nichts mehr zu tun ✓')
                return self._set_status('Rucksack ist fertig')
            if self.halt.is_set():
                return self._build_halted(tr)
            done = self._build_execute(build, autocap, attempt, acts, tr)
            if done is None:
                return self.status                       # vom Spieler angehalten
            if done is False:
                fails += 1
                continue
            tr['passes'] += 1
            gain = self._refine_gain(ref)                # nachbessern nur bei grossem Gewinn
            if gain < REFINE_MIN_GAIN:
                LOG.info('F9: umgebaut; weiterlaufende Rechnung %+.1f %% – kein Nachbessern', gain * 100)
                break
            self._set_sweep(f'F9 Anlauf {attempt}: umgebaut – Rechnung fand {gain:.0%} mehr, bessere nach …')
        if fails >= BUILD_TRIES:
            tr.update(outcome=BR_FAIL, note=f'{fails} Abweichungen, Kontrolle siehe Plan')
            self._build_rescue(build, autocap)
        if self.halt.is_set():                           # F10: kein Kontrollscan mehr (Maus bleibt beim Spieler)
            return self._build_halted(tr)
        self._f9_sweep()
        self._set_sweep('F9 fertig ✓ (Kontrolle: siehe Plan)')
        return self.status

    def _build_halted(self, tr):
        tr['outcome'] = BR_HALT
        self._set_sweep('F9 gestoppt')
        return self._set_status('Gestoppt')

    def _plan_ref(self):
        """(Rechenauftrag, Wert) des Plans, nach dem gleich umgebaut wird (Vergleich fuer REFINE_MIN_GAIN)."""
        with self.lock:
            return self.job_id, (self.plan or {}).get('score')

    def _deep_view(self):
        """Tiefenrechnung fuer die Anzeige unter dem F9-Balken: laeuft sie, wie weit, und wie viel besser ist ihr
        bester Plan als der, nach dem gerade umgebaut wird."""
        pr = dict(self.progress) if isinstance(getattr(self, 'progress', None), dict) else {}
        ref = getattr(self, 'build_ref', None)
        gain = None
        if ref and ref[1]:
            job, score = self.job_id, (self.plan or {}).get('score')
            if job == ref[0] and score:
                gain = round((score / ref[1] - 1.0) * 100, 1)
        return dict(busy=bool(pr.get('busy')), phase=pr.get('phase') or '', pct=pr.get('pct') or 0,
                    elapsed=pr.get('elapsed') or 0, gain=gain, refine_min=round(REFINE_MIN_GAIN * 100))

    def _refine_gain(self, ref):
        """Wie viel besser die seit ref weiterlaufende Rechnung (gleicher Auftrag) ist; 0 ohne Vergleich."""
        with self.lock:
            job, score = self.job_id, (self.plan or {}).get('score')
        if job != ref[0] or not score or not ref[1]:
            return 0.0
        return score / ref[1] - 1.0

    def _f9_sweep(self):
        """Interner F8-Durchlauf waehrend F9: den Mausbesitz (sweep-Lock) kurz an sweep_scan abgeben."""
        self._sweep_lock.release()
        try:
            return self.sweep_scan()
        finally:
            self._sweep_lock.acquire()

    def _build_scan(self, attempt):
        """Zu Beginn eines Anlaufs erfassen; im ersten Anlauf genuegt ein frischer F8-Scan.
        Rueckgabe: None = erfasst, sonst Grund des abgebrochenen Durchlaufs."""
        if attempt == 1 and self._scan_fresh():
            self._set_sweep('F9: Scan ist frisch – plane direkt')
            return None
        if self.halt.is_set():                           # sweep_scan loescht den Stopp sonst
            return 'Gestoppt'
        self._set_sweep(f'F9 Anlauf {attempt}: Lager erfassen …')
        self._f9_sweep()
        if self.sweep_error:
            return self.sweep_error
        if not (self.board or {}).get('stash_info', {}).get('complete', True) and not self.halt.is_set():
            self._f9_sweep()                             # einmal nachfassen
        return self.sweep_error

    def _build_execute(self, build, autocap, attempt, acts, tr):
        """Eine Arbeitsliste ausfuehren. True = umgebaut, False = Abweichung (neu planen), None = angehalten.
        Uebersprungene Einzelschritte zaehlen zusammen als eine Abweichung: der naechste Anlauf erfasst
        einmal neu und plant nur den Rest."""
        b = build.Builder(autocap.capture, autocap.find_game, autocap.to_screen, self._set_status, self.halt.is_set)
        b.economy, b.repair_mult = self.economy, self.repair_mult
        b.on_repair_mult = lambda n: self.set_repair_mult(n, 'von F9 gemessen')
        b.lager_map = [dict(e) for e in (self.board or {}).get('stash') or [] if 'list_y' in e]   # Karte aus F8
        self.last_sweep = None                           # ab jetzt veraendert sich das Spiel: Scan nicht mehr frisch
        tr.update(changed=True, seq=self.detect_seq)     # 'nachher' erst aus einem Scan nach dieser Aenderung
        started, order = [0], [acts]

        def step(i, a):
            started[0] += 1                              # diese Aktion beginnt: die vorigen sind erledigt
            self._on_step(attempt, i, a, order[0])

        def on_plan(seq):                                # Reihenfolge, wie der Builder sie wirklich abarbeitet
            order[0] = seq
            with self.lock:
                self.run_plan = list(seq)
                self.build_info = {**self.build_info, 'acts': [_act_view(a) for a in seq], 'n': len(seq)}
                self.rev += 1
        try:
            self._set_build(attempt, None, acts)
            n = b.execute(acts, rescan=self._rescan_map, on_step=step, on_plan=on_plan)
            tr['actions'] += n if isinstance(n, int) else len(acts)
            skipped = list(getattr(b, 'skipped', None) or [])
            if skipped:
                self._build_skipped(build, attempt, skipped)
                return False
            return True
        except build.UserStop as e:
            started[0] = max(0, started[0] - 1)
            tr['actions'] += started[0]
            tr.update(outcome=BR_HALT, note=str(e))
            LOG.warning('F9 angehalten: %s', e)
            self._set_sweep(f'F9 angehalten: {e}')
            self._set_status(f'Umbau angehalten: {e}')
            return None
        except build.Stop as e:
            tr['actions'] += max(0, started[0] - 1)
            if isinstance(e, build.MergeSkipped) and e.item:   # dieses Aufwerten weglassen, Rest weiter (live 11.12.)
                self.skip_merge(e.item)
            if isinstance(e, build.MergeRefused):        # Grenze gelernt: Aufwertungen neu planen, auch ohne Aenderung
                self.replan()
            LOG.warning('F9 Abweichung (Anlauf %d): %s – plane neu', attempt, e)
            self._set_sweep(f'F9: {e} – erfasse und plane neu')
            return False
        finally:
            self._build_set(passes=tr['passes'], actions=tr['actions'])

    def _build_skipped(self, build, attempt, skipped):
        """Nach einer Liste mit uebersprungenen Schritten: Gelerntes uebernehmen (Aufwerten weglassen, Grenze)."""
        refused = False
        for _, _, _, err in skipped:
            if isinstance(err, build.MergeSkipped) and err.item:
                self.skip_merge(err.item)
            refused = refused or isinstance(err, build.MergeRefused)
        if refused:
            self.replan()
        why = skipped[0][2]
        LOG.warning('F9 Anlauf %d: %d Schritt(e) uebersprungen, zuerst: %s', attempt, len(skipped), why)
        self._set_sweep(f'F9 Anlauf {attempt}: {len(skipped)} Schritt(e) übersprungen ({why}) – '
                        'erfasse und plane den Rest neu')

    def _build_rescue(self, build, autocap):
        """Nach dem endgueltigen Abbruch keinen Rucksack ohne Waffe hinterlassen. Kandidaten: Waffen des
        Plans (hoechste DPS zuerst), dann erlaubte Lager-Waffen nach Seltenheit; die erste gefundene kommt auf ein
        freies Feld. Scheitert das, bleibt es bei der Meldung (kein weiterer Versuch)."""
        if self.halt.is_set():
            return None
        with self.lock:
            views, board = self.views or {}, self.board or {}
        planned = sorted((views.get('optimal') or {}).get('weapons') or [], key=lambda w: -(w.get('dps') or 0))
        cands = [(w['id'], w.get('r')) for w in planned if w.get('id')]
        lager = sorted((e for e in board.get('stash') or [] if M.is_weapon(e['id']) and not e.get('unsure')
                        and not M.is_banned(e['id'], board)),
                       key=lambda e: -(RANK.index(e['r']) if e.get('r') in RANK else -1))
        cands += [(e['id'], e.get('r')) for e in lager if (e['id'], e.get('r')) not in cands]
        if not cands:
            return None
        b = build.Builder(autocap.capture, autocap.find_game, autocap.to_screen, self._set_status, self.halt.is_set)
        b.economy, b.repair_mult = self.economy, self.repair_mult
        b.on_repair_mult = lambda n: self.set_repair_mult(n, 'von F9 gemessen')
        b.lager_map = [dict(e) for e in board.get('stash') or [] if 'list_y' in e]
        try:
            name = b.rescue_weapon(cands[:RESCUE_CANDS])
        except build.Stop as e:
            LOG.warning('F9: Waffe zuruecklegen nicht gelungen: %s', e)
            return None
        if name:
            LOG.info('F9: Rucksack war ohne Waffe – %s zurueckgelegt', name)
            self._set_sweep(f'F9: Rucksack war ohne Waffe – {name} zurückgelegt')
        return name

    # ---------- F9: Vorher/Nachher (build_result) ----------
    def _build_begin(self):
        """Neues Umbau-Ergebnis anlegen (ersetzt das vorige); Rueckgabe: lokaler Zaehler fuer diesen Lauf."""
        with self.lock:
            self.build_result = dict(t=time.time(), status=BR_RUN, before=None, after=None, deltas=None,
                                     passes=0, actions=0, seconds=0.0, note='')
            self.run_plan = []                     # Aktionen in der Reihenfolge, wie F9 sie ausfuehrt
            self.rev += 1
        return dict(t0=time.monotonic(), outcome=BR_DONE, note='', passes=0, actions=0, changed=False, seq=0)

    def _build_set(self, **kw):
        with self.lock:
            self.build_result = {**(self.build_result or {}), **kw}
            self.rev += 1

    def _build_figs(self):
        """Kennzahlen der Ansicht 'jetzt' (letzter Scan): Gesamtwert, Waffen-DPS, Wurf, Tempo, Haende, je Waffe DPS."""
        with self.lock:
            if self.views is None and self.loaded is not None:
                self.views = self._build_views()
            view = (self.views or {}).get('jetzt')
        if not view:
            return None
        weapons = [{k: w.get(k) for k in ('id', 'n', 'r', 'dps', 'hands')} for w in view.get('weapons') or []]
        return {**{k: view.get(k) for k in BL.STAT_KEYS}, 'weapons': weapons}

    def _build_end(self, tr):
        """Abschluss: 'nachher' nur, wenn nach der letzten Aenderung erkannt wurde (sonst None = Zwischenstand)."""
        fresh = not tr['changed'] or self.detect_seq > tr['seq']
        after = self._build_figs() if fresh else None
        before = (self.build_result or {}).get('before')
        self._build_set(status=tr['outcome'], after=after, deltas=BL.deltas(before, after) if after else None,
                        passes=tr['passes'], actions=tr['actions'], note=tr['note'],
                        seconds=round(time.monotonic() - tr['t0'], 1))
        LOG.info('F9 Ergebnis: %s, %d Aktionen, %d Durchgaenge', tr['outcome'], tr['actions'], tr['passes'])

    def _on_step(self, attempt, i, a, acts):
        name = M.item_name(a['id']) if not M.is_expansion(a['id']) else a['id']
        self._set_sweep(f'F9 Anlauf {attempt}: Aktion {i + 1}/{len(acts)} – {a["op"]} {name}')
        self._set_build(attempt, i, acts)

    def _set_build(self, attempt, i, acts):
        with self.lock:
            self.build_info = dict(active=True, attempt=attempt, i=i, n=len(acts),
                                   acts=[_act_view(a) for a in acts] if i is None else self.build_info.get('acts', []))

    def _rescan_map(self):
        """Nach dem Raeumen: Lager neu erfassen (nur die Liste, ohne neu zu rechnen) und als Karte liefern."""
        sweep = importlib.import_module(__package__ + '.sweep')
        autocap = importlib.import_module(__package__ + '.autocap')
        _, st = sweep.Sweep(autocap.capture, autocap.find_game, autocap.to_screen, self._set_status, self.halt.is_set).run()
        return [dict(e) for e in st['items'] if 'list_y' in e]

    def set_holds(self, repair, sell):
        """Haltezeiten (s) passend zur Spiel-Einstellung "Zeit zum Reparieren/Verkaufen" (+ kleine Reserve)."""
        for v in (repair, sell):
            if not isinstance(v, (int, float)) or isinstance(v, bool) or not 0.1 <= v <= 4:
                raise ValueError('Haltezeit muss zwischen 0,1 und 4 s liegen')
        from . import mouse
        mouse.set_holds(float(repair), float(sell))
        with self.lock:
            self.holds = dict(repair=float(repair), sell=float(sell))
            self.rev += 1
        try:
            _update_prefs({'holds': dict(repair=float(repair), sell=float(sell))})   # dauerhaft (A6)
        except OSError as e:                             # gilt trotzdem fuer diese Sitzung
            LOG.warning('Haltezeiten nicht gespeichert: %s', e)

    @staticmethod
    def _init_holds() -> dict:
        """Gespeicherte Haltezeiten laden und an die Maus geben; ohne/ungueltig: Standard aus mouse.py."""
        from . import mouse
        h = _load_prefs().get('holds')
        try:
            repair, sell = float(h['repair']), float(h['sell'])
            if not (0.1 <= repair <= 4 and 0.1 <= sell <= 4):
                raise ValueError(h)
        except (TypeError, KeyError, ValueError):
            repair, sell = mouse.REPAIR_HOLD_DEFAULT, mouse.SELL_HOLD_DEFAULT
        mouse.set_holds(repair, sell)
        return dict(repair=repair, sell=sell)

    def _scan_fresh(self):
        """Letzter F8-Scan vollstaendig, juenger als FRESH_S und seitdem kein Umbau."""
        t = getattr(self, 'last_sweep', None)
        return t is not None and time.monotonic() - t < FRESH_S

    def _wait_plan(self, max_s):
        """Warten, bis der Plan eine Tendenz hat: TREND_CALM_S ohne Verbesserung (ab TREND_MIN_S Rechenzeit),
        spaetestens TREND_MAX_S, oder die Rechnung ruht. Die Rechnung laeuft danach weiter (Anzeige)."""
        t0 = time.monotonic()
        while time.monotonic() - t0 < max_s:
            if self.halt.is_set():                       # F10 wirkt sofort, nicht erst nach bis zu 90 s
                return False
            if self._trend_ready(time.monotonic()):
                return True
            time.sleep(0.25)
        with self.lock:
            return self.plan is not None

    def _trend_ready(self, now):
        with self.lock:
            plan, busy, run = self.plan, self.progress.get('busy'), now - self.job_t0
        if plan is None:
            return False
        if not busy or run >= TREND_MAX_S:
            return True
        return run >= TREND_MIN_S and now - plan.get('t', now) >= TREND_CALM_S

    def sweep_scan(self):
        """F8: Lager selbst durchscrollen und scannen (Maus wird kurz uebernommen), dann einmal rechnen."""
        try:
            sweep = importlib.import_module(__package__ + '.sweep')
            autocap = importlib.import_module(__package__ + '.autocap')
        except ImportError as e:
            LOG.warning('Durchlauf nicht verfuegbar: %s', e)
            return self._set_status(ST_NO_DETECT)
        if not self._sweep_lock.acquire(blocking=False):
            return self.status                           # laeuft schon
        was_auto = bool(self.auto and self.auto.enabled.is_set())
        if was_auto:
            self.auto.set_enabled(False)
        try:
            self.halt.clear()
            self.sweep_error = None
            sw = sweep.Sweep(autocap.capture, autocap.find_game, autocap.to_screen, self._set_status, self.halt.is_set)
            self._set_sweep('läuft …')
            res, st = sw.run()
            if getattr(sw, 'last_a', None) is not None and res and res.get('grid'):
                self.shot = (sw.last_a, dict(res['grid']))   # Rucksack aendert sich beim Lager-Scrollen nicht
            LOG.info('F8-Durchlauf fertig: %d Lager-Items, lueckenlos %s', len(st['items']), SM.complete(st))
            self._set_sweep(f'Fertig: {len(st["items"])} Lager-Items' + ('' if SM.complete(st) else ', Lücke im Lager'))
            self.apply_detection(res, stash_state=st)
            self.last_sweep = time.monotonic() if SM.complete(st) else None
            return self.status
        except sweep.Aborted as e:
            LOG.warning('F8-Durchlauf abgebrochen: %s', e)
            self.sweep_error = str(e)
            self.last_sweep = None                       # alter Stand gilt nicht mehr als frisch (F9 scannt neu)
            self._set_sweep(f'Abgebrochen: {e}')
            return self._set_status(f'Durchlauf abgebrochen: {e}')
        except Exception as e:  # Fremdcode/Windows-API: sichtbar machen, Server laeuft weiter
            LOG.exception('Durchlauf fehlgeschlagen')
            self.sweep_error = str(e)
            self.last_sweep = None
            self._set_sweep(f'Fehler: {e}')
            return self._set_status(f'Durchlauf fehlgeschlagen: {e}')
        finally:
            if was_auto:
                self.auto.set_enabled(True)
            self._sweep_lock.release()

    def _keep_shot(self, img, res):
        """Letzte Aufnahme mit Raster merken (Pruefkarte). Zusatz: Fehler hier stoeren den Scan nie."""
        try:
            if isinstance(res, dict) and isinstance(res.get('grid'), dict):
                self.shot = (importlib.import_module(__package__ + '.detect_grid').to_array(img), dict(res['grid']))
        except Exception:  # z. B. kein echtes Bild
            LOG.debug('Aufnahme fuer die Pruefkarte nicht gemerkt', exc_info=True)

    def crop_png(self, cells):
        """Echter Ausschnitt der letzten Spielaufnahme fuer diese Rucksackfelder (Pruefkarte), PNG oder None.
        Nur das Spielfenster (eigene Aufnahme), nichts sonst."""
        shot = getattr(self, 'shot', None)
        if shot is None:
            return None
        a, g = shot
        try:
            cs = [(ord(c[0]) - 65, int(c[1:]) - 1) for c in cells]
        except (ValueError, IndexError):
            return None
        p, pad = g['pitch'], 0.18 * g['pitch']
        x0 = int(max(0, g['x0'] + min(c for c, _ in cs) * p - pad))
        y0 = int(max(0, g['y0'] + min(r for _, r in cs) * p - pad))
        x1 = int(min(a.shape[1], g['x0'] + (max(c for c, _ in cs) + 1) * p + pad))
        y1 = int(min(a.shape[0], g['y0'] + (max(r for _, r in cs) + 1) * p + pad))
        if x1 - x0 < 4 or y1 - y0 < 4:
            return None
        import io

        from PIL import Image
        im = Image.fromarray(a[y0:y1, x0:x1].astype('uint8'))
        im = im.resize((im.width * CROP_ZOOM, im.height * CROP_ZOOM), Image.NEAREST)
        buf = io.BytesIO()
        im.save(buf, 'PNG')
        return buf.getvalue()

    def _disabled_rarity(self, items, cur):
        """Ausgegraute (vom Spiel abgeschaltete) Items zeigen keine Kachelfarbe. Seltenheit uebernehmen: vom vorigen
        Scan (gleiches Item, gleiche Felder), sonst aus dem letzten Plan, der es dorthin legte. Sonst bleibt es
        unsicher. Zusaetzlich: Vergleich mit dem Modell (Fruehwarnung fuer unbekannte Abschaltregeln)."""
        dis = [i for i in items if i.get('disabled')]
        if not dis:
            self.rule_note = None
            return items
        with self.lock:
            prior = list((cur or {}).get('items') or []) + list(((self.views or {}).get('optimal') or {}).get('items') or [])
        def key(i):
            return str(i.get('id')), tuple(sorted(map(str, i.get('cells') or [])))
        known = {}
        for i in prior:
            if not i.get('disabled') and i.get('r') and key(i) not in known:
                known[key(i)] = i['r']
        out = []
        for i in items:
            if i.get('disabled') and key(i) in known:
                i = {**i, 'r': known[key(i)], 'unsure': False, 'note': 'vom Spiel abgeschaltet (grau); Seltenheit vom '
                     'vorigen Stand'}
            out.append(i)
        self.rule_note = self._rule_mismatch(out)
        return out

    def _rule_mismatch(self, items):
        """Schaltet das Spiel Items ab, die das Modell fuer wirksam haelt? Dann kennt der Rechner eine Regel nicht
        (Fruehwarnung statt stiller Fehlplaene). Rueckgabe Klartext oder None."""
        try:
            st = M.load_board({**(self.board or {}), 'items': [dict(i, unsure=False) for i in items], 'stash': []})
            _, d = M.evaluate(st['insts'], st['place'], st['cellset'], detail=True, weights=M.make_weights())
        except Exception:  # Fruehwarnung ist Zusatz: nie den Scan stoeren
            LOG.exception('Abschalt-Vergleich nicht moeglich')
            return None
        dead_ids = {st['insts'][k].id for k in d.get('dead') or ()}
        miss = sorted({i['id'] for i in items if i.get('disabled') and i['id'] not in dead_ids})
        if not miss:
            return None
        names = ', '.join(M.item_name(x) for x in miss)
        LOG.warning('Spiel schaltet %s ab, Modell nicht: unbekannte Regel', names)
        return (f'Das Spiel hat {names} abgeschaltet (grau), der Rechner kennt den Grund nicht. Bitte melden – '
                'bis dahin den Plan für diese Items prüfen.')

    def apply_detection(self, res, stash_state=None, keep_diag=False):
        """Erkennung uebernehmen: Lager mit frueheren Scans zusammensetzen; nur bei Aenderung neu rechnen.
        Rueckgabe True, wenn sich Feld oder Lager geaendert haben. ValueError bei unbrauchbarem Ergebnis."""
        if not isinstance(res, dict) or not isinstance(res.get('stash', []), list):
            raise ValueError('Erkennung lieferte kein Feld-Objekt')
        with self.lock:
            st = stash_state if stash_state is not None else SM.merge(self.stash_state, res)
            self.stash_state = st
            self.detect_seq += 1
            cur = self.board
            scrap_new = self._take_scrap_locked(res.get('scrap_count'))
        board = {k: v for k, v in res.items() if k not in ('stash', 'stash_view', 'stash_note', 'scrap_count')}
        board['items'] = self._disabled_rarity(board.get('items') or [], cur)
        board['stash'] = [dict(e) for e in st['items']]
        game = st.get('game_count') or res.get('lager_count')
        if game:
            with self.lock:
                self.lager_cap = game[1]                 # Lagerplaetze laut Spiel
        board['stash_info'] = dict(complete=SM.complete(st), coverage=round(SM.coverage(st), 2),
                                   scrolling=st.get('thumb') is not None, count=len(st['items']),
                                   game_count=game[0] if game else None,
                                   bag_count=len(res.get('items') or []))
        same = cur is not None and _signature(cur) == _signature(board) and not (scrap_new and _has_chest(board))
        if same:                                         # gleiche Anordnung, aber andere Unsicher-Markierungen:
            carried = carry_unsure(cur.get('items') or [], board.get('items') or [])   # neu rechnen (Pruefkarte)
            # auch „abgeschaltet“ zaehlt: ein Item, das grau wird, ohne sich zu bewegen, braucht den Verkaufsschutz.
            # Vergleich je Item (Felder), nicht je Listenplatz: die Erkennung liefert keine feste Reihenfolge
            same = [bool(i.get('unsure')) for i in carried] == [bool(i.get('unsure')) for i in cur.get('items') or []] \
                and _disabled_cells(board) == _disabled_cells(cur)
        with self.lock:                                  # Inventar erkannt: ALTE Fehlerdiagnose gilt nicht mehr;
            if not keep_diag and getattr(self, 'diag', None) and not self.diag['ok']:   # die frische des Scans bleibt
                self.diag = None
        if same:
            with self.lock:
                self.board = {**cur, 'stash_info': board['stash_info']}
                self.rev += 1
            return False
        self.set_board(board, source='scan')
        return True

    def set_keep(self, key, on):
        if not isinstance(key, str) or len(key) > 100:
            raise ValueError('Ungueltiger Schluessel')
        with self.lock:
            self.keep_once = (self.keep_once | {key}) if on else (self.keep_once - {key})
            self.rev += 1

    def set_never(self, item_id, on):
        """Item-Art dauerhaft vom Verkaufen ausnehmen (on=True) oder wieder freigeben."""
        if not isinstance(item_id, str) or item_id not in M.ITEMS and not M.is_expansion(item_id):
            raise ValueError('Unbekanntes Item')
        with self.lock:
            self.never_sell = (self.never_sell | {item_id}) if on else (self.never_sell - {item_id})
            _save_never(self.never_sell)
            self.rev += 1

    def set_targets(self, item_id, on):
        """Zielwaffe sammeln (on=True) oder abwaehlen; gespeichert. Bei nur Nah/Fern neu rechnen (Aufwerten aendert sich)."""
        if not isinstance(item_id, str) or not is_weapon(item_id):
            raise ValueError('Unbekannte Waffe')
        if not isinstance(on, bool):
            raise ValueError('on muss true oder false sein')
        with self.lock:
            self.targets = (self.targets | {item_id}) if on else (self.targets - {item_id})
            _save_targets(self.targets)
            self.rev += 1
            # Ziel gewinnt gegen Abwahl: auch dann neu rechnen, wenn die Waffe abgewaehlt ist
            board = self.board if self.weapon_mode in ('nah', 'fern') or item_id in self.excluded else None
        if board is not None:
            self._replan(board)

    def set_excluded(self, item_id, on):
        """Item abwaehlen (on=True: nie einplanen, immer verkaufen) oder wieder zulassen; gespeichert, neu rechnen."""
        if not isinstance(item_id, str) or not is_excludable(item_id):
            raise ValueError('Unbekanntes oder nicht abwaehlbares Item')
        if not isinstance(on, bool):
            raise ValueError('on muss true oder false sein')
        with self.lock:
            self.excluded = (self.excluded | {item_id}) if on else (self.excluded - {item_id})
            self._fix_sell(item_id, on)
            _save_excluded(self.excluded)
            self.rev += 1
            board = self.board
        if board is not None:
            self._replan(board)

    def set_must(self, item_id, must):
        """POST /must: Item muss im Rucksack liegen (True) oder darf raus (False); gespeichert, neu rechnen."""
        if not isinstance(item_id, str) or item_id not in M.ITEMS:
            raise ValueError('Unbekanntes Item')
        if not isinstance(must, bool):
            raise ValueError('"must" muss true oder false sein')
        with self.lock:
            keep = {**self.void_keep, item_id: must}
            _save_void_keep(keep)
            self.void_keep = keep
            if getattr(self, 'preview', None) is not None:   # alte Anleitung gilt nicht mehr
                self.preview = {**self.preview, 'sig': None}
            self.rev += 1
            board = self.board
        if board is not None:
            self._replan(board)

    def set_item_state(self, item_id, state):
        """POST /item_state („Meine Items“): genau ein Zustand je Item, der Server haelt die Listen ausschliesslich.
        auto = Rechner entscheidet · sell = nie einplanen, immer verkaufen · keep = nie verkaufen · collect = Zielwaffe."""
        if state not in ITEM_STATES:
            raise ValueError('Zustand muss auto, sell, keep oder collect sein')
        if not isinstance(item_id, str) or item_id not in M.ITEMS and not M.is_expansion(item_id):
            raise ValueError('Unbekanntes Item')
        if state == 'collect' and not is_weapon(item_id):
            raise ValueError('Sammeln geht nur bei Waffen')
        if state == 'sell' and not is_excludable(item_id):
            raise ValueError('Dieses Item plant der Rechner immer ein, es lässt sich nicht verkaufen')
        one = {item_id}
        with self.lock:
            ex = self.excluded | one if state == 'sell' else self.excluded - one
            tg = self.targets | one if state == 'collect' else self.targets - one
            nv = self.never_sell | one if state == 'keep' else self.never_sell - one
            fixed = self.sell_fixed
            self._fix_sell(item_id, state == 'sell')
            replan = ex != self.excluded or tg != self.targets or fixed != self.sell_fixed
            for new, old, save in ((ex, self.excluded, _save_excluded), (tg, self.targets, _save_targets),
                                   (nv, self.never_sell, _save_never)):
                if new != old:
                    save(new)
            self.excluded, self.targets, self.never_sell = ex, tg, nv
            self.rev += 1
            board = self.board if replan else None
        if board is not None:
            self._replan(board)

    def finish_setup(self, data):
        """POST /setup (Erststart-Karte): Waffenart, F9-Modus und Werkbank-Upgrade auf einmal speichern."""
        if not isinstance(data, dict):
            raise ValueError('Erststart: JSON-Objekt erwartet')
        mode, plan, plus = data.get('weapon_mode'), data.get('plan_only'), data.get('plus')
        if mode not in ('alle', 'nah', 'fern'):
            raise ValueError('Waffenart muss alle, nah oder fern sein')
        if not isinstance(plan, bool) or not isinstance(plus, bool):
            raise ValueError('F9-Modus und Werkbank-Upgrade: true oder false')
        UP.set_plus(plus)
        self.set_plan_only(plan)
        self.set_weapon_mode(mode)               # schreibt die Einstellungen und rechnet bei vorhandenem Feld neu
        with self.lock:
            self.first_run = False
            self.rev += 1

    def econ_eff(self):
        """Wirtschaftsdaten mit dem aktuellen Reparatur-Faktor (Reparatur = Faktor x 12 x Seltenheit)."""
        e = self.economy
        if not e:
            return e
        return {**e, 'repair_base': e['repair_base'] * max(1, int(self.repair_mult or 1)),
                'repair_base_1': e['repair_base']}

    def set_repair_mult(self, n, src='Spieltag'):
        """Reparatur-Faktor setzen (aus dem Spieltag oder von F9 gemessen) und dauerhaft merken."""
        if not isinstance(n, int) or isinstance(n, bool) or not 1 <= n <= 50:
            raise ValueError('Reparatur-Faktor muss eine ganze Zahl von 1 bis 50 sein')
        with self.lock:
            self.repair_mult, self.repair_mult_src = n, src
            self.rev += 1
        _update_prefs({'repair_mult': {'n': n, 'src': src}})
        LOG.info('Reparatur-Faktor x%d (%s)', n, src)

    def set_threat(self, level):
        """Gefahrenlevel eingetragen (Warnlampe): dauerhaft merken und neu rechnen."""
        if not _is_level(level):
            raise ValueError(f'Gefahrenlevel muss eine ganze Zahl von 0 bis {LEVEL_MAX} sein')
        with self.level_lock:
            _update_prefs({'threat_level': level})
            self.threat_level = level
            self.set_settings({'threat': level})

    def set_level(self, level):
        """Charakterlevel eingetragen: dauerhaft merken und neu rechnen."""
        if not _is_level(level):
            raise ValueError(f'Charakterlevel muss eine ganze Zahl von 0 bis {LEVEL_MAX} sein')
        with self.level_lock:                            # Level und Faktor immer gemeinsam (zwei Klicks kurz nacheinander)
            _update_prefs({'char_level': level})
            self.char_level = level
            self.set_settings({'sheriff_reload': level * LEVEL_RELOAD})

    def set_day(self, day):
        """Spieltag eingetragen: Faktor = (Tag - 1) // 8 + 1 (Spieldaten, economy.json)."""
        if not isinstance(day, int) or isinstance(day, bool) or not 1 <= day <= 400:
            raise ValueError('Spieltag muss eine ganze Zahl ab 1 sein')
        self.set_repair_mult((day - 1) // 8 + 1, f'Spieltag {day}')

    def set_scrap(self, n):
        """Eingetragener Schrott-Wert (None = wieder vom Bildschirm lesen). Mit Schatzkiste aendert er die Bewertung."""
        if n is not None and (not isinstance(n, int) or isinstance(n, bool) or not 0 <= n <= 1_000_000):
            raise ValueError('Schrott muss eine ganze Zahl ab 0 sein')
        with self.lock:
            changed = n != self.scrap
            self.scrap = n
            self.scrap_manual = n is not None
            self.rev += 1
            board = self.board if changed and _has_chest(self.board) else None
        if board is not None:
            self._replan(board)

    def _take_scrap_locked(self, seen):
        """Schrott vom Bildschirm (Scan) uebernehmen, sofern der Spieler keinen eigenen Wert eingetragen hat; nicht
        abgelesen (None) laesst den alten Wert stehen. Aufrufer haelt self.lock. True, wenn er sich geaendert hat."""
        if self.scrap_manual or isinstance(seen, bool) or not isinstance(seen, int) or seen == self.scrap:
            return False
        self.scrap = seen
        return True

    def _eval_overrides(self):
        """Gewichte fuer jede Bewertung: Einstellungen + Schrott-Bestand (Schatzkiste; None = unbekannt)."""
        return {**self.weights, 'scrap': self.scrap}

    def set_weapon_mode(self, mode):
        """Nur Nahkampf / nur Fernkampf / alle Waffen planen; neu rechnen, falls ein Feld da ist."""
        if mode not in ('alle', 'nah', 'fern'):
            raise ValueError('Modus muss alle, nah oder fern sein')
        with self.lock:
            self.weapon_mode = mode
            _update_prefs({'weapon_mode': mode})
            board = self.board
            self.rev += 1
        if board is not None:
            self._replan(board)

    def _with_coop(self, board):
        """Koop-Einstellung ins Board: 'aus' entfernt sie, 'an' setzt die Grenze in die Mitte (falls der Scan keine
        lieferte), 'auto' laesst die erkannte; cross_synergy kommt immer aus der Einstellung. ValueError bei Unsinn."""
        raw = board.get('coop')
        if self.coop_mode == 'aus' or (self.coop_mode == 'auto' and not raw):
            return {k: v for k, v in board.items() if k != 'coop'}
        raw = dict(raw) if isinstance(raw, dict) else {}
        out = {**board, 'coop': {**raw, 'cross_synergy': self.coop_cross}}
        M.coop_config(out)
        return out

    @staticmethod
    def _coop_detect(on):
        """Koop-Suche in der Erkennung nur bei eingeschaltetem Koop (sonst kein detect_coop je Scan)."""
        try:
            importlib.import_module(__package__ + '.detect_grid').set_coop_detect(on)
        except ImportError as e:  # ohne Erkennung (numpy/PIL fehlt): nur die Rechnung betroffen
            LOG.info('detect_grid nicht importierbar (%s), Koop-Suche nicht gesetzt', e)

    @classmethod
    def _init_coop(cls):
        """Gespeicherte Koop-Einstellung laden (ungueltig/fehlend -> aus, Synergien an) und an die Erkennung geben."""
        prefs = _load_prefs()
        mode, cross = prefs.get('coop_mode', COOP_DEFAULT), prefs.get('coop_cross', True)
        if mode not in COOP_MODES:
            LOG.warning('Koop-Modus %r unbekannt, nehme %s', mode, COOP_DEFAULT)
            mode = COOP_DEFAULT
        cross = cross if isinstance(cross, bool) else True
        cls._coop_detect(mode != 'aus')
        return mode, cross

    def set_coop(self, mode=None, cross=None):
        """Koop-Modus ('aus'/'auto'/'an') und/oder Synergien ueber die Grenze setzen, speichern; neu rechnen, falls ein
        Feld da ist. 'aus' (Standard): keine Koop-Suche im Scan, Rechnung wie ohne Koop."""
        if mode is not None and mode not in COOP_MODES:
            raise ValueError('Koop-Modus muss aus, auto oder an sein')
        if cross is not None and not isinstance(cross, bool):
            raise ValueError('Synergien ueber die Grenze: true oder false')
        with self.lock:
            self.coop_mode = self.coop_mode if mode is None else mode
            self.coop_cross = self.coop_cross if cross is None else cross
            board, mode, cross = self.board, self.coop_mode, self.coop_cross
            self.rev += 1
        self._coop_detect(mode != 'aus')
        try:
            _update_prefs({'coop_mode': mode, 'coop_cross': cross})
        except OSError as e:  # gilt trotzdem bis zum Neustart
            LOG.warning('Koop-Einstellung nicht gespeichert (%s)', e)
        LOG.info('Koop: %s, Synergien ueber die Grenze %s', mode, cross)
        if board is not None:
            self._replan(board)

    def set_lager_cap(self, cap):
        if not isinstance(cap, int) or isinstance(cap, bool) or not 0 <= cap <= LAGER_CAP_MAX:
            raise ValueError(f'Lagerplatz muss eine ganze Zahl von 0 bis {LAGER_CAP_MAX} sein')
        with self.lock:
            self.lager_cap = cap
            self.rev += 1

    def _set_sweep(self, text):
        with self.lock:
            self.sweep_status = time.strftime('%H:%M:%S ') + text
            self.rev += 1
            self._run_observe(text)                      # F9-Fortschritt (nur Anzeige)

    def stop_now(self):
        """Stopp-Knopf / F10: laufendes F8/F9 sofort abbrechen."""
        self.halt.set()
        LOG.warning('STOPP gedrueckt')
        self._set_sweep('Gestoppt')

    def reset(self):
        """Alles Erkannte vergessen (Rucksack, Lager, Plan, Korrekturen) und frisch beginnen."""
        with self.lock:
            if self.stop is not None:
                self.stop.set()
            self.board, self.loaded, self.ref = None, None, None
            self.board_up, self.merges, self.last_sweep = None, [], None
            self.plan, self.views, self.error = None, None, None
            self.stash_state, self.keep_once, self.corrections, self.assigned = None, set(), {}, []
            self.sweep_status, self.build_result = '', None
            self.status = ST_IDLE
            self.progress = dict(phase='', pct=0.0, elapsed=0.0, iterations=0, busy=False)
            self.rev += 1
        LOG.info('Zurueckgesetzt')

    def set_auto(self, on):
        if self.auto is None:
            raise ValueError('Auto-Modus nur unter Windows verfuegbar')
        self.auto.set_enabled(bool(on))
        with self.lock:
            self.auto_status = 'Auto an' if on else 'Auto aus'
            self.rev += 1

    def _auto_status(self, text):
        with self.lock:
            if text != self.auto_status:
                self.auto_status = text
                self.rev += 1

    def _set_status(self, text):
        fresh = time.monotonic() - getattr(self, 'diag_t', -99.0) < 3.0
        if any(k in str(text) for k in DIAG_TRIGGERS) and not fresh and not getattr(self, '_diag_busy', False):
            self._diag_busy = True                       # F8/F9 gescheitert: genaue Diagnose nachreichen

            def run():
                try:
                    self.diagnose_now()
                finally:
                    self._diag_busy = False
            threading.Thread(target=run, daemon=True).start()
        with self.lock:
            self.status = text
            if str(text).startswith(RUN_SKIP_PREFIX):    # Builder: Einzelaktion uebersprungen (F9-Fortschritt)
                self._run_observe(text)
        return text

    # ---------- F9 transparent: Fortschritt (nur Anzeige, greift nicht in den Ablauf ein) ----------
    def _run_observe(self, text=None):
        """Unter self.lock: F9-Fortschritt fortschreiben aus build_info, build_result und dem F9-Statustext."""
        try:
            self.run_track = self._run_next(getattr(self, 'run_track', None), time.monotonic(), text)
        except Exception:  # Anzeige darf den Umbau nie stoeren
            LOG.exception('F9-Fortschritt nicht fortschreibbar')

    def _run_next(self, T, now, text):
        R = self.build_result or {}
        if not self._build_lock.locked() or self._restarting:   # kein F9: Lauf abschliessen, sobald das Ergebnis steht
            if T is not None and T['end'] is None and R.get('status') not in (None, BR_RUN):
                return {**T, 'end': now, 'outcome': R.get('status'), 'phase': R.get('status')}
            return T
        if T is None or T['end'] is not None or T['rid'] != R.get('t'):
            T = _new_run_track(R.get('t'), now)
        B = self.build_info or {}
        if B.get('active') and B.get('attempt'):
            T = self._run_attempt(T, B, R, now)
        return self._run_text(T, B, text) if text else T

    def _run_attempt(self, T, B, R, now):
        """Anlauf und laufenden Schritt aus build_info uebernehmen; Schrittdauern fuer die Restzeit messen."""
        att, i = B.get('attempt'), B.get('i')
        if att != T['attempt']:
            if T['attempt']:
                done = min(len(T['acts']), max(T['cur'], (R.get('actions') or 0) - T['base']))
                hist = T['history'] + [dict(attempt=T['attempt'], done=done, total=len(T['acts']),
                                            why='; '.join(T['fails'].values()))]
                T = {**T, 'history': hist[-10:], 'done_prev': T['done_prev'] + done}
            T = {**T, 'attempt': att, 'cur': -1, 'step_t': now, 'fails': {}, 'base': R.get('actions') or 0,
                 'phase': 'umbauen', 'acts': []}
        acts = self._run_acts(B)
        if acts:
            T = {**T, 'acts': acts}
        idx = -1 if i is None else i
        if idx > T['cur']:
            durs = T['durs']
            if idx == T['cur'] + 1 and 0 <= T['cur'] < len(T['acts']):
                op = T['acts'][T['cur']]['op']
                durs = {**durs, op: (durs.get(op, []) + [now - T['step_t']])[-10:]}
            T = {**T, 'cur': idx, 'step_t': now, 'durs': durs, 'phase': 'umbauen'}
        return T

    def _run_acts(self, B):
        """Ausgefuehrte Reihenfolge: self.run_plan (Builder meldet sie ueber on_plan), sonst die Liste aus build_info."""
        base = B.get('acts') or []
        rp = getattr(self, 'run_plan', None)
        if isinstance(rp, list) and rp and len(rp) == len(base):
            views = [run_step_view(a) for a in rp]
            if sorted((v['op'], str(v['id'])) for v in views) == sorted((v['op'], str(v['id'])) for v in base):
                return views
        return [{**v, 'rr': v.get('rr') or 0, 'text': act_text(v)} for v in base]

    def _run_text(self, T, B, text):
        """F9-Statustext auswerten: Phase, Abweichung mit Grund, Anlauf fertig umgebaut."""
        kind = _run_phase_of(text)
        if kind == 'dev':
            skip = RUN_SKIP_PREFIX in text
            if not skip and T['fails'] and re.search('übersprungen', text, re.IGNORECASE):
                return T                                 # Sammelmeldung zu schon einzeln markierten Schritten
            step = B.get('i') if B.get('active') and B.get('attempt') == T['attempt'] else None
            step = _run_skip_step(T, step, text) if skip else step
            ok = step is not None and 0 <= step < len(T['acts'])
            dev = dict(attempt=T['attempt'], step=step + 1 if ok else None, text=T['acts'][step]['text'] if ok else '',
                       why=_run_reason(text))
            fails = {**T['fails'], step: dev['why']} if ok else T['fails']
            return {**T, 'devs': (T['devs'] + [dev])[-RUN_MAX_DEVS:], 'fails': fails}
        if kind == 'umgebaut':
            return {**T, 'checked': True, 'phase': 'kontrolle', 'cur': max(T['cur'], len(T['acts']))}
        if kind in ('scannen', 'rechnen'):
            return {**T, 'phase': 'kontrolle' if T['checked'] else kind}
        return {**T, 'phase': 'umbauen'} if kind == 'umbauen' else T

    def _run_view(self, now):
        """Unter self.lock: state['run'] – Phase, Schritt n/m, Klartext, erledigt/naechster, Abweichungen, Restzeit."""
        T = getattr(self, 'run_track', None)
        if T is None:
            return None
        R, acts, busy, fails = self.build_result or {}, T['acts'], T['end'] is None, T['fails']
        done_r = (R.get('actions') or 0) - T['base'] if R.get('t') == T['rid'] else 0
        prog = len(acts) if acts and done_r >= len(acts) - len(fails) else max(T['cur'], done_r, 0)
        cur = prog if busy and T['phase'] == 'umbauen' and 0 <= prog < len(acts) else None
        steps = [{**a, 'n': j + 1, 'why': fails.get(j),
                  'state': 'fail' if j in fails else 'done' if j < prog else 'now' if j == cur else 'open'}
                 for j, a in enumerate(acts)]
        done = sum(s['state'] == 'done' for s in steps)
        nxt = next((s['text'] for s in steps if s['state'] == 'open'), '')
        eta = run_eta(steps, cur, now - T['step_t'], T['durs']) if busy and acts and T['phase'] == 'umbauen' else None
        return dict(id=T['wall'], active=busy, phase=T['phase'], attempt=T['attempt'], step=cur + 1 if cur is not None else done,
                    total=len(acts), done=done, done_total=T['done_prev'] + done, text=steps[cur]['text'] if cur is not None else '',
                    next=nxt, steps=steps, devs=list(T['devs']), history=list(T['history']), eta_s=eta,
                    elapsed_s=round((T['end'] or now) - T['t0'], 1), note='' if busy else R.get('note') or '')

    # ---------- „Nur planen“: Nachbau-Liste und Endbild ohne Maus ----------
    def set_plan_only(self, on):
        """Modus „Nur planen“ an/aus (gespeichert): F9 und „Umbauen“ zeigen dann nur die Nachbau-Liste."""
        if not isinstance(on, bool):
            raise ValueError('Nur Anleitung: an oder aus (true/false)')
        with self.plan_only_lock:                        # Anzeige und Datei gemeinsam: sonst startet F9 nach einem
            with self.lock:                              # Neustart im anderen Modus als zuletzt angezeigt
                self.plan_only = on
                self.rev += 1
            _update_prefs({'plan_only': on})

    def press_f9(self):
        """F9-Taste: Autopilot; im Modus „Nur planen“ nur die Nachbau-Liste (keine Maus, kein Scan)."""
        if not getattr(self, 'plan_only', False):
            return self.run_build()
        try:
            return self.plan_only_build()
        except ValueError as e:
            self._set_sweep(f'Nur Anleitung: {e}')
            return self._set_status(str(e))

    def plan_only_build(self):
        """Arbeitsliste wie F9 (gleiche Reihenfolge) und Endbild aus dem aktuellen Plan. ValueError ohne Plan."""
        try:
            build = importlib.import_module(__package__ + '.build')
        except ImportError as e:
            raise ValueError(f'Nachbau-Liste nicht verfügbar: {e}') from e
        plan = self.build_plan()
        acts = self._preview_order(build, build.actions(plan))
        with self.lock:
            V = (self.views or {}).get('optimal') or {}
            cells = sorted([x, y] for x, y in self.loaded['cellset']) if self.loaded else []
            self.preview = dict(id=f'{time.time():.3f}', t=time.time(), sig=_signature(self.board or {}),
                                busy=bool(self.progress.get('busy')),
                                steps=[{**run_step_view(a), 'n': j + 1} for j, a in enumerate(acts)],
                                end=self._preview_end(V, cells))
            self.rev += 1
        text = f'Nur Anleitung: {len(acts)} Schritte zum Nachbauen – Liste unten' if acts else 'Nur Anleitung: nichts zu tun ✓'
        self._set_sweep(text)
        return self._set_status(text)

    def _preview_order(self, build, acts):
        """Verkaufsreihenfolge wie im Builder (Lagerposition aus F8); ohne Lagerkarte bleibt die Liste, wie sie ist."""
        with self.lock:
            lmap = [dict(e) for e in (self.board or {}).get('stash') or [] if 'list_y' in e]
        fn = getattr(getattr(build, 'Builder', None), 'order_sells', None)
        if fn is None or not lmap:
            return list(acts)
        try:
            return list(fn(types.SimpleNamespace(lager_map=lmap), list(acts)))
        except (AttributeError, KeyError, TypeError) as e:  # Builder geaendert: Reihenfolge des Plans anzeigen
            LOG.warning('Nur planen: Verkaufsreihenfolge nicht uebernommen (%s)', e)
            return list(acts)

    @staticmethod
    def _preview_end(V, cells):
        """Endbild: Items mit Zellen und Drehung, Felder inkl. neuer Erweiterungen, Kennzahlen des Plans."""
        exp = [dict(id=e.get('id'), n=e.get('n'), c=[list(c) for c in e.get('c') or []]) for e in V.get('exp_placed') or []]
        seen = {tuple(c) for c in cells}
        extra = [c for e in exp for c in e['c'] if tuple(c) not in seen]
        items = [dict(id=i.get('id'), n=i.get('n'), r=i.get('r'), c=i.get('c'), rr=i.get('rr') or 0) for i in V.get('items') or []]
        return dict(items=items, cells=cells + extra, exp=exp, figs={k: V.get(k) for k in BL.STAT_KEYS})

    def auto_from_plan(self, done):
        """„Ab hier automatisch“ vorbereiten: Hat der Spieler schon Schritte erledigt, gilt der letzte Scan nicht mehr
        als frisch, F9 erfasst also zuerst neu und plant nur den Rest. Starten muss der Aufrufer (run_build)."""
        if not isinstance(done, int) or isinstance(done, bool) or not 0 <= done <= 10000:
            raise ValueError('Erledigte Schritte: ganze Zahl ab 0')
        if done:
            with self.lock:
                self.last_sweep = None

    def _preview_state(self):
        """Unter self.lock: state['preview'] ohne interne Signatur, mit stale = Feld/Lager seitdem geaendert."""
        P = getattr(self, 'preview', None)
        if P is None:
            return None
        return {**{k: v for k, v in P.items() if k != 'sig'}, 'stale': P['sig'] != _signature(self.board or {})}

    # ---------- Korrekturen ----------
    @staticmethod
    def _corr_key(item, orig_id):
        return (tuple(sorted(str(c) for c in item.get('cells') or [])), str(orig_id))

    def _remember_corrections(self, board):
        """Erst alle Berichtigungen pruefen, dann alle uebernehmen (nie teilweise)."""
        corr = [it for it in board.get('items') or [] if isinstance(it, dict) and it.get('corrected_from')
                and not it.get('assigned')]
        for it in corr:
            if not shape_fits(it.get('id'), it.get('cells') or []):
                raise ValueError(f'Berichtigung passt nicht: {M.item_name(it.get("id"))} hat eine andere Form '
                                 f'als die Felder {" ".join(map(str, it.get("cells") or []))} – nichts übernommen')
        for it in corr:
            self.corrections[self._corr_key(it, it['corrected_from'])] = (it.get('id'), it.get('r'))

    def assign_item(self, cells, item_id, rarity, shown=None):
        """POST /assign (Pruefkarte): angeklickte Felder gehoeren zu diesem Item. Ist es groesser, nimmt der Rechner die
        unsicheren Nachbarfelder dazu (live 13.12.2026: Gewehr 3x1 in drei Teile zerfallen, Zuweisen ging nicht).
        shown: Item-Id, die die Karte an dieser Stelle zeigte; inzwischen etwas anderes erkannt -> ablehnen."""
        if not isinstance(cells, list) or not all(isinstance(c, str) for c in cells) or not isinstance(rarity, str):
            raise ValueError('Felder und Seltenheit fehlen')
        with self.lock:
            board = self.board
        if board is None:
            raise ValueError('Noch nichts erfasst – erst F8')
        if shown is not None and not any(it.get('id') == shown and set(map(str, it.get('cells') or [])) == set(cells)
                                         for it in board.get('items') or []):
            raise ValueError('Dort wurde inzwischen etwas anderes erkannt – bitte die Karte noch einmal ansehen')
        spot = {M.name(p) for p in place_over(item_id, cells, rarity, board)}
        was = {}
        for it in board.get('items') or []:
            for c in it.get('cells') or []:
                if str(c) in spot:
                    was[str(c)] = str(it.get('corrected_from') or it.get('id'))
        fix = dict(cells=sorted(spot), id=item_id, r=rarity, was=was)
        items = self._merge_assigned(board.get('items') or [], [fix])
        self.set_board({**_raw_board(board), 'items': items}, base=board)      # abgelehnt: Zuweisung auch nicht merken
        self.assigned = [f for f in self.assigned if not spot & set(f['cells'])] + [fix]

    @staticmethod
    def _merge_assigned(items, fixes):
        """Zuweisungen anwenden, solange an diesen Feldern dasselbe (Falsche) erkannt wird."""
        for f in fixes:
            spot = set(f['cells'])
            now = {str(c): str(it.get('corrected_from') or it.get('id')) for it in items for c in it.get('cells') or []
                   if str(c) in spot}
            if now != f['was']:
                continue
            out = []
            for it in items:
                cs = [c for c in it.get('cells') or [] if str(c) not in spot]
                if len(cs) == len(it.get('cells') or []):
                    out.append(it)
                elif cs:                                 # Rest eines falsch erkannten Items: wieder offen
                    out.append(dict(id='Unknown', r=it.get('r'), cells=cs, conf=0.0, unsure=True))
            items = out + [dict(id=f['id'], r=f['r'], cells=list(f['cells']), conf=1.0, unsure=False, corrected_from='Unknown',
                                assigned=True)]          # gilt nur ueber self.assigned weiter, nicht als Einzelkorrektur
        return items

    def _apply_corrections(self, board):
        """Korrektur bleibt, solange an derselben Stelle dasselbe Symbol erkannt wird."""
        if self.assigned:
            board = {**board, 'items': self._merge_assigned(list(board.get('items') or []), self.assigned)}
        items = []
        for it in board.get('items') or []:
            fix = self.corrections.get(self._corr_key(it, it.get('id'))) if isinstance(it, dict) else None
            items.append({**it, 'id': fix[0], 'r': fix[1] or it.get('r'), 'corrected_from': it.get('id'), 'unsure': False} if fix else it)
        return {**board, 'items': items}

    # ---------- Rechnung ----------
    def _new_job_locked(self):
        """Alten Auftrag abbrechen, neuen anlegen (Aufrufer haelt self.lock, startet den Thread sofort darunter)."""
        if self.stop is not None:
            self.stop.set()
        self.job_id += 1
        self.stop = threading.Event()
        prev = self.thread
        self.thread = threading.Thread(target=self._run, args=(self.job_id, self.board_up, self._eval_overrides(), self.stop, prev),
                                       name=f'rechnung-{self.job_id}', daemon=True)
        self.status = 'Rechne … (schnelle Runde)'
        self.job_t0 = time.monotonic()
        self.progress = dict(phase='schnell', pct=0.0, elapsed=0.0, iterations=0, busy=True)
        return self.thread

    def _run(self, job_id, board, overrides, stop, prev):
        if prev is not None:
            prev.join()
        t0 = time.monotonic()
        total = self.quick_s + self.deep_s
        phases = [('schnell', self.quick_s, 0, 'Vertiefe … (bis 2 min)'), ('tief', self.deep_s, 1, 'Fertig')]
        iters_before = 0
        try:
            for phase, secs, seed, done_text in phases:
                if stop.is_set() or secs <= 0:
                    continue
                cb = self._progress_cb(job_id, phase, t0, total, iters_before)
                with self.lock:                          # Vertiefung setzt die schnelle Runde fort (ohne Erweiterungen)
                    plan = self.plan if job_id == self.job_id else None
                start = dict(plan['place']) if seed and plan and not plan.get('exp') else None
                res = O.optimize(board, seconds=secs, procs=self.procs, callback=cb, weights=overrides, stop_event=stop,
                                 seed=seed, start=start)
                iters_before += res['iterations']
                self._offer(job_id, res['place'], res['best']['score'], res.get('expansion'))
                with self.lock:
                    if job_id == self.job_id and not stop.is_set():
                        self.status = done_text
        except Exception as e:  # Rechenfehler anzeigen statt den Thread still sterben zu lassen
            LOG.exception('Rechnung fehlgeschlagen')
            with self.lock:
                if job_id == self.job_id:
                    self.status, self.error = 'Rechenfehler', str(e)
        with self.lock:
            if job_id == self.job_id:
                self.progress = {**self.progress, 'busy': False, 'pct': 100.0 if not stop.is_set() else self.progress['pct']}

    def _progress_cb(self, job_id, phase, t0, total, iters_before):
        def cb(p):
            self._offer(job_id, p['best_place'], p['best_score'], p.get('best_exp'))
            el = time.monotonic() - t0
            with self.lock:
                if job_id == self.job_id:
                    self.progress = dict(phase=phase, pct=round(min(99.0, el / total * 100), 1), elapsed=round(el, 1),
                                         iterations=iters_before + p['iterations'], busy=True)
        return cb

    def _offer(self, job_id, place, score, exp=None):
        """Kandidat uebernehmen, wenn er zum aktuellen Auftrag gehoert und besser ist. exp = angelegte Erweiterungen."""
        with self.lock:
            if job_id != self.job_id or self.ref is None:
                return
            lval = O.penal(score, place, self.ref)
            if self.plan is None or lval > self.plan['lval'] + 1e-12:
                self.plan = dict(place=dict(place), lval=lval, score=score, exp=list(exp or []), t=time.monotonic())
                self.views = None
                self.rev += 1

    # ---------- Ausgabe ----------
    def state(self):
        game = self.game_state()
        with self.lock:
            if self.views is None and self.loaded is not None:
                self.views = self._build_views()
            loaded = self.loaded
            self._run_observe()
            return dict(run=self._run_view(time.monotonic()), plan_only=self.plan_only, preview=self._preview_state(),
                        first_run=getattr(self, 'first_run', False),
                        rev=self.rev, version=__version__, status=self.status, error=self.error, progress=dict(self.progress),
                        weights={k: M.make_weights(self.weights)[k] for k in M.TUNABLE},
                        tunable={k: list(v) for k, v in M.TUNABLE.items()},
                        never_sell=sorted(self.never_sell), lager_cap=self.lager_cap, weapon_mode=self.weapon_mode,
                        targets=sorted(self.targets), excluded=sorted(self.excluded),
                        excluded_soft=sorted(self._soft_excluded()), target_warning=self._target_warning(),
                        holds=dict(self.holds),
                        coop=dict(mode=self.coop_mode, cross=self.coop_cross,
                                  active=M.coop_config(self.board_up) if self.board_up else None),
                        scrap=self.scrap, economy=self.econ_eff(),
                        repair_mult=dict(n=self.repair_mult, src=self.repair_mult_src), char_level=self.char_level, threat_level=self.threat_level,
                        sweep=self.sweep_status, werkbank=UP.werkbank_state(),
                        build=dict(self.build_info), build_result=self.build_result, game=game, deep=self._deep_view(),
                        scale=self.scale_state(game),
                        compare=BL.deltas((self.views or {}).get('jetzt'), (self.views or {}).get('optimal')) if self.views else None,
                        auto=dict(available=self.auto is not None, on=bool(self.auto and self.auto.enabled.is_set()),
                                  status=self.auto_status),
                        doubt=scan_doubt(self.board),
                        diag=getattr(self, 'diag', None),
                        window_note=getattr(self, 'window_note', None),
                        update=self.update_state(),
                        must=must_view(self.board, self.void_keep),
                        board=self.board, merges=list(self.merges),
                        warnings=(loaded['warnings'] if loaded else []) + ([self.rule_note] if getattr(self, 'rule_note', None) else []),
                        grid=dict(cols=loaded['cols'], rows=loaded['rows'], cells=sorted([x, y] for x, y in loaded['cellset'])) if loaded else None,
                        views=self.views)

    def _target_warning(self):
        """Unter self.lock: Warnung, wenn die Zielwaffen allein mehr Lagerplatz brauchen, als da ist."""
        V = self.views and (self.views.get('optimal') or self.views.get('jetzt'))
        return target_warning(V['stash'], self.targets, self.lager_cap) if V else None

    def _build_views(self):
        wg = M.make_weights(self._eval_overrides(), coop=M.coop_config(self.board_up) if self.board_up else None)
        st, ref = self.loaded, self.ref
        jetzt = M.export_view('jetzt', st, ref, ref, weights=wg, board=self.board_up)
        if self.plan is None:
            return dict(jetzt=jetzt, optimal=None)
        optimal = M.export_view('optimal', st, self.plan['place'], ref, weights=wg, board=self.board_up,
                                exp=self.plan.get('exp'))
        return dict(jetzt=jetzt, optimal=optimal)

    def shutdown(self):
        with self.lock:
            if self.stop is not None:
                self.stop.set()
            thread = self.thread
        if thread is not None:
            thread.join(timeout=15)


def _host_ok(host_header, port):
    """Schutz gegen DNS-Rebinding: nur Aufrufe an localhost/127.0.0.1 annehmen."""
    return host_header in (f'127.0.0.1:{port}', f'localhost:{port}')


class Handler(BaseHTTPRequestHandler):
    app = None  # wird in make_server gesetzt
    server_version = 'Rucksack-Rechner/1'

    def log_message(self, fmt, *args):
        LOG.debug('%s ' + fmt, self.address_string(), *args)

    def _send(self, code, body, ctype='application/json; charset=utf-8'):
        data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.end_headers()
        self.wfile.write(data)

    def _guard(self):
        if not _host_ok(self.headers.get('Host', ''), self.server.server_address[1]):
            self._send(403, dict(error='Falscher Host'))
            return False
        return True

    def do_GET(self):
        if not self._guard():
            return
        path = self.path.split('?', 1)[0]
        if path in ('/', '/plan.html'):
            return self._page()
        if path == '/state':
            return self._send(200, self.app.state())
        if path == '/catalog':
            return self._send(200, M.catalog())
        if path == '/lexicon':
            return self._send(200, lexicon())
        if path == '/builds':
            return self._send(200, BL.listing())
        if path == '/report':                            # letzten Bericht ansehen (die Datei enthaelt keine Skripte)
            if not self.app.last_report:
                return self._send(404, dict(error='Noch kein Bericht erstellt'))
            return self._file(self.app.last_report, 'text/html; charset=utf-8')
        if path == '/news':                              # Was ist neu (CHANGELOG) + letzte 3 F9-Laeufe
            return self._send(200, dict(changelog=changelog_text(), runs=RL.read_runs(RUNLOG_FILE)))
        m = BUILD_RE.match(path)
        if m:
            try:
                if m.group(2):                           # eigenstaendige Seite zum Teilen (Download)
                    body = BL.export_html(m.group(1)).encode('utf-8')
                    self.send_response(200)
                    self.send_header('Content-Type', 'text/html; charset=utf-8')
                    self.send_header('Content-Disposition', f'attachment; filename="rucksack_build_{m.group(1)}.html"')
                    self.send_header('Content-Length', str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return None
                return self._send(200, BL.get(m.group(1)))
            except ValueError as e:
                return self._send(404, dict(error=str(e)))
        m = ICON_RE.match(path)
        if m:
            return self._file(os.path.join(ICON_DIR, m.group(1) + '.png'), 'image/png')
        m = CROP_RE.match(path)
        if m:
            png = self.app.crop_png(m.group(1).split('-'))
            return self._send(200, png, 'image/png') if png else self._send(404, dict(error='Kein Bild'))
        self._send(404, dict(error='Nicht gefunden'))

    def _page(self):
        """plan.html mit der Kennung dieses Starts (die Update-Bestaetigung gilt nur fuer diese Seite)."""
        try:
            with open(os.path.join(WEB_DIR, 'plan.html'), encoding='utf-8') as f:
                html = f.read()
        except OSError as e:
            LOG.warning('plan.html nicht lesbar: %s', e)
            return self._send(500, dict(error='Seite nicht lesbar'))
        self._send(200, html.replace('__BOOT_ID__', self.app.boot).encode('utf-8'), 'text/html; charset=utf-8')

    def _file(self, fp, ctype):
        try:
            with open(fp, 'rb') as f:
                data = f.read()
        except FileNotFoundError:
            return self._send(404, dict(error='Nicht gefunden'))
        except OSError as e:
            LOG.warning('Datei %s nicht lesbar: %s', fp, e)
            return self._send(500, dict(error='Datei nicht lesbar'))
        self._send(200, data, ctype)

    def _json_body(self, limit=MAX_BODY):
        """JSON-Koerper lesen. Verlangt Content-Type application/json (fremde Seiten koennen das nicht ohne CORS senden)."""
        if not self.headers.get('Content-Type', '').startswith('application/json'):
            raise ValueError('Content-Type muss application/json sein')
        n = int(self.headers.get('Content-Length') or 0)
        if n < 0 or n > limit:
            raise ValueError('Anfrage zu gross')
        raw = self.rfile.read(n) if n else b'{}'
        try:
            body = json.loads(raw.decode('utf-8'))
        except (UnicodeDecodeError, json.JSONDecodeError) as e:
            raise ValueError(f'Kein gueltiges JSON: {e}') from e
        if not isinstance(body, dict):                   # [] oder null: alle Routen lesen Felder
            raise ValueError('Anfrage muss ein JSON-Objekt sein')
        return body

    def do_POST(self):
        if not self._guard():
            return
        path = self.path.split('?', 1)[0]
        try:
            body = self._json_body(UPDATE_FILE_MAX if path in ('/update/file', '/report') else MAX_BODY)
            if path == '/report':
                return self._send(200, self.app.make_report(body.get('comment') or '', body.get('page'), body.get('size')))
            if path.startswith('/update/'):
                return self._send(200, self.app.update_action(path[len('/update/'):], body))
            if path == '/board':
                self.app.set_board(body)
            elif path == '/settings':
                if 'sheriff_reload' in body or 'threat' in body:     # folgen allein aus /level und /threat
                    raise ValueError('Bitte Charakterlevel bzw. Gefahrenlevel eintragen')
                self.app.set_settings(body)
            elif path == '/stop':
                self.app.stop_now()
            elif path == '/reset':
                self.app.reset()
            elif path == '/keep':
                self.app.set_keep(body.get('key'), body.get('on'))
            elif path == '/scale':
                self.app.set_scale_mode(body.get('mode'))
            elif path == '/build':
                if self.app.plan_only:                   # „Nur planen“: Liste sofort, keine Maus
                    self.app.plan_only_build()
                else:
                    threading.Thread(target=self.app.run_build, daemon=True).start()
            elif path == '/build/auto':                  # „Ab hier automatisch“: Autopilot auch im Modus „Nur planen“
                self.app.auto_from_plan(body.get('done', 0))
                threading.Thread(target=self.app.run_build, daemon=True).start()
            elif path == '/plan_only':
                self.app.set_plan_only(body.get('on'))
            elif path == '/never':
                self.app.set_never(body.get('id'), body.get('on'))
            elif path == '/targets':
                self.app.set_targets(body.get('id'), body.get('on'))
            elif path == '/excluded':
                self.app.set_excluded(body.get('id'), body.get('on'))
            elif path == '/item_state':
                self.app.set_item_state(body.get('id'), body.get('state'))
            elif path == '/diagnose':
                self.app.diagnose_now()
            elif path == '/must':
                self.app.set_must(body.get('id'), body.get('must'))
            elif path == '/setup':
                self.app.finish_setup(body)
            elif path == '/scrap':
                self.app.set_scrap(body.get('n'))
            elif path == '/holds':
                self.app.set_holds(body.get('repair'), body.get('sell'))
            elif path == '/mode':
                self.app.set_weapon_mode(body.get('mode'))
            elif path == '/coop':
                self.app.set_coop(body.get('mode'), body.get('cross'))
            elif path == '/lager':
                self.app.set_lager_cap(body.get('cap'))
            elif path == '/auto':
                self.app.set_auto(body.get('on'))
            elif path == '/werkbank':
                self.app.set_werkbank(body)
            elif path == '/builds/save':
                return self._send(200, self.app.save_build(body.get('name'), body.get('which') or 'optimal'))
            elif path == '/day':
                self.app.set_day(body.get('day'))
            elif path == '/assign':
                self.app.assign_item(body.get('cells'), body.get('id'), body.get('r'), body.get('was'))
            elif path == '/level':
                self.app.set_level(body.get('level'))
            elif path == '/threat':
                self.app.set_threat(body.get('level'))
            elif path == '/scan':
                self.app.sweep_scan() if body.get('sweep') else self.app.scan()
            else:
                return self._send(404, dict(error='Nicht gefunden'))
        except ValueError as e:
            return self._send(400, dict(error=str(e)))
        self._send(200, self.app.state())


def make_server(app, host=HOST, port=PORT):
    handler = type('BoundHandler', (Handler,), {'app': app})
    return ThreadingHTTPServer((host, port), handler)


def _hotkey(app):
    """F8 = Lager durchscrollen, scannen, rechnen (Windows, ohne Fremdpaket)."""
    hk = start_hotkey(app.sweep_scan)
    hk10 = start_hotkey(app.stop_now, vk=0x79)          # F10 = Stopp
    if hk10 is not None:
        LOG.info('F10 = Stopp ist aktiv')
        app.hk10 = hk10
    hk9 = start_hotkey(app.press_f9, vk=0x78)          # F9 = Umbau ausfuehren
    if hk9 is not None:
        LOG.info('F9 = Umbau ausfuehren ist aktiv')
        app.hk9 = hk9
    if hk is not None:
        LOG.info('F8 = Lager durchscrollen und scannen ist aktiv')
    return hk


def _start_auto(app):
    """Auto-Modus (nur Windows): sichere Aufnahme des Spielfensters alle 2 s, nur Aenderungen werden erkannt."""
    if sys.platform != 'win32':
        return
    from . import auto, autocap, detect_items
    app.auto = auto.AutoScanner(autocap.capture, detect_items.detect, app.apply_detection, app._auto_status)
    app.auto.start(enabled=False)                       # standardmaessig aus: F8 ist der verlaessliche Weg
    LOG.info('Auto-Modus bereit (aus): Spielfenster alle %.0f s, Bilder mit Aenderung in %s (hoechstens %d)',
             auto.INTERVAL, auto.SAVE_DIR, auto.KEEP_FILES)


LOG_DIR = os.path.join(os.path.dirname(PKG_DIR), 'logs')


def _setup_logging():
    """Konsole und Datei logs/rechner.log (je 1 MB, 3 alte Dateien), damit Fehler nachlesbar bleiben."""
    from .logsetup import setup
    setup(LOG_DIR)


def main():
    _setup_logging()
    app = App()
    srv = make_server(app)
    hk = _hotkey(app)
    _start_auto(app)
    LOG.info('Rucksack-Rechner laeuft auf http://%s:%d (Beenden: Strg+C)', HOST, PORT)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        if hk is not None:
            hk.stop()
        if app.auto is not None:
            app.auto.stop()
        srv.server_close()
        app.shutdown()


if __name__ == '__main__':
    main()
