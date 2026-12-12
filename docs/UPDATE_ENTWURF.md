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
