# Leak Finder

Poker-Solver mit Hand-History-Import. Rechnet jede eigene Entscheidung aus No-Limit-Hold'em-Händen nach und zeigt, was sie gegenüber der besten Aktion gekostet hat. Läuft komplett lokal, ohne Konto und ohne Internet.

Nur zum Nacharbeiten nach dem Spiel. Während des Spielens verbieten GGPoker und andere Anbieter solche Hilfen.

## Installation unter Windows

1. [Python](https://www.python.org/downloads/) ab 3.12 installieren.
2. [MSYS2](https://www.msys2.org) installieren, den vorgeschlagenen Ordner `C:\msys64` lassen. Es liefert den C++-Compiler.
3. Windows-Taste drücken, `ucrt64` eintippen und "MSYS2 UCRT64" öffnen. Dort eingeben und mit Enter bestätigen:
   ```
   pacman -S mingw-w64-ucrt-x86_64-gcc mingw-w64-ucrt-x86_64-libgomp
   ```
4. [Leak Finder als ZIP laden](https://github.com/kili07/leak-finder/archive/refs/heads/main.zip) und entpacken.
5. Im entpackten Ordner doppelt auf `start.py` klicken. Der erste Start dauert etwa eine Minute.

Öffnet der Doppelklick nur einen Editor: im Ordner in die Adresszeile klicken, `cmd` eingeben, dann `py start.py`.

Linux und macOS: siehe [Bauen](#bauen).

## Start

```
python3 start.py
```

Unter Windows `py start.py` oder ein Doppelklick auf `start.py`. Der Browser öffnet sich von selbst, meist mit http://localhost:8790. Ist der Port belegt, nimmt das Programm den nächsten freien. Ein zweiter Start öffnet das laufende Programm.

Beenden mit dem Knopf oben rechts oder mit Strg+C im Terminal. Das Fenster zu schließen reicht nicht. Offene Berechnungen gehen beim nächsten Start weiter.

| Option | Wirkung |
|---|---|
| `--no-browser` | keinen Browser öffnen |
| `--port 9000` | erster Port, der versucht wird |

## Bauen

Der Rechenkern ist in C++ geschrieben und wird beim ersten Start gebaut. Das dauert unter einer Minute. Nötig sind [Python](https://www.python.org/downloads/) ab 3.12 und ein C++-Compiler mit OpenMP:

| System | Einmal installieren |
|---|---|
| Linux (Debian, Ubuntu, Mint) | `sudo apt install g++` |
| Linux (Fedora) | `sudo dnf install gcc-c++` |
| macOS | `xcode-select --install`, danach mit [Homebrew](https://brew.sh) `brew install libomp` |
| Windows | siehe [Installation unter Windows](#installation-unter-windows) |

Ein anderer Compiler lässt sich über die Variable `CXX` wählen. Von Hand bauen: `python3 -m app.engine`, unter Windows `py -m app.engine`.

GitHub Actions baut und testet Leak Finder unter Linux, Windows und macOS (Apple-Prozessor).

## Wo die Daten liegen

Hände, Ergebnisse, Übungen und Einstellungen liegen im Ordner des Nutzers, nicht im Programmordner:

| System | Ordner |
|---|---|
| Linux | `~/.local/share/LeakFinder` |
| Windows | `%LOCALAPPDATA%\LeakFinder` |
| macOS | `~/Library/Application Support/LeakFinder` |

`leakfinder.db` ist die Datenbank, `leakfinder.log` das Protokoll des letzten Starts. `LEAKFINDER_DATA_DIR` verlegt den Ordner.

Bis 2026-12-29 lag die Datenbank in `data/solver.db`. Der erste Start kopiert sie, die alte Datei bleibt liegen. Eine vorhandene neue Datenbank wird nie überschrieben.

## Neue Hände

GGPoker: PokerCraft, Game History herunterladen, die .zip oder .txt ins Fenster ziehen. Doppelte Hände werden erkannt. Hände, deren Beträge nicht auf den Cent aufgehen, werden abgelehnt und mit Grund gemeldet.

## Schnellmodus

Für viele Hände auf einmal, einzuschalten unter Einstellungen, Rechenleistung. Neue Hände werden zuerst vereinfacht gerechnet: Vor dem Flop mit weniger Durchläufen und einheitlichen Stacks der Gegner, am Flop mit weniger Einsatzgrößen und einer Straße weniger mit Einsätzen. Turn und River werden normal gelöst. Danach rechnet das Programm alles genau nach, gemeldete Fehler zuerst.

Gemessen an 279 Händen gegen die genaue Rechnung:

| | vor dem Flop | ab dem Flop |
|---|---|---|
| Fehler gefunden | 45 von 46 | 22 von 26 |
| Falsch gemeldet | 2 von 301 Entscheidungen | 19 von 167 Entscheidungen |

Der erste Durchgang dauerte 17 statt rund 80 Minuten. Gegen mehrere Gegner am Flop ist er am ungenauesten.

## Bereiche

| Bereich | Inhalt |
|---|---|
| Übersicht | ein Bildschirm: Ergebnis, Verlaufsgraph (im Vollbild zoombar), drei Kennzahlen und der EV-Verlust je Straße |
| Hände | Liste mit Filtern nach Bewertung, Position, eigenem Blatt (Paar bis Royal Flush) und Startkarten, jede Hand zum Durchklicken mit Solver-Lösung je Entscheidung |
| Leaks | EV-Verlust je Straße als Filter, die teuersten zuerst, dann alle Situationen zum Aufklappen mit Schlussfolgerung, Fallzahl und Belastbarkeit |
| Statistiken | Glück in All-ins, Quoten im Vergleich, EV-Verlust je Straße, Positionen, teuerste Entscheidungen |
| Üben | Runden mit zehn Entscheidungen aus den eigenen Händen, gemischt, nach Thema oder nach Session. Abgespielter Verlauf, Denkanstoß, Vergleich mit der Entscheidung am Tisch, Historie |
| Ranges | eigene Starthände neben dem Ideal, mit Fazit: eröffnen, gegen ein Raise, gegen eine 3-Bet. Dazu die eigene Ziel-Range, wenn `data/zielranges.json` vorhanden ist |
| Solver | freie Situation oder eine Straße aus einer eigenen Hand, erreichbar über die Handansicht |
| Einstellungen | Sprache (Deutsch, Englisch, Spanisch, Italienisch, Russisch), Rake, Rechenleistung, Schnellmodus, Daten löschen |

## Aufbau

| Pfad | Aufgabe |
|---|---|
| `engine/` | Rechenkern in C++: Discounted CFR, Postflop bis River, Preflop auf 169 Handklassen |
| `app/parser.py` | Hand-Histories lesen (GGPoker, PokerStars) |
| `app/analyze.py` | Hand nachspielen, Ranges mitführen, Entscheidungen bewerten |
| `app/worker.py` | Warteschlange im Hintergrund |
| `app/stats.py` | Auswertung, Leaks, Erklärtexte |
| `start.py`, `app/launcher.py` | Start, freier Port, Browser, Beenden |
| `app/paths.py` | wo Programmdateien und Nutzerdaten liegen |
| `app/engine.py` | Rechenkern bauen, starten, ansprechen |
| `app/server.py` | lokaler Webserver, nur 127.0.0.1 |
| `app/calibrate.py`, `app/blend.py` | Realisierungsfaktoren für den Preflop-Teil messen und mischen |
| `static/` | Oberfläche ohne Framework und ohne Build |
| `tables/` | feste Tabellen: Equity und Realisierung |
| `data/` | alte Ablage mit echten Händen. Privat, nicht hochladen |

## Tests

```
python3 -m app.engine test
python3 -m unittest discover tests
```

## Grenzen

- Alle Gegner werden als fast perfekt angenommen. Gegen schwache Gegner kann eine andere Aktion mehr bringen.
- Preflop ist eine Näherung: Wie viel eine Hand nach dem Flop wert ist, kommt aus einer Tabelle. Sie mischt gesetzte Startwerte mit eigenen Messungen auf wenigen Flops (`app/blend.py`) und ist so gewählt, dass die Eröffnungsranges in der üblichen Größe liegen. Unterschiede unter etwa 0,1 bb nicht ernst nehmen.
- Heads-up ab dem Flop wird bis zum River gelöst, aber mit wenigen Einsatzgrößen. Bei drei oder vier Spielern ist der Baum stärker vereinfacht, die Karten der Gegner untereinander werden nicht ausgeschlossen (Fehler der EV-Summe im Test 2,3 %).
- Gegen einen Einsatz wird ab der eigenen Entscheidung neu gelöst, mit den Ranges, die zu den echten Aktionen passen. Im Solver-Tab läuft die ganze Straße in einem Baum, dort können die Werte leicht abweichen.
- Bei Einsätzen, die ein Solver selten macht, ist die Range des Gegners eine Annahme: Hände, die mit diesem Einsatz am wenigsten verlieren.
- Ab fünf Spielern am Flop wird nur Preflop bewertet.
- Turniere rechnen ohne ICM. Turnier- und PokerStars-Import sind nur mit nachgebauten Beispielen geprüft.
- Bei selten gespielten Zügen hängen EV und Häufigkeit schon an der letzten Rundungsstelle: In Vergleichsläufen schwankte der EV dort um bis zu 0,6 bb. Auf Prozessoren ohne AVX2 und FMA sowie auf ARM können die Werte deshalb abweichen.
- Wird `tables/realization.txt` geändert, müssen alle Hände neu berechnet werden (Einstellungen).

## Gegnertypen

Tight, Normal, Callt viel, Raist viel: geschätzt aus den übrigen Händen mit demselben Spieler, ab 10 Händen (`opp_type` in `app/db.py`). Der Export enthält keine Farbmarkierungen, und GG vergibt je Tisch neue Namen. Der Solver rechnet nicht mit den Typen.

## Erklärungen beim Üben

`app/why.py` begründet jede Antwort in Worten: Fehlerart, Gründe, Merksatz. Der Solver nennt selbst keine Gründe. Sie werden aus seinen Ranges abgeleitet: was der Gegner halten kann, was davon besser oder schlechter ist, der Preis des Calls und die Hände derselben Familie.

Bluffs mit mehr als dem Pot gelten nicht als beste Aktion, wenn ihr Vorteil bei 3 Prozentpunkten weniger Folds verschwindet (`fragile` in `app/db.py`).

## Gestaltung

Jede Straße hat eine Farbe des Vierfarbdecks: Preflop Pik schwarz, Flop Herz rot, Turn Karo blau, River Kreuz grün. Aktionen: Fold grau, Check und Call gelb, Bet und Raise lila. Die Farben stehen oben in `static/style.css`.

`static/mouse.js` meldet die Mausposition an Elemente mit der Klasse `move`. Schrift: Bricolage Grotesque, liegt in `static/fonts/`.

## Sprachen

Der Code ist deutsch. `static/i18n.js` übersetzt jeden Text beim Anzeigen mit einem Wörterbuch: `static/en.js`, `es.js`, `it.js`, `ru.js`. Neue Texte brauchen dort je eine Zeile `Deutsch => Übersetzung`. Fehlt sie, erscheint Englisch, sonst Deutsch. Die Wahl liegt im Browser.

## Lizenz

MIT, siehe `LICENSE`. Die Schrift Bricolage Grotesque steht unter der SIL Open Font License, siehe `static/fonts/OFL-Bricolage.txt`.
