"""Dicht belegter Rucksack mit abgesetztem linken Arm: Ohne Kachelfarben zerfiel die Tasche und das Raster sass
falsch (live 12.12.2026: 9 Items statt 24, zwei davon unbekannt)."""
import os
import sys

import pytest
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
IMG = os.path.join(ROOT, 'tests', 'data', 'rucksack_dicht', 'inventar.png')

from rechner import detect_grid as DG  # noqa: E402

NEED_IMG = pytest.mark.skipif(not os.path.exists(IMG), reason="Testbild aus einer Spielsitzung fehlt")


@NEED_IMG
def test_region_covers_whole_bag():
    a = DG.to_array(Image.open(IMG))
    x0, y0, x1, y1 = DG.bag_region(a)
    assert x0 < 700 and x1 > 1600 and y0 < 260 and y1 > 850


@NEED_IMG
def test_grid_spans_whole_bag():
    g = DG.detect(Image.open(IMG))['grid']
    assert g['cols'] == 14 and g['rows'] >= 10
    assert abs(g['pitch'] - 66.0) < 0.5


@NEED_IMG
def test_all_items_known():
    from rechner import detect_items as DI
    items = DI.detect(Image.open(IMG))['items']
    assert len(items) == 24
    assert not [i for i in items if i['id'] == 'Unknown' or i.get('unsure')]
    assert {'LMG', 'RobotArm', 'ShieldGenerator', 'HealthKit'} <= {i['id'] for i in items}


def test_foreign_tile_area_does_not_win():
    """Fremde kachelfarbene Flaeche ohne Bezug zur Tasche verdraengt die braune Tasche nicht (Zweitmeinung)."""
    import numpy as np
    a = np.zeros((720, 1280, 3), np.float32) + np.array([20, 20, 40], np.float32)
    a[200:500, 192:384] = DG.BAG
    a[100:650, 656:1152] = np.array(DG.RARITY_COLORS['Common'], np.float32)
    x0, y0, x1, y1 = DG.bag_region(a, panel=0)
    assert x0 < 300 and x1 < 600
