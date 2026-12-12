"""Strukturierte Startlayouts (Methode 1) und Diversitaetspool (Methode 2) fuer den Optimierer.

construct(): baut aus der aktuellen Anordnung einen legalen Start mit anderem Kern. Art 'wurf' behaelt die
Hauptwaffe und baut Wurf-/Scope-Gruppe samt ihren Verstaerkern neu auf; Art 'anker' setzt die Hauptwaffe auf
eine andere legale Pose und legt ihre Verstaerker gierig darum. Einsetzen je Item: alle legalen Posen (mit Lager
auch 'ins Lager') inkrementell bewerten, zufaellig aus den drei besten waehlen (GRASP), Seed-gesteuert. Ziele vor
Verstaerkern, sonst Items mit wenigen Posen zuerst. Unvollstaendig, handunzulaessig oder zu langsam -> None
(der Aufrufer startet dann bei der aktuellen Anordnung).

signature()/select_pool(): strukturelle Signatur (Waffenposen, wirksame gerichtete Links inkl. Yoyo-Abstand,
Scope-Ausloesung, Wurf-/Scope-Belegung von Feld und Lager, Items nach Typ und Seltenheit) und Auswahl von bis
zu n verschiedenen, konkurrenzfaehigen Alternativen zum Bestwert."""
import math
import random
import time
from collections import Counter

from . import inceval as IE
from . import model as M

KINDS = ('wurf', 'anker')
RCL = 3                    # GRASP: Auswahl unter den besten RCL Posen ...
RCL_GAP = 0.05             # ... die hoechstens so viel lval unter der besten liegen
ANCHOR_RCL = 8             # Anker: Auswahl unter so vielen besten neuen Waffenposen
MAX_RUIN = 9               # hoechstens so viele Feld-Items neu einsetzen
LINK_DIFF = 2              # Signaturen gelten als verschieden ab so vielen abweichenden Links


def _lv(score, moved, pen):
    return math.log(max(score, 1e-9)) - pen * moved


def _occ(insts, place):
    occ = {}
    for inst in insts:
        p = place.get(inst.k)
        if p is not None:
            for cx, cy in inst.orients[p[0]][0]:
                occ[(cx + p[1], cy + p[2])] = inst.k
    return occ


def _poses(inst, occ, cellset):
    """Alle legalen Posen von inst auf freien Zellen (occ ohne inst)."""
    out = []
    for o, (cells, _) in enumerate(inst.orients):
        ax, ay = cells[0]
        for fx, fy in cellset:
            if (fx, fy) in occ:
                continue
            x, y = fx - ax, fy - ay
            if all((cx + x, cy + y) in cellset and (cx + x, cy + y) not in occ for cx, cy in cells):
                out.append((o, x, y))
    return sorted(set(out))


def hands_ok(insts, place, cellset, weights=None):
    """Handbedarf aller platzierten Waffen passt (wie das Spiel: sonst laesst sich die Waffe nicht einlegen).
    Koop: je Spieler, und kein Item liegt ueber der Grenze."""
    _, d = M.evaluate(insts, place, cellset, detail=True, weights=weights)
    return d['hands_ok']


def legal(insts, place, cellset, weights=None):
    """Geometrie (Zellen im Feld, keine Ueberlappung, Drehung vorhanden) und Haende."""
    seen = set()
    for inst in insts:
        p = place.get(inst.k)
        if p is None:
            continue
        if not 0 <= p[0] < len(inst.orients):
            return False
        for cx, cy in inst.orients[p[0]][0]:
            c = (cx + p[1], cy + p[2])
            if c not in cellset or c in seen:
                return False
            seen.add(c)
    return hands_ok(insts, place, cellset, weights)


def _ruin_set(insts, place, d, kind, main, locked):
    """Items, die neu eingesetzt werden: Kern (Wurf/Scope bzw. Hauptwaffe) plus Verstaerker, die darauf wirken."""
    byk = {i.k: i for i in insts}
    if kind == 'wurf':
        core = {k for k in d['other']} | {i.k for i in insts if i.id == 'Scope' and place.get(i.k) is not None}
    else:
        core = {main} | {i.k for i in insts if i.id == 'Scope' and place.get(i.k) is not None}
    amps = sorted({a for a, t, _ in d['links'] if t in core} - core)
    ruin = [main] if kind == 'anker' else []
    ruin += [k for k in sorted(core) if k not in locked and k not in ruin]
    ruin += [a for a in amps if a not in locked and not M.is_character(byk[a].id)]
    return ruin[:MAX_RUIN]


def _order(insts, ruin, main, kind, place, occ, cellset):
    """Einsetzreihenfolge: Hauptwaffe (anker), dann Ziele, dann Verstaerker; je Gruppe wenige Posen zuerst."""
    byk = {i.k: i for i in insts}
    npos = {k: len(_poses(byk[k], occ, cellset)) for k in ruin}

    def key(k):
        grp = 0 if (kind == 'anker' and k == main) else (1 if not byk[k].sel else 2)
        return (grp, npos[k], k)
    return sorted(ruin, key=key)


def _insert(ev, inst, place, occ, cellset, ref, moved, rng, stash_ok, pen, avoid=None):
    """inst (liegt nicht) auf eine der RCL besten Posen setzen. Gibt (place, moved) oder None."""
    cands = _poses(inst, occ, cellset)
    if avoid is not None:
        cands = [p for p in cands if p != avoid] or cands
    if stash_ok and not M.is_character(inst.id):
        cands.append(None)
    if not cands:
        return None
    r = ref.get(inst.k)
    scored = []
    for sp in cands:
        sc = ev.apply([(inst.k, sp)])
        ev.undo()
        scored.append((_lv(sc, moved + (sp != r), pen), sp is not None, sp or (-1, 0, 0)))
    scored.sort(reverse=True)
    if avoid is not None:                       # Anker: neue Pose zufaellig unter den ANCHOR_RCL besten
        pick = scored[rng.randrange(min(ANCHOR_RCL, len(scored)))]
    else:
        top = [x for x in scored[:RCL] if x[0] >= scored[0][0] - RCL_GAP]
        pick = top[rng.randrange(len(top))]
    sp = pick[2] if pick[1] else None
    ev.apply([(inst.k, sp)])
    ev.commit()
    place = {**place, inst.k: sp}
    if sp is not None:
        for cx, cy in inst.orients[sp[0]][0]:
            occ[(cx + sp[1], cy + sp[2])] = inst.k
    return place, moved + (sp != r)


def construct(insts, place, cellset, ref, kind, seed, locked=frozenset(), weights=None, stash_ok=False,
              pen=0.001, budget=0.25):
    """Strukturierter Start (siehe Modul-Docstring). Deterministisch je seed (bis auf das Zeitlimit budget in s,
    bei dessen Ueberschreiten None kommt). Gibt eine neue legale Anordnung oder None."""
    if kind not in KINDS:
        raise ValueError(f'unbekannte Startart {kind!r}')
    t_end = time.monotonic() + budget
    rng = random.Random(seed)
    _, d = M.evaluate(insts, place, cellset, detail=True, weights=weights)
    eq = [(dps, k) for k, (dps, _) in d['equipped'].items() if dps > 0 and k not in locked]
    if not eq:
        return None
    main = max(eq)[1]
    ruin = _ruin_set(insts, place, d, kind, main, locked)
    stash = [i.k for i in insts if place.get(i.k) is None and i.k not in locked and i.known]
    old = place[main]
    cur = {**place, **{k: None for k in ruin}}
    occ = _occ(insts, cur)
    order = _order(insts, ruin, main, kind, cur, occ, cellset) + (stash if stash_ok else [])
    ev, _ = IE.make_evaluator(insts, cellset, cur, weights)
    moved = sum(1 for k, v in cur.items() if v != ref.get(k))
    byk = {i.k: i for i in insts}
    for k in order:
        if time.monotonic() > t_end:
            return None
        avoid = old if (kind == 'anker' and k == main) else None
        res = _insert(ev, byk[k], cur, occ, cellset, ref, moved, rng, stash_ok, pen, avoid)
        if res is None:
            return None
        cur, moved = res
    if cur[main] is None or not legal(insts, cur, cellset, weights):
        return None
    return cur


# ---------- Methode 2: Diversitaetspool ----------

def signature(insts, place, cellset, weights=None):
    """Strukturelle Signatur einer Anordnung (Items nach Typ und Seltenheit, Posen nur bei ausgeruesteten Waffen)."""
    _, d = M.evaluate(insts, place, cellset, detail=True, weights=weights)
    byk = {i.k: i for i in insts}
    _, yoyo = M._marked(insts, place, M._occupancy(insts, place))
    weap = tuple(sorted((byk[k].id, byk[k].r, place[k]) for k, (dps, _) in d['equipped'].items() if dps > 0))
    links = Counter((byk[a].id, byk[a].r, byk[t].id, byk[t].r, w, yoyo.get((a, t), 0)) for a, t, w in d['links'])
    scope = tuple(sorted((i.r, d['B'][i.k]['gem'] > 0) for i in insts if i.id == 'Scope' and place.get(i.k)))
    field = tuple(sorted((i.id, i.r, place.get(i.k) is not None) for i in insts
                         if M.is_thrown(i.id) or i.id == 'Scope'))
    return weap, tuple(sorted(links.items())), scope, field


def distinct(a, b):
    """Zwei Signaturen gelten als strukturell verschieden: andere Waffenpose, Scope- oder Wurfbelegung, oder
    mindestens LINK_DIFF abweichende gerichtete Links."""
    if a[0] != b[0] or a[2] != b[2] or a[3] != b[3]:
        return True
    la, lb = Counter(dict(a[1])), Counter(dict(b[1]))
    return sum(((la - lb) + (lb - la)).values()) >= LINK_DIFF


def select_pool(best, cands, n, margin):
    """Bis zu n Alternativen zu best: absteigend nach lval (Gleichstand nach Reihenfolge in cands), innerhalb
    best.lval - margin, strukturell verschieden von best und untereinander. Eintraege: dicts mit lval, sig."""
    if n <= 0:
        return []
    chosen, alts = [best], []
    for c in sorted(cands, key=lambda c: -c['lval']):
        if len(alts) >= n:
            break
        if c['lval'] < best['lval'] - margin:
            break
        if all(distinct(c['sig'], x['sig']) for x in chosen):
            chosen.append(c)
            alts.append(c)
    return alts
