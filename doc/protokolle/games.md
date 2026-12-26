# PoPT games (GAME): line dialogue at a game table and in the lobby

| | |
|---|---|
| Status | stable (tables in use since 2.127.15, lobby since 2.127.55); table part content DEV-Games (GAMES>DOKU-1/-2), lobby part content DEV-Plan-Automation (PLAN-AUTOMATION>DOKU-2), text DEV-Doku |
| Version | no version field in the dialogue – document 2026-12-22 (`integration/2026-12-21-r38`, VER 2.127.55) |
| Owner | DEV-Games (tables, games); DEV-Plan-Automation (lobby, invitation) |
| Code | `games/game_manager.py` (`GameManager`, singleton `GAME_MANAGER`: tables, seats, spectators, time limits, resume), `games/game_base.py` (output `Out`, `timeout`, `DRAW`), `games/game_poker.py`, `game_chess.py`, `game_checkers.py`, `game_mill.py`, `game_connect4.py`, `game_battleship.py`, `game_mastermind.py`, `game_tictactoe.py`, `games/registry.py` (list of all games, `_GAME_MODULES`; a new game = a new module plus one line here), `games/lobby.py` (`Lobby`: lobby, lobby chat, invitations, opt-in), `cli/cli_commands/cli_cmd_game.py` (`CliCmdGame`, CLI state 20 = table, 21 = lobby; hooks to UserDB, BBS and CLI), `cli/cli_main/cliMain.py` (state 21 registered), help `data/help/de|en/game.txt`. The package `games/` imports nothing from PoPT; the CLI passes lines in and gets text back |
| Layer | text dialogue over an existing connection to the PoPT CLI (AX.25 I frames PID 0xF0, NET/ROM L4, Telnet); no own frames, no UI frames, no beacons |
| Tests | `tests/test_games*.py` (manager, each game), lobby `tests/test_games_lobby.py`, `tests/test_games_cli_lobby.py`, help baseline `tests/test_cli_help*.py` |

## Kurzfassung (Deutsch)

Gegenstationen spielen über die CLI von PoPT: allein gegen den Computer oder mit anderen Stationen an einem
gemeinsamen Tisch, auch über verschiedene Ports. Es gibt Poker (Texas Hold'em, 2–6 Spieler), Schach, Dame, Mühle,
Vier gewinnt, Seeschlacht, Codeknacker und Tic-Tac-Toe. Es ist kein Binärprotokoll, sondern ein Text-Dialog: eine
Zeile ist ein Befehl oder Zug, die Ausgabe ist reiner ASCII-Text mit höchstens 79 Zeichen je Zeile. Ein Schachzug
kostet beim Gegner gut 220 Byte Nutzdaten, bei 1200 Bd knapp 2 s. Eine abgebrochene Verbindung hält den Platz 10
Minuten. In der Lobby sieht man, wer spielt und welche Tische offen sind, kann chatten und andere Stationen
zu einem Spiel für zwei einladen; wer nicht in der Lobby ist, bekommt Einladungen nur mit eigenem Opt-in
(Standard aus). Ein Neustart von PoPT beendet alle Tische und Einladungen. Keine Verschlüsselung, keine Signatur, kein Sysop-Recht nötig.

## 1. Purpose

Games are a text dialogue over an existing connection to the PoPT CLI. "Protocol" here means: line format of
input and output, states and time limits. The aim is a low radio load (1200 Bd ≈ 40–80 bytes/s in practice).

The lobby is the common place of the game system. There a station sees who is in the lobby or at a table and
which tables are open, opens, joins or watches tables, chats with everyone in the lobby and invites other
stations to a two-player game. Privacy: only stations in the lobby or at a table are shown, never a list of
all connected users.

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

### 2.4 Lobby input and output

Input follows 2.1 (one line = one command, case does not matter). Commands in the lobby (CLI state 21):

| Command | Effect |
|---|---|
| `NEW <game> [AI n]` (`NEU`, `KI`) | open a table, optionally with n computer opponents → state 20 |
| `J <n>` / `W <n>` (`JOIN`, `WATCH`) | join / watch table n → state 20 |
| `INV <call> <game>` (`INVITE`, `EINLADEN`) | invite a station (3.1) |
| `ACC [nr]` / `DEC [nr]` (`ACCEPT`/`JA`, `DECLINE`/`NEIN`) | accept / decline an invitation; without a number the newest one |
| `OPTIN [ON\|PN\|OFF]` | show or set the own invitation level (3.1) |
| `WHO` | who is there (list only) |
| `QUIET` | lines for comings and goings off/on |
| `'text` | chat to everyone in the lobby |
| `.` / `L` / `LOBBY` | lobby picture without the command block |
| `?` / `H` / `HELP` | command block |
| `RULES <game>` (`REGELN`) | rules |
| `EXIT` / `Q` / `QUIT` / `BYE` | leave the lobby → state 1 |
| `//<cmd>` | normal CLI command |

From the command state (1) also: `GAME INV <call> <game>`, `GAME ACC [nr]`, `GAME DEC [nr]`,
`GAME OPTIN [ON|PN|OFF]`. From a table (state 20) `''text` writes to the lobby chat; a single `'text` stays at
the table. From a table an invitation goes only with `//GAME INV <call> <game>` and only at the own waiting table.

Output:

- Line end CR, lines ≤ 64 characters (`LINE_MAX`); lists are wrapped. German or English after the language of
  the user.
- Lobby picture (on entry and with `.`/`L`/`LOBBY`):

```
=== PoPT Spielelobby ===
In der Lobby (3):
  MD1AAA* MD2BBB MD3CCC-2W
  (* = spielt, W = sieht zu)
Offene Tische:
  #4 Schach     laeuft   MD1AAA,MD5EEE
  #7 Codeknack  wartet   MD2BBB,(reserv. MD6FFF)
Spiele: BS C4 CHESS CODE DAME MILL POKER TTT
Regeln: RULES <spiel>
----------------------------------------------------------------
<command block, only on the first visit per connection>
================================================================
```

- The command block (11 lines) comes only on the first entry per connection; later `? = alle Befehle` stands
  in its place (radio load).
- Marks in the picture: `*` = plays, `W` = watches, no mark = only in the lobby. Computer seats and players who left are not
  counted. Reserved tables show `(reserv. <call>)`.
- Comings and goings, collected in one line: `* MD2BBB kommt; MD3CCC geht` or `* MD2BBB, MD4DDD kommen`. At most
  200 characters and at most one such line per 30 s (`EVENT_EVERY`), counted from the last line really sent. A
  station that comes and goes before the next line is not reported. `QUIET` turns these lines off and on for
  oneself.
- Chat: `<MD1AAA> text`. The text is at most 79 characters (`CHAT_MAX`); control characters become spaces.
- Invitation in the lobby: `* Einladung von MD1AAA: Codeknacker  (ACC 5 / DEC 5)`.
- Invitation in the command state: `* Einladung von MD1AAA: Codeknacker  (GAME ACC 5 / GAME DEC 5)`.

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

### 3.1 Lobby and invitation

Entering: `GAME` or `GAME LOBBY` leads to the lobby (state 21). A call that sits at a table gets back to its
table instead (state 20).

Lobby chat:

- Receivers: everyone in the lobby except the sender. Stations at a table do not get the lobby chat.
- Brake: at most 5 lines in 30 s per call (`CHAT_LINES`, `CHAT_WINDOW`). Above that the sender gets "too many
  lines, please wait" and the line is not sent.
- If nobody else is in the lobby, the sender gets "nobody else in the lobby" and nothing is sent. An empty chat
  line gives a usage hint.
- No history, no log: the chat text is never stored or logged.

Invitation (`INV <call> <game>`), only for games playable by two (`min_players <= 2 <= max_players`). Checks, in
this order; each refusal is one line to the inviter, nothing is sent and nothing is reserved:

1. Valid call (`[A-Z0-9]{3,6}` with SSID 0–15, not NOCALL), not oneself (base call).
2. Known game for two.
3. At most 3 open invitations per inviter (`INV_OPEN`).
4. After `DEC` the same pair cannot invite again for 1 h (`INV_REFUSED`).
5. The same pair at most once in 10 min (`INV_PAIR`).
6. The inviter sits at no other table. Exception: his own waiting table of the same game with a free seat that is
   not reserved.
7. The target does not play or watch right now ("<call> is playing, please invite later"). An invitation never
   breaks into a running game.

Delivery, the first way that fits:

| Target | Way |
|---|---|
| in the lobby | always delivered, also without opt-in |
| connected, not in the lobby, opt-in `online` or `pn` | notice line via `cli.offer_notice`; only to an incoming, free user CLI (not to link or outgoing connections, not to a replaced CLI); a busy user gets it at the next prompt |
| not connected, opt-in `pn` | local system PN (see below) |
| else | "<call> does not accept invitations"; nothing is sent |

On delivery in the lobby or online the inviter gets a table of the game (a new one or his waiting one) and moves
to it (state 20). The table is reserved for the base call of the target (`Table.reserved`); nobody else can join
it. The inviter gets "invitation to <call> (<game>), table n is reserved for <call>".

- `ACC [nr]`: the target joins the reserved table, the reservation ends. If the table is gone, already running
  or no longer reserved for the target: "the invitation is no longer valid". If the target sits at another
  table: "you are already at another table".
- `DEC [nr]`: the reservation ends and the 1 h block for the pair starts. The inviter gets "<call> declined the
  invitation" if he is in the lobby or at a table.
- An online invitation is valid 30 min (`INV_TTL`), a PN invitation 12 h (`PN_TTL`). An invitation also ends when
  its table disappears, starts running or loses the reservation; the reservation is then released.
- Each invitation has a running number `nr`, in memory only.

Invitation as PN (opt-in `pn`, target not connected):

- At most 3 PN invitations per target and day, from all inviters together (`PN_PER_DAY`). Above that: "<call>
  has enough invitations today".
- Way: `bbs.queue_system_pn(call, subject, text)` (DEV-BBS) creates a local system PN, never forwarded.
  Subject `Spieleinladung (bis DD.MM. HH:MM UTC)`; text in German and English: who invites to which game,
  `GAME ACC <nr>` / `GAME DEC <nr>`, validity, and how to opt out (`GAME OPTIN OFF`).
- No table is reserved yet. With `ACC` the target opens the table itself, reserved for the inviter.
- The inviter learns the answer ("<call> accepts your invitation: <game>, J <n>" or "… declined") directly if he
  is in the lobby or at a table, else as a notice line if he is connected, else at the next visit of the lobby.
  At most 5 such lines are kept per inviter, until 12 h after the last one.

Opt-in (invitations to me):

- Levels: `off` (default), `online` (only while connected), `pn` (also as PN). `OPTIN ON` sets `online`.
- Stored in the UserDB: `get_game_invite(call)`, `set_game_invite(call, level, by_owner=True)` (DEV-UserDB).
- Only the user sets his own level, always for the base call of his own connection; no other call can be given.
- `OPTIN OFF` ends all open invitations to oneself at once and releases their reservations.
- If the UserDB function is missing or fails, `off` applies. An error never means "yes".

## 4. States

| Level | States |
|---|---|
| Table | `wait` (waiting for players) → `run` → `over` (finished, rematch possible) → closed |
| Seat | connected · connection lost (seat kept) · left · computer |
| CLI | 1 normal · 20 at a table · 21 in the lobby |
| Invitation | open (table reserved, or PN pending) → accepted · declined (1 h pair block) · expired · void (table gone, running, reservation lost, `OPTIN OFF`) |

CLI transitions:

| From | To | By |
|---|---|---|
| 1 | 21 | `GAME`, `GAME LOBBY` (to 20 if the call already sits at a table) |
| 21 | 1 | `EXIT`/`Q`/`QUIT`/`BYE` |
| 21 | 20 | `NEW`, `J`, `W`, `ACC`, `INV` (inviter moves to the reserved table) |
| 20 | 1 | leaving the table |

`Lobby.input()` returns to the CLI `None` (stay in the lobby), `'table'` (now at a table, state 20) or `'exit'`
(back to state 1).

A call sits at one table at most (as player or spectator). A second connection with the same call takes over the
seat; the old one is dropped. The same holds in the lobby: the new connection takes the place, the old one is
detached; no "comes" line is sent for it.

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

Lobby limits (factory values; class values of `Lobby` in `games/lobby.py`, `LINE_MAX` and `CHAT_MAX` module
constants there):

| Limit | Value | Constant |
|---|---|---|
| Line length of the lobby picture | 64 characters | `LINE_MAX` |
| Lobby chat line | 79 characters | `CHAT_MAX` |
| Chat brake | 5 lines / 30 s per call | `CHAT_LINES`, `CHAT_WINDOW` |
| Comings and goings | at most 1 line / 30 s, 200 characters | `EVENT_EVERY` |
| Open invitations per inviter | 3 | `INV_OPEN` |
| Same pair | 1 invitation / 10 min | `INV_PAIR` |
| After `DEC` | 1 h block for the pair | `INV_REFUSED` |
| Online invitation (reserved table) | 30 min | `INV_TTL` |
| PN invitation | 12 h | `PN_TTL` |
| PN invitations per target | 3 / day | `PN_PER_DAY` |
| Stored answers for an absent inviter | 5 lines, 12 h | – |

Known minor points (DEV-Games, test network R38, not urgent): a finished table is still listed under "Offene
Tische:"; the collected "comes" line can arrive up to 30 s late when the guest already sits at a table.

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

A restart of PoPT ends all tables and all open invitations; nothing is stored (only the opt-in level is in the
UserDB).

## 6. Security

- `GAME` exists in the CLI types user, NODE and BOX and for guests; not in MCAST and not for Telnet guests.
  `POKER` is a short form of `GAME POKER`.
- No sysop right needed; no settings can be changed through a game.
- No encryption, no HMAC; the game state is in memory only. Call = call of the connection.
- Abuse protection: table limit, chat lengths, computer step limit; in the lobby also a chat brake and invitation
  limits (3 open invitations, 10 min per pair, 1 h after a refusal, 3 PN per day).
- Privacy: no list of all connected users; only the lobby and the tables are visible.
- Invitations to stations not in the lobby only with explicit opt-in of the target; default is off. Only the
  owner of a call sets its level. An error in the UserDB means off.
- No interference with running games: players and spectators cannot be invited.
- Notice lines go only to incoming user CLIs, never to link or outgoing connections.
- PN invitations stay local and are never forwarded.
- Control characters are removed from the chat. The chat is not stored and not logged. Only the fact that a PN
  invitation was sent is logged (`Games: invitation A -> B (GAME) as PN`), without content.
- Calls can be faked on AX.25. Opt-in and `ACC`/`DEC` depend on the base call of the connection.

## 7. Versions

- 2.127.15: game system `GAME` with 8 games, replaces the old poker dialogue (old texts removed).
- 2.127.x: board after the opponent's or computer's move, `AUTO`.
- 2.127.55 (R38): lobby, invitation, opt-in. Steps L1 lobby, picture, `WHO`, `QUIET`, table commands; L2 chat and
  `''` from the table; L3 invitation in the lobby with reservation; L4 online via `offer_notice` and opt-in;
  L5 PN invitation. With the conditions of DEV-Games: no invitation to players, command block only on the first
  visit, `offer_notice` result checked.
- Game names since R38: CODE/code breaker, four in a row, sea battle; the old short names stay as aliases.

No version field in the dialogue; an older PoPT without `GAME` answers with its text for unknown commands.

## 8. Compatibility with FBB, TNN and BPQ

No special peer needed: any terminal over any connection to the PoPT CLI can play. Tested 2026-12-21: access via
TNN 1.79 (Telnet guest → connect to the PoPT call over AXIP) – ok, all commands, board output and resume after a
hard disconnect. FBB and BPQ as access nodes not tested.

The lobby is plain text in the normal node dialogue, too. `games/` imports nothing from PoPT; the CLI layer sets
the hooks (`opt_in`, `set_opt_in`, `notify_online`, `send_pn`) once per manager. A missing counterpart is found
via `getattr`: without the UserDB function opt-in is `off`; without `queue_system_pn` of the BBS no PN
invitation; without `offer_notice` of the CLI no online invitation. Then only the invitation in the lobby is
left. The table dialogue (state 20) is unchanged; new there are only `''text` and the reservation on joining.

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

Lobby (DEV-Games, R38 test network): lobby picture 716 bytes on the first visit, 288 bytes later; lobby chat line
28 bytes.

Enter the lobby, chat, invite (both in the lobby):

```
MD1AAA: GAME
PoPT:   === PoPT Spielelobby === ... (picture with command block)
MD1AAA: 'moin, jemand Lust auf Codeknacker?
MD2BBB gets: <MD1AAA> moin, jemand Lust auf Codeknacker?
MD1AAA: INV MD2BBB CODE
PoPT→MD1AAA: Einladung an MD2BBB (Codeknacker), Tisch 7 ist fuer MD2BBB reserviert.
PoPT→MD2BBB: * Einladung von MD1AAA: Codeknacker  (ACC 1 / DEC 1)
MD2BBB: ACC
(both sit at table 7, state 20)
```

Online invitation, target in the command state (MD3CCC has `OPTIN ON`):

```
MD1AAA (lobby): INV MD3CCC C4
MD3CCC (prompt): * Einladung von MD1AAA: Vierer-Reihe  (GAME ACC 2 / GAME DEC 2)
MD3CCC: GAME DEC 2
PoPT→MD3CCC: Einladung abgelehnt.
PoPT→MD1AAA: MD3CCC hat die Einladung abgelehnt.
(MD1AAA cannot invite MD3CCC again for 1 h)
```

PN invitation (MD4DDD not connected, `OPTIN PN`):

```
MD1AAA: INV MD4DDD CODE
PoPT→MD1AAA: MD4DDD ist nicht da: Einladung als PN, gilt bis 22.12. 11:30 UTC.
(MD4DDD connects later and reads the PN)
MD4DDD: GAME ACC 3
PoPT→MD4DDD: Tisch 9 wartet auf MD1AAA.
PoPT→MD1AAA (when reachable): * MD4DDD nimmt deine Einladung an: Codeknacker, J 9
```

Refused invitations:

```
INV MD5EEE CODE   → MD5EEE spielt gerade, bitte spaeter einladen.
INV MD6FFF CODE   → MD6FFF nimmt keine Einladungen an.   (not in the lobby, opt-in off)
INV MD2BBB CHESS  → MD2BBB wurde gerade erst eingeladen, bitte spaeter.   (within 10 min)
```

## 10. References

- `games/README.md` (rules, architecture, data volume)
- `cli_station_ident_login.md` (`//` prefix, CLI types)
- Help texts `data/help/de|en/game.txt` (lobby commands)
- Manual, chapter "Spiele" (to be written)
