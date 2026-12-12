"""Verkaufsreihenfolge bei vollem Lager (Fehlerfall: Laserpointer/Jo-Jo wurden verkauft):
zuerst ungebrauchte Waffen, dann doppelte Nutz-Items, Verstaerker zuletzt."""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from rechner import budget as BU  # noqa: E402
from rechner import server as S  # noqa: E402


def view(items, stash, score=100):
    return dict(score=score, items=items, stash=stash, weapons=[], exp_placed=[])


class SellOrderTest(unittest.TestCase):
    def test_buffs_are_kept_weapons_go_first(self):
        bag = [dict(k=0, id='SMG', r='Epic', c=[[0, 0], [1, 0], [0, 1], [1, 1]], rr=0, rot=0)]
        stash = [dict(k=1, id='Laserpointer', r='Common'), dict(k=2, id='Yoyo', r='Common'),
                 dict(k=3, id='Pistol', r='Rare'), dict(k=4, id='Revolver', r='Uncommon')]
        V = view(bag, stash)
        plan = S.make_build_plan(V, V, set(), set(), 2, None, None)
        sold = sorted(i for i, _ in plan['sell'])
        self.assertEqual(sold, ['Pistol', 'Revolver'])             # Verstaerker bleiben, ungenutzte Waffen gehen

    def test_buff_detection(self):
        for i in ('Laserpointer', 'Yoyo', 'Dice', 'Battery'):
            self.assertTrue(S.is_buff(i), i)
            self.assertTrue(BU.is_buff(i), i)
        for i in ('SMG', 'HealthKit', 'SherrifStar_Character'):
            self.assertFalse(S.is_buff(i), i)


if __name__ == '__main__':
    unittest.main()


class WeaponModeSellTest(unittest.TestCase):
    """Nahkampf aus -> Boxhandschuh (nur Nahkampf-Verstaerker) haette verkauft werden muessen."""

    def test_melee_buff_sold_first_in_ranged_mode(self):
        bag = [dict(k=0, id='SMG', r='Epic', c=[[0, 0], [1, 0], [0, 1], [1, 1]], rr=0, rot=0)]
        stash = [dict(k=1, id='BoxingGlove', r='Rare'), dict(k=2, id='Laserpointer', r='Common')]
        V = view(bag, stash)
        plan = S.make_build_plan(V, V, set(), set(), 1, None, None, only='fern')
        self.assertEqual([i for i, _ in plan['sell']], ['BoxingGlove'])


class RobotArmPrioTest(unittest.TestCase):
    """Roboterarm ist essentiell fuers Lategame -> standardmaessig nie verkaufen."""

    def test_robot_arm_never_sold_even_when_lager_full(self):
        V = view([], [dict(k=i, id=a, r=b) for i, (a, b) in enumerate([('RobotArm', 'Legendary'), ('Dart', 'Rare'), ('Yoyo', 'Rare')])])
        plan = S.make_build_plan(V, V, set(), set(), 1, None, None, only='fern')
        self.assertNotIn(('RobotArm', 'Legendary'), [tuple(x) for x in plan['sell']])


class DeadExpansionTest(unittest.TestCase):
    """Rucksack voll ausgebaut -> Erweiterungen, die nicht mehr passen, verkaufen."""

    def test_unplaceable_expansion_sold(self):
        V = view([], [])
        V['expansions'] = [dict(id='Backpack_4Slot_2x2', n='Rucksack', r='Common')]
        plan = S.make_build_plan(V, V, set(), set(), 5, None, None)
        self.assertIn(('Backpack_4Slot_2x2', 'Common'), [tuple(x) for x in plan['sell']])

    def test_never_sell_protects_expansion(self):
        V = view([], [])
        V['expansions'] = [dict(id='Backpack_4Slot_2x2', n='Rucksack', r='Common')]
        plan = S.make_build_plan(V, V, {'Backpack_4Slot_2x2'}, set(), 5, None, None)
        self.assertNotIn(('Backpack_4Slot_2x2', 'Common'), [tuple(x) for x in plan['sell']])
