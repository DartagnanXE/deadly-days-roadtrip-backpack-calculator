"""Laufende Spielphase (Belohnung waehlen): Rechner meldet das klar und arbeitet nicht (live 12.12.2026)."""
import os
import sys

import numpy as np
import pytest
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
REWARD_IMG = os.path.join(ROOT, 'tests', 'data', 'phase', 'belohnung.png')
BUS_IMG = os.path.join(ROOT, 'tests', 'data', 'rucksack_dicht', 'inventar.png')

from rechner import phase as P  # noqa: E402

NEED = pytest.mark.skipif(not (os.path.exists(REWARD_IMG) and os.path.exists(BUS_IMG)),
                          reason='Testbilder aus einer Spielsitzung fehlen')


def test_synthetic_reward_panel():
    a = np.zeros((1080, 1920, 3), np.uint8) + np.array([17, 18, 55], np.uint8)
    assert P.live_phase(a) is None
    a[20:1040, 403:460] = P.REWARD
    a[20:1040, 715:768] = P.REWARD
    assert P.live_phase(a)
    assert P.no_inventory_reason(a).startswith(P.ST_LIVE)


@NEED
def test_live_images():
    assert P.live_phase(Image.open(REWARD_IMG).convert('RGB'))
    assert P.live_phase(Image.open(BUS_IMG).convert('RGB')) is None
