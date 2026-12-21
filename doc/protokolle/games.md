# PoPT games (GAME): line dialogue at a game table

| | |
|---|---|
| Status | stable (in use since 2.127.15); lobby and invitation part still to be added – draft, content DEV-Games (GAMES>DOKU-1/-2), text DEV-Doku |
| Version | no version field in the dialogue – document 2026-12-22 (`integration/2026-12-21-r38`, VER 2.127.54) |
| Owner | DEV-Games (tables, games); DEV-Plan-Automation (lobby, invitation) |
| Code | `games/game_manager.py` (`GameManager`, singleton `GAME_MANAGER`: tables, seats, spectators, time limits, resume), `games/game_base.py` (output `Out`, `timeout`, `DRAW`), `games/game_poker.py`, `game_chess.py`, `game_checkers.py`, `game_mill.py`, `game_connect4.py`, `game_battleship.py`, `game_mastermind.py`, `game_tictactoe.py`, `games/lobby.py` (lobby), `cli/cli_commands/cli_cmd_game.py` (`CliCmdGame`, CLI state 20 = table, 21 = lobby). The package `games/` imports nothing from PoPT; the CLI passes lines in and gets text back |
| Layer | text dialogue over an existing connection to the PoPT CLI (AX.25 I frames PID 0xF0, NET/ROM L4, Telnet); no own frames, no UI frames, no beacons |
| Tests | `tests/test_games*.py` (manager, each game, lobby), help baseline `tests/test_cli_help*.py` |

## Kurzfassung (Deutsch)

Gegenstationen spielen über die CLI von PoPT: allein gegen den Computer oder mit anderen Stationen an einem
gemeinsamen Tisch, auch über verschiedene Ports. Es gibt Poker (Texas Hold'em, 2–6 Spieler), Schach, Dame, Mühle,
Vier gewinnt, Seeschlacht, Codeknacker und Tic-Tac-Toe. Es ist kein Binärprotokoll, sondern ein Text-Dialog: eine
Zeile ist ein Befehl oder Zug, die Ausgabe ist reiner ASCII-Text mit höchstens 79 Zeichen je Zeile. Ein Schachzug
kostet beim Gegner gut 220 Byte Nutzdaten, bei 1200 Bd knapp 2 s. Eine abgebrochene Verbindung hält den Platz 10
Minuten. Ein Neustart von PoPT beendet alle Tische. Keine Verschlüsselung, keine Signatur, kein Sysop-Recht nötig.

## 1. Purpose

Games are a text dialogue over an existing connection to the PoPT CLI. "Protocol" here means: line format of
input and output, states and time limits. The aim is a low radio load (1200 Bd ≈ 40–80 bytes/s in practice).

## 2. Frame format (line format)

### 2.1 Input (player → PoPT)

- One line = one command, ended by CR (LF is handled as in the rest of the CLI).
- Leading and trailing spaces are removed; an empty line has no effect.
- First word = command, case does not matter; further words = arguments, separated by spaces.
- Fixed prefixes, checked before the command:

| Prefix | Effect |
|---|---|
| `'text` or `SAY text` | chat to everyone at the table (players and spectators), cut to 200 characters |
| `''text` | chat to the lobby (from the table) |
| `//<cmd>` | normal CLI command, then back at the table |

- Common commands at every table: `?`/`H`/`HELP`, `RULES`/`REGELN`, `EXIT`/`LEAVE`/`QUIT`/`BYE` (leave; during a
  two-player game = resign; in poker = fold now and leave the following hands, the others play on), `WHO`, `.`/`BOARD`/`TABLE` (board again), `AUTO` (board also after the own move, on/off); while
  the table waits: `START`, `AI`; after the end: `NEW`/`AGAIN`/`NEU` (rematch, sides or button change).
- Everything else goes to the game of the table as a move.

### 2.2 Output (PoPT → player)

- Plain ASCII text, line end CR, lines ≤ 79 characters (boards much narrower; chess 19 characters), except chat
  lines `<CALL>> <text>` (text up to 200 characters).
- German or English after the language of the connection.
- After a move the mover gets only the move line (`<CALL>: <move>`); the opponent gets the move line, "your move",
  the board and "last move: …". With `AUTO` the mover also gets the board. At the end everyone gets the board.
- Chess, checkers and mill boards are turned for black / player 2.
- Output is sent only after the manager lock is released (outbox), so a slow connection cannot block the manager.

### 2.3 Moves per game

The help texts of the games (`?` at the table) are the authoritative form.

| Game (key) | Players | Move input |
|---|---|---|
| Poker (`POKER`) | 2–6 (computer seats possible) | `C` check/call, `R <n>` bet/raise by n, `A` all-in, `F` fold |
| Chess (`CHESS`) | 2 | `e2e4`, `e2-e4`, `e7e8q`, `O-O`, `O-O-O` or SAN `Nf3`, `exd5`; `DRAW` offer/accept draw, `RESIGN` |
| Checkers (`DAME`) | 2 | `c3-d4`, capture `a3xc5` or chain `a3xc5xe7`; `DRAW`, `RESIGN` |
| Mill (`MILL`) | 2 | place `d2`, move `d2-d3`, after a mill the square of the removed piece (`a7`); `DRAW`, `RESIGN` |
| Four in a row (`C4`) | 2 | column `1`–`7` |
| Sea battle (`BS`) | 2 | first confirm the fleet with `NEU`/`OK`, then shoot at a square (`b7`) |
| Code breaker (`CODE`) | 1 | 4 digits 1–6 (`1123`); answer B = right digit in the right place, W = right digit in the wrong place |
| Tic-tac-toe (`TTT`) | 2 | square `1`–`9` (1 = top left) |

## 3. Procedures

```
Player MD1AAA              PoPT (GameManager)                         Player MD2BBB
GAME CHESS        ──────▶  create table n, MD1AAA = seat 1
                  ◀──────  "Table n: chess. Waiting for players (2-2). START, AI, EXIT, ?"
                                                            ◀──────  GAME J n
                  ◀──────  "MD2BBB sits down at table n (2/2)."  ──────▶
                  ◀──────  board (MD1AAA white, "your move")     board (turned for chess, checkers, mill) ──────▶
e4                ──────▶  check move
                  ◀──────  "MD1AAA: e4"                          move + board ──────▶
...
EXIT              ──────▶  MD1AAA resigns, result to all, table stays 5 min for NEW
```

- Against the computer: `GAME <game> AI`, or `AI` at a waiting table; the computer moves right after, at most 500
  computer steps in a row (protection against endless loops).
- Watching: `GAME W <n>`; spectators get board and chat, they cannot move.
- Lobby and invitation: to be added by DEV-Plan-Automation.

## 4. States

| Level | States |
|---|---|
| Table | `wait` (waiting for players) → `run` → `over` (finished, rematch possible) → closed |
| Seat | connected · connection lost (seat kept) · left · computer |
| CLI | 1 normal · 20 at a table · 21 in the lobby |

A call sits at one table at most (as player or spectator). A second connection with the same call takes over the
seat; the old one is dropped.

## 5. Errors, edge cases, limits

| Limit | Value |
|---|---|
| Tables at the same time | 50 |
| Spectators per table | no fixed limit |
| Chat line at the table | 200 characters (lobby: 79) |
| Waiting table without enough players | closed after 30 min |
| Finished table | kept 5 min for a rematch (`NEW`) |
| Connection lost | seat kept 10 min; the others get "<CALL>: connection lost, waiting 10 min." |
| Resume | reconnect and `GAME` (or `GAME R`): "continuing at table n (…)" plus board; the others get "<CALL> is back." |
| Computer steps in a row | 500 |

Move time (connected players only; a lost connection has its 10 min):

| Game | Move time | When it runs out |
|---|---|---|
| Poker | 5 min | automatic check, otherwise fold; third time in a row = seat lost |
| Tic-tac-toe | 10 min | game lost |
| Four in a row, sea battle | 15 min | game lost |
| Mill | 20 min | game lost |
| Chess, checkers | 30 min | game lost |
| Code breaker | 60 min | game lost |

At half the move time one reminder ("n min left"). Draw rules: checkers 50 half-moves with kings only and no
capture; mill 100 half-moves without a mill in the moving phase; chess the usual rules (stalemate, threefold
repetition, 50 moves, insufficient material) and `DRAW`.

A restart of PoPT ends all tables; nothing is stored.

## 6. Security

- `GAME` exists in the CLI types user, NODE and BOX and for guests; not in MCAST and not for Telnet guests.
  `POKER` is a short form of `GAME POKER`.
- No sysop right needed; no settings can be changed through a game.
- No encryption, no HMAC; the game state is in memory only. Call = call of the connection.
- Abuse protection: table limit, chat lengths, computer step limit; in the lobby also a chat brake and invitation
  limits.

## 7. Versions

- 2.127.15: game system `GAME` with 8 games, replaces the old poker dialogue (old texts removed).
- 2.127.x: board after the opponent's or computer's move, `AUTO`.
- 2.127.54: lobby, invitation, opt-in.

No version field in the dialogue; an older PoPT without `GAME` answers with its text for unknown commands.

## 8. Compatibility with FBB, TNN and BPQ

No special peer needed: any terminal over any connection to the PoPT CLI can play. Tested 2026-12-21: access via
TNN 1.79 (Telnet guest → connect to the PoPT call over AXIP) – ok, all commands, board output and resume after a
hard disconnect. FBB and BPQ as access nodes not tested.

## 9. Examples

Byte load measured in the test network (payload in I frames; gross incl. AX.25 header and RR in brackets):

| Action | Bytes |
|---|---|
| chess move, mover (`<CALL>: e4`) | 11–12 (64) |
| chess move, opponent (move + board) | 223–225 (≈ 277) |
| start of a chess game, per player | ≈ 270–280 (≈ 340) |
| table opened (status line) | ≈ 70 |
| chat line at the table (`<CALL>> <text>` CR) | length of the call + 3 + text (9 + text with a 6-character call) |
| end of game with board | ≈ 300 |

At 1200 Bd a chess move takes just under 2 s at the opponent and under 0.5 s at the mover. Smaller games (four in a
row 7×6, tic-tac-toe 3×3) need much less.

## 10. References

- `games/README.md` (rules, architecture, data volume)
- `cli_station_ident_login.md` (`//` prefix, CLI types)
- Manual, chapter "Spiele" (to be written)
