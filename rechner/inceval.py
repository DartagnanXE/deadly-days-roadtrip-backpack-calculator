"""Inkrementelle Bewertung fuer die Suche: Apply/Undo je Zug statt vollem model.evaluate.

Zustand (flach ueber dem tatsaechlichen Koordinatenbereich des Feldes, Offset = min x/y, negative Koordinaten
wie 'A0' -> y = -1 sind erlaubt):
- Belegung occ[Zelle] = k oder -1 und Rueckindex cover[Zelle] = Quellen mit einer Markierung auf dieser Zelle,
- je Quelle die wirksamen ausgehenden Kanten out[s] = {Ziel: Yoyo-Abstand}, je Ziel die eingehenden inc[t],
- je Ziel die Buff-Summe fold[t] aus den Eingangskanten (Quellen in aufsteigendem k wie model._buffs), auf der
  Quellseite Schild-Zaehler ssrc[s] und markierte Schuhe feet[s] (Sprungfeder),
- gecachte Waffen-DPS wd[k] = (Schluessel aus Krit/Warnlampe, dps, Haende) und Wurf-/Ausloese-Werte od[k] = (crit_all, d).

apply(changes) raeumt die alten Plaetze, setzt die neuen und rechnet nur betroffene Quellen (bewegte und solche
mit Markierung auf geaenderten Zellen) und Ziele mit geaenderten Eingangskanten neu. Jede Aenderung kommt in ein
Journal; undo() spielt es rueckwaerts ab, commit() leert es.

Bitgleichheit mit model.evaluate (Differenztest tests/out/forschung/r2i_diff.py, Unit-Test in
tests/test_optimizer.py): Summen laufen in derselben Reihenfolge und mit denselben Ausdruecken wie im Modell;
sum() bleibt sum() (ab Python 3.12 kompensiert summiert), Schleifen bleiben Schleifen. Direkt genutzt werden
model._apply_link, _mult, _others, _best_hands,
chain_extra und trigger_rate. Einzige Kopie ist die DPS-Formel einer Waffe (_weapon_dps),
weil model._weapons sie nur zusammen mit der Handauswahl liefert; ein Test haelt beide gleich.
Voraussetzung: Die Art einer Verknuepfung haengt nur von den IDs (beim Yoyo zusaetzlich vom Abstand) ab, wie im
heutigen model._apply_link (statische Wirkmatrix eff).
"""
from . import model as M

MAXKEYS = ('razor_n', 'razor_c')    # Buffs, die model._apply_link per max() statt Summe setzt
OTHER_IDS = ('Grenade', 'GlassBottle', 'Molotov', 'LightningShoes', 'HeavyBoots')   # Items mit Wert in _others
SPRINT = 'Sprint (Schuhwerk)'       # Verknuepfungsart Sprungfeder -> Schuh (zaehlt fuer Sprints)
GEO_CAP = 200_000                   # Obergrenze Geometrie-Cache; natuerlich begrenzt durch Items x Drehungen x Zellen
_EMPTY = {}


def weapon_dps(inst, wb, b, WG):
    """DPS und benoetigte Haende einer Waffe mit Buff-Summe b; Formel wie in model._weapons (dort nicht einzeln
    aufrufbar). wb = model.weapon_base(inst.id, inst.r)."""
    dmg = wb['dmg'] * (1 + b['dmg'])
    aps = wb['aps'] * (1 + b['aps'])
    clip = max(1, round(wb['clip'] * (1 + b['clip'])))
    rl = max(0.1, wb['reload'] * max(WG['min_reload_factor'], (1 + b['reload']) * (1 - min(b['yoyo'], 0.9))))
    pel = wb['pellets'] + b['fork']
    dps = dmg * pel * clip * (1 + b['mags']) / ((clip - 1) / aps + max(rl, 1 / aps)) * M._mult(b, WG)
    if inst.id in ('RocketLauncher', 'PizzaLauncher'):
        dps *= WG['explosion_targets']
    need = max(1, int(round(wb["hands"] - b["dumb"])))
    return dps, need


class IncEval:
    """Bewertung einer Anordnung, die Zug fuer Zug nachgefuehrt wird.

    insts: nach k durchnummeriert (insts[k].k == k, wie model.load_board). cellset: nutzbare Zellen (inklusive
    Erweiterung). place: {k: (Drehung, x, y) oder None}. weights: Dict aus model.make_weights (None = Standard).
    Ungueltige Plaetze (Zelle ausserhalb, doppelt belegt) loesen ValueError aus statt still falsch zu rechnen."""

    def __init__(self, insts, cellset, place, weights=None):
        if any(i.k != n for n, i in enumerate(insts)):
            raise ValueError('insts muessen nach k durchnummeriert sein')
        if not cellset:
            raise ValueError('leeres Feld')
        if any(i.id == M.VOID for i in insts):           # Leere haengt am ganzen Rucksack: nur model.evaluate
            raise ValueError('Leere: vollstaendige Bewertung')
        if M.has_deactivation_rule(insts):               # Magnet/Teslaspule koennen abschalten: nur model.evaluate
            raise ValueError('Abschaltregel: vollstaendige Bewertung')
        self.insts, self.n = insts, len(insts)
        self.WG = M.WEIGHTS if weights is None else weights
        coop = self.WG.get('coop')
        self.coop = coop
        self.split = coop['split_col'] if coop else None
        self.cut = bool(coop) and not coop['cross_synergy']
        self._init_grid(cellset)
        self._init_lists()
        self._init_consts()
        self._init_effects()
        n, cells = self.n, self.W * self.H
        self.occ = [-1] * cells
        self.cover = [frozenset()] * cells
        self.pl = [None] * n
        self.out = [_EMPTY] * n
        self.inc = [_EMPTY] * n
        self.fold = [M.new_buffs()] * n          # geteilt, wird nie veraendert (nur ersetzt)
        self.ssrc = [0] * n
        self.feet = [0] * n
        self.wd = [None] * n
        self.od = [None] * n
        self.geo = {}
        self._wlast = {}                         # je Spieler (None = Einzelspieler): (Schluessel, Summe, Haende)
        self._wgc = self.WG                      # Gewichte mit Schatzkisten-Krit (je _score neu, wie model.evaluate)
        self.chain = _EMPTY                      # Zahnrad: Zusatz-Ausloesungen/s je Item (je _score neu)
        self.J, self.S = [], [0.0]
        self.apply([(k, p) for k, p in place.items() if p is not None])
        self.J.clear()

    # ---------- statische Daten ----------
    def _init_grid(self, cellset):
        xs = [x for x, _ in cellset]
        ys = [y for _, y in cellset]
        self.ox, self.oy = min(xs), min(ys)
        self.W, self.H = max(xs) - self.ox + 1, max(ys) - self.oy + 1
        self.inside = bytearray(self.W * self.H)
        for x, y in cellset:
            self.inside[(y - self.oy) * self.W + (x - self.ox)] = 1

    def _init_lists(self):
        """Index-Listen je Item-Art (aufsteigendes k = Reihenfolge von 'on' in model.evaluate)."""
        insts = self.insts

        def ks(f):
            return [i.k for i in insts if f(i)]
        self.amp = [bool(i.sel) for i in insts]
        self.yoyo = [i.id == 'Yoyo' for i in insts]
        self.isw = [M.is_weapon(i.id) for i in insts]
        self.wb = [M.weapon_base(i.id, i.r) if self.isw[i.k] else None for i in insts]
        self.srcside = [i.id in ('ShieldGenerator', 'Spring') for i in insts]
        self.L_weap = ks(lambda i: self.wb[i.k] is not None)
        self.L_other = ks(lambda i: i.id in OTHER_IDS)
        self.L_robot = ks(lambda i: i.id == 'RobotArm')
        self.L_scope = ks(lambda i: i.id == 'Scope')
        self.L_coffee = ks(lambda i: i.id == 'Coffee')
        self.L_roll = ks(lambda i: i.id == 'Rollerblades')
        self.L_walk = ks(lambda i: i.id == 'WalkingShoes')
        self.L_armor = ks(lambda i: i.id in M.ARMOR_FD)
        self.L_shield = ks(lambda i: i.id == 'ShieldGenerator')
        self.L_spring = ks(lambda i: i.id == 'Spring')
        self.L_util = ks(lambda i: M.is_utility(i.id))
        self.L_heal = ks(lambda i: i.id in M.HEAL_IDS)
        self.L_alarm = ks(lambda i: i.id == M.ALARM and i.known)
        self.L_syringe = ks(lambda i: i.id == 'Syringe')
        self.L_chest = ks(lambda i: i.id == M.CHEST)
        self.L_gear = ks(lambda i: i.id == M.GEAR)
        self.L_must = ks(lambda i: i.must)

    def _init_consts(self):
        """Spielwerte je Item (dieselben model.val-Aufrufe wie model.evaluate, nur einmal statt je Bewertung)."""
        v, insts = M.val, self.insts

        def per(keys, fd):
            return {k: v(fd, insts[k].r) for k in keys}
        self.c_robot = per(self.L_robot, 'FD_RobotArm_Hands')
        self.c_scope = per(self.L_scope, 'FD_Scope_CritChance')
        self.c_coffee = per(self.L_coffee, 'FD_Coffee_MoveSpeed')
        self.c_roll = per(self.L_roll + self.L_walk, 'FD_Rollerblades_Movespeed')
        self.c_armor = {k: v(M.ARMOR_FD[insts[k].id], insts[k].r) for k in self.L_armor}
        self.c_smul = per(self.L_shield, 'FD_ShieldGenerator_Multiplicator')
        self.c_sreg = per(self.L_shield, 'FD_ShieldGenerator_RegenTime')
        self.c_spring = per(self.L_spring, 'FD_Spring_DashPerItem')
        self.c_armred = v('FD_PlayerArmorMovementReduction', 'Common')
        self.wx = [[max(cx for cx, _ in cells) for cells, _ in i.orients] for i in insts]   # Breite-1 je Drehung

    def _init_effects(self):
        """Statische Wirkmatrix: eff[s] = Ziele, auf die Quelle s ueberhaupt wirkt (t == s zaehlt im Modell nie)."""
        self.pair = {}
        n = self.n
        self.eff = [frozenset(t for t in range(n) if t != s and self.amp[s]
                              and self._pair(s, t, 2 if self.yoyo[s] else 0)[0]) for s in range(n)]

    # ---------- Geometrie und Paar-Wirkung (Caches) ----------
    def _geo(self, k, p):
        """(Zellindizes, (Markierungs-Zellindex, Markierungsnummer)) von Item k auf Platz p."""
        g = self.geo.get((k, p))
        if g is not None:
            return g
        cells_rel, marks_rel = self.insts[k].orients[p[0]]
        W, H, inside = self.W, self.H, self.inside
        x0, y0 = p[1] - self.ox, p[2] - self.oy
        cells = []
        for cx, cy in cells_rel:
            x, y = cx + x0, cy + y0
            if not (0 <= x < W and 0 <= y < H) or not inside[y * W + x]:
                raise ValueError(f'Item {k} liegt ausserhalb des Feldes: {p}')
            cells.append(y * W + x)
        marks = []
        for mi, (mx, my) in enumerate(marks_rel):        # Markierung ausserhalb trifft nie ein Item: weglassen
            x, y = mx + x0, my + y0
            if 0 <= x < W and 0 <= y < H and inside[y * W + x]:
                marks.append((y * W + x, mi))
        if len(self.geo) >= GEO_CAP:
            self.geo.clear()
        g = self.geo[(k, p)] = (tuple(cells), tuple(marks))
        return g

    def _pair(self, s, t, d):
        """Wirkung Quelle s -> Ziel t bei Yoyo-Abstand d: (Art, ((Buff, Wert), ...), Schild auf der Quellseite)."""
        key = (s, t, d)
        e = self.pair.get(key)
        if e is None:
            b, bs = M.new_buffs(), M.new_buffs()
            kind = M._apply_link(self.insts[s], self.insts[t], b, bs, {(s, t): d} if d else {}, self.WG)
            e = self.pair[key] = (kind, tuple((q, w) for q, w in b.items() if w), bs['shield'])
        return e

    # ---------- Apply / Commit / Undo ----------
    def apply(self, changes):
        """changes: [(k, neuer Platz oder None)]. Setzt den Zustand vorlaeufig um und gibt den neuen Score."""
        self.J.append((self.S, 0, self.S[0]))
        touched = self._clear_old(changes)
        touched.extend(self._set_new(changes))
        sources = {k for k, _ in changes if self.amp[k]}
        cover = self.cover
        for c in touched:
            sources |= cover[c]
        self._refresh(sources)
        self.S[0] = sc = self._score()
        return sc

    def _clear_old(self, changes):
        J, occ, cover, pl = self.J, self.occ, self.cover, self.pl
        touched = []
        for k, _ in changes:
            old = pl[k]
            if old is None:
                continue
            cells, marks = self._geo(k, old)
            for c in cells:
                J.append((occ, c, k))
                occ[c] = -1
            touched.extend(cells)
            for c, _mi in marks:
                J.append((cover, c, cover[c]))
                cover[c] = cover[c] - {k}
        return touched

    def _set_new(self, changes):
        J, occ, cover, pl = self.J, self.occ, self.cover, self.pl
        touched = []
        for k, sp in changes:
            J.append((pl, k, pl[k]))
            pl[k] = sp
            if sp is None:
                continue
            cells, marks = self._geo(k, sp)
            for c in cells:
                if occ[c] != -1:
                    raise ValueError(f'Zelle doppelt belegt ({k} und {occ[c]})')
                J.append((occ, c, -1))
                occ[c] = k
            touched.extend(cells)
            for c, _mi in marks:
                J.append((cover, c, cover[c]))
                cover[c] = cover[c] | {k}
        return touched

    def _refresh(self, sources):
        """Kanten der Quellen neu bestimmen, danach Buff-Summen der Ziele mit geaenderten Eingangskanten."""
        dirty = set()
        for s in sources:
            self._update_out(s, dirty)
        J, fold, wd, od = self.J, self.fold, self.wd, self.od
        for t in dirty:
            J.append((fold, t, fold[t]))
            fold[t] = self._fold(t)
            J.append((wd, t, wd[t]))
            wd[t] = None
            J.append((od, t, od[t]))
            od[t] = None

    def commit(self):
        """Letzten apply() uebernehmen."""
        self.J.clear()

    def undo(self):
        """Letzten apply() zuruecknehmen (Journal rueckwaerts)."""
        J = self.J
        for arr, i, old in reversed(J):
            arr[i] = old
        J.clear()

    @property
    def score(self):
        return self.S[0]

    def _new_out(self, s):
        """Wirksame ausgehende Kanten der Quelle s am aktuellen Platz (Yoyo: groesster Abstand je Ziel)."""
        new = {}
        p = self.pl[s]
        if p is None:
            return new
        occ, effs = self.occ, self.eff[s]
        if self.yoyo[s]:
            for c, mi in self._geo(s, p)[1]:
                t = occ[c]
                if t in effs and (mi + 1) * 2 > new.get(t, -1):
                    new[t] = (mi + 1) * 2
        else:
            for c, _mi in self._geo(s, p)[1]:
                t = occ[c]
                if t in effs:
                    new[t] = 0
        if self.cut and new:                             # Koop ohne Synergien ueber die Grenze
            me = self._side(s)
            new = {t: d for t, d in new.items() if self._side(t) == me}
        return new

    def _update_out(self, s, dirty):
        new, old = self._new_out(s), self.out[s]
        if new == old:
            return
        J, inc = self.J, self.inc
        J.append((self.out, s, old))
        self.out[s] = new
        for t in old.keys() | new.keys():
            d = new.get(t)
            if old.get(t) == d:
                continue
            nd = dict(inc[t])
            if d is None:
                del nd[s]
            else:
                nd[s] = d
            J.append((inc, t, inc[t]))
            inc[t] = nd
            dirty.add(t)
        if self.srcside[s]:
            J.append((self.ssrc, s, self.ssrc[s]))
            J.append((self.feet, s, self.feet[s]))
            self.ssrc[s] = sum(self._pair(s, t, d)[2] for t, d in new.items())
            self.feet[s] = sum(1 for t, d in new.items() if self._pair(s, t, d)[0] == SPRINT)

    def _fold(self, t):
        """Buff-Summe des Ziels: Quellen in aufsteigendem k (= Reihenfolge von model._buffs)."""
        b = M.new_buffs()
        inc = self.inc[t]
        for s in sorted(inc):
            for q, w in self._pair(s, t, inc[s])[1]:
                if q in MAXKEYS:
                    b[q] = max(b[q], w)
                else:
                    b[q] += w
        return b

    # ---------- Ableitungen (wie model.evaluate) ----------
    def _eff(self, k, crit_all, lamp=(0.0, 0.0)):
        """Buff-Vektor von Item k wie B[k] in model.evaluate (Eingang + Quellseite + Scope-Krit und Warnlampe fuer
        Waffen)."""
        b = dict(self.fold[k])
        b['shield'] += self.ssrc[k]
        if k in self.chain:
            b['chain'] = self.chain[k]
        if self.isw[k]:
            b['crit'] += crit_all
            b['dmg'] += lamp[0]
            b['aps'] += lamp[1]
        return b

    def _lamp(self, side=None):
        """Bonus der platzierten Warnlampen (je Spieler) wie in model._hands_and_weapons."""
        if not self.L_alarm:
            return 0.0, 0.0
        return M.alarm_bonus([self.insts[k] for k in self.L_alarm
                              if self.pl[k] is not None and (side is None or self._side(k) == side)], self.WG)

    def _side(self, k):
        """Koop: Spieler (0/1) des platzierten Items k nach seiner linken Kante (wie model.coop_side)."""
        return 0 if self.pl[k][1] < self.split else 1

    def _straddle(self):
        """Koop: Zahl der platzierten Items ueber der Grenze."""
        n, split = 0, self.split
        for k, p in enumerate(self.pl):
            if p is not None and p[1] < split <= p[1] + self.wx[k][p[0]]:
                n += 1
        return n

    def _crit_all(self, side=None):
        WG, pl, crit_all = self.WG, self.pl, 0.0
        for k in self.L_scope:
            if pl[k] is not None and (side is None or self._side(k) == side):
                rate = self.fold[k]['gem'] * WG['xp_pickups_per_s'] + self.chain.get(k, 0)
                crit_all += self.c_scope[k] * min(1.0, rate / (1 / 1.5)) * min(1.0, 1.0 / 1.5 * 1.5)
        return crit_all

    def _weapons(self, crit_all, hands_avail, side=None):
        """(Summe der ausgeruesteten DPS, benoetigte Haende aller Waffen) wie model._weapons; side: nur Spieler."""
        pl, wd, J, weap = self.pl, self.wd, self.J, []
        lamp = self._lamp(side)
        for k in self.L_weap:
            if pl[k] is None or (side is not None and self._side(k) != side):
                continue
            r, key = wd[k], (crit_all, self._wgc['crit_mult'], lamp)
            if r is None or r[0] != key:
                r = (key, *weapon_dps(self.insts[k], self.wb[k], self._eff(k, crit_all, lamp), self._wgc))
                J.append((wd, k, wd[k]))
                wd[k] = r
            weap.append((r[1], r[2], k))
        weap.sort(reverse=True)
        key = (int(hands_avail + 1e-9), weap)
        last = self._wlast.get(side)
        if last is not None and last[0] == key:        # reine Funktion der Eingabe: kein Journal noetig
            return last[1], last[2]
        chosen = M._best_hands(weap, key[0])
        total, need_all = 0.0, 0
        for dps, need, k in weap:
            need_all += need
            if k in chosen:
                total += dps
        self._wlast[side] = (key, total, need_all, chosen)
        return total, need_all

    def _others(self, crit_all, crits=None):
        """Werte der Wurf- und Ausloese-Items ungleich 0, in k-Reihenfolge (wie model._others).
        crits: Koop-Krit je Spieler (dann gilt der Krit des Spielers, dem das Item gehoert)."""
        pl, od, J, out = self.pl, self.od, self.J, []
        for k in self.L_other:
            if pl[k] is None:
                continue
            c = crit_all if crits is None else crits[self._side(k)]
            r, cm, ch = od[k], self._wgc['crit_mult'], self.chain.get(k, 0)
            if r is None or r[0][1] != cm or r[0][2] != ch or (self.isw[k] and r[0][0] != c):
                r = ((c, cm, ch), M._others([self.insts[k]], {k: self._eff(k, c)}, self._wgc).get(k, 0))
                J.append((od, k, od[k]))
                od[k] = r
            if r[1]:
                out.append(r[1])
        return out

    def _lifesteal(self):
        """Faktor der Spritze wie model._lifesteal: Ziele = wirksame Kanten der platzierten Spritzen, DPS aus der
        letzten Handauswahl (_wlast je Spieler), Wurfwert aus od (beides in diesem _score frisch berechnet)."""
        pl, out = self.pl, self.out
        targets = {t for s in self.L_syringe if pl[s] is not None for t in out[s]}
        if not targets:
            return 1.0
        wd, od, other = self.wd, self.od, set(self.L_other)
        top = {g: max([wd[k][1] for k in last[3] if wd[k][1] > 0], default=0.0) for g, last in self._wlast.items()}
        hits = []
        for t in targets:
            g = None if not self.coop else self._side(t)
            chosen = self._wlast[g][3]
            dps = wd[t][1] if t in chosen else 0.0
            thrown = od[t][1] if t in other else 0.0
            hits.append((dps, top[g], thrown))
        return M.lifesteal_factor(hits, self.WG)

    def _armor(self):
        """(Panzerung, Schutz) wie model._armor."""
        WG, pl = self.WG, self.pl
        armor = sum([self.c_armor[k] for k in self.L_armor if pl[k] is not None])
        regen = 0.0
        for k in self.L_shield:
            if pl[k] is None or not armor:
                continue
            limit = (self.fold[k]['shield'] + self.ssrc[k]) * self.c_smul[k]
            if limit <= 0:
                continue
            per_min = 60.0 / self.c_sreg[k]
            regen += per_min * min(1.0, min(limit, armor) / max(WG['regen_full_at'], 1e-9))
        return armor, armor + regen * WG['regen_window']

    def _speed_and_protect(self):
        pl = self.pl
        speed = sum([self.c_coffee[k] for k in self.L_coffee if pl[k] is not None])
        speed += sum([self.c_roll[k] * (1 + self.fold[k]['sock']) for k in self.L_roll if pl[k] is not None])
        speed += sum([self.c_roll[k] for k in self.L_walk if pl[k] is not None])
        armor, protect = self._armor()
        if not M.PROTOTYPE_COMPAT:
            speed -= armor * self.c_armred
        return speed, protect

    def _thrown(self, others):
        pl, dashes = self.pl, 0
        for k in self.L_spring:
            if pl[k] is not None:
                dashes += (self.feet[k] // 2) * self.c_spring[k]
        return sum(others) * (1 + 0.1 * min(dashes, 10))

    def _coop_hands(self):
        """Koop: (Waffensumme, Krit je Spieler, [(verfuegbar, benoetigt) je Spieler]) wie model._hands_and_weapons."""
        pl, total, crits, per = self.pl, 0.0, [], []
        for side in (0, 1):
            hands_avail = 2 + sum([self.c_robot[k] for k in self.L_robot if pl[k] is not None and self._side(k) == side])
            crit = self._crit_all(side)
            t, need = self._weapons(crit, hands_avail, side)
            total += t
            crits.append(crit)
            per.append((hands_avail, need))
        return total, crits, per

    def _chests(self):
        """Wirksame Schatzkisten wie model.chest_active: nicht von einer anderen (gleiche Seite bei Koop ohne
        Synergien) markiert. Markierung = Zelle unter einer Markierung der anderen Kiste."""
        pl, occ = self.pl, self.occ
        placed = [k for k in self.L_chest if pl[k] is not None]
        hit = set()
        for s in placed:
            for c, _mi in self._geo(s, pl[s])[1]:
                t = occ[c]
                if t != s and t in placed and (not self.cut or self._side(t) == self._side(s)):
                    hit.add(t)
        return [self.insts[k] for k in placed if k not in hit]

    def _chain(self):
        """Zahnrad-Kettenreaktion wie model._chain: Gruppen aus den wirksamen Kanten (out) der platzierten
        Zahnraeder, eigene Raten aus der Buff-Summe (fold)."""
        pl, out, fold, insts, WG = self.pl, self.out, self.fold, self.insts, self.WG
        marks = [set(out[g]) for g in self.L_gear if pl[g] is not None]
        if not marks:
            return _EMPTY
        return M.chain_extra(marks, lambda k: M.trigger_rate(insts[k], fold[k], WG))

    def _score(self):
        """Score des aktuellen Zustands; Terme und Reihenfolge wie model.evaluate."""
        WG, pl = self.WG, self.pl
        if self.L_gear:
            self.chain = self._chain()
        self._wgc = M._with_crit(WG, M.chest_crit(self._chests(), WG)) if self.L_chest else WG
        if self.coop:
            total, crits, per = self._coop_hands()
            others = self._others(None, crits)
        else:
            hands_avail = 2 + sum([self.c_robot[k] for k in self.L_robot if pl[k] is not None])
            crit_all = self._crit_all()
            total, need_all = self._weapons(crit_all, hands_avail)
            per = [(hands_avail, need_all)]
            others = self._others(crit_all)
        speed, protect = self._speed_and_protect()
        thrown = self._thrown(others)
        util = sum(1 for k in self.L_util if pl[k] is not None)
        heal = sum(1 for k in self.L_heal if pl[k] is not None)
        if M.BALANCED:
            score = total * max(thrown, 1.0) ** WG['w_thrown'] * max(0.05, 1 + speed) ** WG['w_speed']
        else:
            score = total + sum(others)
        score *= (1 + WG.get('w_util', 0.0)) ** util * (1 + WG.get('w_heal', 0.0)) ** heal
        score *= (1 + protect) ** WG.get('w_armor', 0.0)
        lifesteal = self._lifesteal()
        if lifesteal != 1.0:
            score *= lifesteal
        for hands_avail, need_all in per:
            if need_all > hands_avail + 1e-9:
                score *= M.OVER_HANDS ** (need_all - hands_avail)
        if self.coop:
            straddle = self._straddle()
            if straddle:
                score *= M.COOP_STRADDLE ** straddle
        missing = sum(1 for k in self.L_must if pl[k] is None)
        if missing:
            score *= M.MUST_MISS ** missing
        return score

    # ---------- Pruefhilfen (Tests, Differenztest) ----------
    def links(self):
        """Verknuepfungen (Quelle, Ziel, Art), sortiert; vergleichbar mit sorted(detail['links'])."""
        return sorted((s, t, self._pair(s, t, d)[0]) for s in range(self.n) for t, d in self.out[s].items())

    def state_key(self):
        """Vergleichbarer Abzug des Zustands (Undo- und Neuaufbau-Pruefung)."""
        return (list(self.occ), [sorted(c) for c in self.cover], list(self.pl), [dict(o) for o in self.out],
                [dict(i) for i in self.inc], [dict(f) for f in self.fold], list(self.ssrc), list(self.feet), self.S[0])

    def sizes(self):
        return dict(geo=len(self.geo), pair=len(self.pair), grid=self.W * self.H)


class FullEval:
    """Gleiche Schnittstelle wie IncEval, bewertet aber jeden Zustand mit model.evaluate.
    Rueckfall fuer Startanordnungen, die IncEval ablehnt (z. B. Ueberlappung aus der Erkennung)."""

    def __init__(self, insts, cellset, place, weights=None):
        self.insts, self.cellset, self.weights = insts, cellset, weights
        self.place = dict(place)
        self._pending = None
        self.S = [M.evaluate(insts, self.place, cellset, weights=weights)]

    def apply(self, changes):
        new = dict(self.place)
        new.update(changes)
        sc = M.evaluate(self.insts, new, self.cellset, weights=self.weights)
        self._pending = (new, sc)
        return sc

    def commit(self):
        if self._pending is not None:
            self.place, self.S[0] = self._pending
            self._pending = None

    def undo(self):
        self._pending = None

    @property
    def score(self):
        return self.S[0]


def make_evaluator(insts, cellset, place, weights=None):
    """IncEval; lehnt er die Anordnung ab (ValueError), FullEval. Gibt (Bewerter, inkrementell ja/nein)."""
    try:
        return IncEval(insts, cellset, place, weights), True
    except ValueError:
        return FullEval(insts, cellset, place, weights), False
