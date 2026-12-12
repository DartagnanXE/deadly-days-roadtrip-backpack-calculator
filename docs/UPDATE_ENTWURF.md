# Entwurf: Update per Knopfdruck (Patch ohne Neuinstallation)

Stand 12.12.2026, vor Recherche-Abgleich und Sparring. Ziel (Leon): Version sichtbar; Knopf „Nach Update suchen";
neue Version per Knopf einspielen, nur geänderte Dateien tauschen, kein Neuinstallieren, wenn möglich ohne Neustart;
wasserdicht. Offline-Vorgabe bleibt: Netz nur auf Knopfdruck, nie automatisch.

## Aufbau
1. **Code als Dateien statt im Exe-Archiv.** PyInstaller `module_collection_mode={'rechner': 'py'}`: das Paket
   `rechner/` liegt als .py-Dateien im Programmordner (contents_directory='.'), nicht im PYZ der Exe. Exe =
   Python-Laufzeit + Fremdbibliotheken + Starter (stabil, Vertrauensanker mit öffentlichem Schlüssel).
2. **Starter (`werkzeuge/rucksack_start.py`, in der Exe, nicht patchbar):** wendet vor jedem Import von `rechner`
   einen bereitgelegten, geprüften Patch an; startet die App; scheitert der Start (Importfehler o. Ä.), stellt er die
   Sicherung wieder her und startet die alte Version (Rollback).
3. **Release-Bestandteile (GitHub Release, öffentliches Repo):** `manifest.json` (Version, Mindest-Starterversion,
   Laufzeit-Kennung, Dateiliste: Pfad, SHA-256, Größe), `manifest.sig` (Ed25519-Signatur über manifest.json),
   `patch.zip` (alle patchbaren Dateien, ~1–2 MB), dazu wie bisher das volle ZIP.
4. **Updater (`rechner/updater.py`):** Knopf → `releases/latest` (HTTPS, Host-Allowlist github.com,
   objects/release-assets.githubusercontent.com) → Manifest + Signatur laden → Signatur mit eingebautem öffentlichen
   Schlüssel prüfen → Version > aktuelle (kein Rollback-Angriff) → Laufzeit-Kennung gleich? sonst „neues Voll-ZIP
   nötig" → patch.zip laden, Größe/Hash prüfen → nur Dateien mit anderem Hash nach `update/staging/` →
   alle Hashes prüfen.
5. **Anwenden:** nur Web/Daten geändert → sofort live (Server liest plan.html je Anfrage; Daten neu laden), Seite
   lädt neu, kein Neustart. Python-Code geändert → „Neustart in 3 s": Exe startet sich neu, der Starter tauscht vor
   dem Import (keine Mischversionen mit den Rechenprozessen), Sicherung nach `update/backup-<alt>/`.
6. **Nutzerdaten** (daten/*.json, builds, spiel/, logs/) werden nie angefasst.
7. **Schlüssel:** privater Signaturschlüssel nur lokal beim Herausgeber (außerhalb des Repos, chmod 600), nie im
   Repo/CI. Öffentlicher Schlüssel fest im Starter.

## Offene Fragen an Recherche/Sparring
- Ed25519-Prüfung ohne große Abhängigkeit (rein Python nach RFC 8032 vs. Bibliothek).
- importlib.reload bewusst NICHT für Python-Code (Threads, multiprocessing spawn lädt Dateien neu -> Mischstand).
- Antivirus-Verhalten bei nachgeladenem Code.

## Entscheidungen nach Recherche (/tmp/.../updater_recherche.md, Abruf 12.12.2026)
- **Signatur:** Ed25519 über manifest.json. Prüfen in reinem Python nach RFC 8032 (nur Verifikation, alle Eingaben
  öffentlich -> Timing unkritisch), mit strengen Prüfungen (S < L, kanonische Punkte, 64-Byte-Signatur) und
  Kreuztests gegen `cryptography` (RFC-8032-Testvektoren + 500 Zufallsfälle + Manipulationen). Grund: keine neue
  Binär-Abhängigkeit im Paket (AV, Offline-Sauberkeit). Signieren nur beim Herausgeber mit `cryptography`.
- **Freshness:** Manifest trägt `version` (monoton, höchste gesehene wird gespeichert) und `expires` (Ablauf);
  abgelaufen -> kein Update angeboten. Zwei öffentliche Schlüssel im Starter (aktiv + Notfall).
- **Austausch an Ort und Stelle statt versions/<x>-Ordner:** Pfade (daten/, logs/) hängen an `rechner/`; ein
  Versionsordner würde Nutzerdaten-Pfade verschieben. Stattdessen: Journal `update/apply.json`, Sicherung
  `update/backup-<alt>/`, Austausch nur durch den Starter vor dem ersten Import von `rechner` (keine Datei in Benutzung,
  keine Mischversion mit Rechenprozessen). Absturz mitten im Tausch -> nächster Start stellt aus der Sicherung her.
  Startprüfung: neue Version muss `rechner.app` importieren und Selbsttest bestehen, sonst Rollback + Patch gesperrt.
- **Live ohne Neustart:** nur plan.html und CHANGELOG.md (werden je Anfrage gelesen). Alles andere: Neustart in 3 s.
- **Laufzeit-Kennung:** Starter-Konstante RUNTIME; Manifest nennt benötigte RUNTIME; anders -> Hinweis „neues
  Voll-ZIP nötig" mit Link, kein Patch.
- **Netz:** nur auf Knopfdruck, HTTPS, Host-Allowlist, Größenlimit, Zeitlimit; 60 API-Anfragen/h reichen.

## Release-Ablauf (Stand 12.12.2026, nach zwei GPT-Gegenprüfungen)
1. **Laufzeit-Kennung** (`werkzeuge/patch_basis.py`): beim Bau aus dem INHALT der Laufzeit berechnet, nicht aus
   den Bytes: jede DLL/.pyd und rechner/bin byte-genau, mitgelieferte `daten/` byte-genau, Quelltext-Hash jedes
   gepackten Moduls (PYZ, base_library.zip, Bootstrap, Runtime-Hooks, Einstieg, `starter/`), Bauplan, PyInstaller-
   Version und Bootloader. Gemessen: Exe-Versionsressource und Bytecode (marshal) ändern sich bei jedem Bau, alle
   DLLs/.pyd nicht. Gleiche Laufzeit = gleiche Kennung, auch bei einem späteren Voll-ZIP (keine getrennten Kanäle).
   `runtime.json` = {Kennung, SHA-256 der Exe}; der Fingerabdruck liegt zur Diagnose in `build/pyi/laufzeit.json`.
2. **Voll-ZIP:** `build_exe.py` → `make_package.py --force --release` (nur für das wirklich veröffentlichte ZIP); das prüft die Laufzeit-Dateien gegen den Bau und hält die Laufzeit des ausgelieferten ZIPs in
   `werkzeuge/laufzeit_release.json` fest (mit dem Release committen).
3. **Patch:** Code in `rechner/` ändern, Version erhöhen, `build_exe.py`, `make_patch.py`. make_patch prüft, dass
   `runtime.json` zur Exe gehört, und verweigert mit Liste der Unterschiede, wenn die Laufzeit vom ausgelieferten
   Voll-ZIP abweicht (dann könnte niemand den Patch einspielen: neues Voll-ZIP nötig).
4. Release-Assets: Voll-ZIP, `manifest.json`, `manifest.sig`, `patch.zip` (und `RucksackRechner_patch_<v>.zip` für
   „Patch aus Datei“).

Abbruchsicherheit (Starter): Vor jedem Ordnertausch (Update und Rollback) schreibt der Starter `update/tausch.json`
(Transaktions-ID, relative Reserve-Pfade aus einer festen Liste, Zustand danach) dauerhaft (fsync); der Kandidat
wird vorher ebenfalls festgeschrieben. Der nächste Start schließt jeden unterbrochenen Tausch ab (`apply.recover`):
fehlt rechner/, kommt die Reserve zurück; Umbenennen wird bei Windows-Sperren (Virenscanner) bis ~5 s wiederholt;
ein unlesbares Journal oder eine unlesbare Version gilt nie als „nichts offen“; solange ein Tausch offen ist, macht
der Start nichts weiter. Update-Aktionen gehen nur im Prozess mit der Installationssperre; die Bestätigung gilt nur
für die Seite dieses Starts (Start-Kennung) und erst nach fertigem Zeichnen.

### Bewusst offene Restrisiken (nach drei GPT-Gegenprüfungen, 12.12.2026)
Behandelt sind alle realistischen Pfade (Strom weg zwischen den Umbenennungen, Virenscanner-Sperren, kaputter neuer
Stand, alter Browsertab, zweite Instanz bei Update-Aktionen, unterbrochenes Bereitlegen). Bewusst offen:
- Verzeichniseinträge bei Stromausfall ohne Plattform-Garantie (NTFS protokolliert Metadaten; Journal mit fsync).
- Fingerabdruck über Quelltext statt über den tatsächlich gepackten Bytecode (Editor ändert Datei während des Baus;
  geänderte PyInstaller-Lademodule bei gleicher Version). Auffangnetz: Bewährung und Sofort-Rollback.
- Zweite Instanz auf einem anderen Port startet eigenen Server (ohne Update-Rechte).
- Sofort-Rollback scheitert an offenen Handles im Codeordner: dann zählt die Fehlstart-Bewährung (2 Starts).
Empfehlung für eine spätere Version: Versionsordner plus atomarer Zeiger statt Ordnertausch (Muster von
Squirrel/Velopack); das entfernt die Umbenennungs-Fälle ganz, braucht aber einmal ein Voll-ZIP.
