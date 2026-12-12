"""Simulated Annealing ueber die Anordnung (Zuege wie prototyp/optimize.py: Verschieben/Drehen, Verdraengen).

Start = aktuelle Anordnung, 1 % Strafe je umgezogenem Item. Mehrere Prozesse mit niedriger Prioritaet,
festes Zeitbudget, Fortschritt ueber callback. Mit Lager (board['stash']): Lager-Items einsetzen, Feld-Items
ins Lager legen, Verdraengte duerfen ins Lager. Gezielte Zuege legen Verstaerker-Markierungen auf Ziele (und
umgekehrt); am Ende jeder Stufe poliert jeder Prozess gierig nach (Lager auffuellen, beste Einzelumzuege).
Bewertung inkrementell (inceval.IncEval, Apply/Undo je Zug, bitgleich zu model.evaluate); am Ende jeder Stufe
rechnet model.evaluate den Bestwert nach (Sicherheitsnetz, Abweichung = Warnung im Log, Modellwert gilt).
Abstimmung gemessen mit tests/out/bench_opt.py (Bericht tests/out/bench_opt_bericht.md)."""
import logging
import math
import multiprocessing as mp
import os
import queue
import random
import time
import traceback

from . import expansions as X
from . import inceval as IE
from . import model as M
from . import starts as S

LOG = logging.getLogger('rechner.optimizer')

MOVE_PEN = 0.001           # log-Strafe je Umzug (0,1 %, nur Gleichstand-Entscheid: die Automatik baut ohnehin neu)
COARSE_T = (0.03, 0.002)   # Start kuehler als prototyp/run_opt.py (0.08): gemessen besserer Mittelwert mit Umzugsstrafe
FINE_T = (0.015, 0.0005)   # wie prototyp/polish.py
STAGES = ((0.5, COARSE_T), (0.25, FINE_T), (0.25, FINE_T))   # Budgetanteil, Temperaturen; ab Stufe 2 vom gemeinsamen Bestwert
REPORT_EVERY = 0.5         # s zwischen Zwischenmeldungen eines Prozesses
TO_STASH = 0.08            # Anteil Zuege "Feld-Item ins Lager" (nur mit Lager)
FREE_FIRST = 0.5           # Lager-Item: erst freie Stelle versuchen, sonst verdraengen
COARSE_SCALE = (0.15, 0.3, 0.5, 1.0)   # Grobstufe: Starttemperatur je Prozess (reihum); kuehle konvergieren schnell
ATTACH = 0.25              # Anteil Zuege: Verstaerker mit einer Markierung auf ein Ziel legen
POLISH_SHARE = 0.15        # Anteil jeder Stufe fuer gieriges Nachpolieren (Lager auffuellen, beste Einzelumzuege)
STRUCT_STARTS = ((2, 'wurf'), (5, 'anker'))   # Methode 1: Prozess -> strukturierter Start in der Grobstufe
STRUCT_BUDGET = 0.15       # s Hoechstzeit je Konstruktion (gemessen < 50 ms); laenger -> aktuelle Anordnung
POOL_ALTS = 0              # Methode 2: alternative Linien je Feinstufe (je ein Prozess; 0 = aus).
#                            Aus: im 15-s-Vergleich kein Gewinn (r4_umsetzung.md); mit 2 einschaltbar
PARENT_CHECK = 2.0         # s: so oft prueft ein wartender Prozess, ob das Hauptprogramm noch lebt
POOL_MARGIN = 0.03         # Alternative nur innerhalb lval(Bestwert) - POOL_MARGIN
SHAPE_W = 0.0002           # leichte Wertung der Flaechenform (expansions.shape_quality 0..1): Gleichstand -> kompakt


def set_low_priority():
    """Eigenen Prozess herunterstufen, damit das Spiel nicht ruckelt (Windows: BELOW_NORMAL, sonst nice 10)."""
    try:
        if os.name == 'nt':
            import ctypes
            k32 = ctypes.windll.kernel32
            k32.SetPriorityClass(k32.GetCurrentProcess(), 0x00004000)
        else:
            os.nice(10)
    except (OSError, AttributeError):
        pass  # Prioritaet ist eine Optimierung; Rechnen geht auch ohne


def _valid(insts, place, cellset):
    """Anordnung passt aufs Feld: jede Zelle im Feld, keine doppelt belegt, Ausrichtung vorhanden."""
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
    return True


def build_occ(insts, place):
    occ = {}
    for inst in insts:
        p = place.get(inst.k)
        if p is None:
            continue
        for cx, cy in inst.orients[p[0]][0]:
            occ[(cx + p[1], cy + p[2])] = inst.k
    return occ


def fits(inst, o, x, y, occ, cellset):
    for cx, cy in inst.orients[o][0]:
        c = (cx + x, cy + y)
        if c not in cellset:
            return False
        t = occ.get(c)
        if t is not None and t != inst.k:
            return False
    return True


def random_spot(inst, occ, cellset, rng, cl, tries=60):
    for _ in range(tries):
        o = rng.randrange(len(inst.orients))
        x, y = rng.choice(cl)
        if fits(inst, o, x, y, occ, cellset):
            return (o, x, y)
    return None


def penal(score, place, ref):
    return _lval(score, _moved(place, ref))


def _moved(place, ref):
    return sum(1 for k, v in place.items() if v != ref.get(k))


def _lval(score, moved):
    """Suchziel: log-Score minus Umzugsstrafe (moved = Zahl umgezogener Items)."""
    return math.log(max(score, 1e-9)) - MOVE_PEN * moved


def _moved_delta(D, place, ref):
    """Aenderung der Umzugszahl, wenn die Aenderungen D [(k, neuer Platz)] auf place angewendet werden."""
    return sum((v != ref.get(k)) - (place[k] != ref.get(k)) for k, v in D)


def _occ_move(occ, byk, D, place):
    """Gepflegte Belegung occ an die Aenderungen D anpassen (place = Stand vor D)."""
    for k, _ in D:
        if place[k] is not None:
            _unplace(byk[k], place[k], occ)
    for k, p in D:
        if p is not None:
            for cx, cy in byk[k].orients[p[0]][0]:
                occ[(cx + p[1], cy + p[2])] = k


def _unplace(inst, p, occ):
    for c in inst.orients[p[0]][0]:
        occ.pop((c[0] + p[1], c[1] + p[2]), None)


def _kick(inst, new, occ, cellset, cl, rng, locked, byk, stash_ok=False, spot=None, keep=None):
    """Item an zufaellige Stelle (oder spot) setzen, Verdraengte (hoechstens 3) neu einsetzen; finden sie keinen
    Platz, gehen sie ins Lager (nur mit Lager, sonst Zug verworfen). keep darf nicht verdraengt werden.
    False = Zug verworfen."""
    if new[inst.k] is not None:
        _unplace(inst, new[inst.k], occ)
    if spot is None:
        spot = (rng.randrange(len(inst.orients)), *rng.choice(cl))
    o, x, y = spot
    cells = [(cx + x, cy + y) for cx, cy in inst.orients[o][0]]
    if any(c not in cellset for c in cells):
        return False
    hit = {occ[c] for c in cells if c in occ}
    if any(h in locked for h in hit) or len(hit) > 3 or keep in hit:
        return False
    for h in hit:
        _unplace(byk[h], new[h], occ)
        new[h] = None
    new[inst.k] = (o, x, y)
    for c in cells:
        occ[c] = inst.k
    for h in hit:
        sp = random_spot(byk[h], occ, cellset, rng, cl, tries=150)
        if sp is None:
            if stash_ok and not M.is_character(byk[h].id):
                continue   # bleibt im Lager (None)
            return False
        new[h] = sp
        for c in byk[h].orients[sp[0]][0]:
            occ[(c[0] + sp[1], c[1] + sp[2])] = h
    return True


def _pick_target(inst, tg, rng):
    """Ziel fuer einen Verstaerker-Zug. Spritze (Lebensraub zaehlt nur voll auf der staerksten
    Waffe): meist die Waffe mit dem hoechsten Grundschaden; sonst zufaellig."""
    if inst.id == 'Syringe' and rng.random() < 0.7:
        weapons = [t for t in tg if M.is_weapon(t.id) and M.weapon_base(t.id, t.r)]
        if weapons:
            return max(weapons, key=lambda t: _base_dps(t.id, t.r))
    return rng.choice(tg)


def _base_dps(item_id, r):
    wb = M.weapon_base(item_id, r) or {}
    return wb.get('dmg', 0) * wb.get('aps', 0) * max(1, wb.get('pellets', 1))


def _is_target(item_id):
    """Kann Ziel einer Verstaerker-Markierung sein (wie model._apply_link: Waffe, Wurf-, Ausloese-, Schuh-Item,
    Panzerung fuer den Schildgenerator)."""
    return (M.is_weapon(item_id) or M.is_thrown(item_id) or M.is_trig(item_id) or M.is_foot(item_id)
            or item_id in getattr(M, 'ARMOR_FD', ()))


def _attach(new, occ, cellset, cl, rng, locked, byk, stash_ok, amps, targets):
    """Gezielter Zug, je zur Haelfte: Verstaerker mit einer Markierung auf eine Zelle eines Ziels (Waffe, Wurf-,
    Ausloese- oder Schuh-Item) legen, oder ein Ziel auf eine markierte Zelle. Zufallsplaetze treffen das auf
    grossen Feldern selten."""
    if rng.random() < 0.5:
        return _target_to_mark(new, occ, cellset, cl, rng, locked, byk, stash_ok, amps, targets)
    inst = rng.choice(amps)
    tg = [t for t in targets if new[t.k] is not None and t.k != inst.k]
    if not tg or (new[inst.k] is None and not stash_ok):
        return None
    t = _pick_target(inst, tg, rng)
    to, tx, ty = new[t.k]
    cx, cy = rng.choice(t.orients[to][0])
    o = rng.randrange(len(inst.orients))
    mx, my = rng.choice(inst.orients[o][1])
    spot = (o, cx + tx - mx, cy + ty - my)
    return new if _kick(inst, new, occ, cellset, cl, rng, locked, byk, stash_ok, spot, keep=t.k) else None


def _target_to_mark(new, occ, cellset, cl, rng, locked, byk, stash_ok, amps, targets):
    """Ziel-Item so legen, dass eine seiner Zellen auf einer Markierung eines liegenden Verstaerkers liegt."""
    t = rng.choice(targets)
    src = [a for a in amps if new[a.k] is not None and a.k != t.k]
    if t.k in locked or not src or (new[t.k] is None and not stash_ok):
        return None
    a = rng.choice(src)
    ao, ax, ay = new[a.k]
    mx, my = rng.choice(a.orients[ao][1])
    o = rng.randrange(len(t.orients))
    cx, cy = rng.choice(t.orients[o][0])
    spot = (o, mx + ax - cx, my + ay - cy)
    return new if _kick(t, new, occ, cellset, cl, rng, locked, byk, stash_ok, spot, keep=a.k) else None


def _propose(insts, place, cellset, cl, rng, movable, locked, byk, stash_ok=False, amps=(), targets=(), occ=None):
    """Zufallszug ab place; gibt die neue Anordnung (Kopie) oder None. occ: gepflegte Belegung zu place
    (wird kopiert, nicht veraendert); ohne occ wird sie neu aufgebaut."""
    new = dict(place)
    occ = build_occ(insts, new) if occ is None else dict(occ)
    if amps and targets and rng.random() < ATTACH:
        return _attach(new, occ, cellset, cl, rng, locked, byk, stash_ok, amps, targets)
    inst = rng.choice(movable)
    if new[inst.k] is None:
        if not stash_ok:
            return None
        if rng.random() < FREE_FIRST:                   # Lager-Item auf freie Stelle
            sp = random_spot(inst, occ, cellset, rng, cl)
            if sp is not None:
                new[inst.k] = sp
                return new
        return new if _kick(inst, new, occ, cellset, cl, rng, locked, byk, stash_ok) else None
    if stash_ok and rng.random() < TO_STASH and not M.is_character(inst.id):   # Feld-Item ins Lager
        new[inst.k] = None
        return new
    if rng.random() < 0.55:
        _unplace(inst, new[inst.k], occ)
        sp = random_spot(inst, occ, cellset, rng, cl)
        if sp is None:
            return None
        new[inst.k] = sp
        return new
    return new if _kick(inst, new, occ, cellset, cl, rng, locked, byk, stash_ok) else None


def anneal(insts, place, cellset, seconds, seed, ref, locked=(), weights=None, temps=COARSE_T, stop=None, report=None,
           stash_ok=False):
    """Zeitgesteuertes Annealing; Temperatur faellt mit der verstrichenen Zeit. Gibt (score, place, Iterationen).
    Bewertung inkrementell: Apply je Kandidat, Commit bei Annahme, sonst Undo; Belegung und Umzugszahl gepflegt."""
    rng = random.Random(seed)
    T0, T1 = temps
    place = dict(place)
    cl = sorted(cellset)
    byk = {i.k: i for i in insts}
    movable = [i for i in insts if i.k not in locked]
    amps = [i for i in movable if i.sel]
    targets = [i for i in insts if i.known and _is_target(i.id)]
    ev, _ = IE.make_evaluator(insts, cellset, place, weights)
    cur = ev.score
    lc = penal(cur, place, ref)
    best, bestp, bestl = cur, dict(place), lc
    if not movable:
        return best, bestp, 0
    occ, moved = build_occ(insts, place), _moved(place, ref)
    t0 = time.monotonic()
    frac, it = 0.0, 0
    while True:
        if it % 32 == 0:
            frac = (time.monotonic() - t0) / seconds
            if frac >= 1 or (stop is not None and stop.is_set()):
                break
            if report:
                report(best, bestl, bestp, it)
        it += 1
        new = _propose(insts, place, cellset, cl, rng, movable, locked, byk, stash_ok, amps, targets, occ)
        if new is None:
            continue
        D = [(k, v) for k, v in new.items() if v != place[k]]
        sc = ev.apply(D)
        mv = moved + _moved_delta(D, place, ref)
        ln = _lval(sc, mv)
        T = T0 * (T1 / T0) ** frac
        if ln >= lc or rng.random() < math.exp((ln - lc) / T):
            ev.commit()
            _occ_move(occ, byk, D, place)
            place, lc, moved = new, ln, mv
            if ln > bestl:
                best, bestp, bestl = sc, dict(new), ln
        else:
            ev.undo()
    return best, bestp, it


def _best_spot(insts, inst, place, cellset, cl, ref, ev, stash_ok, moved):
    """Bester Platz fuer inst ohne Verdraengen (alle Drehungen x freie Stellen, mit Lager auch 'ins Lager');
    der bisherige Platz zaehlt mit. ev: Bewerter im Zustand place (Apply/Undo je Stelle), moved: Umzuege von
    place. Gibt (lval, score, spot)."""
    trial = {**place, inst.k: None}
    occ = build_occ(insts, trial)
    cands = [place[inst.k]]
    if stash_ok and place[inst.k] is not None and not M.is_character(inst.id):
        cands.append(None)
    free = [c for c in cl if c not in occ]
    for o, (cells, _) in enumerate(inst.orients):
        ax, ay = cells[0]
        for fx, fy in free:                               # Anker so, dass die erste Zelle frei ist
            x, y = fx - ax, fy - ay
            if (o, x, y) != place[inst.k] and fits(inst, o, x, y, occ, cellset):
                cands.append((o, x, y))
    best, r = None, ref.get(inst.k)
    base = moved - (place[inst.k] != r)
    for sp in cands:
        sc = ev.apply([(inst.k, sp)])
        ev.undo()
        ln = _lval(sc, base + (sp != r))
        if best is None or ln > best[0]:
            best = (ln, sc, sp)
    return best


def polish(insts, place, cellset, ref, locked=(), weights=None, deadline=None, stash_ok=False, stop=None):
    """Gieriges Nachpolieren: erst Lager-Items, dann Feld-Items je auf ihren besten freien Platz (oder ins
    Lager), solange das den Wert verbessert; endet spaetestens bei deadline (time.monotonic). Gibt (score, place)."""
    place, cl = dict(place), sorted(cellset)
    ev, _ = IE.make_evaluator(insts, cellset, place, weights)
    cur, moved = ev.score, _moved(place, ref)
    cur_l = _lval(cur, moved)
    improved = True
    while improved:
        improved = False
        order = sorted((i for i in insts if i.k not in locked), key=lambda i: place[i.k] is not None)
        for inst in order:
            if (deadline is not None and time.monotonic() > deadline) or (stop is not None and stop.is_set()):
                return cur, place
            if place[inst.k] is None and not stash_ok:
                continue
            ln, sc, sp = _best_spot(insts, inst, place, cellset, cl, ref, ev, stash_ok, moved)
            if ln > cur_l + 1e-12:
                ev.apply([(inst.k, sp)])
                ev.commit()
                moved += _moved_delta([(inst.k, sp)], place, ref)
                place[inst.k], cur, cur_l, improved = sp, sc, ln, True
    return cur, place


def _used(insts, place):
    """Belegte Felder einer Anordnung."""
    return set(build_occ(insts, place))


def exp_key(lval, base, layout):
    """Auswahlwert eines Ergebnisses mit Erweiterungen: lval plus leichte Formwertung der Gesamtflaeche
    (SHAPE_W * shape_quality, hoechstens 0,02 %): bei Gleichstand gewinnt die kompaktere Flaeche."""
    return lval + SHAPE_W * X.shape_quality(set(base) | X.cells_of(layout))


def _worker(wid, board, weights, task_q, out_q, stop):
    """Prozess: nimmt Suchauftraege (start, Sekunden, Seed, Temperaturen) an, bis None kommt."""
    set_low_priority()
    st = M.load_board(board)
    ref = M.resolve_ambiguous(st['insts'], st['place'], st['cellset'], weights, M.known_rot(board))
    done_iters = 0
    stop = _StopOrOrphan(stop)                          # laufende Suche endet auch, wenn das Hauptprogramm stirbt
    while True:
        task = _next_task(task_q)
        if task is ORPHAN:
            out_q.cancel_join_thread()                  # niemand liest mehr: nicht auf das Leeren der Pipe warten
            return
        if task is None:
            return
        try:
            done_iters = _run_task(wid, task, st, ref, weights, out_q, stop, done_iters)
        except Exception:  # Fehler sichtbar machen statt still die Startanordnung zu liefern
            out_q.put(('error', wid, traceback.format_exc(), None, None, None))
            return


def _parent_gone():
    """True, wenn das Hauptprogramm nicht mehr lebt (hart beendet oder abgestuerzt)."""
    par = mp.parent_process()
    return par is not None and not par.is_alive()


ORPHAN = object()          # _next_task: Hauptprogramm tot


def _next_task(task_q, wait=PARENT_CHECK):
    """Naechster Auftrag, None (regulaeres Ende) oder ORPHAN. Wartet nie unbegrenzt: Stirbt das Hauptprogramm, endet
    der Prozess statt fuer immer auf einen Auftrag zu warten (sonst bleiben verwaiste Prozesse mit ~40 MB je Prozess)."""
    while True:
        try:
            return task_q.get(timeout=wait)
        except queue.Empty:
            if _parent_gone():
                return ORPHAN


class _StopOrOrphan:
    """Stop-Signal fuer die Suche: gesetzt, wenn das Hauptprogramm stoppt ODER nicht mehr lebt (hoechstens alle
    PARENT_CHECK Sekunden geprueft, die Suche fragt sehr oft)."""

    def __init__(self, stop):
        self._stop, self._next, self._gone = stop, 0.0, False

    def is_set(self):
        if self._stop.is_set():
            return True
        now = time.monotonic()
        if now >= self._next:
            self._next = now + PARENT_CHECK
            self._gone = _parent_gone()
        return self._gone


def _run_task(wid, task, st, ref, weights, out_q, stop, done_iters):
    """Ein Suchauftrag eines Prozesses: Annealing, Polieren, Restzeit kalt weiter; meldet 'done'.
    Rueckgabe: Iterationen insgesamt (fuer die Fortschrittsanzeige)."""
    insts, cellset, fixed = st['insts'], st['cellset'], st['fixed']
    start, seconds, seed, temps, layout = task[:5]
    build = task[5] if len(task) > 5 else None          # Startart (Methode 1) oder None
    cs = cellset | X.cells_of(layout)                   # Flaeche dieser Erweiterungs-Variante
    last = [0.0, -math.inf]

    def report(score, lval, place, it):
        now = time.monotonic()
        if lval > last[1] and now - last[0] >= REPORT_EVERY:
            score = _checked(insts, place, cs, weights, score, wid, 'Zwischenstand', out_q)
            last[0], last[1] = now, lval
            out_q.put(('progress', wid, score, penal(score, place, ref), place, done_iters + it))

    p0 = {**(start or ref), **{k: None for k in st['banned']}}   # ausgeschlossene Waffen raus
    locked, stash_ok = fixed | st['banned'], bool(st['stash_ks']) or bool(st['banned'])
    deadline = time.monotonic() + seconds
    if build:
        p0 = _built_start(insts, p0, cs, ref, build, seed, locked, weights, stash_ok, wid, out_q)
    sa_time = max(0.0, deadline - time.monotonic() - seconds * POLISH_SHARE)
    b, p, n = anneal(insts, p0, cs, sa_time, seed, ref, locked, weights, temps, stop, report, stash_ok=stash_ok)
    b, p = polish(insts, p, cs, ref, locked, weights, deadline, stash_ok, stop)
    rest = deadline - time.monotonic()
    if rest > 0.05:                                  # Polieren frueher fertig: Restzeit kalt weitersuchen
        b, p, n2 = anneal(insts, p, cs, rest, seed + 1000003, ref, locked, weights, (temps[1], temps[1]), stop,
                          report, stash_ok=stash_ok)
        n += n2
    done_iters += n
    b = _checked(insts, p, cs, weights, b, wid, 'Stufenende', out_q)
    out_q.put(('done', wid, b, penal(b, p, ref), p, done_iters))
    return done_iters


def _built_start(insts, p0, cs, ref, build, seed, locked, weights, stash_ok, wid, out_q):
    """Strukturierter Start (Methode 1); scheitert die Konstruktion, bleibt p0 (Fehler als Warnung ins Log)."""
    try:
        c = S.construct(insts, p0, cs, ref, build, seed, frozenset(locked), weights, stash_ok, MOVE_PEN,
                        STRUCT_BUDGET)
    except Exception:  # optionaler Start: ein Fehler darf die Suche nicht beenden
        out_q.put(('warn', wid, f'Startkonstruktion {build}: {traceback.format_exc()}', None, None, None))
        return p0
    return p0 if c is None else c


def _checked(insts, place, cellset, weights, score, wid, what, out_q):
    """Sicherheitsnetz der inkrementellen Bewertung: Score mit model.evaluate nachrechnen. Bei Abweichung geht eine
    Warnung an den Elternprozess (Log) und der Modellwert gilt."""
    full = M.evaluate(insts, place, cellset, weights=weights)
    if full != score:
        out_q.put(('warn', wid, f'{what}: inkrementeller Score {score!r} != model.evaluate {full!r}; Modellwert gilt',
                   None, None, None))
    return full


def _frame(board, st):
    """Anbaubare Rahmenfelder (Boden und gelernte Verbote ausgenommen) oder None ohne Rahmen (kein Spielbildschirm)."""
    return X.buildable(st['cols'], st['rows'], set(st['cellset'])) if board.get('frame') else None


def _variants(board, st, n, seed, frame=None, split=None):
    """Erweiterungs-Varianten. Nur mit Rahmen und Erweiterungen im Lager; jede Variante legt alle Teile an, fuer
    die es eine legale Stelle gibt, sonst [[]]."""
    if frame is None:
        return [[]]
    return X.variants(set(st['cellset']), frame, X.pieces(board), n, seed, split)


def _settler(st, variants, frame, split):
    """Layout eines Ergebnisses: Teile mit Items bleiben, leere Teile kompakt neu angelegt (expansions.settle).
    Zwischengespeichert je (Variante, belegte Teile), weil sich das in einem Lauf selten aendert."""
    memo = {}

    def settle(var, place):
        layout = variants[var]
        if not layout:
            return []
        used = _used(st['insts'], place)
        hit = tuple(i for i, (_, _, cs) in enumerate(layout) if used & {tuple(c) for c in cs})
        if (var, hit) not in memo:
            memo[(var, hit)] = X.settle(st['cellset'], frame, layout, used, split)
        return memo[(var, hit)]
    return settle


def _metrics(st, place, ref, weights):
    s, d = M.evaluate(st['insts'], place, st['cellset'], detail=True, weights=weights)
    return dict(score=s, weapons_per_s=d['weapons_total'], thrown_per_s=d['thrown'], speed_pct=d['speed'] * 100,
                links=len(d['links']), hands=list(d['hands']),
                moves=sum(1 for k, v in place.items() if v != ref.get(k)))


def _collect(procs, out_q, deadline, stop_event, mp_stop, on_result, on_done=None):
    """Meldungen einer Stufe einsammeln, bis jeder Prozess 'done' gemeldet hat (oder Zeit/Prozesse weg)."""
    done = set()
    while len(done) < len(procs):
        if stop_event is not None and stop_event.is_set():
            mp_stop.set()
        try:
            kind, wid, score, lval, place, iters = out_q.get(timeout=0.2)
        except queue.Empty:
            if time.monotonic() > deadline + 10 or not any(p.is_alive() for p in procs):
                return False
            continue
        if kind == 'error':
            raise RuntimeError(f'Rechenprozess {wid} abgestuerzt:\n{score}')
        if kind == 'warn':
            LOG.warning('Rechenprozess %s: %s', wid, score)
            continue
        on_result(wid, score, lval, place, iters)
        if kind == 'done':
            done.add(wid)
            if on_done is not None:
                on_done(wid, score, lval, place)
    return True


def _shutdown(procs, task_qs):
    for q in task_qs:
        q.put(None)
    for p in procs:
        p.join(timeout=2)
        if p.is_alive():
            p.terminate()


def _stage_plan(stage, n, seed_place, best, finals, st, variants, wg):
    """(Start, Variante, Startart) je Prozess. Grobstufe: alle ab der aktuellen Anordnung (bzw. start), die
    Prozesse aus STRUCT_STARTS mit strukturiertem Start, Varianten reihum. Feinstufen: alle ab dem Bestwert,
    die letzten POOL_ALTS Prozesse ab strukturell verschiedenen Endstaenden der Vorstufe (Methode 2)."""
    if stage == 0:
        builds = dict(STRUCT_STARTS)
        return [(seed_place, w % len(variants), builds.get(w)) for w in range(n)]
    plan = [(best['place'], best['var'], None)] * n
    alts = _pool(best, finals, st, variants, wg) if POOL_ALTS > 0 and n > 2 else []
    for i, a in enumerate(alts):
        plan[n - 1 - i] = (a['place'], a['var'], None)
    return plan


def _pool(best, finals, st, variants, wg):
    """Methode 2: bis zu POOL_ALTS Endstaende der Vorstufe, strukturell verschieden vom Bestwert und
    untereinander, innerhalb POOL_MARGIN (lval). Endauswahl bleibt beim originalen lval (on_result)."""
    def entry(e):
        cs = st['cellset'] | X.cells_of(variants[e['var']])
        return {**e, 'sig': S.signature(st['insts'], e['place'], cs, wg)}
    top = entry(dict(lval=best['lval'], place=best['place'], var=best['var']))
    cands = [entry(e) for e in sorted(finals, key=lambda e: (-e['lval'], e['wid']))
             if e['lval'] >= best['lval'] - POOL_MARGIN]
    return S.select_pool(top, cands, POOL_ALTS, POOL_MARGIN)


def optimize(board, seconds=15, procs=8, callback=None, weights=None, stop_event=None, seed=0, start=None):
    """Beste Anordnung fuer board suchen. weights: Overrides fuer model.make_weights. stop_event: threading.Event.
    seed: Laufnummer, damit Folge-Laeufe (Vertiefung) andere Zufallsfolgen nutzen.
    start: Anordnung eines frueheren Laufs auf demselben Board (place-Dict, ohne Erweiterungen); die Suche
    beginnt dann dort statt bei der aktuellen Anordnung (Vertiefung setzt die schnelle Runde fort).

    Stufen laut STAGES: zuerst alle Prozesse grob ab der aktuellen Anordnung (Starttemperatur je Prozess
    gestaffelt), danach alle Prozesse fein ab dem bis dahin besten Ergebnis.
    Rueckgabe: dict mit place, board (neue Zellen), current/best Kennzahlen, Iterationen, Zeit, cancelled."""
    wg = M.make_weights(weights, coop=M.coop_config(board))
    st = M.load_board(board)
    ref = M.resolve_ambiguous(st['insts'], st['place'], st['cellset'], wg, M.known_rot(board))
    t0 = time.monotonic()
    start0 = {**ref, **{k: None for k in st['banned']}}       # Startloesung ohne ausgeschlossene Waffen
    score0 = M.evaluate(st['insts'], start0, st['cellset'], weights=wg)
    best = dict(score=score0, lval=penal(score0, start0, ref), place=start0)
    seed_place = None
    if start and set(start) == set(start0) and _valid(st['insts'], start, st['cellset']):
        seed_place = {**start, **{k: None for k in st['banned']}}
        s1 = M.evaluate(st['insts'], seed_place, st['cellset'], weights=wg)
        if penal(s1, seed_place, ref) > best['lval']:
            best = dict(score=s1, lval=penal(s1, seed_place, ref), place=seed_place)
    iters, n = {}, max(1, procs)
    coop = M.coop_config(board, st['cols'])
    split, frame = (coop['split_col'] if coop else None), _frame(board, st)
    variants = _variants(board, st, n, seed, frame, split)
    cur_var = [0] * n                                  # Variante je Prozess in der laufenden Stufe
    settle = _settler(st, variants, frame, split)
    best.update(var=0, exp=settle(0, best['place']))   # Startloesung legt die Teile schon an (kostet nichts)
    best['key'] = exp_key(best['lval'], st['cellset'], best['exp'])
    ctx = mp.get_context('spawn')
    out_q, mp_stop = ctx.Queue(), ctx.Event()
    task_qs = [ctx.Queue() for _ in range(n)]
    workers = [ctx.Process(target=_worker, args=(w, board, wg, task_qs[w], out_q, mp_stop), daemon=True) for w in range(n)]
    for p in workers:
        p.start()
    finals = []                                        # Endstaende der laufenden Stufe (fuer den Pool)

    def on_result(wid, score, lval, place, it):
        iters[wid] = it
        exp = settle(cur_var[wid], place)
        key = exp_key(lval, st['cellset'], exp)        # Gleichstand: kompaktere Flaeche
        if key > best['key']:
            best.update(score=score, lval=lval, place=place, var=cur_var[wid], exp=exp, key=key)
        if callback:
            el = time.monotonic() - t0
            callback(dict(elapsed=el, seconds=seconds, pct=min(100.0, el / seconds * 100), best_score=best['score'],
                          best_place=best['place'], best_exp=best['exp'], best_key=best['key'],
                          iterations=sum(iters.values())))

    try:
        for stage, (frac, temps) in enumerate(STAGES):
            if stop_event is not None and stop_event.is_set():
                break
            plan = _stage_plan(stage, n, seed_place, best, finals, st, variants, wg)
            finals.clear()
            for w, q in enumerate(task_qs):
                start, cur_var[w], build = plan[w]
                tw = temps if stage else (temps[0] * COARSE_SCALE[w % len(COARSE_SCALE)], temps[1])
                q.put((start, seconds * frac, 104729 * seed + 7919 * w + stage + 1, tw,
                       variants[cur_var[w]], build))
            if not _collect(workers, out_q, time.monotonic() + seconds * frac, stop_event, mp_stop, on_result,
                            lambda wid, sc, lv, pl: finals.append(dict(wid=wid, lval=lv, place=pl, var=cur_var[wid]))):
                break
    finally:
        _shutdown(workers, task_qs)
    place, layout = best['place'], best['exp']
    st_best = {**st, 'cellset': st['cellset'] | X.cells_of(layout)}
    return dict(place=place, key=best['key'], board=X.apply(M.place_to_board(board, st['insts'], place), layout, board.get('stash') or []), expansion=layout,
                current=_metrics(st, ref, ref, wg), best=_metrics(st_best, place, ref, wg), ref_place=ref,
                iterations=sum(iters.values()),
                elapsed=time.monotonic() - t0, cancelled=bool(stop_event is not None and stop_event.is_set()))
