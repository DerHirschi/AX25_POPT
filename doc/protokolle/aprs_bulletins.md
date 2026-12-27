# PoPT APRS bulletins: sending, receiving, CLI (N128)

| | |
|---|---|
| Status | **built** (DEV-Rechte, feature/rechte-n128-bln; `ax25aprs/aprs_bln_tx.py`, `aprs_bln_users.py`, `aprs_bln_core.py`, `cli/cli_commands/cli_cmd_aprsBln.py`). User release N128 (2026-12-26, via KOORDINATION). Replaces `aprs_bulletin_tx.md` (N162 (3), N163); where they differ, this file holds (section 11.1). Questions F1–F4 decided by KOORDINATION (2026-12-26, section 11.3); the user may still object |
| Version | – (standard APRS, no PoPT-own format on the wire) |
| Owner | DEV-APRS (core, scheduler, store), DEV-CLI (commands `ABLN`, `ABTX`), DEV-Config (keys), DEV-GUI (settings page, board) |
| Code (today, receive side) | `ax25aprs/aprs_sms.py` (`_bulletin_rx`, `_bulletin_alarm`, `bulletins_mark_read`), `ax25aprs/aprs_msg_store.py` (`BULLETIN_FORMATS`, `bulletin_id`, `bulletin_parts`, `bln_groups`, `bulletin_wanted`, `upsert_bulletin`, `prune`, `log_bulletin`, `clean_tx_path`, `msg_default_path`), `ax25aprs/aprs_station.py` (`send_it`, `send_APRS_as_UI`), `cli/cli_commands/cli_cmd_aprsChat.py` (`ACHAT`, `AMSGS`, `ACLEAR`) |
| Code (built, R66) | `cfg/schema/aprs_bln.py` (the pure rules: id, text, limits, `normalize_line`, `normalize_cfg`, frame info; moved there from `aprs_bln_tx.py`, 0d7d6e058), `ax25aprs/aprs_bln_tx.py` (scheduler, imports the rules under the same names; no Tk, no DB), `ax25aprs/aprs_bln_users.py` (user rules 6.3, 6.4), `ax25aprs/aprs_bln_core.py` (`BlnService`: sending, board, core functions), `ax25aprs/aprs_ui_port.py` (`aprs.bln_tx_*`), `cli/cli_commands/cli_cmd_aprsBln.py` (`ABLN`, `ABTX`). GUI page 7.4 built in R66 (629e63299): `gui/aprs/guiAPRS_Settings/guiAPRS_Settings_BlnTx.py`, page "Bulletins (senden)" of the APRS settings; the APRS assistant offers it as its next step (`gui/wizard/aprs_app.open_aprs_bulletins`). R71: "Check the setup" names active lines that never go out (`core/wizard/setup_check._check_aprs_bulletins`) |
| Layer | AX.25 UI frames, PID 0xF0, APRS message format, on own RF ports only. Never APRS-IS |
| Reference | APRS Protocol Reference 1.0.1, chapter 14 (messages, bulletins and announcements); `foreign_protocols_aprs.md` |
| Tests | `tests/test_proto_aprs_bulletins.py` (DEV-Testwache, section 10.2), `tests/test_aprs_bln_tx.py`, `tests/test_aprs_bln_users.py`, `tests/test_aprs_bln_core.py`, `tests/test_cli_aprs_bln.py`, `tests/test_aprs_achat_bulletin_r65.py` (12.1, 12.2), `tests/test_gui_aprs_bln_tx_page.py` (page 7.4), `tests/test_wizard_r71_aprs_bln_check.py` (setup check) |

Placeholders: calls `MD1XYZ` (station), `MD2ABC`, `MD3DEF` (users); ports from 10093 where a network port is meant.

## Kurzfassung (Deutsch)

PoPT empfängt APRS-Bulletins schon (Anschlagbrett im Nachrichtenfenster). Neu:

- **Senden durch den Sysop:** eigene Bulletins (`BLN0`–`BLN9`), Ankündigungen (`BLNA`–`BLNZ`) und
  Gruppen-Bulletins (`BLN<n><Gruppe>`), nach APRS 1.0.1 Kapitel 14, ohne Nachrichtennummer und ohne Ack.
- **Senden und Lesen durch Nutzer** am BBS- und am Node-Prompt: `ABLN` liest, `ABTX` sendet, ändert und stoppt.
  - Senden darf nur ein Nutzer mit geprüftem Rufzeichen, unter seinem eigenen Rufzeichen, mit festen Grenzen je
    Nutzer und je Station.
  - Ab Werk ist das Senden für Nutzer aus, und kein Port ist freigegeben.
- **Gemeinsame Grenzen:**
  - Ab Werk ist alles aus.
  - Je Port liegen mindestens 30 s zwischen zwei Bulletin-Frames, und es gibt höchstens 30 Bulletin-Frames je
    Port und Stunde.
  - Nach dem Start von PoPT werden fällige Bulletins zeitlich verteilt, nie als Schwall.
  - Gesendet wird nie über APRS-IS.
- **Ändern:** gleiche Kennung, neuer Text, das ersetzt den alten beim Empfänger.
- **Löschen:** Es gibt in APRS keinen Löschbefehl. Löschen heißt: nicht mehr senden; beim Empfänger läuft die
  Zeile ab.
- Heute schon möglich und zu schließen: `ACHAT BLN1` sendet ein Bulletin mit Nachrichtennummer und Wiederholung
  (Befund 12.1).

## 1. Purpose and scope

- Own bulletins and announcements for a local net or club: net times, a meeting, a digi outage.
- Users of the box and the node can read the bulletin board and, if the sysop allows it, post their own
  bulletins over the station.
- In scope:
  - the frame format;
  - repetition, lifetime, change and stop;
  - the receive board (list, duplicates, expiry), as it is today and what the CLI needs from it;
  - the CLI commands `ABLN` and `ABTX` with syntax and rights;
  - abuse limits;
  - the settings.
- Out of scope:
  - relaying or re-sending bulletins of other stations (digi and IGate rules stay as they are);
  - automatic bulletins from other PoPT parts (BBS, WX, alarms); each would need its own user decision;
  - sending over APRS-IS (N128: never);
  - bulletins over the BBS mail forward (that is the BBS bulletin, `bbs_forward.md`).

## 2. What exists today (read only, R65)

| Part | Today | Where |
|---|---|---|
| receive and decode | bulletin, announcement, group bulletin (format `bulletin`, `announcement`, `group-bulletin`) | `aprs_sms.py` (about line 309), `aprs_msg_store.BULLETIN_FORMATS` |
| key of a line | sender (upper case, with SSID as heard) + bulletin id (`BLN1`, `BLNA`, `BLN3WX`) | `bulletin_id`, `bulletin_key` |
| duplicates | the board is the dupe check: same key and same text → `same` (only `last_rx` set); same key, new text → `changed` (old line replaced and logged); else `new` | `upsert_bulletin`, `_bulletin_rx` |
| expiry | by age of the last reception, factory 7 days (`aprs_bln_keep_days`, 0 = no limit), cleanup every 600 s; an expired line is logged | `prune`, `store_limits`, `log_bulletin('expired')` |
| log | replaced and expired lines into `data/logs/aprs_bulletins*.log`, through `safe_text` | `bulletin_log_line` |
| groups | `aprs_bln_groups` (empty = all); unwanted group bulletins are stored, but not unread and no alarm | `bln_groups`, `bulletin_wanted` |
| alarm | new or changed wanted line → alarm, re-sound every 5 min while unread; APRS-IS lines only with `aprs_bln_alarm_is` | `_bulletin_alarm`, `bln_alarm_params` |
| read marks | one `unread` flag per line for the whole station (GUI) | `bulletin_unread_count`, `bulletins_mark_read` |
| own lines | a line from an own call is stored, never unread | `aprs_sms.py` (`own`) |
| sending | **none for bulletins.** Messages: `send_pn_msg` (67-character lines, message number with ack, spooler with retry) | `aprs_sms.send_pn_msg` |
| CLI | `ACHAT` (chat state, sends messages under the user's call over a chosen port), `AMSGS` (own and CQ messages), `ACLEAR`; default rights: NODE and BOX (deny `USER`, `MCAST`) | `cli_cmd_aprsChat.py` |
| call check in the CLI | `call_unproven()`: Telnet guest without login, call from alias or reconnect line = unproven; a passed BBS password login proves | `cliMain.call_unproven` |
| port gate | `user_may_send(conn, port)`: radio ports always, Telnet ports per user | `ax25/ax25_ports/telnet/config.py` |
| no CLI read of bulletins | – | – |

## 3. Frame format (APRS 1.0.1 ch. 14)

```
MD1XYZ-1>APZPOP,WIDE1-1::BLN1     :Net tonight 20:00 on 438.000
MD1XYZ-1>APZPOP,WIDE1-1::BLNA     :Meeting 2027-01-10 at the club
MD1XYZ-1>APZPOP,WIDE1-1::BLN2CLUB :Digi MD2ABC off until Friday
MD2ABC>APZPOP,MD1XYZ-1*,WIDE1-1::BLN3     :Looking for a 70cm yagi, QRV 2m
```

### 3.1 Addressee

- Exactly 9 characters, padded with spaces: `BLN` + id + group.
- General bulletin: id `0`–`9`, no group.
- Announcement: id `A`–`Z`, no group.
- Group bulletin: id `0`–`9` plus a group name of 1–5 letters or digits with at least one letter (ASCII, upper
  case; `BLN_GROUP_MAX`; `BLN10` is refused, B1).
  Group names are free (N163 (3)), not limited to the groups the station receives.
- Anything else is refused at input, with a message; nothing is cut.

### 3.2 Text

- Printable ASCII `0x20`–`0x7E` except `|`, `~` and `{`; at most 67 characters; at least one character that is not a
  space.
- German umlauts become `ae`, `oe`, `ue`, `ss` (`convert_umlaute_to_ascii`, as for messages). Line breaks and tabs
  become one space; spaces at both ends are removed.
- A text that is still too long or holds a forbidden character is **refused**, never cut silently.
- No message number (`{nn}`), so no ack and no retry. The text never ends with `{` and digits.

### 3.3 Source, destination, path

- **Destination:** `APZPOP` like all own APRS packets.
- **Sysop lines:**
  - Source: an own station call (`ais_call` or a call of the own station list).
  - `NOCALL` or an invalid call sends nothing (one log line).
- **User lines (`ABTX`):**
  - Source: the **base call of the user** (no SSID), as `ACHAT` does today. The id space `BLN0`–`BLNZ` is then the
    user's own, and receivers show the real author.
  - Path: the call of the station the user is connected to, with the H-bit set (`MD1XYZ-1*`), then the message path
    of the port. The marked call shows that the frame came through this station; no digi treats it as a hop to do.
  - The builder adds the marked station call **after** `clean_tx_path`; that function removes every `*`.
  - The user never chooses the source call.
- **Path:** per port the message path (`msg_default_path`, cleaned with `clean_tx_path`).
- **Never APRS-IS:**
  - The scheduler takes RF ports only. `I-NET` (`INET_PORT_IDS`) is refused in the config check and again
    before each send.
  - A bulletin that an IGate of this station hears is gated like any other packet (IGate rules unchanged), and
    the station's own frames go on the own server feed as today (`_srv_feed 'own'`). Both are not "sending over
    APRS-IS" in the sense of N128.

### 3.4 Size and air time

- One frame is at most about 100 bytes on the air, about 0.8 s at 1200 Bd.
- A bulletin line costs at most `duration / interval + 1` frames per port (section 4). With the factory values
  that is 9 frames for a bulletin, 49 for an announcement.

## 4. Repetition, lifetime, change and stop

### 4.1 Interval and lifetime

| | general / group bulletin | announcement |
|---|---|---|
| interval, factory | 30 min | 60 min |
| interval, limits (sysop) | 10 – 240 min | 30 – 1440 min |
| send for, factory | 4 h after start | 2 days after start |
| send for, limits (sysop) | 1 h – 24 h | 1 h – 4 days |
| user lines (`ABTX`) | interval fixed 30 min, send for fixed 4 h | interval fixed 60 min, send for at most 24 h (factory 24 h) |

- APRS 1.0.1 asks for bulletins "a few times an hour for a few hours" and for announcements less often "for a
  few days"; the values follow that (N163 (1)).
- Users get no free interval: the station keeps the air time in hand. A user may only shorten the lifetime.

### 4.2 Start, due times and spacing

- **Start of a line:** the first frame is due at once, then every interval, until `started + duration`.
- **Per port at least 30 s** between two bulletin frames of this station, sysop and user lines together (N128).
  - Due frames wait in one queue per port, oldest due time first.
  - At most 30 bulletin frames per port and rolling hour. A frame over that waits for the next free slot.
  - A line never catches up: if several of its due times pass while it waits, it is sent once, and the next due
    time is counted from that send.
- **After the start of PoPT** (N128: spread in time):
  - No bulletin frame in the first 120 s after the APRS part is up (ports and beacons settle).
  - Then each active line gets its first due time spread over the first 10 minutes (or over its interval, if
    that is shorter): line `k` of `n` active lines on a port at `120 s + k × (600 s / n)`, plus a random 0–30 s.
  - The 30-s spacing and the hourly cap still apply.
  - A line whose lifetime ended while PoPT was down is not sent; it is inactive.
- **The global beacon switch** (`gui_cfg_beacon`) stops all bulletin sending (sysop and user lines) like beacons;
  the remote lock (`core/security/remote_lock`) also stops the user lines (decision Q1, KOORDINATION 26.12.).
  There is no other "APRS send lock". After switching on again the due times are set anew: the spreading of
  "after the start" applies (120 s, then over 10 minutes).

### 4.3 Change

- A new text with the **same id** (and group) replaces the old one at the receivers (`upsert_bulletin`: `changed`).
- PoPT sends only the current text. A change keeps `started` and the lifetime and makes the next frame due at once
  (subject to 4.2).
- The id of an active line cannot be changed; stop it and start a new one.

### 4.4 Stop and delete

- APRS has no delete frame. **Delete means: stop sending.**
  - At the receivers the line stays until their own expiry (PoPT: 7 days after the last reception).
  - To withdraw a text sooner, the author changes it first (for example `cancelled`) and stops it after one or two
    frames. PoPT does not do that by itself.
- **Stop:** the line becomes inactive at once; a frame already handed to the port is not called back.
- **Delete:** a stopped line is removed from the own list. A user line is removed by itself 24 h after it became
  inactive.
- A line stops by itself at the end of its lifetime and stays in the list as inactive (sysop lines) or until the
  24 h above (user lines).

## 5. Receiving: board, duplicates, expiry

The receive side stays as in section 2. New or fixed by this spec:

- **Own lines:**
  - A frame of an own line goes into the board as `own`, never unread, no alarm, no sound.
  - A user line of this station (source = user call, path with the marked station call) also counts as own for
    the board: it is stored, never unread.
  - When the same frame comes back over a digi, `upsert_bulletin` gives `same`; nothing changes but `last_rx`.
- **Duplicates:** the board key stays sender + id. A frame heard over RF and APRS-IS gives one line.
- **Expiry:** unchanged (`aprs_bln_keep_days`, factory 7 days, by last reception). The CLI shows the age of each
  line.
- **Read marks:** the station-wide `unread` stays the GUI's matter. Reading over the CLI never changes it.
- **Text from the air:** every text of the board goes through `safe_text` before it reaches a CLI user (no control
  character, no Telnet IAC, length bounded); the same as the bulletin log does.

## 6. CLI commands

Both commands are in the command registry (`cli/cli_help/registry.py`), area `aprs`, at the BBS prompt (`cliBOX`)
and the node prompt (`cliNODE`). Default right lists: NODE and BOX; not `MCAST`, not the sysop CLI type `USER`
(as `ACHAT`). Help texts in the CLI string tables (DE and EN).
`ABLN` is also in the level `guest` (reading the public board), `ABTX` is not; the level `telnet_guest` has
neither (decision Q2, KOORDINATION 26.12., `CLI_RIGHTS_MIGRATION` 19 and 20). `ABTX` carries the tag "air" of
`core/rights` like `ACHAT`.

### 6.1 `ABLN` – read

```
ABLN                    list of the board, newest first, at most 20 lines
ABLN <n>                more lines (n = 1..100)
ABLN G <group>          only group bulletins of <group>
ABLN A                  only announcements
ABLN <call>             only lines of <call> (base call, any SSID)
ABLN MY                 own lines of the caller (needs a proven call, 6.3)
```

- Abbreviation: the registry decides the minimum length (proposal: 4 for `ABLN` and `ABTX`).
- One row per line: `HH:MM` of the last reception (or `dd.mm` if older than today), sender, id, group, text.
  At most 79 characters per row; a longer text goes on the next row, indented.
- Shown are the wanted lines (`bulletin_wanted` with the station's groups); `ABLN G <group>` shows that group in
  any case.
- Read-only: no unread mark changes, no alarm, no write to the user DB.
- Works for every connection that has the command, also for unproven calls (the board is public on the air).

### 6.2 `ABTX` – send, change, stop

```
ABTX                         own lines with state, port(s), time left
ABTX <id>[<group>] <text>    start a new line, or change the text of an own active line with that id
ABTX STOP <id>[<group>]      stop an own line
ABTX DEL <id>[<group>]       delete an own stopped line
```

- `<id>`: `0`–`9` or `A`–`Z`; `<group>`: 1–5 letters or digits, only after a digit id.
- Example: `ABTX 3 Looking for a 70cm yagi`, `ABTX 2CLUB Meeting moved to 19:30`, `ABTX A Fieldday 2027-06-05`.
- Port: the ports the sysop gave for user lines (`aprs_bln_user_ports`, 8). With one port the user names none;
  with more, the line goes on all of them, each port with its own queue (4.2). `user_may_send(conn, port)` must
  hold for each port; a port that fails it is left out, and if none is left the command is refused.
- Lifetime: fixed by 4.1; `ABTX A …` may add `/H<hours>` (1–24) as the last word to shorten it.
- Each answer is one or two rows: what was done, the source call, the addressee, the time of the first frame.
- Refusals give a short reason (switched off, call not proven, limit reached, text invalid, no port); never a
  stack trace, never the config.

### 6.3 Who may send (`ABTX`)

All of these must hold, checked in the core, not only in the CLI:

1. The sysop switched user lines on (`aprs_bln_user_tx = True`, factory off) and gave at least one RF port.
2. The global beacon switch is on and the remote lock is off (4.2, decision Q1).
3. **The call is proven:** `call_unproven()` is false.
   - Refused: Telnet guest without login, a call taken from an alias or a `*** reconnected` line.
   - Allowed: an AX.25 connection with its own source call, a Telnet or web login with password, a passed BBS
     password login.
4. The base call is a valid amateur call (`validate_ax25Call`, not `NOCALL`, not a `BLN…`, `ALL`, `QST`, `CQ`
   address) and is **not an own station call** (the station's lines are the sysop's).
5. The call is not on the block list for user lines (`aprs_bln_user_block`, sysop, 8).
6. Optional, sysop choice: only listed calls (`aprs_bln_user_allow` not empty → only these calls).

Reading (`ABLN`) needs none of this, but `ABLN MY` needs 3.

### 6.4 Limits per user and per station

| Limit | Value |
|---|---|
| active lines per user (base call) | 2 |
| new lines (starts) per user and UTC day | 4 |
| text changes per user line | 3 |
| active user lines per station, all users | 6 |
| active sysop lines | 10 |
| user line ports | only `aprs_bln_user_ports` |

- A stopped or expired line still counts against the starts of that day.
- The counters are kept per base call in the runtime store, so a reconnect or a restart does not reset them.
- The sysop can stop and delete any user line (GUI and core interface, 7).

## 7. Settings and core interface

### 7.1 Config (area `aprs_ais`, owner DEV-Config)

| Key | Factory | Meaning |
|---|---|---|
| `aprs_bln_tx_active` | `False` | master switch for all bulletin sending (sysop and user lines) |
| `aprs_bln_tx` | `[]` | sysop lines: `{'id', 'group', 'text', 'ports', 'interval_min', 'duration_min', 'active'}`; `inet` is gone (N128) |
| `aprs_bln_user_tx` | `False` | user lines over `ABTX` |
| `aprs_bln_user_ports` | `[]` | RF ports for user lines |
| `aprs_bln_user_allow` | `[]` | empty = every user that passes 6.3; else only these base calls |
| `aprs_bln_user_block` | `[]` | base calls that may never send |

- `normalize` checks every key: types, ids, groups, texts (3.2), limits (4.1), ports (RF only; whether a port exists is checked before each send, not here).
  A bad value gets its factory value and one throttled log line without the text.
  In a stored sysop line an interval or lifetime outside 4.1 gets its factory value, `I-NET` and bad ports are left
  out of its port list; a bad id or text drops the line. `aprs.bln_tx_set` is strict instead: any such value refuses
  the whole list (KOORDINATION 26.12.).
- An old config with `inet: True` in a sysop line loads with `inet` dropped and one log line (11.1).

### 7.2 Runtime (`aprs_runtime`)

- Per line: `started`, `last_tx` per port, `next_due` per port, `changes`.
- User lines: `{'call', 'id', 'group', 'text', 'ports', 'started', 'duration_min', 'active', 'stopped_at'}`,
  and per base call the counters of 6.4 with their UTC day.
- These are user data of the station: they are never exported, never sent and never logged with their text
  outside the bulletin log.

### 7.3 Core interface

- Query `aprs.bln_tx_list` (sysop and user lines, with state and time left).
- Commands `aprs.bln_tx_set` (whole sysop list, checked in the core), `aprs.bln_tx_start`, `aprs.bln_tx_stop`,
  `aprs.bln_tx_delete` (one line, sysop or user line). Role `operator`, `local_only`.
- The CLI goes through one core function per action (`BlnService.user_start(call, bid, group, text, proven, ports_ok,
  via, hours, conn_typ)`, `user_stop`, `user_delete`, `user_list` in `aprs_bln_core.py`); the core does all checks
  of 6.3 and 6.4 again. `proven` is the result of `call_unproven()` at the CLI, the only fact the core cannot see.

### 7.4 GUI

Built (R66, 629e63299, `gui/aprs/guiAPRS_Settings/guiAPRS_Settings_BlnTx.py`) as described below.

- A page "Bulletins (senden)" in the APRS settings (DEV-Config and DEV-GUI decide the place; no scroll bar, no
  sub-tab without asking): sysop lines with a 67-character counter, ports, interval, time left; below, the user
  lines (call, id, text, time left) with "Stop" and "Delete", and the switches of 7.1.
- Own sent lines go into the board as `own` (5).

## 8. Abuse limits

- **Off by default** on three levels: master switch, user switch, per line. No port for users by default.
- **No foreign source:** a user sends only under the own base call (6.3), never under the station call or a third
  call. The station's marked call in the path makes the way visible.
- **Bounded air time:** 30 s per port, 30 frames per port and hour, fixed user intervals, 2 active lines per user,
  6 per station (4.2, 6.4). Worst case for users on one port: 6 lines × 2 frames/h = 12 frames/h, about 10 s of
  air time per hour at 1200 Bd.
- **No relay:** nothing is sent from text that came over the air, over APRS-IS or from another station's board.
  `ABTX` takes only text typed in this CLI session.
- **No message number, no ack, no retry:** a bulletin never starts a retry storm.
- **Block and allow lists** (7.1); the sysop can stop and delete any line.
- **Log:** every start, change, stop and delete of a user line goes into the bulletin log with call, id, group,
  connection type and port, text through `safe_text`; a refusal gives one throttled line without the text.
- **Content:** PoPT does not filter words. The author is named on the air by the source call; the sysop answers for
  the station and can stop a line at once.
- **No secrets:** a bulletin is clear text on the air; nothing is encrypted (also no "private" bulletins).

## 9. Errors and edge cases

| Case | Behaviour |
|---|---|
| master switch off, `NOCALL`, no RF port | nothing is sent; `ABTX` answers "switched off" |
| port down or not accepting the frame | the frame counts as not sent; next due time by interval; one throttled log line |
| `I-NET` in a port list | refused by `normalize` and before each send |
| text with `{`, `|`, `~`, control character, over 67 | refused with reason (3.2) |
| user reconnects with another SSID | same base call, same lines and counters |
| user is a Telnet guest | `ABLN` works, `ABTX` and `ABLN MY` are refused (6.3) |
| sysop takes a port out of `aprs_bln_user_ports` | user lines on that port stop sending there; on no port left they stop |
| clock goes back | due times stay; a line never sends twice within 30 s per port |
| board line from the air with control characters | shown through `safe_text` only |

## 10. Examples and tests

### 10.1 Examples

```
=> ABTX 3 Looking for a 70cm yagi, QRV 2m
 BLN3 from MD2ABC on port 1, first frame at 18:42, every 30 min until 22:42

on the air:
MD2ABC>APZPOP,MD1XYZ-1*,WIDE1-1::BLN3     :Looking for a 70cm yagi, QRV 2m

=> ABLN
18:42 MD2ABC    BLN3       Looking for a 70cm yagi, QRV 2m
17:10 MD3DEF    BLN2CLUB   Meeting moved to 19:30
24.12 MD1XYZ-1  BLNA       Fieldday 2027-06-05
```

### 10.2 Test order to DEV-Testwache (before the code)

Every rule with a counter test. Fakes only (`tests/aprs_fakes.py`), fake clock; never over the air, never against
APRS-IS.

| # | Rule | Test | Counter test |
|---|---|---|---|
| B1 | 3.1 addressee | `BLN0`–`BLN9`, `BLNA`–`BLNZ`, `BLN2CLUB` padded to 9 | `BLN`, `BLN10`, `BLNA1`, `BLN2TOOLONG`, `BLN2C-B`, lower case input is upper cased |
| B2 | 3.2 text | 67 characters taken; umlauts to ASCII; line break to space | 68 characters, `{`, `|`, `~`, `\x07`, only spaces: refused, never cut; no `{nn}` in the frame |
| B3 | 3.3 source | sysop line from `ais_call`; user line from the user's base call with `MD1XYZ-1*` after the cleaned path | `NOCALL` → nothing; the user cannot set another source |
| B4 | 3.3 never APRS-IS | no frame ever reaches `FakeIS`, also with `I-NET` in a port list | the RF port gets its frame |
| B5 | 4.1 limits | factory values; sysop limits taken at both ends | one below and one above each limit refused; user interval not settable |
| B6 | 4.2 spacing | two lines due at once on one port: second frame 30 s later | two ports: no wait between ports |
| B7 | 4.2 hourly cap | the 31st frame of a rolling hour on a port waits | – |
| B8 | 4.2 after start | no frame in the first 120 s; n lines spread over 600 s | a line whose lifetime ended while down is not sent |
| B9 | 4.2 no catch-up | three missed due times give one frame | – |
| B10 | 4.2 beacon switch | `gui_cfg_beacon` off or send lock → no frame | switched on again → spread as after the start |
| B11 | 4.3 change | same id, new text: frame due at once, `started` kept | other id → new line |
| B12 | 4.4 stop/delete | stop: no further frame; delete only after stop; user line gone 24 h after stop | no frame is sent for "delete" |
| B13 | 5 own lines | own frame stored as own, never unread, no alarm; heard again over a digi → `same` | a foreign line with the same id stays its own line |
| B14 | 6.1 `ABLN` | list newest first, 79 columns, filters `G`, `A`, `<call>`; unread marks unchanged | text with control characters shown through `safe_text` |
| B15 | 6.3 rights | proven call sends | Telnet guest, alias call, reconnect call, own station call, `NOCALL`, blocked call, call not in a non-empty allow list: refused; `ABLN` still works |
| B16 | 6.4 limits | 2 active lines per user, 4 starts per UTC day, 3 changes, 6 per station | the counters survive reconnect with another SSID and a restart |
| B17 | 6.2 ports | `user_may_send` false on a port → left out; none left → refused | – |
| B18 | 7.1 config | `normalize`: bad values → factory, log without text; old `inet: True` dropped | factory: all off, no ports |
| B19 | 8 log | start/change/stop/delete of a user line logged with call and id | refusal logged once, without the text |
| B20 | 12.1 `ACHAT` | `ACHAT BLN1` and `ACHAT BLNA` are refused | `ACHAT MD2ABC` still sends a message |

## 11. Relation to other specs, decisions, open questions

### 11.1 Changes against `aprs_bulletin_tx.md` (N162 (3), N163)

| Point | `aprs_bulletin_tx.md` | here (N128) |
|---|---|---|
| APRS-IS | allowed per line, factory off (N163 (2)) | never |
| spacing per port | 10 s | 30 s, plus at most 30 frames per hour |
| after a restart | continue with the next due time | spread over the first 10 minutes after 120 s |
| who sends | sysop only | sysop, and users over `ABTX` (6) |
| reading over the CLI | – | `ABLN` |

N128 (2026-12-26) is the newer user release; KOORDINATION confirmed that it overrides N163 (2) (11.3, F1).
`aprs_bulletin_tx.md` keeps only a pointer to this file.

### 11.2 References

- `foreign_protocols_aprs.md` (receive, store, limits), `aprs_tracer.md`.
- `bbs_forward.md` (the BBS bulletin is a different thing).
- APRS Protocol Reference 1.0.1, chapter 14.

### 11.3 Questions, decided (KOORDINATION 2026-12-26, by the recommendation; changed if the user objects)

| # | Question | Decision |
|---|---|---|
| F1 | N128 "never over APRS-IS" overrides N163 (2) "APRS-IS per line, factory off"? | yes: never APRS-IS, 30 s per port |
| F2 | user lines under the user's own call (path with the marked station call), or under the station call with `de <call>` in the text? | user's own call: own id space per user, the receivers show the author, as `ACHAT` does |
| F3 | user lines for every proven call, or only for listed calls (`aprs_bln_user_allow`) by default? | every proven call, with the block list; the user switch is off by default |
| F4 | limits of 6.4 (2 active per user, 4 starts per day, 6 per station) | as in 6.4 |

## 12. Findings in the code of today (for the owners)

### 12.1 `ACHAT` sends bulletins (MUSS, DEV-CLI / DEV-APRS) - done in R65 (`is_special_addressee`)

- `ACHAT BLN1` (also `BLNA`, `BLN2WX`) passes `validate_ax25Call`, and `BLN1` is no CQ address, so
  `send_pn_msg(with_ack=True)` sends a bulletin **with a message number**, puts it in the retry spooler and repeats
  it until an ack that never comes.
- Fix: `ACHAT` refuses every addressee that starts with `BLN`. Bulletins go only through `ABTX` and its limits.
  Test B20.

### 12.2 `ACHAT` path loses the H-bit of the station call (KANN, DEV-APRS) - done in R65 (`marked_via`)

- `ACHAT` builds `[<station>*] + path`; `send_pn_msg` runs `clean_tx_path`, which removes every `*`. The frame goes
  out as `MD2ABC>APZPOP,MD1XYZ-1,WIDE…`, with the station call as a hop still to do.
- Fix like 3.3: add the marked station call after the cleaning.
