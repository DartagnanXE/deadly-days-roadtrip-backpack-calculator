"""Erweiterungsplanung - Teile werden grundsaetzlich angelegt; es zaehlt nur das Wo:
Felder mit Items, kompakte rechteckige Flaeche (kein Turm, kein Auslaeufer), Rahmen fuer spaetere Anbauten offen."""
import os
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from rechner import expansions as X  # noqa: E402
from rechner import model as M  # noqa: E402
from rechner import optimizer as O  # noqa: E402

FRAME = {(x, y) for x in range(14) for y in range(11)}


def block(x0, y0, w, h):
    return {(x, y) for x in range(x0, x0 + w) for y in range(y0, y0 + h)}


def touches(cells, other):
    return any(n in other for c in cells for n in X._neighbors(c))


def contacts(cells, other):
    return sum(1 for c in cells for n in X._neighbors(c) if n in other)


def thin(area):
    """Auslaeufer-Felder einer Flaeche: hoechstens ein Nachbar in der Flaeche."""
    return {c for c in area if sum(n in area for n in X._neighbors(c)) <= 1}


class VariantShapeTest(unittest.TestCase):
    def test_line_lies_flat_not_as_tower(self):
        base = block(4, 4, 3, 2)
        v = X.variants(base, FRAME, [(0, 'Backpack_3Slot_1x3')], 8)
        cells = {tuple(c) for c in v[0][0][2]}
        self.assertTrue(all(touches({c}, base) for c in cells), cells)    # ganze Laenge an der Grundflaeche

    def test_two_squares_both_touch_base(self):
        base = block(4, 4, 4, 4)
        v = X.variants(base, FRAME, [(0, 'Backpack_4Slot_2x2'), (1, 'Backpack_4Slot_2x2')], 8)
        for _, _, cs in v[0]:
            self.assertTrue(touches({tuple(c) for c in cs}, base), cs)    # kein Turm aus Teil auf Teil

    def test_pieces_prefer_base_contact(self):
        base = {(0, 0), (1, 0)}                                          # kleiner Grund: Teile nicht verketten
        frame = block(0, 0, 6, 4)
        parts = [(0, 'Backpack_4Slot_2x2'), (1, 'Backpack_3Slot_1x3')]
        lay = X.variants(base, frame, parts, 4)[0]
        self.assertEqual(X._detached(base, lay, None), 0, lay)

    def test_all_placements_considered_and_distinct(self):
        base = block(4, 4, 4, 4)
        v = X.variants(base, FRAME, [(0, 'Backpack_4Slot_2x2')], 8)
        self.assertEqual(len(v), 8)
        self.assertTrue(all(v), v)                                       # keine leere Variante mehr
        self.assertEqual(len({frozenset(X.cells_of(lay)) for lay in v}), 8)

    def test_every_variant_places_all_pieces(self):
        base = block(4, 4, 3, 2)
        parts = [(0, 'Backpack_4Slot_2x2'), (3, 'Backpack_3Slot_1x3'), (5, 'Backpack_1Slot_1x1')]
        for lay in X.variants(base, FRAME, parts, 6):
            self.assertEqual(sorted(si for si, _, _ in lay), [0, 3, 5], lay)
            self.assertEqual(X.build_order(base, lay), lay)              # gueltige Anlege-Reihenfolge

    def test_no_piece_or_no_spot_gives_empty_variant(self):
        base = block(0, 0, 2, 2)
        self.assertEqual(X.variants(base, FRAME, [], 8), [[]])
        self.assertEqual(X.variants(base, set(base), [(0, 'Backpack_1Slot_1x1')], 8), [[]])   # Rahmen voll

    def test_single_cell_fills_notch(self):
        base = block(4, 4, 3, 2) | {(4, 3), (5, 3)}                      # Kerbe bei (6, 3)
        cells = X.cells_of(X.variants(base, FRAME, [(0, 'Backpack_1Slot_1x1')], 4)[0])
        self.assertEqual(cells, {(6, 3)})

    def test_shape_quality_prefers_compact(self):
        base = block(4, 4, 3, 2)
        flat = base | {(4, 3), (5, 3), (6, 3)}
        tower = base | {(4, 3), (4, 2), (4, 1)}
        self.assertGreater(X.shape_quality(flat), X.shape_quality(tower))


class PruneTest(unittest.TestCase):
    base = block(4, 4, 2, 2)
    a = (0, 'Backpack_4Slot_2x2', [(6, 4), (7, 4), (6, 5), (7, 5)])      # an der Grundflaeche
    b = (1, 'Backpack_4Slot_2x2', [(8, 4), (9, 4), (8, 5), (9, 5)])      # nur ueber a erreichbar
    c = (2, 'Backpack_1Slot_1x1', [(4, 3)])                               # an der Grundflaeche

    def test_empty_piece_dropped(self):
        self.assertEqual(X.prune_empty(self.base, [self.a, self.c], {(4, 3)}), [self.c])

    def test_empty_bridge_kept(self):
        self.assertEqual(X.prune_empty(self.base, [self.a, self.b], {(8, 4)}), [self.a, self.b])

    def test_build_order(self):
        self.assertEqual(X.build_order(self.base, [self.b, self.a]), [self.a, self.b])
        self.assertIsNone(X.build_order(self.base, [self.b]))


class SettleTest(unittest.TestCase):
    """settle: Teile mit Items bleiben, wo sie sind; leere Teile werden kompakt neu angelegt, nie weggelassen."""
    base = block(4, 4, 3, 2)
    used_sq = (0, 'Backpack_4Slot_2x2', [(4, 2), (4, 3), (5, 2), (5, 3)])   # traegt ein Item
    tower = (0, 'Backpack_3Slot_1x3', [(4, 1), (4, 2), (4, 3)])

    def test_used_piece_stays_empty_piece_moves_compact(self):
        spur = (1, 'Backpack_1Slot_1x1', [(7, 4)])                       # leer, Auslaeufer rechts am Grund
        out = X.settle(self.base, FRAME, [self.used_sq, spur], {(4, 2)})
        self.assertEqual(out[0], self.used_sq)
        self.assertEqual(out[1][:2], (1, 'Backpack_1Slot_1x1'))
        cell = {tuple(c) for c in out[1][2]}
        self.assertEqual(cell, {(6, 3)})                                 # Kerbe zwischen Grund und Teil
        self.assertGreaterEqual(contacts(cell, self.base | X.cells_of([self.used_sq])), 2)

    def test_used_tower_is_not_moved(self):
        self.assertEqual(X.settle(self.base, FRAME, [self.tower], {(4, 1)}), [self.tower])

    def test_empty_tower_laid_flat(self):
        out = X.settle(self.base, FRAME, [self.tower], set())
        self.assertEqual(len(out), 1)                                    # wird angelegt, nicht weggelassen
        cells = X.cells_of(out)
        self.assertTrue(all(touches({c}, self.base) for c in cells), cells)
        self.assertFalse(thin(self.base | cells), out)

    def test_all_used_unchanged(self):
        lay = [self.used_sq, (1, 'Backpack_1Slot_1x1', [(7, 4)])]
        self.assertEqual(X.settle(self.base, FRAME, lay, {(4, 2), (7, 4)}), lay)


class ExpKeyTest(unittest.TestCase):
    base = block(4, 4, 3, 2)
    flat = [(0, 'Backpack_3Slot_1x3', [(4, 3), (5, 3), (6, 3)])]

    def test_tie_prefers_compact(self):
        tower = [(0, 'Backpack_3Slot_1x3', [(4, 3), (4, 2), (4, 1)])]
        self.assertGreater(O.exp_key(1.0, self.base, self.flat), O.exp_key(1.0, self.base, tower))

    def test_no_price_for_pieces(self):
        self.assertGreaterEqual(O.exp_key(1.0, self.base, self.flat), O.exp_key(1.0, self.base, []))


def board(usable, items, stash):
    return {'grid': {'cols': 6, 'rows': 5}, 'frame': True, 'cells_usable': usable, 'items': items, 'stash': stash}


def occupied(res):
    return {M.parse(c) for it in res['board']['items'] for c in it['cells']}


def placed_cells(res):
    return [{M.parse(c) for c in p['cells']} for p in res['board'].get('expansions_placed') or []]


DART = {'id': 'Dart', 'r': 'Rare'}


@mock.patch.object(X, 'forbidden', return_value=set())
class OptimizeExpansionTest(unittest.TestCase):
    """Kurze echte Laeufe (2 Prozesse): jedes Teil im Lager wird angelegt, gueltig und kompakt."""

    def run_opt(self, b):
        res = O.optimize(b, seconds=2.0, procs=2)
        base = {M.parse(c) for c in b['cells_usable']}
        self.assertEqual(X.build_order(base, res['expansion']), res['expansion'])   # Anlege-Reihenfolge gueltig
        self.assertFalse([s for s in res['board']['stash'] if M.is_expansion(s['id'])])   # nichts bleibt im Lager
        return res

    def test_expansion_chosen_when_items_need_it(self, _):
        b = board(['A1'], [{**DART, 'cells': ['A1']}],
                  [{'id': 'Revolver', 'r': 'Rare'}, {'id': 'Backpack_4Slot_2x2', 'r': 'Common'}])
        res = self.run_opt(b)
        self.assertEqual([p['id'] for p in res['board']['expansions_placed']], ['Backpack_4Slot_2x2'])
        self.assertIn('Revolver', [i['id'] for i in res['board']['items']])

    def test_expansion_placed_even_when_unneeded(self, _):
        b = board(['A1', 'B1', 'C1', 'D1', 'A2', 'B2', 'C2', 'D2'], [{**DART, 'cells': ['A1']}],
                  [{'id': 'Revolver', 'r': 'Rare'}, {'id': 'Backpack_4Slot_2x2', 'r': 'Common'}])
        res = self.run_opt(b)
        self.assertEqual([p['id'] for p in res['board']['expansions_placed']], ['Backpack_4Slot_2x2'])
        self.assertIn('Revolver', [i['id'] for i in res['board']['items']])
        base = {M.parse(c) for c in b['cells_usable']}
        cells = placed_cells(res)[0]
        self.assertTrue(touches(cells, base), cells)                     # direkt am Grund
        self.assertFalse(thin(base | cells), cells)                      # keine Auslaeufer-Felder

    def test_single_cell_in_stash_placed_compact(self, _):
        b = board(['A1', 'B1', 'A2'], [{**DART, 'cells': ['A1']}], [{'id': 'Backpack_1Slot_1x1', 'r': 'Common'}])
        res = self.run_opt(b)                                            # Live-Fehler 11.12.: 1x1 blieb im Lager
        self.assertEqual(res['board']['expansions_placed'], [{'id': 'Backpack_1Slot_1x1', 'cells': ['B2']}])
        self.assertGreaterEqual(contacts(placed_cells(res)[0], {(0, 0), (1, 0), (0, 1)}), 2)

    def test_line_lies_flat_when_unneeded(self, _):
        b = board(['A1', 'B1', 'C1', 'D1', 'A2', 'B2', 'C2', 'D2'], [{**DART, 'cells': ['A1']}],
                  [{'id': 'Backpack_3Slot_1x3', 'r': 'Common'}])
        res = self.run_opt(b)
        base = {M.parse(c) for c in b['cells_usable']}
        cells = placed_cells(res)[0]
        self.assertTrue(all(touches({c}, base) for c in cells), cells)  # kein Turm, kein Zipfel

    def test_all_pieces_placed(self, _):
        b = board(['A1', 'B1'], [{**DART, 'cells': ['A1']}, {**DART, 'cells': ['B1']}],
                  [{'id': 'Revolver', 'r': 'Rare'}, {'id': 'Backpack_4Slot_2x2', 'r': 'Common'},
                   {'id': 'Backpack_3Slot_1x3', 'r': 'Common'}, {'id': 'Backpack_1Slot_1x1', 'r': 'Common'}])
        res = self.run_opt(b)
        self.assertIn('Revolver', [i['id'] for i in res['board']['items']])
        self.assertEqual(sorted(p['id'] for p in res['board']['expansions_placed']),
                         ['Backpack_1Slot_1x1', 'Backpack_3Slot_1x3', 'Backpack_4Slot_2x2'])
        self.assertTrue(occupied(res) <= {(0, 0), (1, 0)} | X.cells_of(res['expansion']))


class StagePlanTest(unittest.TestCase):
    def test_fine_stage_starts_from_best(self):
        st = M.load_board(board(['A1'], [{**DART, 'cells': ['A1']}], []))
        best = dict(place={0: (0, 0, 0)}, var=1, lval=0.0)
        plan = O._stage_plan(1, 8, None, best, [], st, [[], []], None)
        self.assertEqual([v for _, v, _ in plan], [1] * 8)


if __name__ == '__main__':
    unittest.main()
