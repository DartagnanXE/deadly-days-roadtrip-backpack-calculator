# Changelog Rucksack-Rechner

Musketier Software (musketier.net) · inoffizielles Werkzeug für Deadly Days: Roadtrip

## 1.2.7 – 13.12.2026
- Neuer Knopf „Problem melden“ oben in der Leiste: Kommentar schreiben, fertig. Der Rechner erstellt eine einzelne
  HTML-Datei mit dem Spielbild samt eingezeichneter Erkennung, der Ansicht des Programms, den letzten Aufnahmen und
  F9-Läufen, dem Protokoll und einer Einschätzung, wo es hängt. Dein Windows-Name wird entfernt, verschickt wird nichts.
- Die Knöpfe oben überlappen bei schmalen Fenstern nicht mehr mit „Vorher → Nachher“.
- Zwei Klicks kurz nacheinander: Die Rechnung bleibt nicht mehr bei „Rechne …“ stehen, ein alter Rucksack kommt nach
  „Neu beginnen“ oder einem neuen Scan nicht zurück, und „Nur planen“ bleibt nach dem Neustart wie zuletzt gewählt.

## 1.2.6 – 13.12.2026
- Rettungsmodus: Passen Felder oder Items nicht, probiert der Rechner selbst andere Lagen des Rasters durch, vergleicht
  sie mit den Symbolen und nimmt die beste. Wird nichts besser, bleibt F9 gesperrt; geraten wird nie.
- Eine FPS-Anzeige oder ein Overlay über einem Teil des Lagerkopfs stört die Erkennung nicht mehr.
- „Erkennung prüfen“: Wählst du ein größeres Item, nimmt der Rechner die unsicheren Nachbarfelder selbst dazu. Geht eine
  Zuweisung nicht, steht der Grund dauerhaft in der Karte.
- Unbekannte Felder zeigen im Rucksack den echten Ausschnitt aus dem Spiel statt nur „Unknown“.
- Kleine Rucksäcke werden nicht mehr riesig gezeichnet und verdecken den Knopf „Prüfen“ nicht mehr.

## 1.2.5 – 13.12.2026
- Kleine, verwinkelte Rucksäcke mit wenigen Items werden vollständig erkannt. Vorher konnte das Raster um einige Pixel
  verrutschen: Felder fehlten, Waffen zerfielen in Teile und F9 war wegen „Unknown“ gesperrt.
- Pistole, Revolver und Desert Eagle werden nur noch aussortiert, wenn deine anderen Waffen schon beide Hände füllen.
  Vorher verkaufte F9 sie immer, auch am Anfang einer Runde. Wählst du selbst „Verkaufen“, gilt das weiterhin immer.
- Bricht beim Laden eines Updates die Verbindung ab, versucht es der Rechner noch zweimal.
- Bei einem unbekannten Item speichert der Rechner das Spielbild als analyse\problembild.png (nur auf deinem PC).

## 1.2.4 – 13.12.2026
Der Rechner passt sich selbst an dein Spielbild an.
- Er sucht den Lagerkopf an seinem Muster und misst daran Größe, Lage und Farben. Helligkeit, Kontrast, Sättigung und
  Farbstich gleicht er selbst aus, du musst nichts einstellen.
- Andere Größen: 2560×1440 ist an einer echten Aufnahme geprüft. 1280×720 bis 4K, 16:10 und 21:9 sind bisher nur mit
  umgerechneten Bildern geprüft.
- Unter 1920×1080 und bei anderen Seitenverhältnissen baut F9 noch nicht selbst um; „Nur Anleitung“ geht.
- F9 misst zu Beginn einmal frisch und hält an, wenn ein Fenster im Spiel das Bild abdunkelt oder das Spielfenster im
  Lauf seine Größe ändert. So klickt es nie auf ein verdecktes Inventar.

## 1.2.3 – 13.12.2026
- Inventar wird auch erkannt, wenn das Spiel heller oder dunkler eingestellt ist. Vorher hieß es „Lagerkopf nicht
  lesbar“ und „Items nicht erkannt“. Der Rechner gleicht die Helligkeit jetzt selbst an.
- 2560×1440: Lager-Items, Lagerzähler und Schrott werden richtig gelesen (geprüft an einer echten Aufnahme).
- Findet der Rechner das Inventar nicht, speichert er das Bild des Spielfensters als analyse\problembild.png, nur auf
  deinem PC. Das hilft bei der Fehlersuche.

## 1.2.2 – 13.12.2026
- Eingetragene Level gehen nicht mehr verloren, wenn F9 im selben Moment die Reparaturkosten speichert.
- Sind Charakter- und Gefahrenlevel gleichzeitig offen, behält die Karte deine zweite Eingabe, wenn du die erste bestätigst.
- Eine Warnlampe, deren Form nicht sicher erkannt ist, gibt keinen Bonus, bis du sie bestätigt hast.

## 1.2.1 – 13.12.2026
- Warnlampe wird gewertet: je Gefahrenlevel +1 % Schaden und +0,5 % Angriffstempo für alle deine Waffen. Vorher zählte
  sie 0 und blieb im Lager liegen. Liegt sie im Rucksack oder Lager, fragt „Erkennung prüfen“ einmal nach deinem
  Gefahrenlevel (Standard: 50); ändern kannst du es jederzeit in den Einstellungen unter „Lager und Schrott“.
  Annahme: Wurf-Items bekommen den Bonus nicht.

## 1.2.0 – 13.12.2026
Update per Knopfdruck, ohne Neuinstallation.
- Unten „Nach Update suchen“: prüft (nur auf Knopfdruck) bei GitHub, lädt den Patch, prüft die Signatur des
  Herausgebers und jede Datei, startet neu und tauscht nur die geänderten Programmdateien. Einstellungen, Builds und
  Spieldaten bleiben. Ohne Internet: „Patch aus Datei“. Startet eine neue Version nicht, geht der Rechner beim
  nächsten Start automatisch auf die vorige zurück.
- Sheriffstern richtig gewertet: Die 6 Nachladekugeln (zusammen ein volles Magazin Schaden je Nachladen) zählen mit,
  und die kürzere Nachladedauer richtet sich nach deinem Charakterlevel. Liegt der Stern im Rucksack, fragt die Karte
  „Erkennung prüfen“ einmal danach (Standard: Level 100, später änderbar in den Einstellungen).
- „Erkennung prüfen“ zeigt zu jedem unsicheren Item den echten Ausschnitt aus deinem Spielbild: ansehen, bestätigen
  oder berichtigen. Unsichere Items werden nie verkauft und nie aufgewertet.
- Vom Spiel abgeschaltete (graue) Items wie doppelte Magnete oder die Teslaspule werden erkannt, statt F9 zu sperren.
  Sie zählen nicht zum Schaden und werden nicht verkauft.
- F9 rechnet mit dem Schrott, den du wirklich hast: Reicht er nicht für alles, baut es das beste Machbare, statt
  abzubrechen. Die mit den Spieltagen steigenden Reparaturkosten lernt es bei der ersten Reparatur.
- Hängt beim Scannen ein Item am Mauszeiger und verdeckt das Lager, legt F8 es ab und liest neu; fehlen danach noch
  zu viele Items, baut F9 nicht.
- Verdorbenes Herz, Pizza, Surfbrett und weitere Überlebens-Items haben jetzt einen Wert und bleiben nicht im Lager
  liegen. Der Wert ist eine Einschätzung, keine Angabe aus dem Spiel.
- Uran (und andere 1×1-Items, deren Symbol die ganze Kachel füllt) wird wieder erkannt. Vorher galten diese Felder als
  „kein Rucksackfeld“, das Item fehlte ohne Warnung.
- Mehr Platz für den Rucksack: Der Bericht des letzten F9-Laufs steht nicht mehr über dem Rucksack, sondern öffnet
  sich über „Letzter Lauf“ oben rechts; der gelbe Lauf-Balken erscheint nur noch, solange F9 läuft. Jetzt/Plan/Beide
  sitzt oben in der Leiste. Verbindungen werden immer angezeigt (kein Schalter mehr), der Hinweis zum Bestätigen-Knopf
  entfällt.
- Das Update ist gegen Abbrüche gesichert: Fällt mitten im Einspielen der Strom aus oder stürzt etwas ab, stellt der
  nächste Start einen lauffähigen Stand her. Ein Virenscanner, der Dateien kurz sperrt, bringt es nicht aus dem Tritt.
- Rechenprozesse beenden sich jetzt selbst, wenn das Hauptprogramm abstürzt oder hart beendet wird. Vorher
  blieben bis zu 8 unsichtbare Prozesse (je ~40 MB) im Task-Manager hängen.
- Läuft der Rechner im Browser statt im eigenen Fenster, steht oben der Grund (z. B. WebView2 fehlt) und die Abhilfe.

## 1.1.0 – 12.12.2026
Spieldaten kommen aus deinem eigenen Spiel, das Programm ist freie Software.
- Item-Daten und -Bilder liegen nicht mehr bei. Der Rechner findet dein Spiel beim Start von selbst (laufendes
  Spiel, sonst Steam und alle Steam-Bibliotheken), liest die Daten einmal aus deiner Installation und legt sie in
  daten\spiel\ ab. Nach einem Spiel-Update liest er beim nächsten Start automatisch neu. Die Spieldateien werden
  nur gelesen. Findet er das Spiel nicht, fragt er einmal nach dem Ordner.
- Lizenz: GNU GPL Version 3 (LIZENZ.txt). Der Quelltext liegt im Ordner „Quelltext“ bei, inklusive des
  Kraken-Entpackers ooz (GPLv3), mit dem die Spieldateien gelesen werden.
- Eigenes Programmsymbol statt des Rucksack-Bildes aus dem Spiel.
- Neue Anordnung wie im Spiel, alles auf einen Blick ohne Scrollen: links das Lager, in der Mitte der Rucksack
  (passt sich der Fensterhöhe an), rechts die Werkbank mit Umbau-Schritten und Waffen; oben links die Steuerung mit
  Ladebalken, oben rechts die Bewertung vorher → nachher. Das Fenster startet kleiner (1280×800). Der letzte
  F9-Lauf steht als einzeilige Zusammenfassung über dem Rucksack und lässt sich aufklappen.
- F8 erkennt Rucksack-Erweiterungen auch dann, wenn ein Hinweiszeichen ihren Umriss verdeckt (an ihren Fächern).
- F9 baut auch, wenn der Rechner weniger Lager-Items erkennt, als das Spiel anzeigt: Nicht erkannte Teile bleiben
  liegen, ihr Lagerplatz wird beim Verkaufen mitgerechnet.
- Die Leere wirkt jetzt im Modell: markierte Waffen und Wurf-Items +40 % je freier Hand und +5 % je leerem
  Rucksackfeld (Super; Epic 20 % / 3 %). Vorher zählte sie 0 und wurde ins Lager gelegt.
- Karte „Pflicht im Rucksack“ (rechts oben): Angehakte Items bleiben sicher im Rucksack, verschieben darf der Rechner
  sie. Anhaken, was immer mit soll (z. B. Heilung), auch aus dem Lager. Items, deren Wirkung der Rechner nicht kennt,
  sind von selbst angehakt und werden nicht mehr ausgeräumt. Liegt die Leere im Spiel, klappt die Karte auf und
  alles, was schon im Rucksack ist, bleibt drin (sonst räumte der Rechner für leere Felder aus); passt die Leere dann
  nicht dazu, bleibt sie im Lager. Die Wahl wird gespeichert.
- Andere Auflösungen werden jetzt automatisch umgerechnet (vorher von Hand einzuschalten): 2560×1440, 3840×2160 usw.
  funktionieren ohne Umstellen. Bei 1920×1080 ändert sich nichts.
- Genaue Diagnose: Klappt F8/F9 nicht, zeigt ein roter Kasten oben jede Stufe mit ✓/✗ – Spiel gefunden, Fenstermodus,
  Auflösung und Monitor, Windows-Skalierung, Aufnahme, Lagerspalte, Lagerkopf, Rucksack, Items, Lagerzähler, Schrott –
  und beim ersten ✗, was zu tun ist. „Neu prüfen“ prüft ohne Maus.
- „Was ist neu · letzte Läufe“ unten: diese Änderungsliste und die letzten 3 F9-Läufe (logs\letzte_laeufe.txt) mit
  jeder Aktion auf Deutsch (verkauft, aufgewertet, verschoben …).
- Laufende Spielphase wird erkannt (Belohnung wählen, „Nimm 1 von 3 Items“): F8 und F9 machen dann nichts und melden
  „Spielphase läuft – Umbau nur zwischen den Phasen im Bus“.
- Ausgerissenes Auge wirkt jetzt im Modell: markierte Waffen +100 % Krit-Chance. Krit-Chance über 100 % zählt weiter
  (weitere Krit-Stufen), weniger Reichweite kostet keinen Schaden (laut Community-Wiki, Kampfseite).
- Dicht belegter Rucksack mit abgesetztem Teil wird wieder ganz erkannt (vorher falsches Raster, unbekannte Items).
- Sicherheitssperre: Bei unbekannten oder mehr als zwei unsicher erkannten Items baut F9 nicht, ein roter Balken oben
  sagt warum und was zu tun ist.
- Startanleitung ohne erfassten Rucksack wird nicht mehr zu einem schmalen Streifen zusammengedrückt.

## 1.0.0 – 11.12.2026
Erste Version zum Weitergeben. Neu seit 0.9.8 (die Punkte unter 0.9.9 gehören ebenfalls dazu):
- F9 läuft flüssiger: Kein kompletter Neu-Scan mehr nach jedem Ablegen ins Lager; ein misslungener Schritt wird
  übersprungen statt den ganzen Umbau zu wiederholen; Aufwertungen, deren Ergebnis ohnehin verkauft würde, fallen
  weg; Verkäufe laufen der Reihe nach durch die Lagerliste; nachgebessert wird nur bei mindestens 5 % Gewinn.
  Bricht F9 ab und liegt keine Waffe mehr im Rucksack, legt der Rechner eine zurück.
- F9 zeigt den Fortschritt: Schritt n von m, Restzeit und den nächsten Schritt. Neuer Modus „Nur Anleitung“:
  F9 zeigt nur das Endbild und die Schrittliste, du baust selbst um, die Maus bleibt bei dir.
- F8 erfasst auch ein sehr volles Lager vollständig: Die Position beim Scrollen wird jetzt aus dem Bild selbst
  bestimmt statt aus der Bildlaufleiste (Testbilder mit 40 Items: vorher 9 erkannt, jetzt alle 40).
- Schatzkiste: wird im Lager erkannt (vorher „unbekannt“); der Rechner liest deinen Schrott vom Bildschirm ab und
  rechnet den Krit-Bonus der Kiste ein.
- Zahnrad: Die Kettenreaktion zwischen markierten auslösbaren Items zählt jetzt in der Bewertung (vorher ohne Wirkung).
- Item-Lexikon: alle 127 Items mit Bild, Form und Größe, Suche und Filter; je Item festlegen, ob es eingeplant,
  gesammelt oder nie verkauft wird.
- Werkbank: Aufwerten wird nur bis Lila (Epic) geplant, außer du bestätigst das Werkbank-Upgrade per Haken.
- Einfachere Oberfläche: Beim ersten Start drei kurze Fragen; vorne nur noch F9-Modus („Automatisch umbauen“ oder
  „Nur Anleitung“), Spielstil, Waffen, Werkbank-Upgrade und „Meine Items“ (je Item Verkaufen, Automatisch, Behalten
  oder ★ Sammeln); alles Weitere unter „Experte“; Hinweise und Fehlermeldungen in Klartext.
- Weitergabe-Paket: neue Kurzanleitung LIESMICH.txt; das ZIP enthält keine persönlichen Daten (Einstellungen,
  Logs, gespeicherte Builds, gelernte Werkbank-Grenze).
- Die Neuerungen seit 0.9.9 sind mit automatischen Tests geprüft, aber noch nicht alle live im Spiel.

## 0.9.9 – 11.12.2026
- F9: Bricht das Erfassen des Lagers ab (z. B. Maus bewegt), endet F9 sofort mit Meldung. Vorher wartete es bis zu
  90 s auf einen Plan und nahm in der Zeit kein neues F9 an.
- Meldung „Maus wurde bewegt“ nennt jetzt erwartete und tatsächliche Zeigerposition.
- Neu: „Items abwählen“ in den Einstellungen – Kachelraster mit Item-Bildern (Waffen, Schuhe, alle anderen):
  Klick schaltet um, abgewählt = ausgegraut und durchgestrichen. Abgewählte Items werden nie eingeplant und immer
  verkauft; Zielwaffen haben Vorrang, „nie verkaufen“ schützt weiter. Standard: Pistole, Revolver, Desert Eagle aus.
- Verstärker nur für die abgeschaltete Waffenart (z. B. Boxhandschuh bei „Nur Fernkampf“) werden immer verkauft,
  auch wenn im Lager noch Platz wäre.
- Zusammenführen: Liegt ein Item in einer Stufe unterhalb der Spieldaten-Leiter (Rollschuhe Uncommon, Daten ab
  Rare), gilt die Grundleiter – vorher wurden solche Paare nie kombiniert.
- Tempo: Aufwerten nutzt die Erkennung der vorigen Kontrolle weiter (−0,9 s je Aufwertung); Dauer je Aufwertung im Log.
- Einstellungen (Waffenart, Zielwaffen, abgewählte Items) bleiben beim Neubau der Exe erhalten.
- Live-Test 0.9.8 (Lager 26/6, 374 Schrott): 31 Aktionen in 138 s, Lager 6/6, Bestätigen aktiv;
  Wertung ×3,5, Waffenschaden ×1,9, Wurfschaden ×2,0, Tempo ×2,0.

## 0.9.8 – 11.12.2026
- Aufnahme: Der Rechner holt sich das Bild direkt vom Spielfenster (Windows PrintWindow). Fenster darüber
  (Chat, Browser, Benachrichtigungen) sind gar nicht mehr im Bild, und das Spiel darunter bleibt vollständig
  lesbar – vorher wurden solche Stellen geschwärzt und fehlten der Erkennung. Schneller: 27 statt 37 ms je Aufnahme.
- Nur wenn Windows kein Fensterbild liefert, gilt der alte Weg (Bildschirmausschnitt, Fremdfenster geschwärzt).
- Grenze: Ingame-Overlays (Discord, Steam), die direkt ins Spielbild zeichnen, bleiben sichtbar.

## 0.9.7 – 11.12.2026
- Lager: ein verdecktes Item (z. B. durch das Discord-Overlay) wurde doppelt gezählt („29 erkannt, Spiel zeigt 28“,
  F9 brach ab). Zwei unsichere Meldungen an derselben Stelle zählen jetzt als eins.
- Tipp: Discord-In-Game-Overlay für das Spiel ausschalten – es verdeckt die Lagerleiste.

## 0.9.6 – 11.12.2026
- Neu: „Zielwaffen sammeln“ (Einstellungen). Gewählte Waffen werden nie verkauft, auch nicht als ausgeschlossene
  Waffenart; alle Exemplare werden gesammelt und zusammengeführt, sobald zwei gleiche da sind (auch die
  ausgeschlossene Art); sie bekommen Lagerplatz vor allem anderen, verkauft wird zuerst der Rest. Das Schrott-Budget
  lässt sie erst als Letztes im Lager. Passen sie allein nicht ins Lager, warnt die Seite deutlich, statt zu verkaufen.
  Gespeichert in `daten/zielwaffen.json`.
- Standard-Zielwaffen: MP, Maschinenpistole, LMG.
- Verkaufen bei vollem Lager: zuerst ungebrauchte Waffen, dann doppelte Nutz-Items; Verstärker (Laserpointer, Jo-Jo,
  Würfel …) zuletzt – sie werden gesammelt und aufgewertet. Verstärker nur für die abgeschaltete Waffenart
  (z. B. Boxhandschuh bei „Nur Fernkampf“) gehen zuerst.
- Waffenart-Einstellung wird gespeichert (vorher bei jedem Start „Alle“); Standard „Nur Fernkampf“.
- Erweiterungen: Rucksackstücke werden grundsätzlich angelegt, kompakt am Rucksack, keine Türme/Ausläufer.
- Spritze (Lebensraub) auf der stärksten Waffe ist ein Muss (Einstellung, Standard an).

## 0.9.5 – 11.12.2026
- Lager-Scan bei sehr vollem Lager (38 Items) behoben: Die Scroll-Position wurde ~5 % zu kurz geschätzt, der Fehler
  wuchs je Schritt, und der Scan begann von vorn („nur teilweise erfasst“). Jetzt wird der Maßstab mitgelernt.

## 0.9.4 – 11.12.2026
- Aufwerten zuverlässig: Item wird ~1 s still über dem gleichen gehalten, bis das Spiel das Upgrade-Fenster öffnet
  (vorher sofort losgelassen -> Aufwerten scheiterte und wurde fälschlich als Werkbank-Grenze gemerkt).
- Waffen aus dem Lager aufwerten, wenn alle Hände belegt sind: Zielwaffe kurz ins Lager, dann zusammenführen.
- Scheitert ein Aufwerten, lässt F9 es weg und baut den Rest fertig (statt den ganzen Umbau zu wiederholen).
- „Maus wurde bewegt“ weniger empfindlich (Zeiger rutscht nach dem Halten einige Pixel nach).

## 0.9.3 – 11.12.2026
- Behoben: Die App öffnete den Browser statt ihres eigenen Fensters (Fenster-Komponente brauchte eine Bibliothek, die beim Verschlanken entfernt worden war).

## 0.9.2 – 11.12.2026
- Vorher/Nachher direkt sichtbar: nach dem Scan (jetzt gegen Plan) und nach dem Umbau (Umbau-Ergebnis vorher → nachher
  mit Faktor, je Waffe, Dauer, Aktionen) – auch wenn F9 ohne vorherigen Scan gedrückt wird.
- Schrott-Budget: Reicht der Schrott nicht für alle Reparaturen (Einsetzen und Aufwerten), bleiben die kaputten Items
  mit dem geringsten Nutzen im Lager und es wird neu gerechnet, statt abzubrechen.
- Umbau schneller (Maus-Wartezeiten −30 %, live geprüft); Reparieren/Verkaufen-Haltezeiten unverändert.
- Erweiterungen: Kontrolle wartet die Einblend-Animation ab (vorher fälschlich „nicht anbaubar“ gemerkt).
- Koop (experimentell, ungetestet) als Schalter in den Einstellungen, standardmäßig aus.

## 0.9.1 – 11.12.2026
- Offline-Härtung: keine SSL/Internet-Bibliotheken im Paket, App-Fenster ohne Hintergrund-Netz, kein Exe-Packer, Versionsangaben in der Exe (Herausgeber Musketier Software).
- „Hilfe holen“ entfernt.
- Skalier-Modus für andere Bildschirmauflösungen (Einstellung, Standard aus).

## 0.9.0 – 11.12.2026 (erste Testversion für Mitspieler)

### Neu
- Eigenes Programmfenster (`RucksackRechner.exe`) statt Batch-Datei; Anzeige „Spiel erkannt – scharf“.
- Oberfläche bildet Lager, Rucksack und Werkbank nach; Hover mit Werten und Verbindungen; F9 live mit
  Arbeitsliste, laufendem Schritt und Zielfeldern.
- Vorher/Nachher-Werte (Gesamtwert, Waffen-DPS, Wurf-Items, Tempo, je Waffe).
- Builds speichern, ansehen und als eigenständige HTML-Datei teilen.
- Einstellungen mit Profilen (Schaden / Ausgewogen / Überleben) und Wichtigkeiten, u. a. Panzerung,
  Schild-Regeneration, Heilung.
- Panzerung im Modell (Körperpanzer, Schwere Stiefel, Raumanzug; −3 % Tempo je Panzerung) und Schildgenerator
  (Reparatur nur mit markierten Panzer-Items).
- Werkbank-Grenze je Spielstand: von Hand oder gelernt, wenn das Spiel ein Aufwerten verweigert.
- F9 baut schon um, sobald die Rechnung eine Tendenz hat, und bessert danach bis zu zweimal nach.

### Verbessert
- Optimierer: inkrementelle Bewertung (3–4,6× mehr Suchschritte pro Sekunde, bitgleich geprüft), gezielte
  Verstärker-Züge, Nachpolieren, strukturierte Startaufbauten. 15-s-Lücke zum besten bekannten Plan im Mittel
  etwa halbiert.
- Bilderkennung 20–28 % schneller (auf 154 Spielbildern exakt gleiches Ergebnis).
- 27 Items erhielten ihre Markierungsfelder (fehlten bisher), u. a. Laserpointer, Schildgenerator, Rollschuhe;
  neue Wirkungen für Laserpointer, Dynamit, Uran, Nagel, Rasierklinge, Propeller, Gummiband, Laufschuhe.

### Entfernt
- „Hilfe holen“ (Diagnose-Knopf) gibt es nicht mehr.

### Behoben
- Aufwerten in falscher Reihenfolge (Item gesucht, das erst entstehen musste).
- Nur gedrehte Items wurden nicht als Änderung erkannt; Auto-Modus übersah kleine lokale Änderungen.
- Seltener Rechengenauigkeitsfehler in der Bilderkennung (konnte die Drehung eines Items falsch lesen).
- Abgestürzte Rechenprozesse lieferten still die alte Anordnung; jetzt Fehlermeldung.
- Exe: fehlende Module für Scan/Umbau („No module named rechner.build“).

### Bekannte Grenzen
- Nur 1920×1080 getestet. Modellwerte sind Rechnung, keine Messung im Spiel.
- Ohne Wirkung im Modell: Teslaspule, Zahnrad, Handspiegel, Glücksklee, Schlagring, Laserschwert, Radar.
