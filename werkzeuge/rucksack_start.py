"""Einstieg der Exe (PyInstaller-Skript). freeze_support() muss vor allen anderen Importen laufen: Der Optimierer
startet Rechenprozesse per multiprocessing (spawn), und jeder Kindprozess startet dieselbe Exe neu."""
import multiprocessing

if __name__ == '__main__':
    multiprocessing.freeze_support()
    from rechner.app import main
    main()
