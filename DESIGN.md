# Rucksack-Rechner für Deadly Days: Roadtrip – Bauplan

Stand 09.12.2026 · Weg A (Begleitprogramm). Testbilder werden synthetisch aus Original-Kacheln und -Symbolen erzeugt.

## Wozu

Der Spieler will während des Spielens sehen, wie er die Items in seinem Rucksack optimal anordnet, ohne jedes Mal von Hand zu rechnen. Das Feld wächst im Lauf eines Runs (neue Taschen), die Items ändern sich ständig. Der Rechner liest den Bildschirm, erkennt Feld und Items und zeigt den besten Aufbau so, wie die bisherige Plan-Seite (`rucksack-plan.html`): Raster mit Item-Bildern, Glitzern beim Darüberfahren, Linien, Umbau-Schritte.

## Ziele

1. **Auf Knopfdruck oder automatisch:** F8 drücken (oder Auto-Modus: alle 3 s prüfen, ob das Inventar offen ist und sich etwas geändert hat).
2. **Erkennen in ~2 s:** Feldform (auch wenn es gewachsen ist), alle Items mit Zellen, Drehung und Seltenheit; Lager-Items, soweit sichtbar.
3. **Plan in ~15 s**, danach Weiterrechnen bis ~2 min zum Bestwert; die Seite aktualisiert sich selbst.
4. **Bewertung wie zuletzt abgestimmt:** Waffen, Wurf-Items und Tempo zusammen, Reichweite zählt, Hände als harte Grenze, Umzüge nur wenn sie etwas bringen.
5. **Unsichere Erkennungen sichtbar machen** und auf der Seite korrigierbar (Auswahlliste), dann neu rechnen.

## Nicht-Ziele

- Kein Eingriff ins Spiel: kein Speicherlesen, keine Mods, kein automatisches Verschieben von Items. Nur Bildschirmfotos lesen.
- Keine KI- oder Online-Aufrufe zur Laufzeit; alles lokal und kostenlos.
- Keine Shop-/Airdrop-Beratung (welches Item kaufen) in Version 1.

## Was als Fehlschlag gälte (Anti-Ziele)

- Erkennung, die still falsch liegt (lieber „unsicher" anzeigen).
- Ein Plan, der Items ungenutzt lässt, weil das Modell sie nicht wertet (Lehre aus Version 1 der Plan-Seite).
- Ruckeln im Spiel durch Dauerlast: Rechnen nur nach Änderung, mit niedriger Priorität.

## Vorgehen (Ansätze)

| Weg | Kern | Entscheidung |
|---|---|---|
| **A: Begleitprogramm + Browserseite** | Python unter Windows liest Bildschirm, erkennt per Symbolvergleich, optimiert, liefert Seite über localhost | **gewählt** |
| B: Reine HTML mit Bildschirmfreigabe | Erkennung + Optimierer in JavaScript | verworfen: Neuschreiben, Freigabe-Dialog bei jedem Start, langsamer |
| C: Bildschirmfoto von Hand auswerten | Aufnahme, Auswertung außerhalb des Spiels | verworfen: nicht in Echtzeit |

## Aufbau

```
rechner/
  start.bat                 Doppelklick startet alles, öffnet die Seite
  rechner/
    capture.py              Bildschirm des Spiel-Monitors aufnehmen (mss), Auto-Modus; F8 in hotkey.py (Windows RegisterHotKey, ohne Fremdpaket)
    detect_grid.py          Feld finden: Zellraster (Abstand, Ursprung) und nutzbare Zellen über Farbe
    detect_items.py         Kacheln → Items: Symbolvergleich gegen Original-Symbole (alle 4 Drehungen), Seltenheit aus Kachelfarbe, Form-Abgleich mit Spieldaten
    model.py                Bewertung (aus optimize.py übernommen, unverändert in der Logik)
    optimizer.py            Simulated Annealing, mehrere Prozesse, Zeitbudget, Umzugs-Strafe
    server.py               localhost:8765: Seite + /state (JSON); Seite fragt alle 1 s nach
    web/plan.html           Plan-Seite (aus rucksack-plan.html abgeleitet) + Korrektur-Liste + Regler
  daten/
    items.json, selectors.json, fd_values.json, weapons.json   aus den Spieldateien
    icons/*.png             Original-Symbole aller Items
  werkzeuge/extract.sh      Spieldaten nach einem Spiel-Update neu auslesen (läuft in WSL, nutzt ooz)
  tests/                    Erkennungs-Test am vorhandenen Screenshot, Modell- und Seiten-Tests
```

- **Laufzeit:** Windows-Python 3.13 (vorhanden). Pakete: Pillow und numpy (vorhanden), dazu `mss`, exakt gepinnt (F8 ohne `pynput`, siehe hotkey.py), `pip install --user`.
- **Erkennung:** Pixel-Art-Symbole sind exakt bekannt (43 px je Zelle im Spiel, unkomprimiert aus den Dateien). Vergleich auf Zellgröße skaliert, nur Vordergrund-Pixel, normierte Korrelation; Treffer unter Schwelle → „unsicher". 3×2-Items: tatsächliche Zellen aus dem Bild übernehmen (Spiel zeigt 5 statt 6).
- **Feldgröße:** wird bei jeder Aufnahme neu bestimmt; Zellgröße darf sich ändern (Spiel kann zoomen, wenn das Feld wächst).
- **Optimierer:** Startpunkt = aktuelle Anordnung; 1 % Strafe je Umzug; erst schnelle Runde (~15 s), dann Vertiefung; Ergebnis nur ersetzen, wenn besser.
- **Einstellungen auf der Seite:** Gewicht Wurf-Items, Gewicht Tempo, Raketen-Treffer, Reichweiten-Wirkung (Standard wie in der Plan-Seite).

## Schnittstelle zwischen Erkennung und Rechner

Die Erkennung liefert JSON im Format von `analyse/board_referenz.json`, erweitert um Unsicherheit und Raster:
`{"grid": {"x0", "y0", "pitch", "cols", "rows"}, "outside": ["A1", ...], "cells_usable": ["C1", ...],
  "items": [{"id": "Dart", "r": "Rare", "cells": ["F4"], "conf": 0.93, "unsure": false}], "stash": [{"id", "r", "conf"}]}`.
Item-IDs = Schlüssel in `prototyp/daten/items.json` ohne Präfix `ItemData_` (z. B. `PowerUp_WarDrum`). Zellnamen Spalte A.. + Zeile 1.. (oben links).

## Abnahme (wann es fertig ist)

1. Erkennungs-Test: Der vorhandene Screenshot `analyse/spielfeld.png` ergibt genau die 61 Items von `board_referenz.json` (Zellen, Seltenheit) und die 29 freien Zellen.
2. Optimierer erreicht auf diesem Feld mindestens 98 % des bisherigen Bestwerts.
3. Ein echter Durchlauf im Spiel: Inventar öffnen → F8 → Plan erscheint auf dem zweiten Monitor.
4. Alle Seiten-Zustände ohne Skriptfehler (wie bisheriger Smoke-Test).

## Technische Entscheidungen

- **Symbole:** werden einmalig in WSL aus den Spieldateien der Installation ausgelesen (seit 1.1.0 beim ersten Start auf dem PC des Spielers). Kachel-Überlagerungen (Hand-Punkte unten links, rotes X bei kaputten Items, Glanz-Effekte) werden beim Vergleich ausmaskiert: nur die Kachelmitte zählt.
- **Inventar offen?** = Raster-Erkennung findet ≥ 20 Zellen im erwarteten Braun mit regelmäßigem Abstand. Sonst „Inventar nicht sichtbar" und nichts rechnen.
- **Rechenlast:** Rechner nutzt höchstens 8 Prozesse mit niedriger Priorität; Zeitbudget wird vor dem Bau am Prototyp unter Windows gemessen.
- **Bestwert für Abnahme 2:** bester Wert aus 3 Rechner-Läufen ≥ 98 % von 21,29 Mio. (Modellwert der Plan-Seite).
- **Unbekannte Items** (z. B. nach Spiel-Update): erscheinen markiert als „unbekannt", zählen 0, bleiben an ihrem Platz; Hinweis „Spieldaten neu auslesen".
- **Version 1 ohne Lager-Tausch:** nur Items auf dem Feld werden umgeordnet; Lager wird angezeigt, nicht eingeplant. Drehen gilt als frei.
- **Korrekturen** bleiben erhalten, solange an derselben Stelle dasselbe Symbol erkannt wird.
- **Browser:** start.bat öffnet die Seite; der Spieler zieht sie auf den gewünschten Monitor (Fenster merkt sich die Position).

## Spiel-Einstellungen (Referenz-Setup)

- Vollbildmodus: **Fenster-Vollbild** (randlos) → Aufnahme mit mss möglich.
- Anzeigemonitor **1**, 1920×1080; Rechner liest standardmäßig diesen Monitor.
- Auflösungsskalierung **80 %** → Symbole leicht weichgezeichnet; Erkennung muss das tolerieren (Vergleich auf weichgezeichneten Vorlagen). 100 % wäre sicherer (optional).

## Offene Punkte für den Bau

- Lager mit Bildlaufleiste: nur sichtbare Lager-Items werden erkannt; Hinweis auf der Seite.
- Erkennung bei anderer Auflösung/UI-Skalierung: wird über die Zellgröße abgefangen; erst am echten Durchlauf prüfbar.
