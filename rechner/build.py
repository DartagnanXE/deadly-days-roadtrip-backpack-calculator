"""F9: den berechneten Plan im Spiel ausfuehren (Windows, Maus ueber mouse.py).

Ablauf: 1. verkaufen, was laut Plan weg soll (bringt Schrott), 2. Rucksack-Items,
die woanders hin sollen, ins Lager legen, 3. Erweiterungen anlegen, 4. Items aus dem Lager holen,
kaputte vorher reparieren, drehen und ablegen. Nach jedem Schritt: Bild aufnehmen, pruefen, sonst anhalten.

Drehmodell (im Spiel gemessen): Rechtsklick beim Halten dreht 90 Grad im Uhrzeigersinn.
Ablegen: das Spiel haelt ein gegriffenes Item mit seiner MITTE am Mauszeiger (gemessen: 1x3-Erweiterung, gegriffen
am obersten Fach, Zeiger auf G9 -> lag auf G8-G10). Darum wird immer auf die Mitte des Zielbereichs gezielt.
Erweiterung ueberlappend angelegt: nur die ueberstehenden Felder kommen dazu.
Sicherheit: nur mit Spiel im Vordergrund; Abbruch, sobald der Spieler die Maus bewegt; hoechstens MAX_ACTIONS.
"""
from __future__ import annotations

import logging
import time

from . import detect_grid, detect_stash, mouse
from . import detect_items as DI
from . import model as M

LOG = logging.getLogger('rechner.build')
MAX_ACTIONS = 80
FIND_STEPS = 12                 # Scroll-Versuche beim Suchen eines Lager-Items
SCROLL_NOTCHES = 15             # Rasten je Suchschritt (~450 px, Sichtfenster ~900 px)
PX_PER_NOTCH = 30.0             # gemessen (F8-Log): 30-32 px je Raste
SCROLL_SETTLE = 0.25            # s warten, bis die Liste nach dem Drehen steht
LIST_GAP = 6                    # px Abstand zwischen Lager-Items (gemessen 3-9)
FOCUS_PLACE_TRIES = 3            # nach Fokus-Rueckholung: so oft Zeiger neu setzen, bevor „Maus bewegt“ gilt
FOCUS_SETTLE = 0.15             # s: dem Spiel Zeit lassen, seinen Zeiger nach der Aktivierung zu setzen
MOVE_TOL = 20                   # px: Zeiger rutscht nach Halten bis ~14 px nach (live 11.12.2026); Hand bewegt mehr
LAGER_MERGE = False             # Lager-Item auf gleiches Lager-Item ziehen wertet NICHT auf (live 11.12.2026, MP x2)
MERGE_LOOKS, MERGE_WAIT = 3, 0.35   # Kontrolle nach dem Aufwerten: Versuche, Pause (s)
HOVER_GAP = 0.3                 # Zellen links der Lagerleiste: freies Holz (wie sweep.py)
NEUTRAL = (0.68, 0.09)          # Anteil Breite/Hoehe: dunkler Hintergrund ueber dem Rucksack, nichts zum Hovern


class Stop(Exception):
    """Umbau angehalten (Grund im Text). Abweichungen -> neu planen."""
    taint = None        # Felder, die nach dem Fehlschlag anders belegt sind als geplant; None = Zustand ungeklaert


class NotDone(Stop):
    """Einzelaktion nicht ausgefuehrt, bevor etwas bewegt wurde (Item nicht gefunden, Form passt nicht ...):
    execute() ueberspringt sie samt abhaengigen Schritten und macht mit dem Rest weiter."""


class MergeRefused(Stop):
    """Das Spiel hat das Aufwerten verweigert (Stufe im Spielstand noch nicht freigeschaltet): neu planen mit Grenze."""


class MergeSkipped(Stop):
    """Dieses Aufwerten geht gerade nicht (z. B. Waffe ohne freie Hand): weglassen und ohne es neu planen."""

    def __init__(self, text, item=None):
        super().__init__(text)
        self.item = item


class UserStop(Stop):
    """Der Spieler hat eingegriffen (Maus bewegt) oder das Spiel ist weg: nicht neu planen, ganz aufhoeren."""


def actions(plan: dict) -> list:
    """Arbeitsliste in einzelne Aktionen zerlegen. Mit plan['bag'] (Belegung jetzt) wird direkt umsortiert:
    nur was den Rucksack verlaesst, geht ins Lager; jedes andere Item zieht direkt auf sein Ziel, sobald dort
    frei ist. Ringtausch: ein Item kurz im Lager parken. Ohne plan['bag'] gilt der alte Ablauf (alles raus, neu rein)."""
    merges = list(plan.get('merges') or [])
    out = [dict(op='sell', id=i, r=r) for i, r in plan['sell']]
    bag_merges = [m for m in merges if m['dst']['where'] == 'bag']
    # Quelle entsteht erst durch eine Werkbank-Aufwertung (2x Common -> Uncommon, dann auf den Rucksack): danach
    # (live 11.12.2026: "Glasflasche nicht im Lager gefunden", F9 dreimal am selben Schritt gescheitert)
    after = _after_bench(bag_merges, merges)
    out += [m for m in bag_merges if m not in after]                 # Ziel liegt jetzt im Rucksack: vor dem Raeumen
    # Arm/Hantel erst am Ende raus (sonst "Nicht genuegend Haende frei": das Spiel schiebt umgesetzte Waffen ins Lager)
    late = [c for c in plan['clear'] if c['id'] in HAND_ITEMS and 'bag' in plan]
    out += [dict(op='to_lager', id=c['id'], cells=c['cells']) for c in plan['clear']
            if not M.is_character(c['id']) and c not in late]
    out += [dict(op='sell', id=i, r=r) for i, r in plan.get('sell_after') or []]   # ausgeraeumt, dann verkaufen
    pend = [_pending(t) for t in plan['place']]
    bench = [m for m in merges if m['dst']['where'] != 'bag']
    if 'bag' in plan:
        bench = _merge_in_place(bench, pend)                           # Aufwerten direkt am Zielplatz
    out += bench                                                       # Werkbank braucht freie Felder: nach dem Raeumen
    out += after
    out += [dict(op='expansion', id=i, cells=c) for i, c in plan['expansions']]
    if 'bag' not in plan:
        for p in pend:
            op = 'move_bag' if M.is_character(p['id']) and not p['stash'] else 'place'
            out.append(dict(op=op, id=p['id'], r=p['r'], cells=p['cells'], rr=p['rr'], origin=p['origin']))
            out += p.get('then', [])
        return out
    occ = {}
    for n, b in enumerate(plan['bag']):
        for c in b['cells']:
            occ[c] = n
    gone = [m['src']['cells'] for m in bag_merges if m['src']['where'] == 'bag'] + [c['cells'] for c in plan['clear']
                                                                                   if not M.is_character(c['id']) and c not in late]
    for cells in gone:
        for c in cells:
            occ.pop(c, None)
    return out + _sequence(pend, occ, [dict(c) for c in late])


def _made_by_bench(m, merges) -> bool:
    """Lager-Quelle einer Rucksack-Aufwertung, die erst eine Werkbank-Aufwertung (Ziel nicht im Rucksack) erzeugt."""
    from .upgrade import next_rarity
    if m['src']['where'] != 'lager':
        return False
    return any(b['dst']['where'] != 'bag' and b['id'] == m['id'] and next_rarity(b['id'], b['r']) == m['r']
               for b in merges)


def _after_bench(bag_merges, merges) -> list:
    """Rucksack-Aufwertungen, die nach der Werkbank laufen muessen: Quelle entsteht erst dort, oder eine fruehere
    Stufe derselben Kette (gleiches Item, gleiche Zielfelder) wartet schon darauf. Sonst zerreisst die Kette
    (Beispiel: Uncommon im Rucksack + 2x Common + Rare im Lager -> Rare->Epic lief vor Uncommon->Rare)."""
    out, waiting = [], set()
    for m in bag_merges:
        key = (m['id'], tuple(sorted(m['dst']['cells'])))
        src = m['src'].get('cells') if m['src']['where'] == 'bag' else None
        skey = (m['id'], tuple(sorted(src))) if src else None
        # Quelle im Rucksack entsteht erst durch eine wartende Stufe (live 11.12.2026 20:55: Fahrradpumpe G2/H2 sollte
        # erst Rare->Epic werden, Epic+Epic->Super lief vorher -> Spiel tauschte die Pumpen statt aufzuwerten)
        if key in waiting or (skey is not None and skey in waiting) or _made_by_bench(m, merges):
            out.append(m)
            waiting.add(key)
            if skey is not None:
                waiting.add(skey)
    return out


def _run_kind(a):
    """Art eines umsortierbaren Lager-Schritts: Verkauf oder Aufwertung Lager->Rucksack; sonst None."""
    if a['op'] == 'sell':
        return 'sell'
    if a['op'] == 'merge' and (a.get('src') or {}).get('where') == 'lager' and (a.get('dst') or {}).get('where') == 'bag':
        return 'merge'
    return None


def _order_run(run, pos, cur):
    """Einen Block nach Lagerposition ordnen, beginnend am Ende naeher an cur[0]; cur[0] danach = letzte Position.
    Unbekannte Positionen ans Ende. Aufwertungen: Gruppe je Item nach ihrer ersten Lage, innen Reihenfolge wie geplant."""
    used = {k: list(v) for k, v in pos.items()}

    def y(a):
        ys = used.get((a['id'], a['r'])) or []
        return ys.pop(0) if ys else None
    keyed = [(y(a), n, a) for n, a in enumerate(run)]
    known = [t for t in keyed if t[0] is not None]
    if run[0]['op'] == 'merge':
        first = {}
        for yy, _, a in known:
            first[a['id']] = min(first.get(a['id'], yy), yy)
        known = [(first[a['id']], n, a) for _, n, a in known]
    if known:
        lo, hi = min(t[0] for t in known), max(t[0] for t in known)
        down = cur[0] is None or abs(cur[0] - lo) <= abs(cur[0] - hi)
        known.sort(key=lambda t: (t[0] if down else -t[0], t[1]))
        cur[0] = known[-1][0]
    return [a for _, _, a in known] + [a for yy, _, a in keyed if yy is None]


def _merge_taint(before, after, extra):
    """Nach einem fehlgeschlagenen Aufwerten: Rucksack wie vorher erkannt -> Zustand bekannt (Felder `extra` sind
    anders belegt als geplant, z. B. Werkbank-Teil); sonst None (ungeklaert, neu erfassen)."""
    def sig(res):
        return sorted((str(it['id']), str(it.get('r')), tuple(sorted(it['cells']))) for it in res.get('items') or [])
    return frozenset(extra) if sig(before) == sig(after) else None


def _act_cells(a) -> set:
    """Alle Rucksackfelder, die eine Aktion beruehrt (Ziel, Herkunft, Quelle, Ziel einer Aufwertung)."""
    cells = list(a.get('cells') or []) + list(a.get('origin') or [])
    for k in ('src', 'dst'):
        cells += list((a.get(k) or {}).get('cells') or [])
    return set(cells)


def _pending(t):
    i, r, c, rr, *src = t
    return dict(id=i, r=r, cells=list(c), rr=rr, stash=bool(src and src[0]),
                origin=list(src[1]) if len(src) > 1 and src[1] else None, rot0=src[2] if len(src) > 2 else None)


def _merge_in_place(bench, pend):
    """Werkbank-Aufwertung, deren Ergebnis eingesetzt wird: erst ein Teil auf den Zielplatz, dann das zweite darauf
    (Ergebnis bleibt am Ziel). Spart den Umweg ueber ein freies Feld und zurueck ins Lager."""
    from .upgrade import next_rarity
    rest = []
    for m in bench:
        want = next_rarity(m['id'], m['r'])
        p = next((p for p in pend if p['stash'] and p['id'] == m['id'] and p['r'] == want and 'then' not in p), None)
        if p is None:
            rest.append(m)
            continue
        p['r'] = m['r']                                                 # erst das Teil einsetzen ...
        p['then'] = [dict(op='merge', id=m['id'], r=m['r'], src={'where': 'lager'},   # ... dann das zweite darauf
                          dst={'where': 'bag', 'cells': p['cells']}, repair=m.get('repair', []))]
    return rest


HAND_ITEMS = ('RobotArm', 'Dumbell')       # vor Waffen aus dem Lager einsetzen (Spiel: "Nicht genuegend Haende frei")


def _rank(p):
    if M.is_character(p['id']) and not p['stash']:
        return 0
    if p['id'] in HAND_ITEMS:
        return 1
    return 2 if M.is_weapon(p['id']) else 3


def _sequence(pend, occ, late=()):
    """Einsetzen/Verschieben ohne Ausraeumen. occ: Zelle -> Rucksack-Item (jetzt). Ein Schritt ist erlaubt, wenn
    alle Zielzellen frei sind (oder dem Item selbst gehoeren). Waffen aus dem Lager erst nach Arm/Hantel.
    late: Arm/Hantel, die den Rucksack verlassen - erst wenn keine Waffe mehr bewegt wird (oder sie im Weg liegen)."""
    out, pend, late = [], list(pend), list(late)
    key = {id(p): n for n, p in enumerate(pend)}
    while pend:
        hands_open = any(p['id'] in HAND_ITEMS for p in pend if p['stash'])
        arms_open = any(p['id'] == 'RobotArm' for p in pend if p['stash'])

        def ok(p):
            if p['stash'] and M.is_weapon(p['id']) and hands_open:
                return False
            # Hantel/Arm im Rucksack erst bewegen, wenn neue Arme liegen: sonst fehlt kurz eine Hand und das Spiel
            # schiebt eine Waffe ins Lager (live 10.12.2026: rotes LMG)
            if not p['stash'] and p['id'] in HAND_ITEMS and arms_open:
                return False
            own = set(p['origin'] or []) if not p['stash'] else set()
            return all(c not in occ or c in own for c in p['cells'])
        cand = [p for p in pend if ok(p)]
        if cand:
            p = min(cand, key=lambda p: (_rank(p), key[id(p)]))
            pend.remove(p)
            if p['stash']:
                out.append(dict(op='place', id=p['id'], r=p['r'], cells=p['cells'], rr=p['rr'], origin=None))
            else:
                out.append(dict(op='move_bag', id=p['id'], r=p['r'], cells=p['cells'], rr=p['rr'],
                                origin=p['origin'], rot0=p['rot0']))
                for c in p['origin']:
                    occ.pop(c, None)
            for c in p['cells']:
                occ[c] = ('neu', p['id'])
            out += p.get('then', [])
            continue
        blocking = [c for c in late if any(x in c['cells'] for p in pend for x in p['cells'])]
        if blocking:                                    # Arm/Hantel liegt im Weg: dann eben jetzt raus
            c = blocking[0]
            late.remove(c)
            out.append(dict(op='to_lager', id=c['id'], cells=c['cells']))
            for x in c['cells']:
                occ.pop(x, None)
            continue
        out.append(_park(pend, occ))
    out += [dict(op='to_lager', id=c['id'], cells=c['cells']) for c in late]
    return out


def _park(pend, occ):
    """Ringtausch aufloesen: das Item im Rucksack, das die meisten offenen Ziele blockiert, ins Lager legen;
    es wird spaeter aus dem Lager eingesetzt."""
    movers = [p for p in pend if not p['stash'] and not M.is_character(p['id'])]
    blocked = [c for p in pend for c in p['cells'] if c in occ]

    def hits(m):
        return sum(1 for c in blocked if c in m['origin'])
    # Arm/Hantel nur parken, wenn nichts anderes hilft (Haende!)
    best = max(movers, key=lambda m: (hits(m) > 0, m['id'] not in HAND_ITEMS, hits(m)), default=None)
    if best is None or hits(best) == 0:
        raise ValueError('Plan nicht umsetzbar: Zielfelder bleiben belegt ' +
                         ' '.join(sorted({c for c in blocked})))
    for c in best['origin']:
        occ.pop(c, None)
    act = dict(op='to_lager', id=best['id'], cells=best['origin'])
    best.update(stash=True, origin=None)
    return act


def rot_offsets(cells: list, grab: tuple, k: int) -> list:
    """Zellen relativ zum gegriffenen Feld nach k Drehungen im Uhrzeigersinn."""
    out = []
    for x, y in cells:
        dx, dy = x - grab[0], y - grab[1]
        for _ in range(k % 4):
            dx, dy = -dy, dx
        out.append((dx, dy))
    return out


def drop_cell(cells: list, grab: tuple, target: list) -> tuple[int, int, int] | None:
    """(Drehungen, Zielspalte, Zielzeile) fuer das gegriffene Feld, sodass das Item genau auf target liegt."""
    want = set(map(tuple, target))
    for k in range(4):
        off = rot_offsets(cells, grab, k)
        mx, my = min(x for x, _ in want), min(y for _, y in want)
        ox, oy = min(x for x, _ in off), min(y for _, y in off)
        d = (mx - ox, my - oy)
        if {(d[0] + x, d[1] + y) for x, y in off} == want:
            yield k, d[0], d[1]


class Builder:
    def __init__(self, capture, game_hwnd, to_screen, status=lambda t: None, stopped=lambda: False):
        """to_screen(x, y): Punkt im aufgenommenen Bild -> Bildschirm (autocap.to_screen, Skalier-Modus)."""
        self.capture, self.game_hwnd, self.to_screen, self.status = capture, game_hwnd, to_screen, status
        self.stopped = stopped                            # Stopp-Knopf / F10
        self.grid = None                                  # Rucksack-Raster (aendert sich nur durch Erweiterungen)
        self.size = None                                  # Bildgroesse des Spiels
        self.panel = None                                 # rechte Kante der Lagerspalte
        self.lager_map = []                               # bekannte Lagerliste aus F8: {id, r, list_y, h}
        self.index, self.temps = DI.load_templates()
        self.actions = 0
        self.hwnd = None
        self.last_pos = None
        self._mut = 0                                     # zaehlt Mausaktionen, die das Spiel veraendern koennen
        self._seen = None                                 # (Zaehlerstand, a, res) der letzten vollen Erkennung
        self._moved = 0                                   # zaehlt Ziehen/Verkaufen (Items wechseln den Platz)
        self._inserted = 0                                # seit der letzten Lagerkarte ins Lager gelegt (Lage offen)
        self._rescan = None                               # Lager neu erfassen (nur wenn find() sonst scheitert)
        self.skipped = []                                 # uebersprungene Aktionen: (Index, Aktion, Grund, Fehler)
        self.economy = None                               # Spieldaten-Preise (economy.json); None = keine Schrottpruefung
        self.repair_mult = 1                              # Reparatur-Faktor (alle 8 Tage +1); misst F9 nach
        self.on_repair_mult = lambda n: None              # gemessenen Faktor an den Server melden

    # ---------- Grundlagen ----------
    def _place_after_focus(self):
        """Nach dem Zurueckholen setzt das Spiel den Zeiger auf seine zuletzt bekannte Stelle (live 12.12.: 100 px
        daneben, Umbau ohne Handbewegung abgebrochen). Zeiger mehrfach neu setzen; bleibt er weg, folgt in _guard
        der Abbruch „Maus bewegt“ (dann bewegt wirklich jemand die Maus)."""
        import ctypes
        for _ in range(FOCUS_PLACE_TRIES):
            time.sleep(FOCUS_SETTLE)
            if self.stopped():                               # F10 waehrend der Wartezeit gilt sofort
                raise UserStop('Gestoppt')
            if ctypes.windll.user32.GetForegroundWindow() != self.hwnd and not mouse.refocus(self.hwnd):
                raise UserStop('Spiel hat den Fokus verloren (2 Versuche)')
            mouse.place(*self.last_pos)
            time.sleep(FOCUS_SETTLE)                         # dem Spiel Zeit fuer seine eigene Zeiger-Korrektur
            cx, cy = mouse.cursor()
            if abs(cx - self.last_pos[0]) <= MOVE_TOL and abs(cy - self.last_pos[1]) <= MOVE_TOL:
                return
            LOG.info('Zeiger nach Fokuswechsel versetzt (%s statt %s), setze neu', (cx, cy), self.last_pos)

    def _guard(self, count=True):
        """count=False: Scrollen zaehlt nicht gegen MAX_ACTIONS (aendert nichts im Spiel; die Suche ohne
        Lager-Vollscan scrollt mehr)."""
        import ctypes
        if self.stopped():
            raise UserStop('Gestoppt')
        if ctypes.windll.user32.GetForegroundWindow() != self.hwnd:
            LOG.info('Fokus verloren, hole das Spiel zurueck')   # z. B. kurze Benachrichtigung
            if not mouse.refocus(self.hwnd):
                raise UserStop('Spiel hat den Fokus verloren (2 Versuche)')
            if self.last_pos is not None:
                self._place_after_focus()
        if self.last_pos is not None:
            cx, cy = mouse.cursor()
            if abs(cx - self.last_pos[0]) > MOVE_TOL or abs(cy - self.last_pos[1]) > MOVE_TOL:
                raise UserStop(f'Maus wurde bewegt – Umbau angehalten (erwartet {self.last_pos}, ist {(cx, cy)})')
        if not count:
            return
        self.actions += 1
        if self.actions > MAX_ACTIONS:
            raise Stop('zu viele Aktionen')

    def _done(self, x, y):
        self.last_pos = (int(x), int(y))
        self._mut += 1                                     # Feld kann sich geaendert haben: alte Erkennung ungueltig

    def _neutral(self):
        """Maus auf dunklen Hintergrund oben (keine Beschreibung, die etwas verdeckt)."""
        w, h = self.size or (1920, 1080)
        x, y = self._screen(NEUTRAL[0] * w, NEUTRAL[1] * h)
        mouse.place(x, y)
        self.last_pos = (int(x), int(y))                   # nur Zeiger geparkt: Feld unveraendert

    def _look(self):
        self._neutral()
        img, why = self.capture()
        if img is None:
            raise Stop(why)
        a = detect_grid.to_array(img)
        res = DI.detect(img)
        if res is None:
            from .phase import no_inventory_reason
            raise Stop(no_inventory_reason(img))
        self.grid, self.size = res['grid'], (img.width, img.height)
        self.panel = detect_grid.stash_panel_right(a)
        self._seen = (self._mut, a, res)
        return a, res

    def _look_cached(self):
        """Volle Erkennung; ohne Mausaktion seit der letzten (z. B. Kontrolle nach dem Aufwerten) gilt diese weiter.
        Spart je Aufwertung ~0,9 s (gemessen DI.detect 0,90-0,93 s, 11.12.2026)."""
        if self._seen is not None and self._seen[0] == self._mut:
            return self._seen[1], self._seen[2]
        return self._look()

    def _look_lager(self):
        """Schnell (~0,5 s): nur die Lagerspalte erkennen; Raster aus dem Zwischenspeicher."""
        if self.grid is None:
            self._look()                                   # Raster einmal bestimmen, dann schnell weiter
        self._neutral()
        img, why = self.capture()
        if img is None:
            raise Stop(why)
        a = detect_grid.to_array(img)
        sv = detect_stash.detect(a, self.grid['pitch'], self.panel, self.index, self.temps)
        if sv is None:
            raise Stop('Lager nicht sichtbar')
        return a, {'grid': self.grid, 'stash': sv['items'], 'scroll': sv['scroll'], 'items': None}

    def _cells_state(self, cells):
        """Schnell: Zustand einzelner Rucksackfelder ('item'/'empty'/'out') auf dem aktuellen Bild."""
        self._neutral()
        img, why = self.capture()
        if img is None:
            raise Stop(why)
        a = detect_grid.to_array(img)
        g, p = self.grid, self.grid['pitch']
        return {n: detect_grid.classify_cell(a, g['x0'] + DI.cell_index(n)[0] * p, g['y0'] + DI.cell_index(n)[1] * p, p)
                for n in cells}

    def _forget(self, e):
        """Item hat das Lager verlassen: aus der Karte nehmen, Nachfolger ruecken auf."""
        if not self.lager_map:
            return
        hit = min((m for m in self.lager_map if m['id'] == e['id'] and m.get('r') == e.get('r')),
                  key=lambda m: abs(m['list_y'] - e.get('list_y', m['list_y'])), default=None)
        if hit is None:
            return
        self.lager_map.remove(hit)
        shift = hit.get('h', 1) * self.grid['pitch'] + LIST_GAP
        for m in self.lager_map:
            if m['list_y'] > hit['list_y']:
                m['list_y'] -= shift

    def _screen(self, px, py):
        return self.to_screen(px, py)

    def _center(self, res, cells):
        """Bildschirmpunkt in der Mitte des Zielbereichs (Begrenzungsrechteck der Zellen)."""
        g = res['grid']
        xs, ys = [c for c, _ in cells], [r for _, r in cells]
        return self._screen(g['x0'] + (min(xs) + max(xs) + 1) / 2 * g['pitch'],
                            g['y0'] + (min(ys) + max(ys) + 1) / 2 * g['pitch'])

    def _cell(self, res, c, r):
        g = res['grid']
        return self._screen(g['x0'] + (c + 0.5) * g['pitch'], g['y0'] + (r + 0.5) * g['pitch'])

    def _rest(self, a, res):
        """Maus auf freies Holz neben der Lagerleiste (kein Hover auf Items)."""
        sb = res.get('scroll') or (detect_stash.scrollbar(a, detect_grid.stash_panel_right(a))
                                   or detect_stash.no_scrollbar(a, detect_grid.stash_panel_right(a)))
        if sb is None:
            raise Stop('Lagerleiste nicht sichtbar')
        x, y = self._screen(sb['x0'] - HOVER_GAP * res['grid']['pitch'], (sb['track'][0] + sb['track'][1]) / 2)
        mouse.place(x, y)
        self._done(x, y)
        return sb

    # ---------- Lager durchsuchen ----------
    def find(self, want_id, want_r=None):
        """Lager so scrollen, dass ein passendes Item ganz sichtbar ist. Rueckgabe (Eintrag, a, res).
        Mit Lagerkarte aus F8 wird direkt hingescrollt, sonst in grossen Schritten gesucht (schnelle Erkennung).
        Wurde seit der Karte etwas ins Lager gelegt (Lage unbekannt, Liste verschoben) und die Suche scheitert,
        wird das Lager einmal neu erfasst und noch einmal gesucht (statt Vollscan nach jedem "ins Lager")."""
        try:
            return self._find(want_id, want_r)
        except NotDone:
            if not (self._inserted and self._rescan is not None):
                raise
        self.status('Lager neu erfassen …')
        LOG.info('%s nicht gefunden, %d Items seit der Karte ins Lager gelegt: Lager neu erfassen',
                 want_id, self._inserted)
        self.lager_map = self._rescan()
        self._seen = None                                   # Durchlauf hat gescrollt: Bild veraltet
        self._inserted = 0
        return self._find(want_id, want_r)

    def _find(self, want_id, want_r=None):
        a, res = self._look_lager()

        def hit(r):
            for e in r['stash']:
                if e['id'] == want_id and (want_r is None or e.get('r') == want_r) and e.get('grab'):
                    return e
            return None
        e = hit(res)
        if e is not None:
            return e, a, res
        target = [m for m in self.lager_map if m['id'] == want_id and (want_r is None or m.get('r') == want_r)]
        if target:                                         # direkt hinscrollen
            sb = res['scroll']
            view = sb['track'][1] - sb['track'][0]
            want_off = max(0.0, target[0]['list_y'] - 0.35 * view)
            notches = int(round((want_off - sb['offset']) / PX_PER_NOTCH))
            if notches:
                self._scroll(a, res, -notches)
                a, res = self._look_lager()
                e = hit(res)
                if e is not None:
                    return e, a, res
        direction, last_off = -1, None                     # Rueckfall: in grossen Schritten absuchen
        for _ in range(FIND_STEPS):
            off = res['scroll']['offset']
            if last_off is not None and abs(off - last_off) < 1:
                if direction == -1:
                    direction = 1
                else:
                    break
            last_off = off
            self._scroll(a, res, direction * SCROLL_NOTCHES)
            a, res = self._look_lager()
            e = hit(res)
            if e is not None:
                return e, a, res
        raise NotDone(f'{M.item_name(want_id)} nicht im Lager gefunden')

    def _scroll(self, a, res, notches):
        self._rest(a, res)
        self._guard(count=False)
        mouse.wheel(notches, stop=self.stopped)
        time.sleep(SCROLL_SETTLE)
        self._done(*mouse.cursor())

    def _hold(self, button, seconds):
        """Taste halten; F10 bricht sofort ab (Taste wird losgelassen, Aktion gilt als nicht ausgefuehrt)."""
        if not mouse.hold(button, seconds, stop=self.stopped):
            raise UserStop('Gestoppt')

    # ---------- Aktionen ----------
    def sell(self, item_id, r):
        e, a, res = self.find(item_id, r)
        x, y = self._screen(*e['grab'])
        self._guard()
        mouse.place(x, y)
        self._hold('right', mouse.SELL_HOLD)
        self._moved += 1
        self._done(x, y)
        self._forget(e)
        self.status(f'Verkauft: {M.item_name(item_id)}')

    def _scrap_now(self) -> int | None:
        """Schrott-Bestand jetzt, direkt von der Anzeige oben rechts (eigene Aufnahme, ~0,2 s). None = nicht lesbar."""
        from .scrap_count import read as read_scrap
        try:
            img, _ = self.capture()
            return read_scrap(detect_grid.to_array(img)) if img is not None else None
        except Exception:  # Lesen ist Zusatz: ohne Wert entscheidet das Spiel selbst
            LOG.exception('Schrott nicht lesbar')
            return None

    def _repair_base(self, r: str) -> int | None:
        """Reparaturpreis bei Faktor 1 (12 x Seltenheitsfaktor laut Spieldaten); None ohne Preisdaten."""
        e = self.economy
        if not e or r not in e.get('mult', {}):
            return None
        return round(e['repair_base'] * e['mult'][r])

    def repair_if_broken(self, e):
        """Kaputtes Lager-Item reparieren. Live 12.12.: Der Rechner nahm Faktor 1 an, im Spiel galt mehr; der
        Schrott ging aus, das Spiel reparierte nicht, die Aufwertung danach scheiterte ohne Grund. Darum:
        vorher echten Schrott gegen den Preis pruefen, nachher nachmessen (Reparatur gelungen? echter Faktor?)."""
        if not e.get('new'):
            return
        base = self._repair_base(e.get('r'))
        have = self._scrap_now() if base else None
        if have is not None and have < base * self.repair_mult:
            raise NotDone(f'Schrott reicht nicht: {M.item_name(e["id"])} reparieren kostet {base * self.repair_mult}, '
                          f'da sind {have}')
        x, y = self._screen(*e['grab'])
        self._guard()
        mouse.place(x, y)
        self._hold('left', mouse.REPAIR_HOLD)
        self._done(x, y)
        if have is None:
            return
        after = self._scrap_now()
        if after is None:
            return
        paid = have - after
        if paid <= 0:
            raise NotDone(f'Reparatur von {M.item_name(e["id"])} nicht gelungen (Schrott unverändert {have}) – '
                          'zu wenig Schrott?')
        n = round(paid / base)
        if n >= 1 and abs(paid - n * base) <= 1 and n != self.repair_mult:
            LOG.warning('Reparatur kostete %d statt %d: Faktor x%d statt x%d', paid, base * self.repair_mult, n,
                        self.repair_mult)
            self.repair_mult = n
            self.on_repair_mult(n)

    def to_lager(self, item, res, a):
        """Rucksack-Item ins Lager ziehen (auf die Lagerliste). Kontrolle: die Felder sind danach leer."""
        c0, r0 = DI.cell_index(item['cells'][0])
        sx, sy = self._cell(res, c0, r0)
        sb = res.get('scroll') or (detect_stash.scrollbar(a, detect_grid.stash_panel_right(a))
                                   or detect_stash.no_scrollbar(a, detect_grid.stash_panel_right(a)))
        # auf freies Holz neben der Leiste ablegen: mitten in der Liste landet es sonst evtl. auf einem gleichen
        # Item, und das Spiel wertet beide auf (gesehen: 2 Roboterarme Gold -> 1 Mythisch)
        tx, ty = self._screen(sb['x0'] - HOVER_GAP * res['grid']['pitch'], (sb['track'][0] + sb['track'][1]) / 2)
        for attempt in range(2):                           # Spiel verpasst gelegentlich das Aufnehmen: einmal nachfassen
            self._guard()
            mouse.drag(sx, sy, tx, ty)
            self._moved += 1
            self._done(*mouse.cursor())
            st = self._cells_state(item['cells'])
            if not any(v == 'item' for v in st.values()):
                break
            LOG.info('%s noch im Rucksack, Versuch %d', item['id'], attempt + 2)
        else:
            raise Stop(f'{M.item_name(item["id"])} liegt noch im Rucksack')
        # Lage in der Liste unbekannt: kein Vollscan mehr (je ~14 s); find() erfasst erst neu, wenn es scheitert
        self._inserted += 1

    def place_from_lager(self, item_id, r, target, rot_target):
        """Item aus dem Lager holen (ggf. reparieren), drehen und auf target (Zellnamen) legen."""
        e, a, res = self.find(item_id, r)
        self.repair_if_broken(e)                           # liegt danach an derselben Stelle: nicht neu suchen
        cells = [tuple(c) for c in e['cells_rel']]
        grab = cells[0]
        tgt = [DI.cell_index(n) for n in target]
        opts = list(drop_cell(cells, grab, tgt))
        if not opts:
            raise NotDone(f'{M.item_name(item_id)}: Form passt nicht auf {" ".join(target)}')
        base = e.get('rot') or 0
        k, dc, dr = min(opts, key=lambda o: ((base + o[0]) % 4 != rot_target % 4, o[0]))
        sx, sy = self._screen(*e['grab'])
        tx, ty = self._center(res, tgt)
        self._guard()
        mouse.drag(sx, sy, tx, ty, rotations=k)
        self._moved += 1
        self._done(*mouse.cursor())
        self._forget(e)
        st = self._cells_state(target)                      # schnelle Kontrolle der Zielfelder
        if M.is_expansion(item_id):
            missing = [n for n, v in st.items() if v == 'out']
            for _ in range(MERGE_LOOKS):                   # neue Felder erscheinen mit Animation (live 11.12.2026:
                if not missing:                            # bei kurzen Wartezeiten zu frueh geprueft -> falsch "fehlt")
                    break
                time.sleep(MERGE_WAIT)
                st = self._cells_state(target)
                missing = [n for n, v in st.items() if v == 'out']
            if missing:                                    # vor dem Merken einmal ganz neu erkennen (Raster frisch)
                self._look()
                st = self._cells_state(target)
                missing = [n for n, v in st.items() if v == 'out']
            if missing:
                from .expansions import forbid
                forbid(missing)                            # merken: dort laesst das Spiel nicht anbauen
                LOG.warning('Anbau an %s nicht moeglich – gemerkt, plane neu', missing)
                raise Stop(f'Erweiterung nicht wie geplant: {" ".join(missing)} fehlen (gemerkt)')
        elif any(v != 'item' for v in st.values()):
            raise Stop(f'{M.item_name(item_id)} liegt nicht auf {" ".join(target)}')
        self.status(f'Gesetzt: {M.item_name(item_id)} -> {" ".join(target)}')

    def move_in_bag(self, item_id, target, rot_target, origin=None, rot0=None):
        """Item im Rucksack direkt an die neue Stelle ziehen. origin = Ausgangsfelder (bei mehreren gleichen Items
        genau dieses), rot0 = Ausgangsdrehung. Sind beide bekannt, entfaellt die volle Erkennung (schnell)."""
        if origin and rot0 is not None and self.grid is not None:
            cells = sorted((DI.cell_index(n) for n in origin), key=lambda p: (p[1], p[0]))
            base, res = rot0, {'grid': self.grid}
        else:
            a, res = self._look()
            same = [x for x in res['items'] if x['id'] == item_id]
            cur = next((x for x in same if origin and sorted(x['cells']) == sorted(origin)), None) or \
                next((x for x in same if sorted(x['cells']) != sorted(target)), None)
            if cur is None:
                raise NotDone(f'{M.item_name(item_id)} nicht im Rucksack gefunden')
            if sorted(cur['cells']) == sorted(target) and (cur.get('rot') or 0) % 4 == rot_target % 4:
                return
            cells = sorted((DI.cell_index(n) for n in cur['cells']), key=lambda p: (p[1], p[0]))
            base = cur.get('rot') or 0
        tgt = [DI.cell_index(n) for n in target]
        opts = list(drop_cell(cells, cells[0], tgt))
        if not opts:
            raise NotDone(f'{M.item_name(item_id)}: Form passt nicht auf {" ".join(target)}')
        k, dc, dr = min(opts, key=lambda o: ((base + o[0]) % 4 != rot_target % 4, o[0]))
        sx, sy = self._cell(res, *cells[0])
        tx, ty = self._center(res, tgt)
        self._guard()
        mouse.drag(sx, sy, tx, ty, rotations=k)
        self._moved += 1
        self._done(*mouse.cursor())
        st = self._cells_state(list(target) + [n for n in (origin or []) if n not in target])
        if any(st[n] != 'item' for n in target) or any(st[n] == 'item' for n in (origin or []) if n not in target):
            raise Stop(f'{M.item_name(item_id)} liegt nicht auf {" ".join(target)}')
        self.status(f'Verschoben: {M.item_name(item_id)} -> {" ".join(target)}')

    def order_sells(self, acts: list, start_y=None) -> list:
        """Lager-Schritte entlang der Lagerliste (Karte aus F8): kein Hin- und Herscrollen. Umsortiert werden nur
        zusammenhaengende Bloecke von Verkaeufen bzw. Aufwertungen Lager->Rucksack; alle anderen Aktionen bleiben.
        Aufwertungen desselben Items behalten ihre Reihenfolge (Kette). start_y: Listenposition der Ansicht jetzt
        (nach F8 unten): jeder Block beginnt am naeheren Ende."""
        pos = {}
        for m in sorted(self.lager_map, key=lambda m: m['list_y']):
            pos.setdefault((m['id'], m.get('r')), []).append(m['list_y'])
        out, run, cur = [], [], [start_y]

        def flush():
            if run:
                out.extend(_order_run(run, pos, cur))
                run.clear()
        for a in acts:
            kind = _run_kind(a)
            if kind is None or (run and _run_kind(run[0]) != kind):
                flush()
            if kind is None:
                out.append(a)
            else:
                run.append(a)
        flush()
        return out

    def _view_y(self):
        """Listenposition der Mitte der Lageransicht laut letzter voller Erkennung (None = unbekannt)."""
        view = (self._seen[2] if self._seen else {}).get('stash_view') or {}
        if 'offset' not in view:
            return None
        return view['offset'] + (view.get('height') or 0) / 2

    def execute(self, acts: list, on_step=lambda i, act: None, rescan=None, on_plan=None) -> int:
        """Aktionen nacheinander ausfuehren, jede mit Kontrolle. Rueckgabe: Zahl erledigter Aktionen.
        Schlaegt eine Einzelaktion fehl, ohne dass der Zustand unklar ist (NotDone, MergeSkipped/-Refused mit
        bekanntem Zustand), wird sie samt abhaengigen Schritten uebersprungen (self.skipped) und der Rest laeuft
        weiter. Andere Stop (unklarer Zustand) und UserStop gehen an den Aufrufer.
        on_plan(acts): einmal mit der endgueltigen Reihenfolge (Anzeige)."""
        self.hwnd = self.game_hwnd()
        if self.hwnd is None or not mouse.refocus(self.hwnd):
            raise UserStop('Spiel nicht im Vordergrund')
        self._rescan, self.skipped = rescan, []
        self._look()                                        # einmal komplett: Raster, Groesse, Lagerspalte merken
        acts = self.order_sells(acts, self._view_y())
        if on_plan is not None:
            on_plan(list(acts))
        bad_ids, taint = set(), set()
        for i, act in enumerate(acts):
            if act['id'] in bad_ids or taint & _act_cells(act):
                self._skip(i, act, 'haengt von einem uebersprungenen Schritt ab', None)
                taint |= _act_cells(act)                    # dessen Felder bleiben auch belegt/frei wie jetzt (Fehlerfall:
                continue                                    # Kiste blieb auf A9-B11 -> Apfeltasche nicht dorthin)
            on_step(i, act)
            LOG.info('Aktion %d/%d: %s', i + 1, len(acts), act)
            moved = self._moved
            try:
                self._run_act(act)
            except UserStop:
                raise
            except (NotDone, MergeSkipped, MergeRefused) as e:
                t = e.taint if e.taint is not None else (frozenset() if self._moved == moved else None)
                if t is None or act['id'] in HAND_ITEMS:   # Zustand unklar / Haende fehlen: neu erfassen
                    raise
                self._skip(i, act, str(e), e)
                bad_ids.add(act['id'])
                taint |= set(t)
        self._look()
        return len(acts) - len(self.skipped)

    def _skip(self, i, act, why, err):
        LOG.warning('Aktion %d uebersprungen (%s): %s', i + 1, why, act)
        self.status(f'Übersprungen: {M.item_name(act["id"]) if not M.is_expansion(act["id"]) else act["id"]} – {why}')
        self.skipped.append((i, act, why, err))

    def _run_act(self, act):
        if act['op'] == 'sell':
            self.sell(act['id'], act['r'])
        elif act['op'] == 'to_lager':
            if self.grid is None:
                self._look()
            a, res = self._look_lager()
            st = self._cells_state(act['cells'])
            if all(v == 'item' for v in st.values()):   # liegt noch da: ins Lager
                self.to_lager({'id': act['id'], 'cells': act['cells']}, res, a)
        elif act['op'] == 'expansion':
            self.place_from_lager(act['id'], None, act['cells'], 0)
        elif act['op'] == 'place':
            self.place_from_lager(act['id'], act['r'], act['cells'], act['rr'])
        elif act['op'] == 'move_bag':
            self.move_in_bag(act['id'], act['cells'], act['rr'], act.get('origin'), act.get('rot0'))
        elif act['op'] == 'merge':
            self.merge(act)

    def _free_spot(self, res, cells_rel):
        """Freie Rucksackfelder fuer eine Form (wie im Lager gezeigt, ungedreht): Zielzellen oder None."""
        used = {DI.cell_index(n) for it in res['items'] for n in it['cells']}
        free = {DI.cell_index(n) for n in res['cells_usable']} - used
        for c0, r0 in sorted(free, key=lambda p: (p[1], p[0])):
            cells = [(c0 + x, r0 + y) for x, y in cells_rel]
            if all(c in free for c in cells):
                return cells
        return None

    def _bag_rarity(self, res, item_id, cells):
        names = set(cells)
        return next((it['r'] for it in res['items'] if it['id'] == item_id and names & set(it['cells'])), None)

    def _weapon_tmp(self, iid, r, bag, a):
        """Zwei gleiche Waffen aus dem Lager aufwerten, wenn die Haende belegt sind (live 11.12.2026: 2x MP im Lager,
        MP eine Stufe hoeher im Rucksack): die Zielwaffe im Rucksack kurz ins Lager, eine Lager-Waffe genau auf ihren
        Platz (gleiche Drehung), die zweite folgt im normalen Ablauf darauf. Danach zieht der Plan die Zielwaffe
        (jetzt im Lager) wieder darauf. Rueckgabe: Zielfelder. Ohne passende Zielwaffe: MergeSkipped."""
        from .upgrade import next_rarity
        want = next_rarity(iid, r)
        w = next((it for it in bag.get('items') or [] if it['id'] == iid and it.get('r') == want), None)
        if w is None:
            raise MergeSkipped(f'{M.item_name(iid)}: zum Aufwerten keine freie Hand und keine Zielwaffe im Rucksack',
                               (iid, r))
        self.status(f'{M.item_name(iid)}: Zielwaffe kurz ins Lager, um Haende fuers Aufwerten frei zu machen')
        self.to_lager({'id': iid, 'cells': list(w['cells'])}, bag, a)
        self.place_from_lager(iid, r, list(w['cells']), w.get('rot') or 0)
        return list(w['cells'])

    def _merge_in_lager(self, iid, r) -> bool:
        """Zwei gleiche Lager-Items in der Lagerliste aufeinander ziehen (wertet auf, live 10.12.2026 gesehen; braucht
        weder Rucksackplatz noch freie Hand). Beim Aufnehmen rutscht die Liste unter dem Item um dessen Hoehe + Abstand
        nach oben: das Ziel darunter entsprechend hoeher anpeilen. False, wenn nicht beide sichtbar sind."""
        from .upgrade import next_rarity
        if not LAGER_MERGE:
            return False
        e1, a, res = self.find(iid, r)
        stash = res.get('stash') or []
        same = [x for x in stash if x is not e1 and x['id'] == iid and x.get('r') == r and not x.get('unsure')]
        if not same:
            return False
        e2 = min(same, key=lambda x: abs(x['grab'][1] - e1['grab'][1]))
        self.repair_if_broken(e1)
        self.repair_if_broken(e2)
        below = sorted((x for x in stash if x['box'][1] > e1['box'][1]), key=lambda x: x['box'][1])
        shift = below[0]['box'][1] - e1['box'][1] if below else 0
        ty = e2['grab'][1] - (shift if e2['box'][1] > e1['box'][1] else 0)
        self._guard()
        mouse.drag(*self._screen(*e1['grab']), *self._screen(e2['grab'][0], ty))
        self._done(*mouse.cursor())
        self._forget(e1)
        want = next_rarity(iid, r)
        for _ in range(MERGE_LOOKS):
            a, res = self._look_lager()
            if any(x['id'] == iid and x.get('r') == want for x in res.get('stash') or []):
                for m in self.lager_map:                   # Karte: das Ziel hat jetzt die hoehere Stufe
                    if m['id'] == iid and m.get('r') == r and abs(m['list_y'] - e2.get('list_y', -1e9)) < 5:
                        m['r'] = want
                from . import upgrade as UP
                UP.note_success(want)
                self.status(f'Aufgewertet im Lager: {M.item_name(iid)} -> {want}')
                return True
            time.sleep(MERGE_WAIT)
        raise MergeSkipped(f'Aufwerten von {M.item_name(iid)} im Lager nicht gelungen', (iid, r))

    def merge(self, act):
        """Zwei gleiche Items aufwerten: Quelle auf das Ziel im Rucksack ziehen (gemessen: Ergebnis bleibt am Ziel)."""
        from .upgrade import next_rarity
        iid, r = act['id'], act['r']
        want = next_rarity(iid, r)
        if want is None:                                   # z. B. Werkbank-Grenze eben gelernt: nicht erst ziehen
            raise NotDone(f'{M.item_name(iid)}: keine hoehere Stufe moeglich')
        t0, cached = time.monotonic(), self._seen is not None and self._seen[0] == self._mut
        a, res = self._look_cached()
        bag = res                                          # volle Erkennung: Rucksackfelder (find liefert nur das Lager)
        if act['dst']['where'] == 'bag' and self._bag_rarity(bag, iid, act['dst']['cells']) != r:
            # Ziel nicht in der erwarteten Stufe (Kette verschoben/Vorstufe fehlgeschlagen): Ziehen wuerde tauschen
            raise NotDone(f'{M.item_name(iid)}: Ziel liegt nicht als {r} auf {" ".join(act["dst"]["cells"])}')
        if act['src']['where'] == 'bag' and self._bag_rarity(bag, iid, act['src']['cells']) != r:
            # Quelle noch nicht in der Stufe (live 11.12.2026 20:55: Rare auf Epic gezogen -> Spiel tauschte, Item am Zeiger)
            raise NotDone(f'{M.item_name(iid)}: Quelle liegt nicht als {r} auf {" ".join(act["src"]["cells"])}')
        if act['dst']['where'] == 'tmp' and self._merge_in_lager(iid, r):   # beide im Lager: direkt in der Liste
            return
        from .upgrade import next_rarity as _nr
        has_target = any(it['id'] == iid and it.get('r') == _nr(iid, r) for it in bag.get('items') or [])
        if act['dst']['where'] == 'tmp' and M.is_weapon(iid) and has_target:   # Haende voll: Platz der Zielwaffe nutzen
            dst = self._weapon_tmp(iid, r, bag, a)
            a, res = self._look()
        elif act['dst']['where'] == 'tmp':                 # erst eins auf ein freies Feld legen (Waffe ohne Ziel-
            # waffe ebenso, live 11.12.2026: 2x MP im Lager, LMG gerade ausgeraeumt -> Haende frei)
            e, a, res = self.find(iid, r)
            self.repair_if_broken(e)
            e = {**e, 'new': False}                         # repariert, liegt an derselben Stelle
            spot = self._free_spot(bag, [tuple(c) for c in e['cells_rel']])
            if spot is None:
                raise NotDone(f'Kein freies Feld zum Aufwerten von {M.item_name(iid)}')
            self._guard()
            mouse.drag(*self._screen(*e['grab']), *self._center(bag, spot))
            self._moved += 1
            self._forget(e)
            self._done(*mouse.cursor())
            a, res = self._look()
            dst = [M.name(c) for c in spot]
        else:
            dst = act['dst']['cells']
        tgt = [DI.cell_index(n) for n in dst]
        now = res if act['dst']['where'] == 'tmp' else bag  # volle Erkennung mit dem Ziel-Item
        dst_rot = next((it.get('rot') or 0 for it in now.get('items') or [] if it['id'] == iid
                        and sorted(it['cells']) == sorted(dst)), 0)
        src_e = None
        if act['src']['where'] == 'lager':
            e, a, res = self.find(iid, r)
            self.repair_if_broken(e)
            src_e = {**e, 'new': False}                     # repariert, liegt an derselben Stelle
            cells, base = [tuple(c) for c in e['cells_rel']], e.get('rot') or 0
            sx, sy = self._screen(*e['grab'])
        else:
            src = next((it for it in bag.get('items') or [] if sorted(it['cells']) == sorted(act['src']['cells'])), None)
            cells = sorted((DI.cell_index(n) for n in act['src']['cells']), key=lambda p: (p[1], p[0]))
            base = (src or {}).get('rot') or 0
            sx, sy = self._cell(bag, *cells[0])
        # deckungsgleich drehen: nur so wertet das Spiel auf (sonst landet es daneben und tauscht ein anderes Item ein)
        opts = list(drop_cell(cells, cells[0], tgt))
        tmp = act['dst']['where'] == 'tmp'
        if not opts:
            err = NotDone(f'{M.item_name(iid)}: Form passt nicht deckungsgleich auf {" ".join(dst)}')
            err.taint = frozenset(dst) if tmp else None     # Werkbank: erstes Teil liegt auf dst
            raise err
        k = min(opts, key=lambda o: ((base + o[0]) % 4 != dst_rot % 4, o[0]))[0]
        self._guard()
        mouse.drag(sx, sy, *self._center(bag, tgt), rotations=k, hover=mouse.MERGE_HOVER)
        self._moved += 1
        self._done(*mouse.cursor())
        for _ in range(MERGE_LOOKS):                       # Aufwerten hat eine kurze Animation: notfalls nachschauen
            a, res = self._look()
            got = self._bag_rarity(res, iid, dst)
            if got == want:
                break
            time.sleep(MERGE_WAIT)
        from . import upgrade as UP
        if got != want and got in UP.UP_ORDER and r in UP.UP_ORDER and UP.UP_ORDER.index(got) > UP.UP_ORDER.index(r):
            LOG.warning('%s: Aufwerten ergab %s statt erwartet %s – gilt als gelungen', iid, got, want)
            want = got                                     # Spiel springt auf andere Stufe: trotzdem aufgewertet
        if got != want:
            if got == r and UP.note_refused(r, want):      # Ziel unveraendert, Stufe noch nie gesehen: Werkbank-Grenze
                err = MergeRefused(f'{M.item_name(iid)}: Aufwerten zu {want} verweigert – Werkbank-Grenze {r} gelernt')
            else:
                err = MergeSkipped(f'Aufwerten von {M.item_name(iid)} nicht gelungen (Seltenheit {got}, '
                                   f'erwartet {want})', (iid, r))
            if self._drop_held(act, res, a):               # Spiel hat getauscht statt aufgewertet: nichts am Zeiger lassen
                a, res = self._look()
            err.taint = _merge_taint(now, res, dst if tmp else ())   # Rucksack unveraendert -> weitermachen (A2)
            raise err
        if src_e is not None:
            self._forget(src_e)                            # erst jetzt sicher aus dem Lager (sonst liegt es noch da)
        UP.note_success(want)
        LOG.info('Aufwerten %s %s->%s: %.1f s (Start-Erkennung %s)', iid, r, want, time.monotonic() - t0,
                 'wiederverwendet' if cached else 'neu')
        self.status(f'Aufgewertet: {M.item_name(iid)} -> {want}')
        if act['dst']['where'] == 'tmp':                   # Ergebnis zurueck ins Lager (Plan setzt es spaeter ein)
            cur = next(x for x in res['items'] if x['id'] == iid and set(x['cells']) & set(dst))
            self.to_lager(cur, res, a)

    def _drop_held(self, act, res, a) -> bool:
        """Nach einem gescheiterten Aufwerten kann ein Item am Zeiger haengen (Spiel tauscht bei ungleicher Stufe,
        live 11.12.2026 20:55, Hinweis „ROTIEREN“). Ablegen dort, wo die Quelle herkam: leere Rucksack-Quellfelder
        bzw. freies Holz neben der Lagerleiste. Ein Klick auf leere Felder/Holz bewirkt ohne gehaltenes Item nichts.
        Rueckgabe: True, wenn geklickt wurde."""
        if act['src']['where'] == 'bag':
            cells = list(act['src']['cells'])
            if any(v != 'empty' for v in self._cells_state(cells).values()):
                return False                               # Quelle liegt noch da: nichts aufgenommen
            x, y = self._center(res, [DI.cell_index(n) for n in cells])
        else:
            sb = res.get('scroll') or (detect_stash.scrollbar(a, detect_grid.stash_panel_right(a))
                                       or detect_stash.no_scrollbar(a, detect_grid.stash_panel_right(a)))
            if sb is None:
                return False
            x, y = self._screen(sb['x0'] - HOVER_GAP * res['grid']['pitch'], (sb['track'][0] + sb['track'][1]) / 2)
        LOG.warning('%s: Aufwerten gescheitert – lege moegliches Item am Zeiger bei %s ab', act['id'], (int(x), int(y)))
        self._guard()
        mouse.place(x, y)
        mouse.hold('left', 0.08)
        self._done(x, y)
        return True

    def rescue_weapon(self, cands: list):
        """Nach einem Abbruch: liegt keine Waffe im Rucksack, die erste gefundene Waffe aus cands
        [(id, Seltenheit)] auf ein freies Feld legen (wie das erste Werkbank-Teil: ungedreht, Mitte des Felds).
        Rueckgabe: Name der Waffe oder None (Waffe da, nichts gefunden oder kein Platz)."""
        self.hwnd = self.game_hwnd()
        if self.hwnd is None or not mouse.refocus(self.hwnd):
            raise UserStop('Spiel nicht im Vordergrund')
        _, bag = self._look()
        if any(M.is_weapon(it['id']) for it in bag.get('items') or []):
            return None
        for iid, r in cands:
            try:
                e, a, res = self._find(iid, r)
            except NotDone:
                continue
            spot = self._free_spot(bag, [tuple(c) for c in e['cells_rel']])
            if spot is None:
                continue
            self.repair_if_broken(e)
            self._guard()
            mouse.drag(*self._screen(*e['grab']), *self._center(bag, spot))
            self._moved += 1
            self._done(*mouse.cursor())
            names = [M.name(c) for c in spot]
            if any(v != 'item' for v in self._cells_state(names).values()):
                raise Stop(f'{M.item_name(iid)} liegt nicht auf {" ".join(names)}')
            self.status(f'Waffe zurückgelegt: {M.item_name(iid)} -> {" ".join(names)}')
            return M.item_name(iid)
        return None

    # ---------- Gesamtablauf ----------
    def run(self, plan: dict):
        """plan: sell [(id, r)], clear [Rucksack-Items, die ins Lager muessen], expansions [(id, Zellen)],
        place [(id, r, Zellen, Drehung)] in Einbau-Reihenfolge."""
        self.hwnd = self.game_hwnd()
        if self.hwnd is None or not mouse.refocus(self.hwnd):
            raise Stop('Spiel nicht im Vordergrund – drück F9 im Spiel')
        a, res = self._look()
        self._rest(a, res)
        for iid, r in plan['sell']:
            self.status(f'Verkaufe {M.item_name(iid)} …')
            self.sell(iid, r)
        a, res = self._look()
        for it in plan['clear']:
            if M.is_character(it['id']):
                continue                                   # Charakter-Items bleiben im Rucksack (direkt verschieben)
            cur = next((x for x in res['items'] if x['id'] == it['id'] and x['cells'] == it['cells']), None)
            if cur is None:
                continue
            self.status(f'Ins Lager: {M.item_name(it["id"])} …')
            self.to_lager(cur, res, a)
            a, res = self._look()
        for iid, cells in plan['expansions']:
            self.status(f'Erweiterung anlegen: {M.EXPANSION_NAMES.get(iid, iid)} …')
            self.place_from_lager(iid, None, cells, 0)
        for iid, r, cells, rr, *src in plan['place']:
            if M.is_character(iid) and not (src and src[0]):
                self.move_in_bag(iid, cells, rr)
                continue
            self.status(f'Setze {M.item_name(iid)} …')
            self.place_from_lager(iid, r, cells, rr)
        a, res = self._look()
        self._rest(a, res)
        return res
