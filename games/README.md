# PoPT-Spiele (Terminal / Packet Radio)

Textbasierte Ein- und Mehrspieler-Spiele über die PoPT-CLI (Node-, Sysop- und Box-CLI). Keine GUI, keine
externen Dienste, nur 7-Bit-ASCII, Zeilen ≤ 79 Zeichen, ereignisbasiert und mit möglichst wenig Datenverkehr.

| Spiel | Befehl | Spieler | Computer | Modul |
|---|---|---|---|---|
| Texas Hold'em | `POKER` / `HOLDEM` | 2–6 | ja | `game_poker.py` |
| Schach | `CHESS` / `SCHACH` | 2 | ja | `game_chess.py` |
| Dame | `DAME` / `CHECKERS` | 2 | ja | `game_checkers.py` |
| Mühle | `MILL` / `MUEHLE` | 2 | ja | `game_mill.py` |
| Vierer-Reihe | `C4` / `VIER` | 2 | ja | `game_connect4.py` |
| Seeschlacht | `BS` / `SCHIFFE` | 2 | ja | `game_battleship.py` |
| Codeknacker | `CODE` / `MM` | 1 | – | `game_mastermind.py` |
| Tic-Tac-Toe | `TTT` | 2 | ja | `game_tictactoe.py` |

---

## 1. Bedienung

### Lobby (normale CLI)

| Eingabe | Wirkung |
|---|---|
| `GAME` | Spiele und offene Tische anzeigen – oder zurück an den eigenen Tisch |
| `GAME <spiel>` | neuen Tisch eröffnen und auf Mitspieler warten |
| `GAME <spiel> AI [n]` | Tisch mit n Computerspielern, startet sofort |
| `GAME J <nr>` / `GAME W <nr>` | an Tisch `<nr>` mitspielen / zusehen |
| `GAME R` | zurück an den eigenen Tisch (nach Verbindungsabbruch) |
| `GAME RULES <spiel>`, `GAME ?` | Regeln, Hilfe |
| `POKER [n]` | Abkürzung: Hold'em gegen n Computerspieler (bisheriges Verhalten des POKER-Befehls) |

In der Sysop-CLI wie üblich mit `//` davor (`//GAME`).

### Am Tisch (CLI-Zustand 20)

Jede Zeile geht an das Spiel – kein Befehlsvorsatz, kein Zeitstempel-Prompt.

| Eingabe | Wirkung |
|---|---|
| Spielzug | z. B. `e2e4`, `c3-d4`, `4`, `R 20` – siehe die Spiele |
| `.` | Brett/Tisch jederzeit anzeigen |
| `AUTO` | Brett zusätzlich nach dem **eigenen** Zug an/aus (Standard: aus; bei Vier gewinnt/Tic-Tac-Toe an). Nach dem Zug des Gegners/der KI kommt das Brett immer |
| `?` / `RULES` / `WHO` | Hilfe / Regeln / Spieler (`*` = am Zug) |
| `'text` | Nachricht an alle am Tisch |
| `START` / `AI` | Wartezimmer: Spiel starten (Eröffner) / Computerspieler hinzufügen |
| `DRAW` / `RESIGN` | Remis anbieten bzw. annehmen / aufgeben (Brettspiele) |
| `NEW` | nach Spielende: Revanche (alle Spieler, Farben/Button wechseln) |
| `EXIT` | Tisch verlassen – ein laufendes Spiel gilt als aufgegeben |
| `//<befehl>` | normaler CLI-Befehl, man bleibt am Tisch (`//MH`, `//QUIT` …) |

### Verbindungsabbruch, Zeitlimits

* Bricht die Verbindung ab (oder `//QUIT`, `//C`, `//CONV`), bleibt der Platz **10 Minuten** reserviert; die
  anderen werden informiert. Nach dem Wiederverbinden genügt `GAME` – Brett und Status kommen einmal neu.
  Danach gilt das Spiel als aufgegeben (Poker: der Spieler steigt aus).
* Dasselbe Rufzeichen auf einer zweiten Verbindung übernimmt den Platz (die alte Verbindung wird gelöst).
* Zugzeit je Spiel (Poker 5, Schach/Dame 30, Mühle 20, sonst 15 Min., Mastermind 60). Zur Hälfte kommt eine
  Erinnerung, danach verliert der Spieler (Poker: automatisch Check/Fold, nach 3 Timeouts in Folge raus).
* Wartende Tische schließen nach 30 Minuten, beendete nach 5 Minuten (Revanche-Fenster).

---

## 2. Architektur

```
cli/cli_main/cliMain.py          Befehle GAME/POKER, Zustand 20, Hooks cli_cron/cli_conn_cleanup
        │
cli/cli_commands/cli_cmd_game.py CLI-Adapter (CliCmdGame): Lobby-Befehle, Eingaben am Tisch,
        │                        _CliLink = "Spieler" einer Verbindung
        ▼
games/game_manager.py            GameManager (Singleton GAME_MANAGER): Tische, Sitze, Zuschauer,
        │                        Sperre, Zeitlimits, Wiederaufnahme, KI-Züge, Ausgabeverteilung
        ▼
games/game_<spiel>.py            je Spiel eine GameBase-Unterklasse: Regeln, Zustand, Darstellung
games/game_base.py               GameBase, Out, GameError, Tx, Textübersetzung
games/registry.py                Liste der Spiele
```

**Kern ohne GUI/CLI:** `games/` importiert nichts aus PoPT (kein `cli`, `cfg`, `gui`) und ist mit einfachen
Unit-Tests und Fake-Spielern testbar. Nur `cli_cmd_game.py` verbindet es mit der CLI.

### Spieler-„Link“
Der Manager kennt keine Verbindungen, sondern Objekte mit `call` (Rufzeichen inkl. SSID = Identität,
ein Tisch je Rufzeichen), `lang` (CLI-Sprache), `send(text)` und `detached()` (Manager hat den Spieler
entlassen → CLI zurück in den Befehlszustand). Die CLI liefert `_CliLink`, die Tests `FakeLink`.

### Ein Spielschritt
1. Eingabezeile → `GameManager.input()` (unter der Sperre). Gemeinsame Befehle (`.`, `?`, `EXIT` …)
   erledigt der Manager, alles andere geht an `game.action(seat, line)`.
2. Das Spiel prüft und ändert seinen Zustand und liefert ein `Out` mit Nachrichten: `to(seat, key, *args)`,
   `all(key, …)`, `others(seat, key, …)`. Ungültiges → `GameError(key, …)` nur an den Absender, der Zustand
   bleibt unverändert.
3. Der Manager lässt Computerspieler ziehen (`ai_command()` → `action()`), schickt die Ansicht an jeden Spieler,
   der danach am Zug ist (nach einem Zug des Gegners/der KI), bei `AUTO` nach jedem Zug, am Spielende an
   alle Spieler; er erkennt das Spielende und startet die Zugzeit neu.
4. Erst **nach** Freigabe der Sperre werden die gesammelten Texte gesendet (je Empfänger zu einem Block
   zusammengefasst → wenige Pakete; eine hängende Verbindung blockiert niemanden).

### Mehrsprachigkeit
Nachrichten sind Textschlüssel mit Argumenten und werden **je Empfänger** in dessen CLI-Sprache übersetzt
(`TXT = {key: (deutsch, englisch)}`; alle anderen Sprachen → Englisch). `Tx(key, …)` als Argument wird
ebenfalls übersetzt (z. B. Handnamen, „Weiß“). Die Spieltexte liegen bewusst im Spielmodul und nicht in
`cfg/string_tab.py`, damit jedes Spiel in sich geschlossen bleibt.

### Geheime Informationen
* `Out.to(seat, …)` erreicht nur diesen Sitz; `all`/`others` erreichen auch Zuschauer.
* `view(seat, lang)` zeigt nur die Geheimnisse dieses Sitzes; `view(None, …)` (Zuschauer) keine.
* Es gibt keine Debug-/Statusausgabe des Spielzustands an Spieler. Tests prüfen: Poker-Handkarten und die
  Flotte bei Schiffe versenken erscheinen nie bei anderen Spielern oder Zuschauern.

### Nebenläufigkeit
CLI-Eingaben kommen aus den RX-Threads der Ports (echt parallel). Alle Zustandsänderungen laufen unter
einer `RLock` im Manager; damit gibt es pro Tisch eine eindeutige Reihenfolge, „nicht am Zug“ wird sauber
abgewiesen. Zeitlimits prüft `tick()`, das aus `cli_cron()` jeder Verbindung aufgerufen wird (höchstens 1×/s
wirksam) – keine eigenen Threads, keine Änderung an `core/`.

### Rechte
`GAME` steht in den Basislisten (`cli/cli_const.py`) neben `POKER`. Gespeicherte Rechte-Tabellen kennen
`GAME` noch nicht – deshalb gilt: **wer `POKER` darf, darf auch `GAME`** (`DefaultCLI.get_allowed_cmds`).

---

## 3. Ein neues Spiel hinzufügen

1. `games/game_<name>.py` mit einer Unterklasse von `GameBase`:

```python
from games.game_base import GameBase, GameError, Out, parse_words

class Nim(GameBase):
    key, aliases, title = 'NIM', ('NIMM',), ('Nimm', 'Nim')
    min_players = max_players = 2
    has_ai = True
    TXT = {'took': ('{0} nimmt {1}, Rest {2}', '{0} takes {1}, {2} left'),
           'help': ('Nimm: 1-3 eingeben', 'Nim: enter 1-3'), 'rules': ('...', '...')}

    def __init__(self, names, rng=None):
        super().__init__(names, rng)
        self.left, self.side = 21, 0

    def start(self):                      return Out().to(0, 'your_turn')
    def turn(self):                       return [] if self.over else [self.side]
    def view(self, idx, lang):            return 'I' * self.left
    def ai_command(self, idx):            return str(max(1, self.left % 4))

    def action(self, idx, line):
        if idx != self.side:
            raise GameError('not_your_turn')
        cmd, _ = parse_words(line)
        if cmd not in ('1', '2', '3') or int(cmd) > self.left:
            raise GameError('bad_move', cmd)
        self.left -= int(cmd)
        out = Out().all('took', self.names[idx], cmd, self.left)
        if self.left == 0:
            return self.finish(out, [1 - idx])        # wer das letzte nimmt, verliert
        self.side = 1 - idx
        return out.to(self.side, 'your_turn')
```

2. Eine Zeile in `games/registry.py` (`_GAME_MODULES`).
3. Tests `tests/test_games_<name>.py` (erste Zeile `import cli`): Regeln, ungültige Züge, Spielende, KI.

Mehr ist nicht nötig – keine Änderung an CLI, Rechten oder Core. Optionale Attribute: `turn_timeout`,
`auto_default`, `start_view`; überschreibbar: `leave()`, `timeout()`, `status()`.

**Regeln für Spiele:** nur ASCII, Zeilen ≤ 79 Zeichen, Meldungen nach einem Zug in einer Zeile, keine
eigene Brett-Ausgabe pro Zug (das macht der Manager), eigener Zufallsgenerator `self.rng` (testbar),
KI-Zug < 0,1 s auf einem PC (läuft unter der Sperre).

---

## 4. Die Spiele

### Texas Hold'em (`POKER`)
* **Regeln:** No Limit, Blinds 5/10, Start 500 Chips, Dealer-Button wandert. Heads-up setzt der Button den
  Small Blind und spricht vor dem Flop zuerst. Pre-Flop, Flop, Turn, River, Showdown; beste 5 aus 7 Karten;
  Side-Pots bei All-in; nicht gecallte Chips gehen zurück; Split-Pot (Restchip an den ersten Gewinner links
  vom Button). Nächste Hand automatisch; Ende, wenn nur noch einer Chips hat.
* **Befehle:** `C` Check/Call, `R <n>` Bet/Raise **um** n (Mindest-Erhöhung = letzte Erhöhung, mind. BB),
  `A` All-in, `F` Fold. `.` Tisch mit eigenen Karten und aktueller Hand.
* **Geheim:** Handkarten nur an den Besitzer; beim Showdown werden die Hände der verbliebenen Spieler offen
  gezeigt, gefoldete nie.
* **Vereinfachung:** Ein All-in unterhalb einer vollen Erhöhung öffnet die Setzrunde ebenfalls wieder.
* **Änderungen gegenüber dem alten Poker:** Mehrspieler, Blinds statt Ante, korrekte Setzrunden, Side-Pots,
  keine offen sichtbare Dealer-Karte mehr, ASCII-Farben (`As Kh Td 9c`), korrekte Wheel-Erkennung.
  Die alten `poker_*`-Texte in `cfg/string_tab.py` sind entfernt; persistente Chips
  (`poker_chips` am UserDB-Eintrag) entfallen – jede Partie beginnt mit 500.

### Schach (`CHESS`)
* **Regeln:** FIDE: Rochade (nicht aus/durch/in Schach), en passant, Umwandlung (Q/R/B/N, Standard Dame),
  Schachmatt, Patt, 50-Züge-Regel, dreifache Wiederholung, zu wenig Material (jeweils automatisch Remis),
  Remis durch Einigung (`DRAW`).
* **Eingabe:** `e2e4`, `e2-e4`, `e7e8q`, `O-O`/`0-0-0` oder SAN (`Nf3`, `exd5`, `Rad1`, `e8=Q`). Ausgabe der
  Züge in SAN mit `+`/`#`.
* **Brett:** 10 Zeilen à ≤ 19 Zeichen, Großbuchstaben = Weiß, aus Sicht des Spielers gedreht.
* **Geprüft** mit den Perft-Zahlen der Standardstellungen (Start, Kiwipete, Pos. 3, Pos. 4).

### Dame (`DAME`) – Regelwerk „PoPT-Dame“
8×8, je 12 Steine auf den dunklen Feldern (a1 dunkel), Weiß (`o`) beginnt. Steine ziehen ein Feld diagonal
vorwärts und **schlagen vor- und rückwärts**. **Fliegende Damen** (`O`/`X`) ziehen und schlagen beliebig weit.
**Schlagpflicht** mit freier Wahl (keine Mehrheitsregel), eine Schlagfolge muss zu Ende geführt werden;
geschlagene Steine verschwinden erst nach dem Zug und dürfen nicht zweimal übersprungen werden. Umwandlung
nur, wenn der Zug auf der letzten Reihe **endet**. Verloren: keine Steine oder kein Zug. Remis: `DRAW` oder
25 Damenzüge je Seite ohne Schlagen. Eingabe `c3-d4`, `a3xc5xe7` (Start/Ziel genügt, wenn eindeutig).

### Mühle (`MILL`)
Je 9 Steine: setzen (`d2`), ziehen (`d2-d3`), mit 3 Steinen springen. Mühle → gegnerischen Stein nehmen
(`a7`, auch kombiniert `d2-d3 a7`); Steine in Mühlen sind geschützt, außer alle stehen in Mühlen. Verloren:
2 Steine oder zugunfähig. Remis: `DRAW` oder 50 Züge je Seite ohne Mühle. Brett in 8 Zeilen:

```
7 O-----.-----.
6 | .---.---X |
5 | | .-.-. | |
4 .-.-.   .-.-.
3 | | .-.-. | |
2 | .---O---. |
1 .-----.-----X
  a b c d e f g
```

### Vierer-Reihe (`C4`)
7×6, Eingabe Spalte `1`–`7`; waagerecht/senkrecht/diagonal; volles Brett = unentschieden. KI: Negamax
Tiefe 4. Das Brett (9 kurze Zeilen) kommt standardmäßig nach jedem Zug (`AUTO` aus = nach dem eigenen Zug nur der Zug).

### Seeschlacht (`BS`)
10×10 (A–J, 1–10), Flotte 5-4-3-3-2, Schiffe berühren sich nicht. Zufällige Aufstellung, `NEU` würfelt neu,
`OK` = bereit. Dann abwechselnd schießen (`b7`): Wasser/Treffer/versenkt; um versenkte Schiffe wird Wasser
markiert. Ansicht: gegnerisches Feld und eigene Flotte nebeneinander (12 Zeilen à 26 Zeichen).

### Codeknacker (`CODE`, früher `MM`, 1 Spieler)
Code aus 4 Ziffern 1–6, 10 Versuche; Antwort `B` = richtige Stelle, `W` = richtige Ziffer an falscher
Stelle (`3. 1123: 2B 1W`, ~20 Byte).

### Tic-Tac-Toe (`TTT`)
Felder `1`–`9` (oben links = 1) oder `a1`–`c3`. Die KI spielt perfekt.

---

## 5. Datenübertragung

Gemessen (Bytes Nutzdaten je Aktion, ohne AX.25-Overhead, Mittel über 12 Aktionen, Mehrspieler):

| Spiel | Start | Ziehender | Gegner | Ansicht `.` |
|---|---:|---:|---:|---:|
| Poker (2 Spieler) | 284 | 70 | 196 | 83 |
| Schach | 343 | 10 | 222 | 195 |
| Dame | 348 | 13 | 234 | 204 |
| Mühle | 355 | 10 | 214 | 166 |
| Vier gewinnt (AUTO an) | 298 | 136 | 152 | 126 |
| Schiffe versenken | 561 | 21 | 349 | 343 |
| Mastermind | 87 | 21 | – | 157 |
| Tic-Tac-Toe (AUTO an) | 226 | 71 | 85 | 56 |

Grundsätze: Brett beim Start, beim Wiederverbinden, auf Anforderung, für den Spieler, der nach dem Zug des
Gegners/der KI am Zug ist, und am Spielende; ein Zug = eine Zeile an alle (`DL1AAA: Nf3`) plus
`Du bist am Zug.` und das Brett an den Nächsten; der Ziehende bekommt nur seine Zugzeile; alle Nachrichten eines Schritts an einen Empfänger in
**einem** `send()`; keine Animationen, keine zyklischen Ausgaben (nur die eine Erinnerung bei Zeitablauf);
keine ANSI-Sequenzen.

## 6. Tests

`tests/test_games_*.py` (97 Tests, `python -m unittest discover -s tests -p "test_games_*"`):
Regeln und Grenzfälle je Spiel, Perft (Schach), Handbewertung/Side-Pots/Chip-Erhaltung (Poker), Sitzungen,
Wiederaufnahme, Zeitlimits, parallele Eingaben aus 4 Threads, Geheimnisse, ASCII/Zeilenbreite,
Datenmenge, CLI-Einbindung mit echter `NodeCLI`/`UserCLI`.
