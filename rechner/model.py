"""Bewertungsmodell fuer das Deadly-Days-Inventar (Logik aus prototyp/optimize.py uebernommen).

Bewertung = Waffen-Schaden/s x Wurf^w_thrown x (1+Tempo)^w_speed. Haende sind harte Grenze.
Eingabe ist ein Board-Dict im Schnittstellen-Format aus DESIGN.md. Die Spieldaten liegen in daten/spiel/; sie werden
beim Spieler aus dessen Spielinstallation ausgelesen (rechner/spieldaten, Start in rechner/spielstart.py)."""
import functools
import json
import os
import re

DATA_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'daten')
GAME_DIR = os.path.join(DATA_DIR, 'spiel')      # aus dem Spiel ausgelesen, nie mitgeliefert
ICON_DIR = os.path.join(GAME_DIR, 'icons')


def _load(name):
    with open(os.path.join(GAME_DIR, name), encoding='utf-8') as f:
        return json.load(f)


ITEMS = {x['id'][9:]: x for x in _load('items.json')}
FD = _load('fd_values.json')
W = _load('weapons.json')
SEL = _load('selectors.json')
DATA = {x['id']: x for x in _load('data.json')}
W_CI = {k.lower(): k for k in W}
ORDER = ['Common', 'Uncommon', 'Rare', 'Epic', 'Super', 'Legendary', 'Mythic', 'Ultimate']
S3_4 = [(0, 0), (1, 0), (2, 0), (0, 1), (1, 1)]  # im Spiel beobachtete Form der 3x2-Items
# Ausnahme: Schatzkiste ist im Spiel ein volles 3x2 (gemessen 11.12.2026, tests/data/sweep_kisten)
FULL_3X2 = frozenset({'TreasureChest'})
# Schatzkiste (DynamicSelectorShape_3x2_AllDirections, fehlt in selectors.json): markiert ihre GANZEN Zeilen und
# Spalten bis zum Rand, in alle vier Richtungen (im Spiel beobachtet: schraffierte Baender ueber den
# ganzen Rucksack; zwei Kisten in gemeinsamer Zeile/Spalte -> beide aus). Markierung hebt nur andere Kisten auf.
CHEST = 'TreasureChest'
CHEST_RAY = 24                                         # > groesstes Feld (Koop 14 breit): reicht bis zum Rand
CHEST_MARKS = ([(x, y) for y in (0, 1) for x in [*range(-CHEST_RAY, 0), *range(3, 3 + CHEST_RAY)]]
               + [(x, y) for x in (0, 1, 2) for y in [*range(-CHEST_RAY, 0), *range(2, 2 + CHEST_RAY)]])
# Magnet (SelectorShape_AllDirections, fehlt in selectors.json, keine 'marks'): ohne Form markierte er im Modell
# nichts, im Spiel schalteten sich zwei benachbarte Magnete ab (live 12.12.2026). Genaue Form NEEDS_REVIEW (wie bei
# der Kiste vermutlich Strahlen bis zum Rand). Vorsichtige Obermenge: Strahlen in alle 8 Richtungen. Unschaedlich,
# denn die Magnet-Markierung wirkt nur auf andere Magnete (schaltet sie ab), auf nichts sonst.
MAGNET_MARKS = [(dx * n, dy * n) for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1))
                for n in range(1, CHEST_RAY + 1)]
# Zahnrad (Gearwheel, Spieltext): loest ein markiertes Item aus, werden alle anderen markierten AUSLOESBAREN Items
# ausgeloest, jedes nur einmal je Kette. Markierung = die beiden diagonalen Eckfelder (items.json/data.json 'marks').
GEAR = 'Gearwheel'
CHAIN = 'Kettenreaktion'                               # Verknuepfungsart Zahnrad -> ausloesbares Item
# Eigene Ausloese-Rate ausloesbarer Items, die das Modell sonst nicht wertet (nur als Quelle einer Kettenreaktion):
# 'Alle X Sekunden' aus den Spieldaten; NEEDS_REVIEW: ob das Intervall im Spiel als Ausloesen zaehlt
TRIGGER_IV = {'ThrowingKnife': 'FD_ThrowingKnife_Interval', 'TeslaCoil': 'FD_TeslaCoil_ShootInterval',
              'Banana_Character': 'FD_Banana_Interval', 'KnabeKola_Character': 'FD_KnabeKola_ThrowInterval',
              'MechanicalEgg_Character': 'FD_MechanicalEgg_Interval', 'EnchantedPumpkin_Character': 'FD_Pumpkin_Interval',
              'Balloon_Character': 'FD_Balloon_Frequency'}
THROW_IV = {'Grenade': 'FD_Grenade_Interval', 'GlassBottle': 'FD_GlassBottle_Interval', 'Molotov': 'FD_Molotov_Interval'}
SPRINT_TRIG = 0.25                                     # Annahme Sprints/s fuer 'Beim Sprinten' (Schwere Stiefel)
SCRAP_MAX = 1_000_000
DEFAULT_COLS, DEFAULT_ROWS = 14, 12

# Modellannahmen (Erwartungswert-Faktoren), Stand der Plan-Seite: Rakete 1,5 Ziele
WEIGHTS = dict(pierce_per=0.10, pierce_cap=0.8, bounce_keep=0.8, bounce_hit=0.7, battery_jump=1.5,
               firework_aoe=1.3, snake_spread=2.0, lighter_eff=0.5, crit_mult=1.5, scope_range=0.05,
               bulletsize_per=0.10, spread_pen=0.04, xp_pickups_per_s=1.0, walk_speed=5.0, min_reload_factor=0.25,
               # Sheriffstern: Nachladedauer -0,5 % je Charakterlevel (Tooltip zeigt den Wert, z. B. 181,5 % = Level
               # 363). Standard Level 100 = 0.5 (Vorgabe 13.12.); in der Oberflaeche als Level einstellbar
               sheriff_reload=0.5,
               # Warnlampe: +1 % Schaden, +0,5 % Angriffstempo je aktuellem GEFAHRENLEVEL (Spieldaten). Standard 50
               # (Spielervorgabe 13.12.); in der Oberflaeche einstellbar
               threat=50.0,
               explosion_targets=1.5, sprint_per_s=0.2, w_thrown=0.5, w_speed=0.5, range_exp=0.35, w_util=0.03,
               # Panzerung: Schutz = Panzerung + Schild-Reparaturen je Kampfminute; Wertung (1+Schutz)^w_armor
               w_armor=0.25, regen_window=1.0, regen_full_at=2.0, w_heal=0.05,
               # Annahmen fuer bisher fehlende Wirkungen (NEEDS_REVIEW, nicht gemessen): Treffer je Gegner fuer Bluten,
               # Anteil treffender Rasierklingen-Kugeln, Tempo-Anteil fuer den Propeller
               nail_hits=3.0, razor_hit=0.25, propeller_speed=0.3,
               # Spritze/Lebensraub (gehoert auf die staerkste Waffe): Faktor (1 + w_lifesteal)
               w_lifesteal=0.5)
ADDITIVE = False
# Nur fuer den Vergleich mit dem Prototyp (Tests): ohne Markierungen aus den Item-Daten und ohne Panzer-Tempo
PROTOTYPE_COMPAT = False
OVER_HANDS = 0.01        # Faktor je fehlender Hand (Waffen im Rucksack brauchen mehr Haende als da sind)
BALANCED = True
# Auf der Seite einstellbar, mit erlaubtem Bereich
TUNABLE = dict(w_thrown=(0.0, 2.0), w_speed=(0.0, 2.0), explosion_targets=(0.0, 10.0), range_exp=(0.0, 2.0),
               w_util=(0.0, 0.2), w_armor=(0.0, 2.0), regen_window=(0.0, 5.0), w_heal=(0.0, 0.5),
               w_lifesteal=(0.0, 2.0), sheriff_reload=(0.0, 5.0), threat=(0.0, 1000.0))
HEAL_IDS = {'HealthKit', 'Bandage', 'BloodBag'}                  # eigenes Gewicht w_heal
ARMOR_FD = {'BodyArmor': 'FD_BodyArmor_Armor', 'HeavyBoots': 'FD_HeavyBoots_Armor', 'SpaceSuite_Character': 'FD_SpaceSuit_Armor'}
# Ueberleben/Nutzen ohne Schadenswert (Heilung, Ruestung, Schuhe, Essen, Schild, Magnet, Guertel): je Item im
# Rucksack Faktor (1 + w_util) -> kommt rein, wenn Platz ist, verdraengt aber keinen deutlichen Schadensgewinn.
# Spritze (Syringe) nicht mehr hier: eigenes Gewicht w_lifesteal (lifesteal_factor).
UTILITY_IDS = {'HealthKit', 'Bandage', 'BloodBag', 'ShieldGenerator', 'Magnet', 'UtilityBelt',
               'TrooperHelmet', 'Socks', 'Rollerblades', 'Coffee', 'Spring'}
# Ohne Schadenswert, bisher ganz ohne Wirkung im Modell (live 12.12.: Verdorbenes Herz angefragt): Ueberleben,
# Wirtschaft, Bewegung. Pauschal als Nutzen (NEEDS_REVIEW: genauer Wert). Mechanik-Items (Plasmahand, Blutige Hand,
# WLAN-Repeater, Handspiegel, Hammer, Boxhandschuh, Gluecksklee) brauchen eigene Regeln, nicht hier.
UTILITY_IDS |= {'RottenHeart', 'Pizza', 'GhostSheet', 'ZombieBloodBag', 'EmptyBloodBag', 'Surfboard',
                'LotteryTicket', 'Radar', 'SmallPresent', 'LongPresent'}
UTILITY_TAGS = {'Armor', 'Footwear', 'Food'}


def is_utility(item_id):
    """Ueberleben/Nutzen (siehe UTILITY_IDS/TAGS); Charakter-Items zaehlen nicht (bleiben ohnehin im Rucksack).
    Panzerung, Schildgenerator und Heilung haben eigene Gewichte (w_armor, w_heal)."""
    if item_id not in ITEMS or is_character(item_id) or item_id in HEAL_IDS or item_id in ARMOR_FD \
            or item_id == 'ShieldGenerator':
        return False
    return item_id in UTILITY_IDS or bool(UTILITY_TAGS & set(ITEMS[item_id]['tags']))


def make_weights(overrides=None, coop=None):
    """Gewichte = Standard + geprueft ueberschriebene einstellbare Werte. Wirft ValueError bei ungueltiger Eingabe.
    coop: Koop-Einstellung aus coop_config (load_board()['coop']); reist unter dem Schluessel 'coop' mit den
    Gewichten zu jeder Bewertung (evaluate, IncEval, Rechenprozesse). None = Einzelspieler (kein Schluessel).
    overrides['scrap']: Schrott-Bestand (ganze Zahl >= 0, None = unbekannt) fuer die Schatzkiste; reist ebenso mit."""
    wg = dict(WEIGHTS)
    for key, value in (overrides or {}).items():
        if key == 'scrap':
            if value is not None and (isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= SCRAP_MAX):
                raise ValueError(f'Schrott muss eine ganze Zahl zwischen 0 und {SCRAP_MAX} sein')
            if value is not None:
                wg['scrap'] = value
            continue
        if key not in TUNABLE:
            raise ValueError(f'Unbekanntes Gewicht: {key}')
        lo, hi = TUNABLE[key]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not lo <= value <= hi:
            raise ValueError(f'Gewicht {key} muss zwischen {lo} und {hi} liegen')
        wg[key] = float(value)
    if coop is not None:
        wg['coop'] = dict(coop)
    return wg


# ---------------- Koop (zwei Rucksaecke in einem Raster) ----------------
# Spiel (tests/out/forschung/koop_spieldaten.md): der 14x12-Rahmen ist im Koop in 7 | 7 Spalten geteilt, Spalten
# < split_col = Spieler 1 (links, blau), sonst Spieler 2 (rechts, gruen). Jeder Spieler hat eigene Haende.
COOP_STRADDLE = 1e-3      # Faktor je Item ueber der Grenze (im Spiel unmoeglich; abwerten statt verbieten wie OVER_HANDS)


def coop_config(board, cols=None):
    """board['coop'] pruefen -> dict(split_col, cross_synergy) oder None (Einzelspieler). ValueError bei Unsinn."""
    raw = (board or {}).get('coop')
    if raw is None or raw is False:
        return None
    if not isinstance(raw, dict):
        raise ValueError('"coop" muss ein Objekt sein')
    cols = _grid_size(board)[0] if cols is None else cols
    split = raw.get('split_col', cols // 2)
    if isinstance(split, bool) or not isinstance(split, int) or not 1 <= split < cols:
        raise ValueError(f'coop.split_col muss zwischen 1 und {cols - 1} liegen')
    cross = raw.get('cross_synergy', True)
    if not isinstance(cross, bool):
        raise ValueError('coop.cross_synergy muss true oder false sein')
    return dict(split_col=split, cross_synergy=cross)


def coop_side(inst, p, split):
    """(Spieler 0/1, liegt ueber der Grenze) fuer Item inst auf Platz p. Spieler nach der linken Kante des Items
    (Zellen sind auf x >= 0 normiert, p[1] ist die linke Kante)."""
    hi = p[1] + max(cx for cx, _ in inst.orients[p[0]][0])
    return (0 if p[1] < split else 1), p[1] < split <= hi


# ---------------- Zellen und Formen ----------------
_CELL_RE = re.compile(r'^([A-Z])(\d{1,2})$')


def parse(c):
    m = _CELL_RE.match(str(c).strip().upper())
    if not m:
        raise ValueError(f'Ungueltige Zelle: {c!r}')
    return (ord(m.group(1)) - 65, int(m.group(2)) - 1)


def name(p):
    return f'{chr(65 + p[0])}{p[1] + 1}'


def norm(cells):
    mx = min(x for x, y in cells)
    my = min(y for x, y in cells)
    return frozenset((x - mx, y - my) for x, y in cells)


def rot(cells, k):
    out = list(cells)
    for _ in range(k % 4):
        out = [(-y, x) for x, y in out]
    return out


def _clamp_rarity(rarity, allowed):
    """Index in allowed fuer eine Seltenheit; ausserhalb wird auf den naechsten Rand begrenzt."""
    if rarity in allowed:
        return allowed.index(rarity)
    ri = ORDER.index(rarity) if rarity in ORDER else 0
    return 0 if ri < ORDER.index(allowed[0]) else len(allowed) - 1


def val(fdname, rarity):
    d = FD[fdname]
    ent = {e['rarity']: e for e in d['entries']}
    if rarity in ent:
        e = ent[rarity]
        return e['value'] if e['type'] == 1 else d['base'] * e['value']
    # niedrigere Stufe ohne Eintrag -> Basis (Basis gilt fuer die Mindestseltenheit)
    best, bi = d['base'], -1
    for r, e in ent.items():
        if r in ORDER and rarity in ORDER and ORDER.index(r) < ORDER.index(rarity) and ORDER.index(r) > bi:
            bi = ORDER.index(r)
            best = e['value'] if e['type'] == 1 else d['base'] * e['value']
    return best


def selector_for(item_id, rarity):
    """Markierungsform inkl. Ueberschreibung je Seltenheit (aus den Item-Daten)."""
    over = {'Drill': ['Up_1x1', 'UpAndLeft_1x1', 'Adjacent_1x1', 'DoubleAdjacent_1x1'],
            'Lighter': ['Up_1x1', 'UpAndLeft_1x1', 'Adjacent_1x1', 'DoubleAdjacent_1x1']}
    if item_id in over:
        idx = _clamp_rarity(rarity, ['Uncommon', 'Rare', 'Epic', 'Super'])
        return SEL['SelectorShape_' + over[item_id][idx]]
    if item_id == 'Fork':
        return SEL['SelectorShape_OnlyDownDouble_1x2' if rarity == 'Super' else 'SelectorShape_OnlyDown_1x2']
    if item_id == 'Dumbell':
        return SEL['SelectorShape_Dumbell_Large' if rarity == 'Mythic' else 'SelectorShape_Dumbell_Small']
    s = ITEMS[item_id]['selector']
    if not s:
        return []
    # Form fehlt in selectors.json (27 Items, gefunden 11.12.2026: u. a. Schildgenerator, Laserpointer, Rollschuhe):
    # dann die Markierungen aus den Item-Daten
    if PROTOTYPE_COMPAT:
        return SEL.get(s, [])
    if item_id == CHEST:
        return CHEST_MARKS
    if item_id == 'Magnet':
        return MAGNET_MARKS
    return SEL.get(s) or [tuple(p) for p in ITEMS[item_id].get('marks') or []]


def shape_for(item_id):
    c = [tuple(p) for p in ITEMS[item_id]['cells']]
    return S3_4 if len(c) == 6 and item_id not in FULL_3X2 else c


TAGS = {k: set(v['tags']) for k, v in ITEMS.items()}
_NO_TAGS = frozenset()
def is_weapon(i): return 'Weapon' in TAGS.get(i, _NO_TAGS)
def is_ranged(i): return 'Ranged' in TAGS.get(i, _NO_TAGS)
def is_thrown(i): return 'Thrown' in TAGS.get(i, _NO_TAGS)
def is_trig(i): return 'Triggerable' in TAGS.get(i, _NO_TAGS)
def is_foot(i): return 'Footwear' in TAGS.get(i, _NO_TAGS)
def is_character(i):
    """Bleibt immer im Rucksack: Startitem der Figur (CharacterItem) oder Faehigkeit (Ability, z. B. Kriegstrommel);
    das Modell bewertet Faehigkeiten nicht, darum darf die Rechnung sie nie aussortieren."""
    t = TAGS.get(i, _NO_TAGS)
    return 'CharacterItem' in t or 'Ability' in t


def weapon_class(i):
    """'nah' (Melee), 'fern' (Ranged) oder None (keine Waffe/ohne Einordnung)."""
    t = TAGS.get(i, _NO_TAGS)
    if 'Weapon' not in t and 'ProxyWeapon_Melee' not in t:
        return None
    if 'Ranged' in t:
        return 'fern'
    if 'Melee' in t or 'ProxyWeapon_Melee' in t:
        return 'nah'
    return None


def is_buff(item_id):
    """Verstaerker: Item mit Markierung, das Waffen bzw. Wurf-Items verstaerkt (Laserpointer, Jo-Jo, Wuerfel, ...).
    Sie werden gesammelt und aufgewertet, nicht verkauft."""
    it = ITEMS.get(item_id) or {}
    return bool(it.get('selector')) and not is_weapon(item_id) and not is_character(item_id) \
        and not is_expansion(item_id)


def buff_class(item_id):
    """'nah' / 'fern', wenn der Verstaerker laut Beschreibung nur eine Waffenart verstaerkt (Boxhandschuh: nur
    NAHKAMPFWAFFEN), sonst None."""
    d = desc_at(item_id, ((ITEMS.get(item_id) or {}).get('ladder') or ['Common'])[0]).upper()
    melee, ranged = 'NAHKAMPF' in d, 'FERNKAMPF' in d
    return 'nah' if melee and not ranged else 'fern' if ranged and not melee else None


def is_banned(i, board):
    """Wird nie eingeplant und verkauft: Waffe der ausgeschlossenen Art (board['only'] = 'nah' oder 'fern' ist die
    ERLAUBTE Art), Verstaerker nur fuer die ausgeschlossene Art (Boxhandschuh bei 'fern') oder vom Spieler abgewaehltes
    Item (board['excluded'], Zielwaffen sind dort schon herausgenommen)."""
    board = board or {}
    if i in (board.get('excluded') or ()):
        return True
    keep = board.get('only')
    if keep not in ('nah', 'fern'):
        return False
    if weapon_class(i) not in (None, keep):
        return True
    return is_buff(i) and buff_class(i) not in (None, keep)


class Inst:
    """Ein Item auf dem Feld. fixed_cells: unbekanntes Item, bleibt an seinem Platz und zaehlt 0."""

    def __init__(self, k, item_id, rarity, fixed_cells=None):
        self.must = False                   # Die Leere: muss im Rucksack liegen (Spieler-Auswahl)
        self.k, self.id, self.r = k, item_id, rarity
        self.known = fixed_cells is None
        if not self.known:
            self.shape = sorted(norm(fixed_cells))
            self.sel, self.orients = [], [(self.shape, [])]
            return
        self.shape = shape_for(item_id)
        self.sel = [tuple(p) for p in selector_for(item_id, rarity)]
        self.orients = []
        seen = set()
        for rr in range(4):
            sc = rot(self.shape, rr)
            mx = min(x for x, y in sc)
            my = min(y for x, y in sc)
            cells = [(x - mx, y - my) for x, y in sc]
            marks = [(x - mx, y - my) for x, y in rot(self.sel, rr)]
            key = (frozenset(cells), frozenset(marks))
            if key in seen:
                continue
            seen.add(key)
            self.orients.append((cells, marks))


def weapon_base(i, r):
    w = W.get(i) or W.get(W_CI.get(i.lower(), ''))
    if w is None or not isinstance(w.get('5'), str) or w['5'] not in FD:
        return None
    dmg = val(w['5'], r)
    aps = w.get('2') or 1.0
    clip = w.get('15') or 1
    reload = w.get('16') or 1.5
    pellets = w.get('20') or 1
    return dict(dmg=dmg, aps=aps, clip=clip, reload=reload, pellets=pellets, hands=ITEMS[i]['hands'] or 1)


# ---------------- Bewertung ----------------
def _occupancy(insts, place):
    occ = {}
    for inst in insts:
        p = place.get(inst.k)
        if p is None:
            continue
        cells, _ = inst.orients[p[0]]
        for cx, cy in cells:
            occ[(cx + p[1], cy + p[2])] = inst.k
    return occ


def _marked(insts, place, occ):
    marked = {inst.k: set() for inst in insts}  # wer markiert wen (Quelle -> Ziele)
    yoyo_dist = {}
    for inst in insts:
        p = place.get(inst.k)
        if p is None or not inst.sel:
            continue
        _, marks = inst.orients[p[0]]
        for mi, (mx, my) in enumerate(marks):
            t = occ.get((mx + p[1], my + p[2]))
            if t is not None and t != inst.k:
                marked[inst.k].add(t)
                if inst.id == 'Yoyo':
                    yoyo_dist[(inst.k, t)] = max(yoyo_dist.get((inst.k, t), 0), (mi + 1) * 2)
    return marked, yoyo_dist


def _apply_link(s, T, b, bs, yoyo_dist, WG):
    """Wirkung von Quelle s auf Ziel T in die Buff-Summe b eintragen; gibt die Art der Verknuepfung zurueck."""
    sid, r, t = s.id, s.r, T.k
    if sid == 'BalloonPump' and is_weapon(T.id):
        b['dmg'] += val('FD_BalloonPump_Damage', r)
        b['bsize'] += val('FD_BalloonPump_BulletSize', r)
        return 'Schaden'
    if sid == 'Dart' and is_weapon(T.id):
        b['aps'] += val('FD_Dart_Firerate', r)
        return 'Angriffstempo'
    if sid == 'Magazines' and is_ranged(T.id):
        v = val('FD_Magazines_Firerate', r)
        b['aps'] += v
        b['reload'] += v
        b['clip'] += val('FD_Magazines_ClipSize', r)
        return 'Tempo+Magazin'
    if sid == 'TrooperHelmet' and is_ranged(T.id):
        b['aps'] += val('FD_TrooperHelmet_FireRate', r)
        b['spread'] += val('FD_TrooperHelmet_Spread', r)
        return 'Angriffstempo'
    if sid == 'Yoyo' and is_ranged(T.id):
        b['yoyo'] += val('FD_Yoyo_ReloadDuration', r) * yoyo_dist.get((s.k, t), 2)
        return 'Nachladen'
    if sid == 'Fork' and is_ranged(T.id):
        b['fork'] += val('FD_Fork_BulletAmount', r)
        return '+Kugel'
    if sid == 'Drill' and is_ranged(T.id):
        b['pierce'] += val('FD_Drill_Piercing', r)
        return 'Durchschlag'
    if sid == 'RubberBall' and is_ranged(T.id):
        b['bounce'] += val('FD_RubberBall_Bounces', r)
        return 'Abpraller'
    hits_any = is_weapon(T.id) or is_thrown(T.id)
    if sid == 'Battery' and hits_any:
        b['batt'] += val('FD_Battery_SpawnChance', r) * val('FD_Battery_Damage', r)
        return 'Blitz'
    if sid == 'Firework' and hits_any:
        b['fire'] += val('FD_Firework_SpawnChance', r) * val('FD_Firework_Damage', r)
        return 'Explosion'
    if sid == 'Rat' and hits_any:
        b['rat'] += val('FD_Rat_Stack_Factor', r)
        return 'Gift'
    if sid == 'Snake' and hits_any:
        b['snake'] += val('FD_Snake_SpawnChance', r) * val('FD_Snake_Stack_Factor', r)
        return 'Gift (Fläche)'
    if sid == 'Lighter' and hits_any:
        b['light'] += val('FD_Lighter_Damage', r)
        return 'Brand'
    if sid == 'Laserpointer' and hits_any:
        b['crit'] += val('FD_Laserpointer_CritChance', r)
        return 'Krit'
    if sid == 'Dynamite' and hits_any:
        b['fire'] += val('FD_Firework_SpawnChance', r) * val('FD_Firework_Damage', r)
        return 'Explosion'
    if sid == 'Uranium' and hits_any:
        b['fire'] += val('FD_Uranium_NukeChance', r) * val('FD_Uranium_NukeDamage', r)
        return 'Atomexplosion'
    if sid == 'Nail' and hits_any:
        b['nail'] += val('FD_Nail_Stack_Factor', r)
        return 'Bluten'
    if sid == 'Razorblade' and hits_any:
        b['razor'] += val('FD_Razorblade_BulletAmount', r) * 1.5
        b['razor_n'] = max(b['razor_n'], val('FD_Razorblade_Chance_Normal', r))
        b['razor_c'] = max(b['razor_c'], val('FD_Razorblade_Chance_Critical', r))
        return 'Klingen'
    if sid == 'Propeller' and is_weapon(T.id):
        b['aps'] += val('FD_Propeller_Flat_AttackSpeed', r) + val('FD_Propeller_Percentage', r) * WG['propeller_speed']
        return 'Angriffstempo'
    if sid == 'RubberBand' and is_thrown(T.id):
        b['tdmg'] += val('FD_RubberBand_Range', r)
        b['tdelay'] += val('FD_RubberBand_DelayReduction', r)
        return 'Wurf+'
    if sid == 'WalkingShoes' and is_trig(T.id):
        b['gem'] += WG['walk_speed'] / val('FD_WalkingShoes_DistanceForTrigger', r) / WG['xp_pickups_per_s']
        return 'Auslösen beim Laufen'
    if sid == 'ShieldGenerator' and T.id in ARMOR_FD:
        bs['shield'] += 1
        return 'Schild'
    if sid == 'Dice' and hits_any:
        b['crit'] += val('FD_Dice_CritChance', r)
        return 'Krit'
    if sid == 'Scope' and hits_any:
        b['scope'] += val('FD_Scope_Range', r)
        return 'Reichweite'
    if sid == 'Dumbell' and is_weapon(T.id):
        b['dumb'] += 1
        return '-1 Hand'
    if sid == 'Rollerblades' and is_trig(T.id):
        b['gem'] += WG['sprint_per_s'] / WG['xp_pickups_per_s']
        return 'Auslösen beim Sprint'
    if sid == 'Gem' and is_trig(T.id):
        b['gem'] += val('FD_Gem_TriggerChance', r)
        return 'Auslösen'
    if sid == 'Socks' and is_foot(T.id) and T.id != 'Socks':
        b['sock'] += val('FD_Socks', r)
        return 'Schuh-Schaden'
    if sid == 'Syringe' and hits_any:
        b['lifesteal'] += 1
        return 'Lebensraub'
    if sid == 'Spring' and is_foot(T.id):
        bs['sock'] += 0
        return 'Sprint (Schuhwerk)'
    if sid == 'SherrifStar_Character' and is_ranged(T.id):
        # Spieltext: Nachladedauer -0,5 % je Charakterlevel (WG['sheriff_reload'], vorher fest 5 %) und beim Nachladen
        # 6 Nachladekugeln mit je 1/6 des Magazin-Schadens = ein volles Magazin zusaetzlich je Nachladen (fehlte,
        # Spielerhinweis 13.12.). Kugelgroessen-Anteil (1/6) nicht gewertet.
        b['reload'] -= WG.get('sheriff_reload', 0.5)
        b['mags'] += 1
        return 'Nachladen + Nachladekugeln'
    if sid == 'RippedEye' and is_weapon(T.id):
        b['crit'] += val('FD_RippedEye_CritChance', r)
        b['scope'] += val('FD_RippedEye_Range', r)              # -75 % Reichweite
        return 'Krit 100 %'
    if sid == VOID and hits_any:
        b['void_h'] += val('FD_Void_DamageForEmptyHands', r)
        b['void_s'] += val('FD_Void_DamageForEmptySlots', r)
        return 'Leere'
    if sid == GEAR and is_trig(T.id):
        return CHAIN                                    # Wirkung erst ueber die Gruppe (chain_extra)
    return None


BUFF_KEYS = ('dmg', 'aps', 'clip', 'reload', 'yoyo', 'fork', 'pierce', 'bounce', 'batt', 'fire', 'rat', 'snake', 'light',
             'crit', 'scope', 'bsize', 'spread', 'dumb', 'gem', 'sock', 'nail', 'razor', 'razor_n', 'razor_c', 'tdmg',
             'tdelay', 'shield', 'lifesteal', 'chain', 'void_h', 'void_s', 'mags')


def new_buffs():
    """Leere Verstaerker-Summe je Item (alle Schluessel, die _mult/_weapons/_others lesen)."""
    return dict.fromkeys(BUFF_KEYS, 0)


def _buffs(insts, on, marked, yoyo_dist, WG):
    by = {i.k: i for i in insts}
    B = {i.k: new_buffs() for i in insts}
    links = []
    for s in on:
        for t in marked[s.k]:
            ok = _apply_link(s, by[t], B[t], B[s.k], yoyo_dist, WG)
            if ok:
                links.append((s.k, t, ok))
    return B, links


def trigger_rate(i, b, WG):
    """Eigene Ausloesungen je Sekunde ohne Kettenreaktion: Wurf-Intervall, Laufen/Sprint, dazu Gem/Schuhe/
    Rollschuhe (b['gem']). Ausloesbare Items ohne eigene Rate (Fernrohr, Armbrust) nur ueber b['gem']."""
    gem = b['gem'] * WG['xp_pickups_per_s']
    if i.id in THROW_IV:
        return 1 / (val(THROW_IV[i.id], i.r) * max(0.1, 1 - b['tdelay'])) + gem
    if i.id == 'LightningShoes':
        return WG['walk_speed'] / val('FD_LightningShoes_DistanceForTrigger_', i.r) + gem
    if i.id in ('HeavyBoots', 'FireShoes'):
        return SPRINT_TRIG + gem
    if i.id in TRIGGER_IV:
        return 1 / val(TRIGGER_IV[i.id], i.r) + gem
    return gem


def chain_extra(gear_marks, rate_of):
    """Kettenreaktion der Zahnraeder. gear_marks: je Zahnrad die markierten ausloesbaren Items (k); Gruppen mit
    gemeinsamen Items werden vereinigt (die Kette laeuft ueber sie weiter). Ein Zahnrad mit weniger als zwei
    solchen Items wirkt nicht. rate_of(k): eigene Rate (trigger_rate). Rueckgabe {k: Summe der Raten aller anderen
    Gruppenmitglieder in aufsteigendem k} - jedes Mitglied loest einmal je Ausloesung eines anderen aus.
    IncEval ruft dieselbe Funktion (Bitgleichheit)."""
    groups = []
    for g in gear_marks:
        if len(g) < 2:
            continue
        merged, rest = set(g), []
        for h in groups:
            if h & merged:
                merged |= h
            else:
                rest.append(h)
        groups = rest + [merged]
    extra = {}
    for g in groups:
        ks = sorted(g)
        rates = [rate_of(k) for k in ks]
        for k in ks:
            extra[k] = sum(r for j, r in zip(ks, rates) if j != k)
    return extra


def _chain(on, B, links, WG):
    """Kettenreaktion in B eintragen (B[k]['chain'] = zusaetzliche Ausloesungen/s); Rueckgabe {k: Zusatzrate}."""
    gear_marks = [{t for a, t, w in links if a == s.k and w == CHAIN} for s in on if s.id == GEAR]
    if not gear_marks:
        return {}
    by = {i.k: i for i in on}
    extra = chain_extra(gear_marks, lambda k: trigger_rate(by[k], B[k], WG))
    for k, v in extra.items():
        B[k]['chain'] = v
    return extra


def _mult(b, WG):
    # Treffer-Faktoren (mehr Treffer) und Krit multiplizieren; Zusatztreffer (Blitz, Feuerwerk, Gift, Brand) addieren sich
    hits = 1 + min(WG['pierce_per'] * b['pierce'], WG['pierce_cap'])
    hits *= 1 + sum(WG['bounce_keep'] ** j * WG['bounce_hit'] for j in range(1, int(b['bounce']) + 1))
    # Krit x1,5; Chance ueber 100 % gibt weitere Krit-Stufen, je Stufe der Bonus erneut -> linear, ohne Deckel
    # (deadlydaysroadtrip.unpacked.wiki/topics/combat, abgerufen 12.12.2026)
    crit = 1 + b['crit'] * (WG['crit_mult'] - 1)
    procs = 1 + b['batt'] * WG['battery_jump'] + b['fire'] * WG['firework_aoe'] + b['rat'] + b['snake'] * WG['snake_spread'] + b['light'] * WG['lighter_eff']
    if b['nail']:                                       # Bluten: +3 % erlittener Schaden je Steigerung, max. 75
        procs += min(0.03 * b['nail'] * WG['nail_hits'], 2.25)
    if b['razor']:                                      # Rasierklinge: Chance (Krit hebt sie) x Kugeln x 150 %
        ch = b['razor_n'] + min(b['crit'], 1.0) * (b['razor_c'] - b['razor_n'])
        procs += ch * b['razor'] * WG['razor_hit']
    # Reichweite: frueher angreifen = mehr Zeit auf jedem Gegner (abnehmender Nutzen)
    # Reichweite: nur mehr Reichweite bringt etwas (frueher treffen); weniger Reichweite kostet keinen Schaden
    # (Schadensformel ohne Reichweite, Wiki combat) - Ausgerissenes Auge -75 % zaehlt daher nicht dagegen
    misc = (1 + max(0.0, b['scope'])) ** WG['range_exp'] * (1 + WG['bulletsize_per'] * b['bsize'] - WG['spread_pen'] * b['spread'])
    if ADDITIVE:
        return 1 + (hits - 1) + (crit - 1) + (procs - 1) + (misc - 1)
    return hits * crit * procs * misc


def _weapons(on, B, hands_avail, WG):
    """Haende pruefen (staerkste Waffe zuerst ausruesten). Gibt (Summe, ausgeruestet, benutzte Haende) zurueck."""
    weap = []
    for i in on:
        if not is_weapon(i.id):
            continue
        wb = weapon_base(i.id, i.r)
        if wb is None:
            continue  # Waffe ohne Kampfdaten: zaehlt 0
        b = B[i.k]
        dmg = wb['dmg'] * (1 + b['dmg'])
        aps = wb['aps'] * (1 + b['aps'])
        clip = max(1, round(wb['clip'] * (1 + b['clip'])))
        rl = max(0.1, wb['reload'] * max(WG['min_reload_factor'], (1 + b['reload']) * (1 - min(b['yoyo'], 0.9))))
        pel = wb['pellets'] + b['fork']
        dps = dmg * pel * clip * (1 + b['mags']) / ((clip - 1) / aps + max(rl, 1 / aps)) * _mult(b, WG)
        if i.id in ('RocketLauncher', 'PizzaLauncher'):
            dps *= WG['explosion_targets']
        need = max(1, int(round(wb["hands"] - b["dumb"])))
        weap.append((dps, need, i.k))
    weap.sort(reverse=True)
    chosen = _best_hands(weap, int(hands_avail + 1e-9))
    used, total, equipped = 0, 0.0, {}
    for dps, need, k in weap:
        if k in chosen:
            used += need
            total += dps
            equipped[k] = (dps, need)
        else:
            equipped[k] = (0.0, need)
    return total, equipped, used


def _best_hands(weap, cap):
    """Beste Waffenauswahl fuer die Haende (exakter Rucksack ueber die Handzahl).
    Wichtig mit Hanteln: zwei einhaendige koennen mehr bringen als die staerkste zweihaendige."""
    best = [(0.0, frozenset())] * (cap + 1)
    for dps, need, k in weap:
        for h in range(cap, need - 1, -1):
            cand = best[h - need][0] + dps
            if cand > best[h][0] + 1e-9:
                best[h] = (cand, best[h - need][1] | {k})
    return max(best, key=lambda x: x[0])[1]


def _others(on, B, WG):
    """Wurf- und Ausloese-Items."""
    other = {}
    for i in on:
        b = B[i.k]
        d = 0.0
        if i.id in THROW_IV:
            dm = val({'Grenade': 'FD_Grenade_Damage', 'GlassBottle': 'FD_GlassBottle_Damage', 'Molotov': 'FD_Molotov_Damage'}[i.id], i.r)
            if i.id == 'Molotov':
                dm += val('FD_Molotov_Burn_Damage', i.r)
            rate = trigger_rate(i, b, WG) + b['chain']
            d = dm * (1 + b['tdmg']) * rate * _mult(b, WG)
        elif i.id == 'LightningShoes':
            rate = trigger_rate(i, b, WG) + b['chain']
            d = val('FD_LightningShoes_Damage', i.r) * 2 * rate * (1 + b['sock'])
        elif i.id == 'HeavyBoots':
            d = val('FD_HeavyBoots_Damage', i.r) * (trigger_rate(i, b, WG) + b['chain']) * (1 + b['sock'])
        if d:
            other[i.k] = d
    return other


def _coop_sides(on, place, coop):
    """Koop: Spieler je Item (k -> 0/1) und Zahl der Items ueber der Grenze. Ohne Koop (None, 0)."""
    if not coop:
        return None, 0
    side, straddle = {}, 0
    for i in on:
        pl, over = coop_side(i, place[i.k], coop['split_col'])
        side[i.k] = pl
        straddle += over
    return side, straddle


def _cut_cross(marked, side):
    """cross_synergy=False: Markierungen nur innerhalb des eigenen Rucksacks."""
    return {s: {t for t in ts if side[t] == side[s]} for s, ts in marked.items()}


MAGNET, TESLA = 'Magnet', 'TeslaCoil'


def deactivated(on, marked) -> set:
    """Vom Spiel abgeschaltete Items (Spieltexte; live 12.12.: Plan legte zwei Magnete nebeneinander, das Spiel
    graute beide aus):
      Magnet       verliert seine Wirkung, wenn ein anderer Magnet ihn markiert
      Teslaspule   wird deaktiviert, wenn sie eine ungerade Anzahl Items markiert
    (Schatzkiste: chest_active.) Abgeschaltete Items geben keine Verstaerkung und keinen Nutzen."""
    mags = [i for i in on if i.id == MAGNET]
    dead = {i.k for i in mags if any(i.k in marked[s.k] for s in mags if s.k != i.k)}
    dead |= {i.k for i in on if i.id == TESLA and len(marked[i.k]) % 2 == 1}
    return dead


def has_deactivation_rule(insts) -> bool:
    """Kommen Items mit Abschaltregel vor (mehrere Magnete, eine Teslaspule)? Dann rechnet nur model.evaluate."""
    return sum(1 for i in insts if i.id == MAGNET) >= 2 or any(i.id == TESLA for i in insts)


ALARM = 'Alarm'


def alarm_bonus(lamps, WG):
    """Warnlampe(n) im Rucksack: (Schaden, Angriffstempo) zusaetzlich fuer alle Waffen des Spielers, wie andere
    Prozent-Boni addiert. Keine Markierungsform in den Spieldaten -> wirkt ohne Markierung (NEEDS_REVIEW: ob auch
    Wurf-Items zaehlen; hier nicht gewertet). IncEval ruft dieselbe Funktion (Bitgleichheit)."""
    if not lamps:
        return 0.0, 0.0
    level = WG.get('threat', 0.0)
    return (sum(val('FD_Alarm_Damage', i.r) * level for i in lamps),
            sum(val('FD_Alarm_AttackSpeed', i.r) * level for i in lamps))


def chest_active(on, marked):
    """Wirksame Schatzkisten (k-Reihenfolge): nicht von einer anderen Schatzkiste markiert (Spieltext)."""
    chests = [i for i in on if i.id == CHEST]
    return [i for i in chests if not any(i.k in marked[s.k] for s in chests if s.k != i.k)]


def chest_crit(active, WG):
    """Zuschlag auf den Krit-Schaden-Multiplikator aller Waffen: je Kiste val(FD_TreasureChest_CritMult) x Schrott.
    Schrott unbekannt (kein WG['scrap']) -> 0. IncEval ruft dieselbe Funktion (Bitgleichheit)."""
    scrap = WG.get('scrap')
    if not active or not scrap:
        return 0.0
    return sum(val('FD_TreasureChest_CritMult', i.r) * scrap for i in active)


def _with_crit(WG, bonus):
    """Gewichte mit erhoehtem Krit-Schaden (neues Dict, WG bleibt unveraendert)."""
    return {**WG, 'crit_mult': WG['crit_mult'] + bonus} if bonus else WG


def _hands_and_weapons(on, B, side, WG):
    """Je Spieler (ohne Koop: einer) Haende = 2 + Roboterarme, Scope-Krit auf die eigenen Waffen, beste Waffenwahl.
    Gibt (Waffensumme, equipped, benutzt, verfuegbar, [(benutzt, verfuegbar, benoetigt) je Spieler])."""
    groups = [on] if side is None else [[i for i in on if side[i.k] == p] for p in (0, 1)]
    total, equipped, used, avail, per = 0.0, {}, 0, 0, []
    for grp in groups:
        hands_avail = 2 + sum(val('FD_RobotArm_Hands', i.r) for i in grp if i.id == 'RobotArm')
        crit_all = 0.0
        for i in grp:
            if i.id == 'Scope':
                rate = B[i.k]['gem'] * WG['xp_pickups_per_s'] + B[i.k]['chain']
                crit_all += val('FD_Scope_CritChance', i.r) * min(1.0, rate / (1 / 1.5)) * min(1.0, 1.0 / 1.5 * 1.5)
        lamp_dmg, lamp_aps = alarm_bonus([i for i in grp if i.id == ALARM and i.known], WG)
        for i in grp:
            if is_weapon(i.id):
                B[i.k]['crit'] += crit_all
                B[i.k]['dmg'] += lamp_dmg
                B[i.k]['aps'] += lamp_aps
        t, eq, u = _weapons(grp, B, hands_avail, WG)
        total += t
        equipped.update(eq)
        used += u
        avail += hands_avail
        per.append((u, hands_avail, sum(n for _, n in eq.values())))
    return total, equipped, used, avail, per


VOID = 'Void'


@functools.lru_cache(maxsize=None)
def has_model_effect(item_id: str) -> bool:
    """Rechnet das Modell mit diesem Item? Waffen mit Kampfdaten, Wurf/Ausloeser, Panzerung, Heilung, Nutzen,
    Sonder-Items und jede Quelle, die laut _apply_link auf irgendein Ziel wirkt. Sonst zaehlt es 0 und der Optimierer
    wuerde es ausraeumen (live 12.12.2026: Ausgerissenes Auge)."""
    if item_id not in ITEMS:
        return False
    r = ITEMS[item_id]['rarity_min'] or 'Common'
    if is_weapon(item_id) and weapon_base(item_id, r) is not None:
        return True                                      # Waffe ohne Kampfdaten (z. B. Pizza, Orbiter): weiter pruefen
    if (item_id in THROW_IV or item_id in TRIGGER_IV or item_id in ARMOR_FD or item_id in HEAL_IDS
            or is_utility(item_id) or item_id in (CHEST, GEAR, VOID, ALARM, 'ShieldGenerator', 'RobotArm')):
        return True
    src = Inst(0, item_id, r)
    for tid in ITEMS:
        if is_expansion(tid):
            continue
        tgt = Inst(1, tid, ITEMS[tid]['rarity_min'] or 'Common')
        if _apply_link(src, tgt, new_buffs(), new_buffs(), {}, WEIGHTS) is not None:
            return True
    return False
MUST_MISS = 1e-3   # je Pflicht-Item ausserhalb des Rucksacks (abwerten statt verbieten, wie OVER_HANDS)


def _void_bonus(on, B, free, empty):
    """Bonus der Leeren je Ziel: Waffen auf den Schaden, Wurf-Items auf den Wurfschaden (B wird veraendert)."""
    for i in on:
        b = B[i.k]
        add = b['void_h'] * free + b['void_s'] * empty
        if add:
            b['tdmg' if i.id in THROW_IV else 'dmg'] += add


def _void(on, B, side, WG, empty):
    """Die Leere: markierte Waffen und Wurf-Items +x je freier Hand und +y je leerem Rucksackfeld. Die Waffenwahl
    haengt selbst vom Bonus ab: genommen wird die groesste Zahl freier Haende f, bei der nach der Waffenwahl mit
    Bonus(f) wirklich mindestens f Haende frei bleiben (f = 0 geht immer; nie zu viel Bonus).
    Koop: freie Haende beider Spieler zusammen (NEEDS_REVIEW). Rueckgabe (freie Haende, leere Felder) oder None."""
    if not any(B[i.k]['void_h'] or B[i.k]['void_s'] for i in on):
        return None
    avail = sum(2 + sum(val('FD_RobotArm_Hands', i.r) for i in on if i.id == 'RobotArm' and (side is None or
                                                                                         side[i.k] == p))
                for p in ((0,) if side is None else (0, 1)))
    free = 0
    for f in range(int(avail + 1e-9), 0, -1):
        trial = {k: dict(v) for k, v in B.items()}
        _void_bonus(on, trial, f, empty)
        _, _, used, _, _ = _hands_and_weapons(on, trial, side, WG)
        if f <= avail - used + 1e-9:
            free = f
            break
    _void_bonus(on, B, free, empty)
    return free, empty


def evaluate(insts, place, cellset, detail=False, weights=None):
    """place[k] = (ori_index, x, y) oder None (im Lager). weights: vollstaendiges Dict aus make_weights().
    Koop (weights['coop']): Haende, Scope-Krit und Waffenwahl je Spieler, Waffensumme = beide zusammen;
    Wurf, Tempo, Panzerung und Nutzen gemeinsam (Annahme NEEDS_REVIEW)."""
    WG = WEIGHTS if weights is None else weights
    coop = WG.get('coop')
    occ = _occupancy(insts, place)
    marked, yoyo_dist = _marked(insts, place, occ)
    on = [i for i in insts if place.get(i.k) is not None]
    side, straddle = _coop_sides(on, place, coop)
    if side is not None and not coop['cross_synergy']:
        marked = _cut_cross(marked, side)
    dead = deactivated(on, marked)
    if dead:                                             # abgeschaltet: liegt da, wirkt aber nicht
        on = [i for i in on if i.k not in dead]
        # weder Quelle noch Ziel: ein Zahnrad, das eine abgeschaltete Teslaspule markiert, loest sie nicht aus
        # (live 12.12.: Ziel blieb in den Markierungen -> KeyError in _chain, Rechenprozess abgestuerzt)
        marked = {s: (set() if s in dead else ts - dead) for s, ts in marked.items()}
    B, links = _buffs(insts, on, marked, yoyo_dist, WG)
    chain = _chain(on, B, links, WG)                     # Zahnrad: Kettenreaktion vor Waffen und Wuerfen
    chests = chest_active(on, marked)
    chest_bonus = chest_crit(chests, WG)
    WGc = _with_crit(WG, chest_bonus)                    # Schatzkiste: Krit-Schaden fuer alle Waffen und Wuerfe
    void = _void(on, B, side, WGc, sum(1 for c in cellset if c not in occ))
    total, equipped, used, hands_avail, per = _hands_and_weapons(on, B, side, WGc)
    other = _others(on, B, WGc)
    # Tempo: Kaffee + Rollerskates (verstaerkt durch Socken); Sprints durch Sprungfeder
    speed = sum(val('FD_Coffee_MoveSpeed', i.r) for i in on if i.id == 'Coffee')
    speed += sum(val('FD_Rollerblades_Movespeed', i.r) * (1 + B[i.k]['sock']) for i in on if i.id == 'Rollerblades')
    speed += sum(val('FD_Rollerblades_Movespeed', i.r) for i in on if i.id == 'WalkingShoes')
    armor, protect = _armor(on, B, WG)
    if not PROTOTYPE_COMPAT:
        speed -= armor * val('FD_PlayerArmorMovementReduction', 'Common')  # Spiel: je PANZERUNG -3 % Tempo
    dashes = 0
    for i in on:
        if i.id == 'Spring':
            feet = sum(1 for a, t, w in links if a == i.k and w == 'Sprint (Schuhwerk)')
            dashes += (feet // 2) * val('FD_Spring_DashPerItem', i.r)
    thrown = sum(other.values()) * (1 + 0.1 * min(dashes, 10))
    util = sum(1 for i in on if is_utility(i.id))
    heal = sum(1 for i in on if i.id in HEAL_IDS)
    score = total * max(thrown, 1.0) ** WG['w_thrown'] * max(0.05, 1 + speed) ** WG['w_speed'] if BALANCED else total + sum(other.values())
    score *= (1 + WG.get('w_util', 0.0)) ** util * (1 + WG.get('w_heal', 0.0)) ** heal
    score *= (1 + protect) ** WG.get('w_armor', 0.0)
    lifesteal = _lifesteal(on, B, equipped, other, side, WG)
    if lifesteal != 1.0:
        score *= lifesteal
    for _, h_av, need in per:
        if need > h_av + 1e-9:
            # Spiel (live 10.12.2026): Waffe ohne freie Hand laesst sich nicht in den Rucksack legen ->
            # Anordnung ungueltig; stark abwerten statt verbieten, damit die Suche den Ausweg findet
            score *= OVER_HANDS ** (need - h_av)
    if straddle:
        score *= COOP_STRADDLE ** straddle
    missing = sum(1 for i in insts if i.must and place.get(i.k) is None)
    if missing:                                          # Pflicht-Item (Die Leere) nicht im Rucksack: fast wertlos
        score *= MUST_MISS ** missing
    if detail:
        ok = straddle == 0 and all(need <= h_av + 1e-9 for _, h_av, need in per)
        return score, dict(equipped=equipped, other=other, links=links, hands=(used, hands_avail), B=B,
                           weapons_total=total, thrown=thrown, speed=speed, dashes=dashes, armor=armor, protect=protect,
                           hands_ok=ok, players=[(u, h) for u, h, _ in per] if side is not None else None,
                           side=side, straddle=straddle, lifesteal=lifesteal,
                           chests=frozenset(i.k for i in chests), chest_crit=chest_bonus, chain=chain, void=void,
                           dead=frozenset(dead))
    return score


# Lebensraub auf einer schwaecheren Waffe oder einem Wurf-Item: nur dieser Anteil von w_lifesteal
LIFESTEAL_WEAK = 0.2


def lifesteal_factor(hits, WG):
    """Spritze (Spieldaten Special: 2 % Chance je Treffer, 2 LEBENSPUNKTE je Gegner, Ueberheilung bis 2x MAX. LEBEN;
    der Malus -50 % MAX. LEBEN wird bewusst nicht gewertet). hits: je Lebensraub-Ziel (DPS als ausgeruestete Waffe,
    hoechste ausgeruestete DPS seines Spielers, Wurf-/Ausloesewert). Staerkste Waffe -> 1 + w_lifesteal,
    schwaechere Waffe oder Wurf-Item -> 1 + LIFESTEAL_WEAK * w_lifesteal, sonst 1. Mehrere Ziele: bestes zaehlt."""
    level = 0
    for dps, top, thrown in hits:
        if dps > 0 and dps >= top:
            level = 2
            break
        if dps > 0 or thrown:
            level = 1
    w = WG.get('w_lifesteal', 0.0)
    return 1 + w if level == 2 else 1 + LIFESTEAL_WEAK * w if level == 1 else 1.0


def _lifesteal(on, B, equipped, other, side, WG):
    """lifesteal_factor fuer die Ziele mit Lebensraub-Markierung (B['lifesteal']); Koop: staerkste Waffe je Spieler."""
    targets = [i.k for i in on if B[i.k]['lifesteal']]
    if not targets:
        return 1.0
    top = {}
    for k, (dps, _need) in equipped.items():
        if dps > 0:
            g = None if side is None else side[k]
            top[g] = max(top.get(g, 0.0), dps)
    hits = [(equipped.get(t, (0.0, 0))[0], top.get(None if side is None else side[t], 0.0), other.get(t, 0.0))
            for t in targets]
    return lifesteal_factor(hits, WG)


def _armor(on, B, WG):
    """Panzerung laut Spieldaten (Koerperpanzer 2/4/6, Schwere Stiefel 1/2/4, Raumanzug 3) und Schild-Reparaturen:
    Schildgenerator repariert 1 PANZERUNG je RegenTime s (Epic 10, Super 5) bis LIMIT = markierte Panzer-Items x
    Multiplikator (1/2). Schutz = Panzerung + Reparaturen in regen_window Kampfminuten, gedeckelt durch Panzerung
    und LIMIT (volle Rate ab regen_full_at). Rueckgabe (Panzerung, Schutz)."""
    armor = sum(val(ARMOR_FD[i.id], i.r) for i in on if i.id in ARMOR_FD)
    regen = 0.0
    for i in on:
        if i.id != 'ShieldGenerator' or not armor:
            continue
        limit = B[i.k]['shield'] * val('FD_ShieldGenerator_Multiplicator', i.r)
        if limit <= 0:
            continue
        per_min = 60.0 / val('FD_ShieldGenerator_RegenTime', i.r)
        regen += per_min * min(1.0, min(limit, armor) / max(WG['regen_full_at'], 1e-9))
    return armor, armor + regen * WG['regen_window']


# ---------------- Board-Dict (Schnittstelle) ----------------
def _grid_size(board):
    g = board.get('grid') or {}
    cols, rows = g.get('cols', DEFAULT_COLS), g.get('rows', DEFAULT_ROWS)
    if not (isinstance(cols, int) and isinstance(rows, int) and 1 <= cols <= 26 and 1 <= rows <= 40):
        raise ValueError('grid.cols/rows ungueltig')
    return cols, rows


def _cellset(board, cols, rows, item_cells):
    if board.get('cells_usable'):
        return {parse(c) for c in board['cells_usable']} | item_cells
    outside = {parse(c) for c in board.get('outside', [])}
    return {(x, y) for x in range(cols) for y in range(rows)} - outside


def _match_orient(inst, cs, rot=None):
    """Index der Ausrichtung, deren Zellen genau (sonst als Teilmenge) den erkannten Zellen entsprechen.
    Passen mehrere (symmetrische Form, z. B. 1x1 mit gerichteter Markierung), entscheidet die erkannte Drehung."""
    mx = min(x for x, y in cs)
    my = min(y for x, y in cs)
    target = frozenset((x - mx, y - my) for x, y in cs)
    exact = [o for o, (cells, _) in enumerate(inst.orients) if frozenset(cells) == target]
    if exact:
        if isinstance(rot, int) and len(exact) > 1:
            exact.sort(key=lambda o: rr_of(inst, o) != rot % 4)
        return exact[0], mx, my
    for o, (cells, _) in enumerate(inst.orients):
        if frozenset(cells) <= target:
            return o, mx, my
    return None


def load_board(board):
    """Board-Dict -> dict(insts, place, cellset, cols, rows, fixed, warnings). Wirft ValueError bei kaputtem Format."""
    if not isinstance(board, dict) or not isinstance(board.get('items'), list):
        raise ValueError('Board braucht eine Liste "items"')
    cols, rows = _grid_size(board)
    insts, place, fixed, warnings, all_cells = [], {}, set(), [], set()
    for k, it in enumerate(board['items']):
        if not isinstance(it, dict) or not isinstance(it.get('cells'), list) or not it['cells']:
            raise ValueError(f'Item {k}: "cells" fehlt')
        cs = [parse(c) for c in it['cells']]
        if all_cells & set(cs):
            raise ValueError(f'Item {k}: Zellen doppelt belegt')
        all_cells |= set(cs)
        iid, r = str(it.get('id', '')), str(it.get('r', 'Common'))
        inst = Inst(k, iid, r) if iid in ITEMS else None
        spot = _match_orient(inst, cs, it.get('rot')) if inst else None
        if inst is None:
            warnings.append(f'Unbekanntes Item "{iid}" auf {" ".join(it["cells"])}: zählt 0, bleibt liegen (Spieldaten neu auslesen?)')
        elif spot is None:
            warnings.append(f'{iid} auf {" ".join(it["cells"])}: Form passt nicht, zählt 0, bleibt liegen')
        if spot is None:
            inst = Inst(k, iid, r, fixed_cells=cs)
            spot = (0, min(x for x, y in cs), min(y for x, y in cs))
            fixed.add(k)
        inst.must = bool(it.get('must')) and k not in fixed
        insts.append(inst)
        place[k] = spot
    cellset = _cellset(board, cols, rows, all_cells)
    if not all_cells <= cellset:
        raise ValueError('Items liegen auf Zellen ausserhalb des Feldes')
    stash_ks = _load_stash(board, insts, place, warnings)
    banned = {i.k for i in insts if getattr(i, 'si', None) is None and is_banned(i.id, board)}
    return dict(insts=insts, place=place, cellset=cellset, cols=cols, rows=rows, fixed=fixed, warnings=warnings,
                stash_ks=stash_ks, banned=banned)


EXPANSION_NAMES = {
    'Backpack_1Slot_1x1': 'Erweiterung 1 Feld', 'Backpack_2Slot_1x2': 'Erweiterung 2 Felder (1×2)',
    'Backpack_3Slot_1x3': 'Erweiterung 3 Felder (1×3)', 'Backpack_3Slot_2x2_L': 'Erweiterung 3 Felder (L)',
    'Backpack_4Slot_2x2': 'Erweiterung 4 Felder (2×2)', 'Backpack_4Slot_2x3_Zigzag': 'Erweiterung 4 Felder (Zickzack)',
    'Backpack_4Slot_3x2_T': 'Erweiterung 4 Felder (T)', 'Backpack_5Slot_3x3_T': 'Erweiterung 5 Felder (großes T)',
    'Backpack_6Slot_2x3': 'Erweiterung 6 Felder (2×3)',
}


def is_expansion(item_id):
    return str(item_id).startswith('Backpack_')


def _load_stash(board, insts, place, warnings):
    """Lager-Items als Kandidaten (place None = im Lager). k laeuft nach den Feld-Items weiter;
    inst.si = Index in board['stash']. Unbekannte Lager-Items zaehlen nicht und bleiben im Lager."""
    stash = board.get('stash') or []
    if not isinstance(stash, list):
        raise ValueError('"stash" muss eine Liste sein')
    ks = []
    for si, it in enumerate(stash):
        if not isinstance(it, dict):
            raise ValueError(f'Lager-Eintrag {si}: kein Objekt')
        iid, r = str(it.get('id', '')), str(it.get('r', 'Common'))
        if is_expansion(iid) or is_banned(iid, board):
            continue                                     # Erweiterung (kein Item) oder ausgeschlossenes Item (wird verkauft)
        if it.get('skip'):
            continue                                     # vom Schrott-Budget ausgeschlossen (budget.py): bleibt im Lager
        if iid not in ITEMS:
            warnings.append(f'Lager: unbekanntes Item "{iid}" bleibt im Lager')
            continue
        inst = Inst(len(insts), iid, r)
        inst.si = si
        inst.must = bool(it.get('must'))
        insts.append(inst)
        place[inst.k] = None
        ks.append(inst.k)
    return ks


def known_rot(board):
    """Feld-Items, deren Drehung die Erkennung geliefert hat (Index wie in board['items'])."""
    return {k for k, it in enumerate(board.get('items') or []) if isinstance(it, dict) and isinstance(it.get('rot'), int)}


def resolve_ambiguous(insts, place, cellset, weights=None, known=()):
    """Mehrdeutige Drehungen (gleiche Zellen, andere Markierung) bestmoeglich lesen (wie prototyp/current.py).
    known: Items, deren Drehung die Erkennung geliefert hat (dann gilt die erkannte)."""
    place = dict(place)
    for inst in insts:
        if place.get(inst.k) is None or inst.k in known:
            continue
        oi, x, y = place[inst.k]
        same = [o for o, (c, _) in enumerate(inst.orients) if frozenset(c) == frozenset(inst.orients[oi][0])]
        if len(same) > 1:
            place[inst.k] = max(((o, x, y) for o in same), key=lambda p: evaluate(insts, {**place, inst.k: p}, cellset, weights=weights))
    return place


def place_to_board(board, insts, place):
    """Neues Board-Dict mit den Zellen aus place (Original bleibt unveraendert). Feld-Items mit place None
    wandern ins Lager, eingeplante Lager-Items aufs Feld."""
    src_items, src_stash = board['items'], board.get('stash') or []
    items, stash = [], []
    for inst in insts:
        si = getattr(inst, 'si', None)
        it = src_stash[si] if si is not None else src_items[inst.k]
        p = place[inst.k]
        if p is None:
            stash.append({k: v for k, v in it.items() if k != 'cells'})
            continue
        o, x, y = p
        items.append({**it, 'cells': [name((cx + x, cy + y)) for cx, cy in inst.orients[o][0]]})
    used = {inst.si for inst in insts if getattr(inst, 'si', None) is not None}
    stash += [x for si, x in enumerate(src_stash) if si not in used]   # Unbekannte, Erweiterungen
    out = {**board, 'items': items}
    if 'stash' in board or stash:
        out['stash'] = stash
    return out


# ---------------- Export fuer die Seite ----------------
def item_name(item_id):
    x = DATA.get(item_id)
    return x['n'] if x else item_id


def desc_at(item_id, rarity):
    x = DATA.get(item_id)
    if not x:
        return ''
    lad = x['lad']
    i = lad.index(rarity) if rarity in lad else 0
    t = re.sub('\u0002([^\u0003]*)\u0003', lambda m: m.group(1).split('\u0001')[min(i, len(m.group(1).split('\u0001')) - 1)], x['d'])
    return t.replace('\r', '').strip()


def chest_note(rarity, scrap, state):
    """Zusatz zur Beschreibung der Schatzkiste, was der Rechner wertet. state: 'aktiv' | 'aufgehoben' | 'lager'."""
    if scrap is None:
        return 'Rechner: Schrott unbekannt – Krit-Schaden der Kiste nicht gewertet (Schrott eintragen oder F8).'
    if state == 'aufgehoben':
        return 'Rechner: von einer anderen Schatzkiste markiert – Effekt aufgehoben, zählt 0.'
    pct = f'{val("FD_TreasureChest_CritMult", rarity) * scrap * 100:.1f}'.replace('.', ',')
    where = 'für alle Waffen' if state == 'aktiv' else 'im Rucksack'
    return f'Rechner: {scrap} Schrott → +{pct} % Krit-Schaden {where} (wirkt nur mit Krit-Chance).'


def gear_note(n):
    """Zusatz zur Beschreibung des Zahnrads. n: markierte ausloesbare Items (None = im Lager)."""
    rule = 'jedes markierte AUSLÖSBARE Item löst so oft aus wie alle der Kette zusammen.'
    if n is None:
        return f'Rechner: {rule[0].upper()}{rule[1:]} Wirkt erst mit zwei markierten auslösbaren Items.'
    if n < 2:
        return 'Rechner: weniger als zwei markierte auslösbare Items – keine Kette, zählt 0.'
    return f'Rechner: Kette aus {n} markierten Items – {rule}'


def _desc(item_id, rarity, scrap, state, gear_n=None):
    """Beschreibung der Stufe; Schatzkiste und Zahnrad mit Rechner-Zusatz (chest_note, gear_note)."""
    t = desc_at(item_id, rarity)
    if item_id == CHEST:
        return f'{t}\n\n{chest_note(rarity, scrap, state)}'
    return f'{t}\n\n{gear_note(gear_n)}' if item_id == GEAR else t


def rr_of(inst, o):
    """Absolute Drehung (0-3, je 90 Grad im Uhrzeigersinn) der Ausrichtung o gegenueber der Grundform."""
    if not inst.known:
        return 0
    cells, marks = inst.orients[o]
    for rr in range(4):
        sc = rot(inst.shape, rr)
        mx = min(x for x, y in sc)
        my = min(y for x, y in sc)
        c2 = frozenset((x - mx, y - my) for x, y in sc)
        m2 = frozenset((x - mx, y - my) for x, y in rot(inst.sel, rr))
        if c2 == frozenset(cells) and m2 == frozenset(marks):
            return rr
    return 0


def catalog():
    """Alle Items fuer die Korrektur-Auswahl: id, deutscher Name, moegliche Seltenheiten."""
    out = [dict(id=k, n=item_name(k), lad=(DATA.get(k) or {}).get('lad') or v.get('ladder') or ['Common'],
                shape=[list(c) for c in shape_for(k)], tags=sorted(TAGS.get(k, ()))) for k, v in ITEMS.items()]
    return sorted(out, key=lambda x: x['n'].lower())


def _buff_list(links, by, k):
    return [dict(k=a, n=item_name(by[a].id), r=by[a].r, what=w) for a, t, w in links if t == k]


def export_view(var, state, place, cur_place, weights=None, board=None, exp=None):
    """Anordnung als JSON fuer die Seite (Format wie prototyp/layout_export.py, erweitert um rr/unsure/unknown)."""
    exp = exp or []                                     # angelegte Erweiterungen: [(Lager-Index, id, Zellen)]
    insts = state['insts']
    cellset = state['cellset'] | {tuple(c) for _, _, cs in exp for c in cs}
    s, d = evaluate(insts, place, cellset, detail=True, weights=weights)
    scrap = (weights or {}).get('scrap')
    by = {i.k: i for i in insts}
    src = (board or {}).get('items') or [{}] * len(insts)
    src_stash = (board or {}).get('stash') or []
    items = []
    for i in insts:
        if place.get(i.k) is None:
            continue
        si = getattr(i, 'si', None)
        meta = src_stash[si] if si is not None else src[i.k]
        o, x, y = place[i.k]
        cs, ms = i.orients[o]
        rr = rr_of(i, o)
        rr0 = rr_of(i, cur_place[i.k][0]) if cur_place.get(i.k) else 0
        items.append(dict(k=i.k, id=i.id, n=item_name(i.id), r=i.r, c=[[cx + x, cy + y] for cx, cy in cs],
                          m=[[mx + x, my + y] for mx, my in ms], rot=(rr - rr0) % 4, rr=rr,
                          d=_desc(i.id, i.r, scrap, 'aktiv' if i.k in d['chests'] else 'aufgehoben',
                                  sum(1 for a, _t, w in d['links'] if a == i.k and w == CHAIN)),
                          unsure=bool(meta.get('unsure')), unknown=not i.known, conf=meta.get('conf'), from_stash=si is not None,
                          disabled=bool(meta.get('disabled')), dead=i.k in d.get('dead', ()),
                          new=bool(meta.get('new')) if si is not None else False))
        if d['side'] is not None:
            items[-1]['pl'] = d['side'][i.k]               # Koop: Spieler 0 (links, blau) / 1 (rechts, gruen)
    weapons = [dict(k=k, id=by[k].id, n=item_name(by[k].id), r=by[k].r, dps=round(dps), hands=need, buffs=_buff_list(d['links'], by, k))
               for k, (dps, need) in sorted(d['equipped'].items(), key=lambda t: -t[1][0])]
    others = [dict(k=k, n=item_name(by[k].id), r=by[k].r, dps=round(v), buffs=_buff_list(d['links'], by, k))
              for k, v in sorted(d['other'].items(), key=lambda t: -t[1])]
    # Lager nach dem Plan: was liegen bleibt (from_bag = aus dem Rucksack dorthin), sortiert nach Seltenheit
    def smeta(i):
        si = getattr(i, 'si', None)
        return src_stash[si] if si is not None else {}
    stash = [dict(k=i.k, id=i.id, n=item_name(i.id), r=i.r, from_bag=getattr(i, 'si', None) is None,
                  new=bool(smeta(i).get('new')), y=smeta(i).get('list_y'), unsure=bool(smeta(i).get('unsure')))
             for i in insts if place.get(i.k) is None]
    for e in stash:                                      # abgelegt, aber im Modell ohne Wert -> selbst pruefen
        if e['from_bag'] and cur_place.get(e['k']) is not None:
            e['unvalued'] = evaluate(insts, {**cur_place, e['k']: None}, cellset, weights=weights) >= evaluate(insts, cur_place, cellset, weights=weights)
    used = {i.si for i in insts if getattr(i, 'si', None) is not None}
    exp_used = {si for si, _, _ in exp}
    rest = [x for si, x in enumerate(src_stash) if si not in used and si not in exp_used and isinstance(x, dict)]
    stash += [dict(k=None, id=str(x.get('id', '')), n=item_name(str(x.get('id', ''))), r=x.get('r', 'Common'), from_bag=False,
                   new=bool(x.get('new')), y=x.get('list_y'), unsure=bool(x.get('unsure')))
              for x in rest if not is_expansion(x.get('id', ''))]
    expansions = [dict(id=str(x['id']), n=EXPANSION_NAMES.get(str(x['id']), 'Rucksack-Erweiterung'), r=x.get('r', 'Common'))
                  for x in rest if is_expansion(x.get('id', ''))]
    stash.sort(key=lambda e: -ORDER.index(e['r']) if e['r'] in ORDER else 1)
    for e in stash:                                      # Hover im Lager: Beschreibung der Stufe
        e['d'] = _desc(e['id'], e['r'], scrap, 'lager') if e['id'] in ITEMS else ''
    moves = sum(1 for k, v in place.items() if v != cur_place.get(k))
    coop = (weights or {}).get('coop')
    return dict(coop=dict(split_col=coop['split_col'], cross=coop['cross_synergy'], straddle=d['straddle'],
                          players=[list(h) for h in d['players']]) if coop else None,
                var=var, score=round(s), wsum=round(d['weapons_total']), thrown=round(d['thrown']), speed=round(d['speed'] * 100),
                hands=list(d['hands']), items=items, weapons=weapons, others=others, links=[[a, t, w] for a, t, w in d['links']],
                stash=stash, expansions=expansions, moves=moves,
                exp_placed=[dict(id=iid, n=EXPANSION_NAMES.get(iid, 'Erweiterung'), c=[list(c) for c in cs]) for _, iid, cs in exp])
