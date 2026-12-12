"""Einstieg der Exe (PyInstaller-Skript). freeze_support() muss vor allen anderen Importen laufen: Der Optimierer
startet Rechenprozesse per multiprocessing (spawn), und jeder Kindprozess startet dieselbe Exe neu (Kinder enden in
freeze_support und erreichen den Rest nie).

Danach spielt der feste Starter (Paket `starter`, in der Exe, nicht patchbar) ein bereitgelegtes, signiertes Update
ein – bevor irgendein Modul aus rechner/ geladen ist (docs/UPDATE_ENTWURF.md). Scheitert ein frisch eingespielter
Stand schon beim Start, rollt der Starter sofort zurueck und startet die Exe mit dem vorigen Stand neu."""
import multiprocessing
import os
import sys


def _relaunch(root):
    import subprocess
    flags = getattr(subprocess, 'DETACHED_PROCESS', 0) | getattr(subprocess, 'CREATE_NEW_PROCESS_GROUP', 0)
    subprocess.Popen([sys.executable], cwd=root, creationflags=flags, close_fds=True)


if __name__ == '__main__':
    multiprocessing.freeze_support()
    frozen = getattr(sys, 'frozen', False)
    root = os.path.dirname(os.path.abspath(sys.executable))
    if frozen:
        from starter import apply as _upd
        _upd.LAST = _upd.on_start(root)
    try:
        from rechner.app import main
        main()
    except Exception as e:
        if frozen and _upd.start_failed(root, f'{type(e).__name__}: {e}'):
            _relaunch(root)
            sys.exit(1)
        raise
