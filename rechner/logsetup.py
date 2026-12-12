"""Logging für die App: Konsole und Datei logs/rechner.log (je 1 MB, 3 alte Dateien). Mehrfacher Aufruf ist harmlos."""
import logging
import os
from logging.handlers import RotatingFileHandler

LOG_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'logs')
_done = False


def setup(log_dir: str = LOG_DIR) -> None:
    global _done
    if _done:
        return
    os.makedirs(log_dir, exist_ok=True)
    fmt = logging.Formatter('%(asctime)s %(levelname)s %(name)s %(message)s')
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    for h in (logging.StreamHandler(), RotatingFileHandler(os.path.join(log_dir, 'rechner.log'), maxBytes=1_000_000,
                                                           backupCount=3, encoding='utf-8')):
        h.setFormatter(fmt)
        root.addHandler(h)
    _done = True
