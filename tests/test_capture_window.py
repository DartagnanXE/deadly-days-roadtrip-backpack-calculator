"""Aufnahme nur des Spielfensters: Fensterbild (PrintWindow) zuerst, Bildschirm mit Schwaerzung nur als Rueckfall."""
import unittest
from unittest import mock

import numpy as np

from rechner import autocap


def _bgrx(h, w, bgr):
    a = np.zeros((h, w, 4), np.uint8)
    a[:, :, :3] = bgr
    return a


class WindowPixelsTest(unittest.TestCase):
    def test_bgrx_to_rgb(self):
        raw = _bgrx(2, 3, (10, 20, 30)).copy()
        raw[0, 0, :3] = (200, 100, 50)                     # Streuung, damit das Bild nicht als leer gilt
        arr = autocap.window_pixels(raw.tobytes(), 3, 2)
        self.assertEqual(arr.shape, (2, 3, 3))
        self.assertEqual(tuple(arr[1, 1]), (30, 20, 10))
        self.assertEqual(tuple(arr[0, 0]), (50, 100, 200))

    def test_black_window_image_is_rejected(self):
        self.assertIsNone(autocap.window_pixels(_bgrx(4, 4, (0, 0, 0)).tobytes(), 4, 4))


class CaptureRouteTest(unittest.TestCase):
    def _run(self, window_img, screen=(None, 'x')):
        with mock.patch.object(autocap, '_ON_WINDOWS', True), \
                mock.patch.object(autocap, 'find_game', return_value=1), \
                mock.patch.object(autocap, '_u32', create=True) as u32, \
                mock.patch.object(autocap, '_client_rect', return_value=(0, 0, 300, 200)), \
                mock.patch.object(autocap, 'grab_window', return_value=window_img), \
                mock.patch.object(autocap, '_grab_screen', return_value=screen) as gs:
            u32.IsIconic.return_value = 0
            img, why = autocap.capture()
        return img, why, gs

    def test_window_image_used_without_screen_or_blackout(self):
        win = np.full((200, 300, 3), 77, np.uint8)
        win[0, 0] = 0
        img, why, gs = self._run(win)
        self.assertEqual(why, 'ok')
        gs.assert_not_called()                             # kein Bildschirm, also auch keine Fremdfenster im Bild
        self.assertEqual(img.getpixel((5, 5)), (77, 77, 77))

    def test_fallback_to_screen_when_window_image_empty(self):
        scr = np.full((200, 300, 3), 9, np.uint8)
        autocap.bericht.SHOTS._shots.clear()
        with mock.patch.dict(autocap._STATE):
            img, why, gs = self._run(None, (scr, '1 Fenster geschwaerzt'))
            self.assertTrue(autocap.screen_used())
        self.assertEqual(autocap.bericht.SHOTS.all(), [])   # Bildschirmbilder nie in den teilbaren Bericht
        gs.assert_called_once()
        self.assertEqual(why, '1 Fenster geschwaerzt')
        self.assertEqual(img.getpixel((1, 1)), (9, 9, 9))

    def test_window_that_opens_during_the_capture_is_blackened(self):
        cap = mock.Mock()
        cap.grab_region.return_value = np.full((200, 300, 3), 9, np.uint8)
        with mock.patch.object(autocap, 'occluders', side_effect=[[], [(0, 0, 20, 10)]]), \
                mock.patch.dict('sys.modules', {'rechner.capture': cap}), mock.patch('rechner.capture', cap, create=True):
            arr, why = autocap._grab_screen(1, (0, 0, 300, 200))
        self.assertEqual((arr[5, 5].tolist(), arr[50, 50].tolist()), ([0, 0, 0], [9, 9, 9]))
        self.assertIn('1 Fenster', why)

    def test_fallback_too_covered_gives_no_image(self):
        img, why, _ = self._run(None, (None, 'Spiel zu 80% verdeckt'))
        self.assertIsNone(img)
        self.assertEqual(why, 'Spiel zu 80% verdeckt')


if __name__ == '__main__':
    unittest.main()
