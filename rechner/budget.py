"""Schrott-Budget fuer F9 (live 11.12.2026: Lager 13/5, 62 Schrott, Plan wollte kaputte Items fuer 72 reparieren
und nichts verkaufen -> F9 brach ab). Der Optimierer kennt den Schrott nicht; darum hier nachtraeglich:
kaputte Lager-Items mit dem geringsten Wert je Reparaturkosten bleiben im Lager (und werden dort verkauft, falls
der Platz nicht reicht), bis die Reparaturen bezahlbar sind. Danach rechnet der Server mit diesen Ausschluessen neu.
"""
from __future__ import annotations

from . import model as M


def repair_cost(r: str, econ: dict) -> int:
    return round(econ['repair_base'] * econ['mult'].get(r, 0))


def sell_value(r: str, econ: dict, broken: bool) -> int:
    """Verkauf: kaputt nur Grundwert, heil x sell_intact (Spieldaten, economy.json)."""
    v = econ['sell_base'] * econ['mult'].get(r, 0)
    return round(v if broken else v * econ.get('sell_intact', 1.0))


def is_buff(item_id: str) -> bool:
    """Verstaerker (Markierung, keine Waffe/Charakter/Erweiterung): werden gesammelt, nicht verkauft."""
    it = M.ITEMS.get(item_id) or {}
    return bool(it.get('selector')) and not M.is_weapon(item_id) and not M.is_character(item_id) \
        and not M.is_expansion(item_id)


def choose_skips(insts, place, cellset, weights, stash, econ, scrap: int, gain: int, extra: int = 0,
                 protect=frozenset()) -> list[int]:
    """Lager-Indizes (board['stash']), die im Lager bleiben sollen, damit Reparaturen <= Schrott + Verkaufserloes.
    insts/place: Ergebnis der Rechnung (Plan); stash: board['stash'] (mit 'new' = kaputt);
    gain: Erloes der schon geplanten Verkaeufe; extra: feste Kosten (Reparaturen fuers Aufwerten, live 36 von 72).
    Gierig nach Wertverlust je eingesparter Reparatur; protect (Item-IDs, z. B. Zielwaffen) kommt zuletzt dran und
    bringt keinen Verkaufserloes (wird nie verkauft)."""
    used = [i for i in insts if getattr(i, 'si', None) is not None and place.get(i.k) is not None
            and (stash[i.si] or {}).get('new')]
    cost = extra + sum(repair_cost(i.r, econ) for i in used)
    budget = scrap + gain
    if cost <= budget or not used:
        return []
    base = M.evaluate(insts, place, cellset, weights=weights)
    ranked = []
    for i in used:
        loss = max(0.0, base - M.evaluate(insts, {**place, i.k: None}, cellset, weights=weights))
        ranked.append((i.id in protect, loss / max(1, repair_cost(i.r, econ)), i))
    ranked.sort(key=lambda t: t[:2])
    skips = []
    for _, _, i in ranked:
        if cost <= budget:
            break
        skips.append(i.si)
        cost -= repair_cost(i.r, econ)
        if i.id not in protect and not is_buff(i.id):       # bleibt im Lager -> bei Ueberlauf verkauft; Verstaerker nie
            budget += sell_value(i.r, econ, broken=True)
    return sorted(skips)


def apply_skips(board: dict, skips: list[int]) -> dict:
    """Neues Board mit markierten Lager-Items (model._load_stash ueberspringt sie)."""
    stash = [dict(e, skip=True) if n in set(skips) else dict(e) for n, e in enumerate(board.get('stash') or [])]
    return {**board, 'stash': stash}
