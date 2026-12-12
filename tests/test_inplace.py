"""Direktes Umsortieren (ohne alles auszuraeumen): Simulator prueft jede Aktion gegen die Belegung.
Prueffall: echter Umbau vom 10.12.2026 (85 Aktionen nach dem alten Ablauf)."""
import json
import os
import random
import unittest

from rechner import build as B
from rechner import model as M

DATA = os.path.join(os.path.dirname(__file__), 'data')


def simulate(plan, acts):
    """Fuehrt die Aktionen auf einer Belegung aus; AssertionError bei unmoeglichem Schritt. Rueckgabe: Belegung."""
    occ = {}
    for n, b in enumerate(plan['bag']):
        for c in b['cells']:
            assert c not in occ, f'Ausgangsbelegung doppelt: {c}'
            occ[c] = b['id']
    pending_hands = sum(1 for a in acts if a['op'] == 'place' and a['id'] in B.HAND_ITEMS)
    for a in acts:
        op = a['op']
        if op == 'merge':
            if a['src']['where'] == 'bag':
                for c in a['src']['cells']:
                    assert occ.pop(c, None) == a['id'], f'Aufwerten: Quelle fehlt {a}'
            if a['dst']['where'] == 'bag':
                assert all(occ.get(c) == a['id'] for c in a['dst']['cells']), f'Aufwerten: Ziel fehlt {a}'
        elif op == 'to_lager':
            for c in a['cells']:
                assert occ.pop(c, None) == a['id'], f'ins Lager: {a["id"]} liegt nicht auf {c}'
        elif op == 'move_bag':
            assert all(occ.get(c) == a['id'] for c in a['origin']), f'Verschieben: {a["id"]} nicht auf {a["origin"]}'
            for c in a['origin']:
                occ.pop(c)
            assert all(c not in occ for c in a['cells']), f'Verschieben: Ziel belegt {a}'
            for c in a['cells']:
                occ[c] = a['id']
        elif op == 'place':
            assert all(c not in occ for c in a['cells']), f'Einsetzen: Ziel belegt {a} {[occ.get(c) for c in a["cells"]]}'
            if M.is_weapon(a['id']):
                assert pending_hands == 0, f'Waffe {a["id"]} vor Arm/Hantel eingesetzt'
            if a['id'] in B.HAND_ITEMS:
                pending_hands -= 1
            for c in a['cells']:
                occ[c] = a['id']
    return occ


def real_plan():
    """Plan-Dict aus der echten Arbeitsliste vom 10.12. zurueckgewinnen (Ausgangs- und Zielbelegung)."""
    old = json.load(open(os.path.join(DATA, 'plan_20261210.json')))['actions'][:85]
    end = json.load(open(os.path.join(DATA, 'ende_20261210.json')))
    places = [a for a in old if a['op'] in ('place', 'move_bag')]
    origins = {tuple(sorted(a['origin'])) for a in places if a.get('origin')}
    merges = [a for a in old if a['op'] == 'merge']
    clear = [dict(id=a['id'], cells=a['cells']) for a in old if a['op'] == 'to_lager'
             and tuple(sorted(a['cells'])) not in origins]
    targets = {tuple(sorted(a['cells'])) for a in places}
    stayed = [dict(id=i['id'], cells=i['cells']) for i in end if tuple(sorted(i['cells'])) not in targets]
    bag = [dict(id=a['id'], cells=a['origin']) for a in places if a.get('origin')] + clear + stayed
    bag += [dict(id=m['id'], cells=m['src']['cells']) for m in merges
            if m['src']['where'] == 'bag' and not any(set(m['src']['cells']) & set(b['cells']) for b in bag)]
    place = [(a['id'], a['r'], a['cells'], a['rr'], a.get('origin') is None, a.get('origin'), None) for a in places]
    return dict(sell=[], sell_after=[], merges=merges, clear=clear, expansions=[], place=place, bag=bag), end


class InPlaceTest(unittest.TestCase):
    def test_real_build_without_clearing(self):
        plan, end = real_plan()
        acts = B.actions(plan)
        occ = simulate(plan, acts)
        self.assertEqual(set(occ), {c for i in end for c in i['cells']})        # Endbelegung wie im Spiel
        old = 85
        self.assertLess(len(acts), old * 0.7, f'{len(acts)} Aktionen statt {old}')
        parks = sum(1 for a in acts if a['op'] == 'to_lager') - len(plan['clear'])
        self.assertLessEqual(parks, 3)

    def test_hand_items_before_weapons(self):
        plan = dict(sell=[], clear=[], expansions=[], bag=[],
                    place=[('LMG', 'Epic', ['A1', 'B1', 'A2', 'B2'], 0, True, None),
                           ('Dumbell', 'Legendary', ['C1', 'D2'], 0, True, None),
                           ('RobotArm', 'Legendary', ['A4', 'B4', 'A5', 'B5'], 0, True, None)])
        acts = B.actions(plan)
        self.assertEqual([a['id'] for a in acts][-1], 'LMG')

    def test_swap_cycle_parks_one(self):
        """A und B tauschen die Plaetze: ein Item parkt kurz im Lager, das andere zieht direkt."""
        plan = dict(sell=[], clear=[], expansions=[],
                    bag=[dict(id='Gem', cells=['A1']), dict(id='Dart', cells=['B1'])],
                    place=[('Gem', 'Rare', ['B1'], 0, False, ['A1'], 0), ('Dart', 'Rare', ['A1'], 0, False, ['B1'], 0)])
        acts = B.actions(plan)
        simulate(plan, acts)
        self.assertEqual([a['op'] for a in acts], ['to_lager', 'move_bag', 'place'])

    def test_workbench_merge_lands_on_target(self):
        plan = dict(sell=[], clear=[], expansions=[], bag=[],
                    merges=[dict(op='merge', id='LMG', r='Rare', src={'where': 'lager'}, dst={'where': 'tmp'}, repair=[])],
                    place=[('LMG', 'Epic', ['A1', 'B1', 'A2', 'B2'], 0, True, None)])
        acts = B.actions(plan)
        self.assertEqual([(a['op'], a['r']) for a in acts], [('place', 'Rare'), ('merge', 'Rare')])
        self.assertEqual(acts[1]['dst'], {'where': 'bag', 'cells': ['A1', 'B1', 'A2', 'B2']})

    def test_random_permutations(self):
        """Zufaellige Umordnungen einzelner Felder: immer umsetzbar, nie mehr Aktionen als Items + Parkvorgaenge."""
        rnd = random.Random(7)
        cells = [M.name((c, r)) for c in range(8) for r in range(6)]
        for _ in range(200):
            n = rnd.randint(2, 30)
            src = rnd.sample(cells, n)
            dst = rnd.sample(cells, n)
            bag = [dict(id=f'X{i}', cells=[s]) for i, s in enumerate(src)]
            place = [(f'X{i}', 'Rare', [d], 0, False, [s], 0) for i, (s, d) in enumerate(zip(src, dst)) if s != d]
            plan = dict(sell=[], clear=[], expansions=[], bag=bag, place=place)
            acts = B.actions(plan)
            occ = simulate(plan, acts)
            self.assertEqual(set(occ), set(dst))
            self.assertLessEqual(len(acts), 2 * len(place))


if __name__ == '__main__':
    unittest.main()


class HandOrderTest(unittest.TestCase):
    def test_arm_leaves_after_weapons_moved(self):
        """Live 10.12.: Arm raus, dann Waffe umsetzen -> 'Nicht genuegend Haende frei', Waffe landet im Lager."""
        plan = dict(sell=[], expansions=[],
                    clear=[dict(id='RobotArm', cells=['A1', 'B1', 'A2', 'B2'])],
                    bag=[dict(id='RobotArm', cells=['A1', 'B1', 'A2', 'B2']), dict(id='SawedOffShotgun', cells=['D1', 'D2'])],
                    place=[('SawedOffShotgun', 'Rare', ['E1', 'E2'], 0, False, ['D1', 'D2'], 0)])
        acts = B.actions(plan)
        simulate(plan, acts)
        self.assertEqual([a['op'] for a in acts], ['move_bag', 'to_lager'])


class HandMoveTest(unittest.TestCase):
    def test_new_arm_before_moving_dumbbell(self):
        plan = dict(sell=[], expansions=[], clear=[],
                    bag=[dict(id='Dumbell', cells=['A1', 'B2'])],
                    place=[('Dumbell', 'Mythic', ['D1', 'E2'], 0, False, ['A1', 'B2'], 0),
                           ('RobotArm', 'Mythic', ['A4', 'B4', 'A5', 'B5'], 0, True, None)])
        acts = B.actions(plan)
        self.assertEqual([a['id'] for a in acts], ['RobotArm', 'Dumbell'])
