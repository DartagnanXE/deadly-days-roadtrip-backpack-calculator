"""Einstieg der Exe (PyInstaller-Skript). freeze_support() muss vor allen anderen Importen laufen: Der Optimierer
startet Rechenprozesse per multiprocessing (spawn), und jeder Kindprozess startet dieselbe Exe neu (Kinder enden in
freeze_support und erreichen den Rest nie).

Danach spielt der feste Starter (Paket `starter`, in der Exe, nicht patchbar) ein bereitgelegtes, signiertes Update
ein – bevor irgendein Modul aus rechner/ geladen ist (docs/UPDATE_ENTWURF.md)."""
import multiprocessing
import os
import sys

if __name__ == '__main__':
    multiprocessing.freeze_support()
    if getattr(sys, 'frozen', False):
        from starter import apply as _upd
        _upd.LAST = _upd.on_start(os.path.dirname(os.path.abspath(sys.executable)))
    from rechner.app import main
    main()
