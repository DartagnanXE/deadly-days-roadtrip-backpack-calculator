"""Findet den Installationsordner von Deadly Days: Roadtrip auf dem PC des Spielers, ohne Rückfrage, wo es geht.

Reihenfolge (die erste gültige Fundstelle gewinnt):
  1. gemerkter Ordner aus daten/spielort.json (wenn er noch gültig ist),
  2. das laufende Spiel: Pfad der Spiel-exe aus der Prozessliste,
  3. Steam: Steam-Ordner aus der Registry, alle Bibliotheken aus libraryfolders.vdf, appmanifest der App 3026450,
  4. übliche Steam-Ordner auf allen Laufwerken,
  5. erst dann fragt die App mit einem Ordner-Dialog (ask_folder).
Gültig ist ein Ordner, wenn darin DDSurvivors/Content/Paks/DDSurvivors-Windows.utoc liegt. Alles hier liest nur."""
from __future__ import annotations

import ctypes
import json
import logging
import os
import re
import string
import sys

LOG = logging.getLogger('rechner.spielort')
APP_ID = '3026450'
INSTALL_DIR = 'Deadly Days Roadtrip'
PAK_REL = os.path.join('DDSurvivors', 'Content', 'Paks')
MARKER = os.path.join(PAK_REL, 'DDSurvivors-Windows.utoc')
GAME_EXES = ('ddsurvivors-win64-shipping.exe', 'ddsurvivors.exe')
STEAM_SUBDIRS = ('Steam', 'SteamLibrary', 'Games\\Steam', 'Games\\SteamLibrary', 'Program Files (x86)\\Steam',
                 'Program Files\\Steam')
MAX_UP = 6                      # so viele Ordnerebenen über der Spiel-exe wird nach dem Spielordner gesucht

_ON_WINDOWS = sys.platform == 'win32'


def is_game_root(path: str | None) -> bool:
    """True, wenn path der Installationsordner des Spiels ist."""
    return bool(path) and os.path.isfile(os.path.join(path, MARKER))


def root_from_exe(exe_path: str) -> str | None:
    """Vom Pfad einer Spiel-exe aufwärts bis zum Installationsordner gehen."""
    p = os.path.dirname(os.path.abspath(exe_path))
    for _ in range(MAX_UP):
        if is_game_root(p):
            return p
        parent = os.path.dirname(p)
        if parent == p:
            break
        p = parent
    return None


def parse_library_paths(vdf_text: str) -> list[str]:
    """Bibliotheksordner aus dem Text von steamapps/libraryfolders.vdf (Schlüssel "path")."""
    return [m.replace('\\\\', '\\') for m in re.findall(r'"path"\s+"([^"]+)"', vdf_text)]


def parse_installdir(acf_text: str) -> str | None:
    """Ordnername aus einem appmanifest_*.acf (Schlüssel "installdir")."""
    m = re.search(r'"installdir"\s+"([^"]+)"', acf_text)
    return m.group(1) if m else None


def _read(path: str) -> str:
    try:
        with open(path, encoding='utf-8', errors='replace') as f:
            return f.read()
    except OSError:
        return ''


def game_in_library(lib: str) -> str | None:
    """Spielordner in einer Steam-Bibliothek (laut appmanifest, sonst Standardname) oder None."""
    apps = os.path.join(lib, 'steamapps')
    name = parse_installdir(_read(os.path.join(apps, f'appmanifest_{APP_ID}.acf'))) or INSTALL_DIR
    for cand in dict.fromkeys((name, INSTALL_DIR)):
        p = os.path.join(apps, 'common', cand)
        if is_game_root(p):
            return p
    return None


def _steam_roots() -> list[str]:
    """Steam-Installationsordner aus der Registry (Benutzer und Maschine)."""
    if not _ON_WINDOWS:
        return []
    import winreg
    keys = ((winreg.HKEY_CURRENT_USER, r'Software\Valve\Steam', 'SteamPath'),
            (winreg.HKEY_LOCAL_MACHINE, r'SOFTWARE\WOW6432Node\Valve\Steam', 'InstallPath'),
            (winreg.HKEY_LOCAL_MACHINE, r'SOFTWARE\Valve\Steam', 'InstallPath'))
    out = []
    for hive, sub, val in keys:
        try:
            with winreg.OpenKey(hive, sub) as k:
                out.append(os.path.normpath(winreg.QueryValueEx(k, val)[0]))
        except OSError:
            continue
    return list(dict.fromkeys(out))


def from_steam() -> str | None:
    """Spielordner über Steam-Registry und alle Bibliotheken."""
    libs = []
    for root in _steam_roots():
        libs.append(root)
        libs += parse_library_paths(_read(os.path.join(root, 'steamapps', 'libraryfolders.vdf')))
    for lib in dict.fromkeys(os.path.normpath(x) for x in libs):
        found = game_in_library(lib)
        if found:
            return found
    return None


def _drives() -> list[str]:
    if not _ON_WINDOWS:
        return []
    mask = ctypes.windll.kernel32.GetLogicalDrives()
    return [f'{c}:\\' for i, c in enumerate(string.ascii_uppercase) if mask >> i & 1]


def from_drives() -> str | None:
    """Übliche Steam-Bibliotheksordner auf allen Laufwerken durchprobieren."""
    for drive in _drives():
        for sub in STEAM_SUBDIRS:
            found = game_in_library(os.path.join(drive, sub))
            if found:
                return found
    return None


def _process_paths() -> list[str]:
    """Vollständige exe-Pfade aller laufenden Spielprozesse (Toolhelp-Schnappschuss, nur lesend)."""
    if not _ON_WINDOWS:
        return []
    from ctypes import wintypes

    class ENTRY(ctypes.Structure):
        _fields_ = [('dwSize', wintypes.DWORD), ('cntUsage', wintypes.DWORD), ('th32ProcessID', wintypes.DWORD),
                    ('th32DefaultHeapID', ctypes.c_size_t), ('th32ModuleID', wintypes.DWORD),
                    ('cntThreads', wintypes.DWORD), ('th32ParentProcessID', wintypes.DWORD),
                    ('pcPriClassBase', ctypes.c_long), ('dwFlags', wintypes.DWORD),
                    ('szExeFile', ctypes.c_wchar * 260)]
    k32 = ctypes.windll.kernel32
    k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    snap = k32.CreateToolhelp32Snapshot(0x2, 0)               # TH32CS_SNAPPROCESS
    if not snap or snap == wintypes.HANDLE(-1).value:
        return []
    pids, e = [], ENTRY()
    e.dwSize = ctypes.sizeof(ENTRY)
    try:
        ok = k32.Process32FirstW(snap, ctypes.byref(e))
        while ok:
            if e.szExeFile.lower() in GAME_EXES:
                pids.append(e.th32ProcessID)
            ok = k32.Process32NextW(snap, ctypes.byref(e))
    finally:
        k32.CloseHandle(snap)
    return [p for p in (_image_path(k32, pid) for pid in pids) if p]


def _image_path(k32, pid: int) -> str | None:
    from ctypes import wintypes
    h = k32.OpenProcess(0x1000, False, pid)                  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return None
    try:
        buf, size = ctypes.create_unicode_buffer(1024), wintypes.DWORD(1024)
        return buf.value if k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)) else None
    finally:
        k32.CloseHandle(h)


def from_process() -> str | None:
    """Spielordner aus dem laufenden Spiel."""
    for exe in _process_paths():
        found = root_from_exe(exe)
        if found:
            return found
    return None


def load_saved(path_file: str) -> str | None:
    try:
        with open(path_file, encoding='utf-8') as f:
            p = json.load(f).get('ordner')
    except (OSError, ValueError, AttributeError):
        return None
    return p if isinstance(p, str) and is_game_root(p) else None


def save(path_file: str, game_root: str, source: str) -> None:
    """Fundort merken (atomar geschrieben); Fehler nur loggen, die App läuft auch ohne."""
    tmp = path_file + '.tmp'
    try:
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump({'ordner': game_root, 'quelle': source}, f, ensure_ascii=False)
        os.replace(tmp, path_file)
    except OSError as exc:
        LOG.warning('Spielort nicht gespeichert: %s', exc)


def find(path_file: str | None = None) -> tuple[str | None, str]:
    """(Spielordner, Quelle) oder (None, 'nicht gefunden'); Quelle: gemerkt/laufendes Spiel/Steam/Laufwerke."""
    steps = (('gemerkt', lambda: load_saved(path_file) if path_file else None), ('laufendes Spiel', from_process),
             ('Steam', from_steam), ('Laufwerke', from_drives))
    for name, fn in steps:
        try:
            found = fn()
        except OSError as exc:
            LOG.warning('Spielsuche %s: %s', name, exc)
            continue
        if found:
            LOG.info('Spiel gefunden (%s): %s', name, found)
            return found, name
    return None, 'nicht gefunden'


def ask_folder(title: str = 'Bitte den Ordner „Deadly Days Roadtrip“ auswählen') -> str | None:
    """Windows-Ordnerdialog; gibt einen gültigen Spielordner oder None (abgebrochen/ungültig) zurück."""
    if not _ON_WINDOWS:
        return None
    from ctypes import wintypes

    class BROWSEINFOW(ctypes.Structure):
        _fields_ = [('hwndOwner', wintypes.HWND), ('pidlRoot', ctypes.c_void_p), ('pszDisplayName', wintypes.LPWSTR),
                    ('lpszTitle', wintypes.LPCWSTR), ('ulFlags', wintypes.UINT), ('lpfn', ctypes.c_void_p),
                    ('lParam', wintypes.LPARAM), ('iImage', ctypes.c_int)]
    shell32, ole32 = ctypes.windll.shell32, ctypes.windll.ole32
    shell32.SHBrowseForFolderW.restype = ctypes.c_void_p
    ole32.CoInitialize(None)
    name = ctypes.create_unicode_buffer(260)
    info = BROWSEINFOW(None, None, ctypes.cast(name, wintypes.LPWSTR), title, 0x41, None, 0, 0)  # NEWDIALOGSTYLE|RETURNONLYFSDIRS
    pidl = shell32.SHBrowseForFolderW(ctypes.byref(info))
    if not pidl:
        return None
    path = ctypes.create_unicode_buffer(1024)
    ok = shell32.SHGetPathFromIDListW(ctypes.c_void_p(pidl), path)
    ole32.CoTaskMemFree(ctypes.c_void_p(pidl))
    if not ok:
        return None
    for cand in (path.value, os.path.dirname(path.value)):       # auch ein Unterordner (z. B. DDSurvivors) zählt
        if is_game_root(cand):
            return cand
        up = root_from_exe(os.path.join(cand, 'x'))
        if up:
            return up
    return None
