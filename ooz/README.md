# ooz (Kraken-Entpacker)

Quelle: https://github.com/powzix/ooz, Commit 0503806, von Powzix. Lizenz: GNU GPL Version 3 oder später
(siehe Kopf von `kraken_lib.cpp` und `COPYING`). `lzna.cpp` und `bitknit.cpp` stammen aus demselben Repository.

Änderungen für den Rucksack-Rechner:
- `kraken_lib.cpp` = `kraken.cpp` ohne Kommandozeilenteil (`main`, DLL-Laden); `Kraken_Decompress` wird als C-Funktion exportiert.
- `stdafx.h` vereint die Windows- und die GCC-Fassung.

Bauen: `werkzeuge\build_ooz.bat` (Visual Studio Build Tools 2019 oder neuer) erzeugt `rechner\bin\ooz.dll`.
Der Rechner benutzt die DLL nur, um die Spieldateien des Spielers auf dessen PC zu entpacken.
