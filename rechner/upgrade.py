"""Aufwerten: zwei gleiche, heile Items derselben Seltenheit ergeben eines der naechsten Stufe.

Live gemessen (10.12.2026, Granaten und Glasflaschen): Item auf ein gleiches ziehen -> Vorschau "ITEM VERBESSERN",
Ergebnis liegt an der Stelle und in der Drehung des Ziels; kaputte vorher reparieren; Drehung des gehaltenen
Items egal. Im Lager rutscht die Liste beim Aufnehmen nach, darum ist das Ziel immer ein Rucksack-Item
(liegen beide im Lager, dient ein freies Rucksackfeld als Werkbank und das Ergebnis geht zurueck ins Lager).
Grenze: ganze Leiter des Items laut Spieldaten. Live belegt: bis Episch und Legendaer -> Mythisch (Roboterarm,
10.12.2026 abends, versehentlich im Lager); Episch -> Super noch ungeprueft (Kontrolle nach dem Ziehen haelt an).
"""
from __future__ import annotations

import json
import logging
import os
import time

from . import model as M

LOG = logging.getLogger('rechner.upgrade')

UP_ORDER = ['Common', 'Uncommon', 'Rare', 'Epic', 'Super', 'Legendary', 'Mythic']
MAX_RARITY = None          # None = Leiter des Items bis oben (Tests/Altcode); im Betrieb gilt die Werkbank-Grenze


BASE_LADDER = ['Common', 'Uncommon', 'Rare', 'Epic', 'Super']   # live: endet die Datenleiter frueher, geht es trotzdem
                                                                # weiter (10.12.2026: Rollschuhe Epic + Epic -> Super)

# Werkbank-Grenze je Spielstand (wie hoch aufgewertet werden kann, haengt vom Spielfortschritt ab;
# nicht darauf verlassen, dass es ueber Lila geht). Drei Quellen:
#   max     - von Hand gesetzt (Einstellungen), gilt bis zur Aenderung
#   learned - das Spiel hat das Aufwerten zu (learned + 1) verweigert; gilt LEARN_TTL_S lang, dann wird neu probiert
#             (Fortschritt im Spiel schaltet hoehere Stufen frei)
#   ok_max  - hoechste live gelungene Ergebnis-Stufe (gilt ebenfalls LEARN_TTL_S, neuer Spielstand kann weniger haben);
#             darunter wird nicht gesperrt (ein Fehlwurf ist dort kein Verbot)
WERKBANK_FILE = os.path.join(M.DATA_DIR, 'werkbank.json')
LEARN_TTL_S = 6 * 3600
BASIS_MAX = 'Epic'         # ohne Werkbank-Upgrade geht Aufwerten nur bis Lila; mit Upgrade hoeher.
                           # Standard Grundstufe, bis der Spieler den Haken setzt ('plus') – spart Fehlversuche ueber Lila.
_wb = None


def _wb_load() -> dict:
    global _wb
    if _wb is None:
        try:
            with open(WERKBANK_FILE, encoding='utf-8') as f:
                d = json.load(f)
        except (OSError, ValueError):
            d = {}
        _wb = {k: (d.get(k) if d.get(k) in UP_ORDER else None) for k in ('max', 'learned', 'ok_max')}
        _wb['learned_t'] = float(d.get('learned_t') or 0)
        _wb['plus'] = bool(d.get('plus'))
        _wb['ok_t'] = float(d.get('ok_t') or 0)
    return _wb


def _wb_save():
    try:
        tmp = WERKBANK_FILE + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(_wb, f)
        os.replace(tmp, WERKBANK_FILE)
    except OSError:
        LOG.exception('Werkbank-Grenze nicht gespeichert')


def werkbank_state() -> dict:
    d = _wb_load()
    ok = _ok_max()
    beyond = ok is not None and BASIS_MAX is not None and UP_ORDER.index(ok) > UP_ORDER.index(BASIS_MAX)
    return dict(max=d['max'], learned=_learned(), ok_max=ok, order=list(UP_ORDER), plus=d['plus'],
                basis_max=BASIS_MAX, suggest_plus=beyond and not d['plus'])   # schon ueber Lila gelungen: Haken vorschlagen


def plus() -> bool:
    """Werkbank-Upgrade freigeschaltet (Aufwerten ueber Lila hinaus)? Vom Spieler einmalig bestaetigt."""
    return bool(_wb_load()['plus'])


def set_plus(on: bool):
    if not isinstance(on, bool):
        raise ValueError('plus muss true oder false sein')
    _wb_load()['plus'] = on
    _wb_save()


def _learned():
    d = _wb_load()
    if d['learned'] and time.time() - d['learned_t'] < LEARN_TTL_S:
        return d['learned']
    return None


def _ok_max():
    d = _wb_load()
    return d['ok_max'] if d['ok_max'] and time.time() - d['ok_t'] < LEARN_TTL_S else None


def cap() -> str | None:
    """Hoechste erreichbare Stufe (None = unbegrenzt)."""
    caps = [c for c in (_wb_load()['max'], _learned(), None if plus() else BASIS_MAX) if c]   # BASIS_MAX None = aus
    return min(caps, key=UP_ORDER.index) if caps else None


def set_max(r: str | None, reset_learned: bool = False):
    if r is not None and r not in UP_ORDER:
        raise ValueError(f'Unbekannte Seltenheit: {r}')
    d = _wb_load()
    d['max'] = r
    if reset_learned:
        d['learned'], d['learned_t'] = None, 0.0
    _wb_save()


def note_success(result: str):
    """Aufwerten zu result ist live gelungen."""
    d, ok = _wb_load(), _ok_max()
    if result not in UP_ORDER:
        return
    if ok is None or UP_ORDER.index(result) >= UP_ORDER.index(ok):
        d['ok_max'], d['ok_t'] = result, time.time()
    if d['learned'] and UP_ORDER.index(d['learned']) < UP_ORDER.index(result):
        d['learned'] = None                             # Sperre war falsch (Fortschritt): aufheben
    _wb_save()


def note_refused(r: str, want: str) -> bool:
    """Aufwerten r -> want ist gescheitert, das Ziel blieb r. Rueckgabe True, wenn daraus eine Grenze gelernt wurde
    (want wurde noch nie live erreicht); sonst war es vermutlich ein Fehlwurf."""
    d, ok = _wb_load(), _ok_max()
    if want not in UP_ORDER or r not in UP_ORDER:
        return False
    if ok is not None and UP_ORDER.index(want) <= UP_ORDER.index(ok):
        return False
    d['learned'], d['learned_t'] = r, time.time()
    _wb_save()
    LOG.warning('Werkbank-Grenze gelernt: hoechstens %s (Aufwerten zu %s verweigert)', r, want)
    return True


def next_rarity(item_id: str, r: str) -> str | None:
    nxt = _ladder_next(item_id, r)
    c = cap() if MAX_RARITY is None else MAX_RARITY
    if nxt is None or (c is not None and UP_ORDER.index(nxt) > UP_ORDER.index(c)):
        return None
    return nxt


def _ladder_next(item_id: str, r: str) -> str | None:
    lad = (M.ITEMS.get(item_id) or {}).get('ladder') or []
    if r not in UP_ORDER:
        return None
    if r not in lad:                                       # Kachelfarbe ausserhalb der Spieldaten-Stufen:
        above = [x for x in lad if x in UP_ORDER and UP_ORDER.index(x) > UP_ORDER.index(r)]
        if above:                                          # naechste vorhandene Stufe der Leiter (live 11.12.2026 22:46:
            return min(above, key=UP_ORDER.index)          # 2x Schatzkiste Common -> Rare; Rollschuhe Uncommon -> Rare)
        if lad and r in BASE_LADDER and r != BASE_LADDER[-1]:   # ueber der Leiter: Grundleiter weiter
            return BASE_LADDER[BASE_LADDER.index(r) + 1]
        return None
    i = lad.index(r)
    if i + 1 < len(lad):
        nxt = lad[i + 1]
        return nxt if nxt in UP_ORDER else None
    if r in BASE_LADDER and r != BASE_LADDER[-1]:          # Datenleiter zu Ende: Grundleiter bis Super
        return BASE_LADDER[BASE_LADDER.index(r) + 1]
    return None


def _eligible(item_id: str) -> bool:
    """Alles mit Stufenleiter, auch Faehigkeiten (Trommel); nur Charakter-Items (Einzelstuecke) nicht."""
    return (item_id in M.ITEMS and 'CharacterItem' not in M.ITEMS[item_id]['tags']
            and not M.is_expansion(item_id))


def plan(board: dict) -> tuple[dict, list]:
    """Alle moeglichen Aufwertungen von der niedrigsten Stufe an. Rueckgabe (Board nach dem Aufwerten, Aktionen).
    Aktion: {op:'merge', id, r, src:{'where':'lager'|'bag','cells'}, dst:{'where':'bag','cells'}|{'where':'tmp'},
    repair:[Seltenheit je kaputtem Teil]}."""
    items = [dict(x) for x in board.get('items') or []]
    skip = {tuple(x) for x in board.get('no_merge') or []}
    stash = [dict(x) for x in board.get('stash') or []]
    merges = []
    for r in UP_ORDER[:-1]:
        ids = sorted({x['id'] for x in items + stash if x.get('r') == r and _eligible(str(x.get('id')))
                      and not M.is_banned(str(x.get('id')), board)})          # ausgeschlossene Waffen nicht aufwerten
        for iid in ids:
            nxt = next_rarity(iid, r)
            if nxt is None or (iid, r) in skip:       # F9: dieses Aufwerten ging live nicht -> diesmal weglassen
                continue
            while True:
                # unsicher erkannte (z. B. ausgegraute mit geratener Seltenheit) nie aufwerten: live 12.12. scheiterte
                # dieselbe Magnet-Aufwertung dreimal, danach hing ein Item am Zeiger
                bag = [x for x in items if x['id'] == iid and x.get('r') == r and not x.get('unsure')]
                lag = [x for x in stash if x['id'] == iid and x.get('r') == r and not x.get('unsure')]   # nur sicher erkannte
                if len(bag) + len(lag) < 2:
                    break
                repair = []
                # immer zusammenfuehren, was geht (hoehere Stufe + ein Feld frei); kein Gegengrund im Spiel bekannt
                if bag:                                   # Ziel im Rucksack: das Ergebnis bleibt dort liegen
                    dst = bag[0]
                    src = lag[0] if lag else bag[1]
                    if src in lag:
                        stash.remove(src)
                        if src.get('new'):
                            repair.append(r)
                        srcd = {'where': 'lager'}
                    else:
                        items.remove(src)
                        srcd = {'where': 'bag', 'cells': list(src['cells'])}
                    dst['r'] = nxt
                    merges.append(dict(op='merge', id=iid, r=r, src=srcd, dst={'where': 'bag', 'cells': list(dst['cells'])},
                                       repair=repair))
                else:                                     # beide im Lager: Werkbank im Rucksack, Ergebnis zurueck
                    a_, b_ = lag[0], lag[1]
                    stash.remove(a_)
                    stash.remove(b_)
                    repair = [r for x in (a_, b_) if x.get('new')]
                    stash.append({**{k: v for k, v in a_.items() if k not in ('new', 'list_y', 'box', 'grab')},
                                  'r': nxt, 'new': False, 'list_y': a_.get('list_y'), 'merged': True})
                    merges.append(dict(op='merge', id=iid, r=r, src={'where': 'lager'}, dst={'where': 'tmp'}, repair=repair))
    return {**board, 'items': items, 'stash': stash}, merges


def repair_cost(merges: list, econ: dict | None) -> int | None:
    if not econ:
        return None
    m = econ['mult']
    return sum(round(econ['repair_base'] * m.get(r, 0)) for mg in merges for r in mg['repair'])
