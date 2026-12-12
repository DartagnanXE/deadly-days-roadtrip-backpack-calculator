"""Genaue Diagnose: jede Stufe sagt, ob sie klappt und was zu tun ist (live 12.12.2026: 2560x1440 beim Kollegen)."""
import os
import sys

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from rechner import diagnose as D  # noqa: E402

WIN_1440 = dict(client=(2560, 1440), monitor=(2560, 1440), mode='Vollbild / Fenster-Vollbild', dpi_scale=125,
                dpi_aware=2, minimized=False)


def test_no_game():
    r = D.report(None, {})
    assert not r['ok'] and r['cause'] == 'Spiel nicht gefunden'


def test_1440_with_scaling_off_names_the_setting():
    r = D.report(WIN_1440, {'mode': 'aus'})
    assert r['cause'] == 'Auflösung 2560×1440, Umrechnung aus'
    assert 'Anpassung einschalten' in r['fix']


def test_1440_with_auto_is_fine_until_image():
    rows = D.window_rows(WIN_1440, {'mode': 'auto', 'factor': 1.3333, 'aspect': '16:9', 'warning': ''})
    res = [r for r in rows if r['key'] == 'res'][0]
    assert res['ok'] and '×0.75' in res['label']
    assert [r for r in rows if r['key'] == 'dpi'][0]['ok']


def test_dpi_unaware_flagged():
    win = {**WIN_1440, 'dpi_aware': 0}
    assert [r for r in D.window_rows(win, {'mode': 'auto', 'factor': 1.3333}) if r['key'] == 'dpi'][0]['ok'] is False


def test_black_capture():
    r = D.report(WIN_1440, {'mode': 'auto', 'factor': 1.3333}, img=np.zeros((1080, 1920, 3), np.uint8))
    assert r['cause'] == 'Aufnahme ist schwarz'


def test_small_window_warned():
    win = {**WIN_1440, 'client': (1280, 720), 'mode': 'Fenster'}
    rows = D.window_rows(win, {'mode': 'auto', 'factor': 0.6667, 'aspect': '16:9'})
    assert any(r['key'] == 'small' and r['ok'] is False for r in rows)
