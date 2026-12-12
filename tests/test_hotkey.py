"""F8 ueber RegisterHotKey: nur unter Windows echt pruefbar (Windows-Python), sonst Rueckfall None."""
import ctypes
import os
import sys
import threading
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from rechner import hotkey as H  # noqa: E402

KEYEVENTF_KEYUP = 0x0002
VK_TEST = 0x7C   # F13: auf normalen Tastaturen nicht vorhanden, kollidiert nicht mit laufendem Rechner/Spiel


class NonWindowsTest(unittest.TestCase):
    @unittest.skipIf(sys.platform == 'win32', 'nur ausserhalb von Windows')
    def test_returns_none(self):
        self.assertIsNone(H.start_hotkey(lambda: None))


@unittest.skipUnless(sys.platform == 'win32', 'braucht Windows')
class WindowsTest(unittest.TestCase):
    def test_f8_fires_and_stops(self):
        fired = threading.Event()
        hk = H.Hotkey(fired.set, vk=VK_TEST)
        self.assertTrue(hk.start(), 'Testtaste liess sich nicht registrieren')
        try:
            user32 = ctypes.windll.user32
            user32.keybd_event(VK_TEST, 0, 0, 0)
            user32.keybd_event(VK_TEST, 0, KEYEVENTF_KEYUP, 0)
            self.assertTrue(fired.wait(3), 'F8 kam nicht an')
        finally:
            hk.stop()
        self.assertFalse(hk._thread.is_alive())
        again = H.Hotkey(lambda: None, vk=VK_TEST)   # nach stop wieder frei
        self.assertTrue(again.start())
        again.stop()

    def test_error_in_callback_keeps_running(self):
        def boom():
            raise RuntimeError('x')
        hk = H.Hotkey(boom, vk=VK_TEST)
        self.assertTrue(hk.start())
        try:
            hk._fire()
            self.assertTrue(hk._thread.is_alive())
        finally:
            hk.stop()


if __name__ == '__main__':
    unittest.main()
