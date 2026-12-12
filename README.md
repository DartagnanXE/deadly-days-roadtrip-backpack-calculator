# Deadly Days: Roadtrip – Backpack Calculator (Rucksack-Rechner)

**Free, offline backpack optimizer and inventory build planner for _Deadly Days: Roadtrip_.**
Press **F8** in the bus inventory: the tool reads your backpack, stash and workbench from the game window, computes the
strongest item layout and shows you step by step how to get there. Press **F9** and it can rearrange the backpack for
you: it sells, repairs, merges, upgrades and places items. **F10** stops at once.

[![Tests](https://github.com/DartagnanXE/deadly-days-roadtrip-backpack-calculator/actions/workflows/tests.yml/badge.svg)](https://github.com/DartagnanXE/deadly-days-roadtrip-backpack-calculator/actions/workflows/tests.yml)
![Platform: Windows 10/11](https://img.shields.io/badge/platform-Windows%2010%2F11-blue)
![License: GPLv3](https://img.shields.io/badge/license-GPLv3-green)
![Offline](https://img.shields.io/badge/internet-not%20required-brightgreen)

> **Unofficial fan tool.** Not made, endorsed or reviewed by Pixelsplit or Sidekick Publishing.
> It ships **no game files**: item data and icons are read once from **your own** installed copy of the game.
> **[Deutsche Beschreibung weiter unten ↓](#deutsch)**

**Download:** [latest release (Windows ZIP)](https://github.com/DartagnanXE/deadly-days-roadtrip-backpack-calculator/releases/latest)
· The interface is currently in **German**; the hotkeys are the same in every language.

---

## Contents

- [What it does](#what-it-does)
- [Features in detail](#features-in-detail)
- [Quick start](#quick-start)
- [Safety, privacy and fair play](#safety-privacy-and-fair-play)
- [System requirements](#system-requirements)
- [How it works (technical)](#how-it-works-technical)
- [Run from source, tests, build](#run-from-source-tests-build)
- [Known limits](#known-limits)
- [FAQ](#faq)
- [License and credits](#license-and-credits)
- [Deutsch](#deutsch)

---

## What it does

In *Deadly Days: Roadtrip* your run lives and dies by the backpack: weapons, amplifiers, throwables, shoes, armor and
backpack expansions all fight for the same grid, and many items only work when they mark or touch the right
neighbours. Finding the best arrangement by hand, between waves, with a full stash and limited scrap, is a puzzle
(inventory Tetris with synergies).

The Backpack Calculator solves that puzzle for you:

1. **Reads the game screen.** One key press captures only the game window, scrolls once through your stash and
   recognises every item, its rarity, rotation and position, plus your scrap and the stash counter.
2. **Computes the best build.** An optimizer searches thousands of layouts per second against a damage/value model
   built from the game's own item data, and respects your play style, weapon choice and items you want to keep.
3. **Shows the plan or does it.** You get the final picture and a numbered list of steps. In automatic mode the tool
   carries the steps out with the mouse. The final **“Confirm”** in the game is always yours.

---

## Features in detail

### Scan (F8)
- **Game-window capture only.** The picture comes straight from the game window (Windows `PrintWindow`), so chat,
  browser or notification windows on top of the game are never in the image. If Windows can't provide a window image,
  it falls back to a screen region with all foreign windows blacked out.
- **Full stash sweep.** The pointer moves onto the stash list and scrolls through it once (no click, no change). The
  scroll position is measured from the image itself, so even very full stashes are captured completely
  (test set with 40 stash items: all 40 recognised).
- **Item recognition** for backpack, stash and workbench: item, rarity tier (Common … Ultimate, Character, Special),
  rotation, broken/intact, occupied cells, active backpack frame and all **backpack expansions** – including
  expansions whose outline is partly covered by an on-screen hint (recognised by their slots).
- **Counters read from the screen:** stash fill (e.g. `23/5`) and your current **scrap**, using learned digit
  templates.
- **Count check with fallback:** if the tool sees fewer stash items than the game reports, it still works. Items it
  could not see stay where they are, and their stash space is kept free in the plan.
- **Auto mode (optional):** watches the inventory and re-plans when something changes, including small local moves
  and rotation-only changes.

### Optimizer and value model
- **Simulated annealing** over the whole layout (move, rotate, displace) with an **incremental evaluator**
  (3–4.6× more search steps per second than a full re-evaluation, verified bit-identical).
- Starts from **your current layout** and adds a small cost per move, so plans stay short. It gives a quick answer
  first, then keeps deepening in the background; a result is only replaced by a better one.
- **Model from the game's data:** weapon damage, fire rate, throwables, speed, armor, shield regeneration,
  healing, life steal, crits, and the **marking/adjacency system** (which item boosts which neighbour).
- **Special item logic**, for example:
  - **Treasure chest:** recognised as a full 3×2 item; its crit bonus is scaled with your scrap.
  - **Gear (cog):** chain reaction between marked triggerable items counts in the score.
  - **Syringe (life steal)** on the strongest weapon can be made mandatory (on by default).
  - **Shield generator** only repairs with marked armor items; armor costs a little speed (−3 % per armor).
- **Play-style profiles** (Damage / Balanced / Survival) and adjustable weights (armor, shield regeneration,
  healing …). **Weapon mode:** ranged only, melee only, or all.
- **Before → after** comparison: total value, weapon DPS, throwable damage, speed and per-weapon numbers.

### Rebuild (F9)
- **Two modes:**
  - **“Guide only”** – shows the final picture and a numbered step list; you rearrange yourself, the mouse stays yours.
  - **“Automatic”** – the tool sells, repairs, merges/upgrades and places items with the mouse.
- **Smart order of operations:** upgrades that need an item which is created by an earlier merge wait for it; merges
  whose result would be sold anyway are skipped; sales run in order through the stash list.
- **Selling when the stash is full:** first unused weapons, then duplicate utility items; **amplifiers last** (they are
  collected and upgraded). Amplifiers for a weapon type you switched off go first.
- **Scrap budget:** if your scrap doesn't cover every repair, the broken items with the least value stay in the stash
  and the plan is recomputed instead of failing.
- **Workbench limit per save:** set by hand or learned automatically when the game refuses an upgrade. Upgrades are
  planned up to Epic (purple) unless you confirm a workbench upgrade.
- **Weapon upgrades from the stash** when all hands are full (target weapon goes to the stash briefly, then merges).
- **Expansions** are always attached, compactly at the backpack (no towers or spikes).
- **Robust:** a failed step is skipped instead of repeating the whole rebuild; afterwards the tool re-checks and
  improves up to twice if it gains at least 5 %. If F9 stops and no weapon is left in the backpack, it puts one back.
- **Live progress:** step *n* of *m*, remaining time, current step and target cells. The last F9 run is shown as a
  one-line summary you can expand.
- **Stops instantly** when you touch the mouse or press **F10**.

### Your items and settings
- **Item lexicon:** every item (127 in the current game data) with icon, shape and size, search and filters.
- Per item: **Sell / Automatic / Keep / ★ Collect.** “Never sell” protects items permanently.
- **Target weapons:** collect all copies of chosen weapons (default: SMG, machine pistol, LMG), merge them as soon as
  two match, and give them stash space before everything else.
- **Deselect items:** greyed-out items are never planned and always sold (defaults: pistol, revolver, Desert Eagle).
- **Saved builds:** store, view and share a build as a stand-alone HTML file.
- **First start:** three short questions, then a simple front page; everything else is under “Expert”.
- **Game-like layout without scrolling:** stash left, backpack in the middle (scales with the window), workbench with
  steps and weapons right; controls top left, before → after top right.
- Settings, workbench limit, never-sell list and builds survive updates of the tool.

### Game data from your own installation
- On first start the tool finds the game by itself (running game process, then Steam and **all Steam libraries**),
  reads item data, texts and icons **read-only** from your installation and stores them in `daten\spiel\`.
- After a game update it notices the change (fingerprint) and re-reads automatically on the next start.
- If the game isn't found, it asks once for the `Deadly Days Roadtrip` folder.

### Co-op and scaling (experimental)
- Co-op layout (14×12 frame split into two halves) as a switch, off by default, not yet tested in a real co-op game.
- Scaling mode for resolutions other than 1920×1080, off by default, untested.

---

## Quick start

1. Download the ZIP from the [latest release](https://github.com/DartagnanXE/deadly-days-roadtrip-backpack-calculator/releases/latest)
   and **extract all files** (right-click → “Extract All…”). Don't run the exe from inside the ZIP.
2. Start `RucksackRechner\RucksackRechner.exe`. On the first start it reads the item data from your game (a few
   seconds). Windows SmartScreen may warn because the program is not code-signed: “More info” → “Run anyway”.
3. Start the game, open the inventory in the bus and press:

| Key | Action |
|---|---|
| **F8** | Scan: sweep the stash once, recognise everything, compute the best build |
| **F9** | Rebuild – “Guide only” shows the steps, “Automatic” does them with the mouse |
| **F10** | Stop immediately |

At the end **you** press “Confirm” in the game. Recommended for the first runs: **Guide only**.

---

## Safety, privacy and fair play

- **Offline by default.** No account, no telemetry, no background connection. The window talks only to its own local
  server on `127.0.0.1`. The only exception: when **you** press “Nach Update suchen” (check for update), it asks GitHub
  for a newer release. Updates are signed (Ed25519) by the publisher and verified before anything is replaced; only the
  program files change, your settings and data stay. Without internet: “Patch aus Datei” (patch from file).
- **Only the game window is captured.** Other windows are not in the picture.
- **Game files are only read**, never modified. Save games are never touched. No memory reading, no injection, no
  hooking: the tool works purely with screenshots and normal mouse input.
- **The mouse only moves when you press a key** (F8: scroll the stash, F9 Automatic: rebuild). Touching the mouse
  stops it. “Confirm” in the game is never pressed by the tool.
- **Writes only to its own folder** (`daten\`, `logs\`, `analyse\`).
- Single-player helper. Use it at your own responsibility and respect the game's rules if you play with others.

---

## System requirements

- Windows 10 or 11, 64-bit. No installation needed.
- *Deadly Days: Roadtrip* installed (Steam).
- Game at **1920×1080** (tested). Other resolutions: experimental scaling mode.
- Microsoft Edge **WebView2** runtime for the app window (included in Windows 11, usually in Windows 10). Without it
  the tool opens in your browser instead.

---

## How it works (technical)

| Part | What it does |
|---|---|
| `rechner/spieldaten/` | Reader for Unreal Engine 5 **Pak** and **IoStore** (`.utoc`/`.ucas`) containers, Zen package parsing, localisation (`.locres`) and icon extraction. Oodle/Kraken blocks are decompressed with the open-source **ooz** library (GPLv3). |
| `rechner/spielort.py` | Finds the game: running process, Steam registry, `libraryfolders.vdf`, `appmanifest_3026450.acf`. |
| `rechner/capture.py`, `autocap.py` | Window capture via `PrintWindow`, fallback screen region with foreign windows blacked out. |
| `rechner/detect_grid.py`, `detect_items.py`, `detect_stash.py` | Computer vision on the pixel-art grid: frame, cells, rarity colours, item matching against the extracted icons, stash list and expansions. |
| `rechner/sweep.py`, `stash_merge.py` | Stash sweep with image-based scroll registration and merging of overlapping views. |
| `rechner/lager_count.py`, `scrap_count.py` | Digit recognition for stash counter and scrap. |
| `rechner/model.py`, `inceval.py` | Value model (damage, speed, armor, marks, special items) and incremental evaluator. |
| `rechner/optimizer.py` | Simulated annealing with move/rotate/displace moves, multi-process. |
| `rechner/build.py`, `upgrade.py`, `budget.py`, `expansions.py` | Turns a target layout into safe mouse steps: sell, repair, merge, attach expansions, place. |
| `rechner/server.py`, `web/plan.html` | Local HTTP server (127.0.0.1) and the single-page interface. |
| `rechner/app.py`, `hotkey.py`, `mouse.py` | App window (pywebview), global hotkeys F8/F9/F10, mouse control with abort on user movement. |

---

## Run from source, tests, build

Requirements: Windows, Python **3.13**.

```bat
git clone https://github.com/DartagnanXE/deadly-days-roadtrip-backpack-calculator.git
cd deadly-days-roadtrip-backpack-calculator
python -m pip install -r requirements.txt
python -m rechner.app
```

Reading game data needs the native ooz library (`rechner/bin/ooz.dll`), built from `ooz/` with the Visual Studio
Build Tools: `werkzeuge\build_ooz.bat`.

**Tests**

```bat
python -m pip install -r requirements-dev.txt
python -m pytest -q
ruff check .
```

Most tests need the game data in `daten/spiel/` (start the tool once). Without it only the data-free tests run;
that is what the CI does.

**Build the Windows package**

```bat
python werkzeuge\build_exe.py      :: PyInstaller, keeps your settings in dist\
python werkzeuge\make_package.py   :: ZIP with exe, license, third-party notices and source
```

---

## Known limits

- Only tested at 1920×1080. Values are a computed model, not measurements in the game.
- Some rare items have no effect in the model yet (e.g. hand mirror, lucky clover, radar).
- Co-op detection and scaling mode are experimental.
- Interface language: German.

---

## FAQ

**Is this a cheat?** It is a planner that looks at screenshots and moves the mouse the way you would. It doesn't read
or change game memory or files, and it never presses “Confirm”. Use “Guide only” if you prefer to do every move yourself.

**Why does it need my game installation?** Item stats, names and icons belong to the game's rights holders, so they
are not distributed here. The tool reads them locally from your copy.

**Does it work after a game update?** Yes. It detects the update and re-reads the data on the next start. If the
game changes how items work, the model may need an update.

**Windows says the program is unknown.** The exe is not code-signed. The full source is here; you can build it
yourself.

---

## License and credits

- Code: **GNU General Public License v3.0** – see [LICENSE](LICENSE).
- Contains the Kraken/Oodle decompressor **ooz** by Powzix (GPLv3), see [`ooz/`](ooz/).
- Third-party licenses of the Windows package: `werkzeuge/paket/DRITTANBIETER.txt`.
- *Deadly Days: Roadtrip* is a game by **Pixelsplit** (publisher: Sidekick Publishing), © Pixelsplit Games GmbH.
  Game title, item names, icons and values belong to their rights holders. This repository contains none of them.
- Made by **Musketier Software** · [musketier.net](https://musketier.net)

<sub>Keywords: Deadly Days Roadtrip backpack calculator, backpack optimizer, inventory optimizer, inventory planner,
build planner, best build, item layout, auto arrange, inventory tetris, upgrade planner, merge planner, scrap,
roguelite, survivors-like, Steam, Windows tool, Rucksack-Rechner, Rucksack Optimierer, Inventar Planer.</sub>

---

<a id="deutsch"></a>

# Deutsch: Rucksack-Rechner für Deadly Days: Roadtrip

**Kostenloser Offline-Rucksack-Optimierer und Build-Planer für _Deadly Days: Roadtrip_.**
Im Bus-Inventar **F8** drücken: Der Rechner liest Rucksack, Lager und Werkbank aus dem Spielfenster, rechnet die
stärkste Anordnung aus und zeigt Schritt für Schritt, wie du dorthin kommst. Mit **F9** baut er auf Wunsch selbst um:
verkaufen, reparieren, zusammenführen, aufwerten, einsortieren. **F10** hält sofort an.

> **Inoffizielles Fan-Werkzeug**, nicht von Pixelsplit oder Sidekick Publishing. Es enthält **keine Spieldateien**:
> Item-Daten und -Bilder liest der Rechner einmal aus **deiner eigenen** Spielinstallation.

**Download:** [neueste Version (Windows-ZIP)](https://github.com/DartagnanXE/deadly-days-roadtrip-backpack-calculator/releases/latest)

## Was er kann

**Erfassen (F8)**
- Nimmt **nur das Spielfenster** auf (Fenster darüber sind nicht im Bild), scrollt einmal durchs Lager und erkennt
  jedes Item mit Seltenheit, Drehung, Zustand (kaputt/heil) und Lage, dazu alle **Rucksack-Erweiterungen**, auch
  wenn ein Hinweiszeichen ihren Umriss verdeckt.
- Liest **Lagerzähler** und **Schrott** vom Bildschirm.
- Erkennt er weniger Lager-Items, als das Spiel anzeigt, arbeitet er trotzdem: Nicht erkannte Teile bleiben liegen,
  ihr Platz wird freigehalten.
- Optionaler Auto-Modus: rechnet neu, sobald sich im Inventar etwas ändert.

**Rechnen**
- Simulated Annealing über die ganze Anordnung mit inkrementeller Bewertung, Start bei deiner aktuellen Anordnung,
  kleine Strafe je Umzug (kurze Pläne), schnelle erste Antwort und Vertiefung im Hintergrund.
- Bewertungsmodell aus den Spieldaten: Waffenschaden, Feuerrate, Wurf-Items, Tempo, Panzerung, Schild, Heilung,
  Lebensraub, Krits und das **Markierungssystem** (welches Item welchen Nachbarn verstärkt).
- Sonderlogik u. a. für **Schatzkiste** (volles 3×2, Krit-Bonus nach Schrott), **Zahnrad** (Kettenreaktion),
  **Spritze** (Lebensraub auf der stärksten Waffe), **Schildgenerator** und Panzerung.
- Profile **Schaden / Ausgewogen / Überleben**, einstellbare Wichtigkeiten, Waffenart (nur Fernkampf, nur Nahkampf,
  alle).
- **Vorher → nachher**: Gesamtwert, Waffen-DPS, Wurfschaden, Tempo, je Waffe.

**Umbauen (F9)**
- **„Nur Anleitung“**: Endbild und Schrittliste, du baust selbst um. **„Automatisch“**: der Rechner verkauft,
  repariert, wertet auf und sortiert mit der Maus.
- Sinnvolle Reihenfolge (Aufwerten wartet auf vorher entstehende Items, unnötige Aufwertungen fallen weg).
- Verkaufen bei vollem Lager: zuerst ungebrauchte Waffen, dann doppelte Nutz-Items, **Verstärker zuletzt**.
- **Schrott-Budget**, **Werkbank-Grenze** je Spielstand (von Hand oder gelernt), Waffen-Aufwerten aus dem Lager,
  Erweiterungen kompakt am Rucksack.
- Robust: ein misslungener Schritt wird übersprungen, danach wird bis zu zweimal nachgebessert (ab 5 % Gewinn).
- Fortschritt live (Schritt n von m, Restzeit), letzter F9-Lauf als aufklappbare Zusammenfassung.
- Hält sofort an, wenn du die Maus berührst oder F10 drückst. **„Bestätigen“ drückst immer du.**

**Deine Items und Einstellungen**
- **Item-Lexikon** mit allen Items (127 in den aktuellen Spieldaten), Bild, Form, Größe, Suche und Filter.
- Je Item **Verkaufen / Automatisch / Behalten / ★ Sammeln**, Liste „Nie verkaufen“.
- **Zielwaffen sammeln** (Standard: MP, Maschinenpistole, LMG), **Items abwählen** (Standard: Pistole, Revolver,
  Desert Eagle).
- **Builds speichern** und als eigenständige HTML-Datei teilen.
- Oberfläche wie im Spiel, ohne Scrollen: links Lager, Mitte Rucksack, rechts Werkbank; oben links Steuerung, oben
  rechts vorher → nachher.

**Spieldaten aus deiner Installation**
- Findet das Spiel selbst (laufendes Spiel, Steam, alle Steam-Bibliotheken), liest die Daten **nur lesend** und
  liest nach Spiel-Updates automatisch neu.

## Start in 3 Schritten

1. ZIP aus dem [Release](https://github.com/DartagnanXE/deadly-days-roadtrip-backpack-calculator/releases/latest)
   laden und **komplett entpacken**.
2. `RucksackRechner\RucksackRechner.exe` starten. Warnt Windows („Der Computer wurde durch Windows geschützt“):
   „Weitere Informationen“ → „Trotzdem ausführen“ (das Programm ist nicht signiert).
3. Spiel starten, im Bus das Inventar öffnen: **F8** erfassen, **F9** umbauen, **F10** anhalten.

## Sicherheit und Datenschutz

Standardmäßig **offline**, kein Konto, keine Telemetrie. Ins Internet geht der Rechner nur, wenn du „Nach Update suchen“
drückst; Updates sind vom Herausgeber signiert und werden vor dem Einspielen geprüft, deine Daten bleiben. Nur das Spielfenster wird aufgenommen. Spieldateien und
Spielstände werden nie verändert, kein Speicherauslesen, keine Injektion. Die Maus bewegt sich nur nach deinem
Tastendruck. Gespeichert wird nur im eigenen Ordner.

## Voraussetzungen

Windows 10/11 (64 Bit), Deadly Days: Roadtrip über Steam, Spiel in 1920×1080, Microsoft Edge WebView2.

## Lizenz

GNU GPL v3. Enthält ooz (GPLv3). *Deadly Days: Roadtrip* ist ein Spiel von Pixelsplit (Publisher: Sidekick
Publishing); Spieltitel, Item-Namen, -Bilder und -Werte gehören ihren Rechteinhabern und liegen hier nicht bei.
Herausgeber: **Musketier Software** · [musketier.net](https://musketier.net)
