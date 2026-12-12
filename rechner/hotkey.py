"""Globale Taste F8 unter Windows ueber RegisterHotKey (nur Standard-Bibliothek, kein Tastatur-Hook).

Windows meldet nur die registrierte Taste; andere Eingaben sieht das Programm nicht.
Solange der Rechner laeuft, bekommt das Spiel F8 nicht (Windows reserviert die Taste)."""
import ctypes
import logging
import sys
import threading
from ctypes import wintypes

LOG = logging.getLogger('rechner.hotkey')
VK_F8 = 0x77
VK_F9 = 0x78
MOD_NOREPEAT = 0x4000
WM_HOTKEY = 0x0312
WM_QUIT = 0x0012


class Hotkey:
    """Ruft on_press in einem eigenen Thread auf, sobald die Taste gedrueckt wird."""

    def __init__(self, on_press, vk: int = VK_F8):
        self.on_press, self.vk = on_press, vk
        self.ready = threading.Event()
        self.ok = False
        self._tid = None
        self._thread = threading.Thread(target=self._loop, name='hotkey', daemon=True)

    def start(self) -> bool:
        """Registriert die Taste; False, wenn sie belegt ist oder kein Windows."""
        self._thread.start()
        self.ready.wait(5)
        return self.ok

    def _loop(self):
        user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
        self._tid = kernel32.GetCurrentThreadId()
        self.ok = bool(user32.RegisterHotKey(None, self.vk, MOD_NOREPEAT, self.vk))   # ID = Tastencode
        if not self.ok:
            LOG.warning('F8 laesst sich nicht registrieren (Fehler %d, von anderem Programm belegt?)',
                        kernel32.GetLastError())
        self.ready.set()
        if not self.ok:
            return
        msg = wintypes.MSG()
        try:
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == WM_HOTKEY and msg.wParam == self.vk:
                    threading.Thread(target=self._fire, daemon=True).start()
        finally:
            user32.UnregisterHotKey(None, self.vk)

    def _fire(self):
        try:
            self.on_press()
        except Exception:  # Fehler im Scan darf die Taste nicht abschalten
            LOG.exception('Scan per F8 fehlgeschlagen')

    def stop(self):
        if self._tid is not None and self._thread.is_alive():
            ctypes.windll.user32.PostThreadMessageW(self._tid, WM_QUIT, 0, 0)
            self._thread.join(2)


def start_hotkey(on_press, vk: int = VK_F8) -> 'Hotkey | None':
    """Taste (Standard F8) aktivieren; None ausserhalb von Windows oder wenn die Taste belegt ist."""
    if sys.platform != 'win32':
        LOG.info('Kein Windows: F8 nicht aktiv, Scan ueber die Seite')
        return None
    hk = Hotkey(on_press, vk)
    return hk if hk.start() else None
