"""Bildschirmaufnahme des Spiel-Monitors mit mss (gepinnt: mss==10.2.0).

Monitor-Nummern wie in mss: 0 = alle Monitore zusammen, 1.. = einzelne Monitore.
Standard ist Monitor 1 (Hauptmonitor, 1920x1080, Fenster-Vollbild).
"""
from __future__ import annotations

from PIL import Image

try:
    import mss
except ImportError as exc:  # pragma: no cover - nur ohne installiertes Paket
    raise ImportError('Paket "mss" fehlt: python -m pip install --user mss==10.2.0') from exc

# mss 10.x: Klasse MSS; aeltere Versionen: Fabrikfunktion mss.mss
_FACTORY = getattr(mss, 'MSS', None) or mss.mss


def grab(monitor: int = 1) -> Image.Image:
    """Nimmt den Monitor `monitor` auf und gibt ein RGB-Bild zurueck.

    Wirft ValueError, wenn es den Monitor nicht gibt.
    """
    with _FACTORY() as sct:
        monitors = sct.monitors
        if not 0 <= monitor < len(monitors):
            raise ValueError(f'Monitor {monitor} nicht vorhanden (gefunden: {len(monitors) - 1})')
        shot = sct.grab(monitors[monitor])
        return Image.frombytes('RGB', shot.size, shot.bgra, 'raw', 'BGRX')


def grab_region(rect: tuple[int, int, int, int]) -> Image.Image:
    """Nimmt das Bildschirm-Rechteck (x0, y0, x1, y1) auf (z. B. nur das Spielfenster)."""
    x0, y0, x1, y1 = rect
    with _FACTORY() as sct:
        shot = sct.grab({'left': x0, 'top': y0, 'width': x1 - x0, 'height': y1 - y0})
        return Image.frombytes('RGB', shot.size, shot.bgra, 'raw', 'BGRX')


if __name__ == '__main__':
    import sys

    target = sys.argv[1] if len(sys.argv) > 1 else 'capture.png'
    mon = int(sys.argv[2]) if len(sys.argv) > 2 else 1
    img = grab(mon)
    img.save(target)
    sys.stdout.write(f'{target}: {img.width}x{img.height}\n')
