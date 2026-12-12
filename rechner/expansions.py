"""Rucksack-Erweiterungen (Backpack_* im Lager) anlegen: Varianten erzeugen, die der Optimierer vergleicht.

Regeln (Wiki "Backpack" und Beobachtung im Spiel): Erweiterungen sind drehbar, ueberlappen nicht, liegen im 14x12-Rahmen
(board['frame']). Annahme NEEDS_REVIEW: sie muessen mit einer Kante an aktive Felder grenzen
(der Rucksack "waechst"); eine Variante wird Teil fuer Teil so gebaut, dass jeder Schritt angrenzt.
Ansatz: begrenzte Aussenschleife - einige verschiedene
Flaechen erzeugen, je Flaeche Items optimieren, die beste vertiefen. Alle Teile werden angelegt;
Flaechen per Strahlsuche ueber alle Lagen und Drehungen, kompakt vor Turm; leere Teile setzt
settle nach der Suche kompakt an die genutzte Flaeche.
"""
from __future__ import annotations

import json
import os
import random

from . import model as M

INDEX = os.path.join(M.ICON_DIR, 'index.json')
_SHAPES = None
BASE_BONUS = 4          # Lage direkt am Grund-Rucksack: Teil bleibt einzeln weglassbar (keine leere Bruecke)
DETACHED_PEN = 6        # je Teil, das nur ueber andere Teile anbaubar ist (sie muessten sonst leer als Bruecke bleiben)
BEAM = 32               # Strahlbreite der Variantensuche (alle Lagen und Drehungen je Teil, beste BEAM Teil-Layouts weiter)


def shapes() -> dict:
    """id -> Liste der Drehungen (je normierte Zellliste)."""
    global _SHAPES
    if _SHAPES is None:
        with open(INDEX, encoding='utf-8') as f:
            idx = json.load(f)
        out = {}
        for iid, meta in idx.items():
            if M.is_expansion(iid) and meta.get('cells'):
                base = [tuple(c) for c in meta['cells']]
                seen, rots = set(), []
                for k in range(4):
                    cs = M.rot(base, k)
                    mx, my = min(x for x, _ in cs), min(y for _, y in cs)
                    norm = tuple(sorted((x - mx, y - my) for x, y in cs))
                    if norm not in seen:
                        seen.add(norm)
                        rots.append(list(norm))
                out[iid] = rots
        _SHAPES = out
    return _SHAPES


def pieces(board: dict) -> list:
    """Erweiterungen im Lager: [(Lager-Index, id)]."""
    return [(si, str(e.get('id'))) for si, e in enumerate(board.get('stash') or [])
            if isinstance(e, dict) and M.is_expansion(e.get('id', '')) and str(e.get('id')) in shapes()]


def _neighbors(c):
    x, y = c
    return ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1))


def _one_half(pl, active, split):
    """Koop: Teil liegt ganz in einer Haelfte und grenzt an aktive Felder derselben Haelfte (eigener Rucksack)."""
    left = {x < split for x, _ in pl}
    if len(left) != 1:
        return False
    side = left.pop()
    return any(n in active and (n[0] < split) == side for c in pl for n in _neighbors(c))


def placements(iid: str, active: set, frame: set, split: int | None = None) -> list:
    """Alle Lagen eines Teils: Zellen frei im Rahmen und mit einer Kante an aktive Felder.
    split (Koop, Spalte der Grenze): nur Lagen ganz in einer Haelfte, angrenzend an Felder dieser Haelfte."""
    out = []
    touch = {n for c in active for n in _neighbors(c)} - active
    for cells in shapes()[iid]:
        for ax, ay in touch:                               # eine Formzelle auf eine Randzelle legen
            for cx, cy in cells:
                pl = frozenset((x - cx + ax, y - cy + ay) for x, y in cells)
                if pl <= frame and not (pl & active) and (split is None or _one_half(pl, active, split)):
                    out.append(pl)
    return list(set(out))


def _touches(pl, active, split):
    """Teil grenzt mit einer Kante an aktive Felder (Koop: an Felder der eigenen Haelfte, Teil ganz in einer)."""
    if split is not None:
        return _one_half(pl, active, split)
    return any(n in active for c in pl for n in _neighbors(c))


def build_order(base: set, layout: list, split: int | None = None) -> list | None:
    """Reihenfolge zum Anlegen, in der jedes Teil an schon aktive Felder grenzt (moeglichst die bisherige);
    None, wenn ein Teil nicht erreichbar ist."""
    active, rest, out = set(base), list(layout), []
    while rest:
        i = next((n for n, p in enumerate(rest) if _touches({tuple(c) for c in p[2]}, active, split)), None)
        if i is None:
            return None
        piece = rest.pop(i)
        out.append(piece)
        active |= {tuple(c) for c in piece[2]}
    return out


def prune_empty(base: set, layout: list, used: set, split: int | None = None) -> list:
    """Teile ohne belegtes Feld (used) weglassen - sie bleiben im Lager -, solange die uebrigen anbaubar bleiben.
    Das zuletzt angelegte leere Teil zuerst; Rueckgabe in gueltiger Anlege-Reihenfolge."""
    cur = list(layout)
    while True:
        for i in range(len(cur) - 1, -1, -1):
            if used & {tuple(c) for c in cur[i][2]}:
                continue
            order = build_order(base, cur[:i] + cur[i + 1:], split)
            if order is not None:
                cur = order
                break
        else:
            return cur


def shape_quality(cells: set) -> float:
    """Nutzbarkeit einer Flaeche, 0..1: Anteil Felder in einem vollen 2x2-Block (Platz fuer 2x2-Items und
    kompakte Formen) minus Anteil Auslaeufer-Felder (hoechstens ein Nachbar, Turm- und Zipfelfelder)."""
    if not cells:
        return 0.0
    in_block = set()
    for x, y in cells:
        sq = ((x, y), (x + 1, y), (x, y + 1), (x + 1, y + 1))
        if all(c in cells for c in sq):
            in_block.update(sq)
    thin = sum(1 for c in cells if sum(n in cells for n in _neighbors(c)) <= 1)
    return max(0.0, (len(in_block) - thin) / len(cells))


def _place_score(pl, active, base, frame):
    """Oertliche Guete einer Lage pl an der Flaeche active: Kontaktkanten, volle 2x2-Bloecke mit Teilfeldern,
    Abzug fuer Auslaeufer-Felder, Bonus fuer direkte Anlage an den Grund-Rucksack (BASE_BONUS), Abzug je freiem
    Rahmenfeld daneben, das hoechstens einen freien Nachbarn behaelt (verbauter Rahmen, Platz fuer spaetere Anbauten)."""
    def inside(c):
        return c in pl or c in active

    def free(c):
        return c in frame and not inside(c)
    contact = sum(1 for c in pl for n in _neighbors(c) if n in active)
    blocks = {(x - dx, y - dy) for x, y in pl for dx in (0, 1) for dy in (0, 1)}
    full = sum(1 for x, y in blocks if inside((x, y)) and inside((x + 1, y)) and inside((x, y + 1))
               and inside((x + 1, y + 1)))
    thin = sum(1 for c in pl if sum(inside(n) for n in _neighbors(c)) <= 1)
    near_base = any(n in base for c in pl for n in _neighbors(c))
    gaps = {n for c in pl for n in _neighbors(c) if free(n) and sum(free(m) for m in _neighbors(n)) <= 1}
    return contact + 2 * full - 3 * thin + (BASE_BONUS if near_base else 0) - len(gaps)


def _beam(base, frame, order, split, rng):
    """Strahlsuche: je Teil (Reihenfolge order) alle legalen Lagen und Drehungen an der bisherigen Flaeche,
    weiter mit den BEAM besten Teil-Layouts. Teile ohne Lage werden uebersprungen. Gibt die letzte Stufe
    vollstaendig, sortiert: [(Guete, Layout, Zellen)]."""
    beam = [(0, [], frozenset())]
    for si, iid in order:
        nxt, seen = [], set()
        for sc, layout, cells in beam:
            active = base | cells
            opts = placements(iid, active, frame, split)
            if not opts and cells not in seen:
                seen.add(cells)
                nxt.append((sc, layout, cells))
            for pl in opts:
                key = cells | pl
                if key not in seen:
                    seen.add(key)
                    nxt.append((sc + _place_score(pl, active, base, frame), layout + [(si, iid, sorted(pl))], key))
        nxt = [e for _, e in sorted(((-e[0], rng.random()), e) for e in nxt)]
        beam = nxt[:BEAM]
    return nxt


def _detached(base, layout, split):
    """Zahl der Teile, die nicht direkt am Grund-Rucksack liegen (nur ueber andere Teile anbaubar)."""
    return sum(1 for _, _, cs in layout if not _touches({tuple(c) for c in cs}, base, split))


def _ranked(base, frame, parts, split, seed):
    """Fertige Layouts mit moeglichst vielen Teilen (alle, wenn es legale Stellen gibt), beste zuerst."""
    order = sorted(parts, key=lambda p: (-len(shapes()[p[1]][0]), p[0]))
    found = [e for e in _beam(set(base), frame, order, split, random.Random(seed)) if e[1]]
    most = max((len(e[1]) for e in found), default=0)
    found = [e for e in found if len(e[1]) == most]
    return sorted(found, key=lambda e: -(e[0] - DETACHED_PEN * _detached(base, e[1], split)))   # stabil


def variants(base: set, frame: set, parts: list, n: int, seed: int = 0, split: int | None = None) -> list:
    """Bis zu n verschiedene Flaechen. Je Variante: [(Lager-Index, id, Zellen)] in Anlege-Reihenfolge.
    Erweiterungen werden grundsaetzlich angelegt; jede Variante enthaelt alle Teile,
    fuer die es eine legale Stelle gibt. Nur ohne Teile oder ohne legale Stelle: [[]]. Grosse Teile zuerst, alle
    legalen Lagen und Drehungen bewertet (_beam: kompakt vor Turm, Rahmen offen halten, Abzug fuer Teile, die nur
    an anderen Teilen haengen); gewaehlt werden die besten, die sich in mindestens der Haelfte ihrer Felder
    unterscheiden (verschiedene Seiten), danach die naechstbesten. seed: Reihenfolge bei Gleichstand.
    split: Koop-Grenze (Teile nur in einer Haelfte, siehe placements)."""
    if not parts or n < 1:
        return [[]]
    ranked = _ranked(base, frame, parts, split, seed)
    if not ranked:
        return [[]]
    chosen, out = [], []
    for _, layout, cells in ranked:
        if len(chosen) < n and all(len(cells ^ c) >= len(cells) for c in chosen):
            chosen.append(cells)
            out.append(layout)
    for _, layout, cells in ranked:
        if len(out) >= n:
            break
        if cells not in chosen:
            chosen.append(cells)
            out.append(layout)
    return out


def settle(base: set, frame: set, layout: list, used: set, split: int | None = None) -> list:
    """Wo liegen die Teile im Ergebnis? Teile mit Items (used) - und Teile, ohne die diese nicht
    anbaubar sind - bleiben; die uebrigen (leeren) werden an der so entstandenen Flaeche neu und moeglichst kompakt
    angelegt (_ranked mit dieser Flaeche als Grund). Gelingt das nicht fuer alle, bleibt layout."""
    keep = prune_empty(base, layout, used, split)
    if len(keep) == len(layout):
        return list(layout)
    kept = {si for si, _, _ in keep}
    rest = [(si, iid) for si, iid, _ in layout if si not in kept]
    ranked = _ranked(set(base) | cells_of(keep), frame, rest, split, 0)
    if not ranked or len(ranked[0][1]) < len(rest):
        return list(layout)
    return keep + ranked[0][1]


def cells_of(layout: list) -> set:
    return {tuple(c) for _, _, cs in layout for c in cs}


def apply(board: dict, layout: list, src_stash: list) -> dict:
    """Board (Ausgabe von place_to_board) mit angelegten Erweiterungen: Felder aktiv, Teile aus dem Lager
    (src_stash = Lager des Eingabe-Boards, Indizes wie in layout), Liste expansions_placed."""
    if not layout:
        return board
    names = {M.name(c) for c in cells_of(layout)}
    rest = list(board.get('stash') or [])
    for si, _, _ in layout:
        if 0 <= si < len(src_stash) and src_stash[si] in rest:
            rest.remove(src_stash[si])
    return {**board, 'cells_usable': sorted(set(board.get('cells_usable') or []) | names),
            'outside': [c for c in board.get('outside') or [] if c not in names], 'stash': rest,
            'expansions_placed': [{'id': iid, 'cells': [M.name(tuple(c)) for c in cs]} for _, iid, cs in layout]}


FORBIDDEN_FILE = os.path.join(M.DATA_DIR, 'anbau_verboten.json')
FLOOR_ROWS = 1          # unterste Rahmenreihe(n) sind Boden: dort wird nicht angebaut


def forbidden() -> set:
    """Gelernte Felder, an denen das Anlegen nicht klappte (Zellnamen -> Koordinaten)."""
    try:
        with open(FORBIDDEN_FILE, encoding='utf-8') as f:
            return {M.parse(c) for c in json.load(f)}
    except (OSError, ValueError):
        return set()


def forbid(cells: list):
    """Felder dauerhaft als nicht anbaubar merken."""
    cur = {M.name(c) for c in forbidden()} | set(cells)
    tmp = FORBIDDEN_FILE + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(sorted(cur), f, indent=1)
    os.replace(tmp, FORBIDDEN_FILE)


def buildable(cols: int, rows: int, active: set) -> set:
    """Rahmenfelder, an die angebaut werden darf: ohne Boden und ohne gelernte Verbote (aktive bleiben aktiv)."""
    cells = {(x, y) for x in range(cols) for y in range(rows - FLOOR_ROWS)}
    return (cells - forbidden()) | set(active)
