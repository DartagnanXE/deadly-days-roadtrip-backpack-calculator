# Deadly Days: Roadtrip – Backpack Calculator (Rucksack-Rechner)

**The free backpack helper for _Deadly Days: Roadtrip_: press one key and see the strongest way to arrange your items.**

![The finished plan: stash on the left, best backpack layout in the middle, upgrades and steps on the right](docs/bilder/plan.png)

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

## Made by a fan, for other players

I love this game, and I built this tool for everyone who wants to enjoy all of it:

- **Puzzles aren't your thing?** Fitting dozens of items together so that they boost each other is hard. The tool does
  the thinking, you play the game.
- **You want to see how far a build can go?** Let it work out the strongest layout and push the limits.

> ⚠️ **Fair warning: this can make the game feel too easy.** The tool optimizes your set so strongly that parts of the
> game may lose their challenge. If working out the backpack is the fun part for you, try it without the tool first, or
> use “Guide only” and take just the hints you want.

## How it works, in plain words

1. **Press F8.** The tool looks at your inventory, like a friend looking over your shoulder, and recognises your items.
2. **It tries thousands of layouts** and keeps the best one. Lines show which item boosts which.
3. **You choose:** follow the step list yourself (“Guide only”), or press **F9** and let the tool move the items with
   the mouse (“Automatic”). **F10** stops it at any time, and the final “Confirm” in the game is always yours.

“Automatic” also **sells** items the plan doesn't need. Start with “Guide only”, and mark favourites as “Keep”.

**Before and after** – same backpack, better neighbours, plus unused items from the stash:

![Left: the backpack as it was. Right: the plan, with more connections between the items](docs/bilder/vorher-nachher.png)

In this example the tool's own value model rates the new layout 2.3 times as high. That is a calculation, not a
measurement in the game.

**Not sure about an item? It asks you.** You see the real cut-out from your game and confirm or correct it:

![A full late-game backpack with the check card on the right](docs/bilder/erkennung-pruefen.png)

## Looking for a cheat, hack, mod or trainer?

Then this may be what you need, but it works differently. It is **not** a mod and **not** a memory hack: no god mode,
no free items, no changed game files or saves. It only gets the most out of the items you already have. It reads the
picture of the game window and, if you want, moves the mouse like you would. Many will still call that a cheat, and
that's fine: use it for your own fun, and agree on it first when you play with others.

---

## Contents

- [Made by a fan, for other players](#made-by-a-fan-for-other-players)
- [How it works, in plain words](#how-it-works-in-plain-words)
- [Looking for a cheat, hack, mod or trainer?](#looking-for-a-cheat-hack-mod-or-trainer)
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
- **Check card:** items the tool is unsure about are shown as a real cut-out from your game to confirm or correct. Until
  then they are never sold or merged.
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
  - **Sheriff star** and **alarm light** depend on your character level and threat level; the tool asks once.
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
- **Deselect items:** greyed-out items are never planned and always sold. Pistol, revolver and Desert Eagle are dropped
  automatically once your other weapons fill both hands.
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
- **Self-adapting recognition:** the tool finds the stash header by its pattern and measures size, position and colours
  from it. Brightness, contrast, saturation and tint are corrected automatically. 1920×1080 and 2560×1440 are checked
  with real captures; 1280×720 to 4K, 16:10 and 21:9 so far only with converted images. Below 1920×1080 and outside 16:9
  only “Guide only” is available.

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
- Game at **1920×1080** or **2560×1440** (checked with real captures). Other sizes adapt automatically, experimental.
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

- Sizes other than 1920×1080 and 2560×1440 are experimental, HDR is untested. Values are a computed model, not measurements in the game.
- Some rare items have no effect in the model yet (e.g. hand mirror, lucky clover, WiFi repeater).
- Co-op detection and scaling mode are experimental.
- Interface language: German.

---

## FAQ

**Is this a cheat?** It gives you a strong advantage, so you can see it that way. Technically it is a planner that looks at
screenshots and moves the mouse the way you would. It doesn't read or change game memory, never changes game files, and
never presses “Confirm”. Use “Guide only” if you prefer to do every move yourself.

**Will it ruin the game for me?** It can make the game feel too easy. If that bothers you, use it only when you are stuck.

**Why does it need my game installation?** Item stats, names and icons belong to the game's rights holders, so they
are not distributed here. The tool reads them locally from your copy.

**Does it work after a game update?** Yes. It detects the update and re-reads the data on the next start. If the
game changes how items work, the model may need an update.

**Something doesn't work. How do I report it?** Press **“Problem melden”** (report a problem) at the top, describe what
happened and create the report. You get one HTML file with pictures of the game window, the tool's view, the last F9 runs
and the log. Your Windows user name is removed. Nothing is sent; you decide whom you give the file to, for example as an
attachment to a [GitHub issue](https://github.com/DartagnanXE/deadly-days-roadtrip-backpack-calculator/issues).

**Windows says the program is unknown.** The exe is not code-signed. The full source is here; you can build it
yourself.

---

## License and credits

- Code: **GNU General Public License v3.0** – see [LICENSE](LICENSE).
- Contains the Kraken/Oodle decompressor **ooz** by Powzix (GPLv3), see [`ooz/`](ooz/).
- Third-party licenses of the Windows package: `werkzeuge/paket/DRITTANBIETER.txt`.
- *Deadly Days: Roadtrip* is a game by **Pixelsplit** (publisher: Sidekick Publishing), © Pixelsplit Games GmbH.
  Game title, item names, icons and values belong to their rights holders. This repository contains no game files;
  the screenshots show the tool in use and therefore also some item icons.
- Made by **Musketier Software** · [musketier.net](https://musketier.net)

<sub>Keywords: Deadly Days Roadtrip backpack calculator, backpack optimizer, inventory optimizer, inventory planner,
build planner, best build, item layout, auto arrange, inventory tetris, upgrade planner, merge planner, scrap,
cheat, cheats, hack, mod, trainer alternative, help, guide, tips, best items, synergies,
roguelite, survivors-like, Steam, Windows tool, Rucksack-Rechner, Rucksack Optimierer, Inventar Planer, Hilfe, Tipps, bester Build, Cheat, Hack, Mod.</sub>

---

<a id="deutsch"></a>

# Deutsch: Rucksack-Rechner für Deadly Days: Roadtrip

**Der kostenlose Rucksack-Helfer für _Deadly Days: Roadtrip_: eine Taste drücken und sehen, wie deine Items am
stärksten zusammenpassen.**

![Der fertige Plan: links das Lager, in der Mitte der beste Rucksack, rechts Aufwertungen und Schritte](docs/bilder/plan.png)

> **Inoffizielles Fan-Werkzeug**, nicht von Pixelsplit oder Sidekick Publishing. Es enthält **keine Spieldateien**:
> Item-Daten und -Bilder liest der Rechner einmal aus **deiner eigenen** Spielinstallation.

**Download:** [neueste Version (Windows-ZIP)](https://github.com/DartagnanXE/deadly-days-roadtrip-backpack-calculator/releases/latest)

## Von einem Fan für andere Spieler

Ich mag dieses Spiel sehr und habe den Rechner für alle gebaut, die es ganz erleben wollen:

- **Knobeln liegt dir nicht?** Dutzende Items so zu legen, dass sie sich gegenseitig verstärken, ist schwer. Das
  Tüfteln übernimmt der Rechner, du spielst.
- **Du willst wissen, was geht?** Lass dir die stärkste Anordnung ausrechnen und reize die Grenzen aus.

> ⚠️ **Ehrliche Warnung: Das Spiel kann damit zu einfach wirken.** Der Rechner optimiert dein Set so stark, dass manche
> Stellen ihren Reiz verlieren können. Wenn dir gerade das Tüfteln am Rucksack Spaß macht, spiel erst ohne ihn oder nimm
> „Nur Anleitung“ und such dir einzelne Tipps heraus.

## So funktioniert es, einfach erklärt

1. **F8 drücken.** Der Rechner schaut auf dein Inventar, wie ein Freund, der dir über die Schulter sieht, und erkennt
   deine Items.
2. **Er probiert tausende Anordnungen durch** und behält die beste. Linien zeigen, welches Item welches verstärkt.
3. **Du entscheidest:** Bau nach der Schrittliste selbst um („Nur Anleitung“), oder drück **F9** und der Rechner bewegt
   die Items mit der Maus („Automatisch umbauen“). **F10** hält jederzeit an, und „Bestätigen“ im Spiel drückst immer du.

„Automatisch umbauen“ **verkauft** auch Items, die der Plan nicht braucht. Fang mit „Nur Anleitung“ an und stell
Lieblings-Items auf „Behalten“.

**Vorher und nachher** – derselbe Rucksack mit besseren Nachbarn und ungenutzten Items aus dem Lager:

![Links der Rucksack vorher, rechts der Plan mit mehr Verbindungen zwischen den Items](docs/bilder/vorher-nachher.png)

In diesem Beispiel bewertet der Rechner die neue Anordnung 2,3-mal so hoch. Das ist gerechnet, nicht im Spiel gemessen.

**Bei einem Item unsicher? Dann fragt er dich.** Du siehst den echten Ausschnitt aus deinem Spiel und bestätigst oder
berichtigst ihn:

![Ein voller Rucksack spät im Spiel, rechts die Karte „Erkennung prüfen“](docs/bilder/erkennung-pruefen.png)

## Du suchst einen Cheat, Hack, Mod oder Trainer?

Dann könnte das hier passen, es funktioniert aber anders. Der Rechner ist **kein** Mod und **kein** Speicher-Hack: keine
Unverwundbarkeit, keine geschenkten Items, keine veränderten Spieldateien oder Spielstände. Er holt nur das Beste aus
den Items heraus, die du schon hast. Dafür liest er das Bild des Spielfensters und bewegt auf Wunsch die Maus, so wie du
es tun würdest. Manche nennen auch das einen Cheat, und das ist in Ordnung: Nutz ihn für deinen eigenen Spaß und sprich
dich vorher ab, wenn du mit anderen spielst.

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
- **Zielwaffen sammeln** (Standard: MP, Maschinenpistole, LMG), **Items abwählen**. Pistole, Revolver
  und Desert Eagle fallen von selbst weg, sobald andere Waffen beide Hände füllen.
- **Builds speichern** und als eigenständige HTML-Datei teilen.
- Oberfläche wie im Spiel, ohne Scrollen: links Lager, Mitte Rucksack, rechts Werkbank; oben links Steuerung, oben
  rechts vorher → nachher.

**Spieldaten aus deiner Installation**
- **Problem melden:** ein Knopf erstellt eine einzelne HTML-Datei mit Bildern, Ansicht, letzten Läufen, Protokoll und
  deinem Kommentar. Sie bleibt auf deinem PC, bis du sie selbst weitergibst.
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

Windows 10/11 (64 Bit), Deadly Days: Roadtrip über Steam, Spiel in 1920×1080 oder 2560×1440 (an echten Bildern
geprüft). Andere Größen, Helligkeit und Farben gleicht der Rechner selbst aus (experimentell). Microsoft Edge WebView2.

## Lizenz

GNU GPL v3. Enthält ooz (GPLv3). *Deadly Days: Roadtrip* ist ein Spiel von Pixelsplit (Publisher: Sidekick
Publishing); Spieltitel, Item-Namen, -Bilder und -Werte gehören ihren Rechteinhabern. Spieldateien liegen hier nicht
bei; die Bildschirmfotos zeigen den Rechner im Einsatz und damit auch einige Item-Bilder.
Herausgeber: **Musketier Software** · [musketier.net](https://musketier.net)
