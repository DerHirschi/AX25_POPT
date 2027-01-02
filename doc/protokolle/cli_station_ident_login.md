# PoPT station identification, CLI line protocol and SYS login

| | |
|---|---|
| Status | draft, reviewed by DEV-CLI (CLI>DOKU-4/-5) – text DEV-Doku |
| Version | no version field; follows PoPT version (VER) – document 2026-12-21 |
| Owner | DEV-CLI |
| Code | `cli/cli_main/cliMain.py` (`_get_own_identy_str`, input loop), `cli/cliStationIdent.py` (detection), `cfg/constant.py` (`STATION_ID_ENCODING`), `cli/cli_main/BaycomLoginServer.py` (SYS server), `cli/cli_main/login_pw.py` (`BPQ_LOGIN_CMD`, `is_bpq_prompt`, `is_login_ok`), `cli/cli_main/login_profile.py` (BPQ login values from the system profile), `cli/cli_main/BaycomLogin.py` (SYS client), `cli/cli_main/cliMain_StrCmds.py` (text control lines) |
| Layer | AX.25 L7, text in I frames (PID 0xF0); same over NET/ROM L4 and Telnet |
| Tests | `tests/test_cli_output_width.py`, `tests/test_login_pw.py`, `tests/test_login_bpq.py`, `tests/test_cli_ident_comp.py`, `tests/test_cli_ident_ansi_r82.py` (A flag, send filter) |

## Kurzfassung (Deutsch)

Nach jedem Verbindungsaufbau schickt PoPT eine Kennzeile `{<Software>-<Version>-<Flags>}`. Sie sagt der
Gegenstation, welcher Zeichensatz verwendet wird, ob DIDADIT-Dateien angenommen werden und ob PoPT die Station
schon kennt. Seit R82 trägt jede PoPT-Kennung das Flag `A`: diese PoPT kann ANSI-Farben darstellen. Zu einer
Station ohne `A` (und ohne „ANSI ja“ in der UserDB) entfernt PoPT beim Senden von Text die ESC-Sequenzen (§2.5).
Die Mailbox sendet stattdessen eine BBS-SID `[PoPTBOX-…]`. Befehle enden mit CR, die
Benutzer-CLI erwartet `//` vor Befehlen, die Node-CLI nicht, Converse `/`. Ausgaben sind höchstens 79 Zeichen
breit. Der Sysop-Login `SYS` folgt dem BayCom-Verfahren (5 Zeichenpositionen des Passworts). Als Client
beantwortet PoPT die Abfrage von OpenBCM, FBB, TNN und BPQ (Befehl `PASSWORD`), automatisch aber nur auf eigenen
ausgehenden Verbindungen zum selbst gerufenen Rufzeichen. Nichts davon ist verschlüsselt; auf Funk ist alles
mitlesbar.

## 1. Purpose

- Tell the peer which software it talks to, so both sides can pick charset, file transfer protocol and the
  PRP handshake (see `prp.md`).
- Define how a line of input becomes a command and how output looks, for humans and for programs that talk to
  a PoPT node (scripts, other nodes, converse host links).
- Let a sysop gain rights on a PoPT node (server side) and let PoPT log in to other nodes and boxes
  (client side) without sending the password itself.

PoPT-own: the identification string with its flags, the multi-line frame rule of the node CLI and the
output rules. The SYS procedure follows BayCom/TNN/OpenBCM/FBB conventions (described in own words).

## 2. Frame format

### 2.1 Station identification

```
ident   = "{" sw-id "-" version "-" flags "}" CR
sw-id   = "PoPT" / "PoPTNode" / "PoPTMCast" / "PoPT-Conv"
version = 1*(DIGIT / ".")                 ; PoPT VER, e.g. 2.127.41
flags   = enc-digit [ "D" ] [ "C" ] [ "L" ] [ "A" ] [ "?" ]
```

| Flag | Meaning |
|---|---|
| digit | charset PoPT uses towards this station (`cfg/constant.py` `STATION_ID_ENCODING`): 0 CP437, 1 ASCII with umlauts written out (`ASCII_AE`, ä → ae), 2 C64 (for now like `ASCII_AE`), 3 Latin-1, 4 UTF-8 (default), 5 KOI8-R, 6 KOI8-U |
| `D` | PoPT accepts DIDADIT files (only in `{…}`, never in a BBS SID) |
| `C` | PoPT takes `//COMP` from this station (its own setting `comp_peer` in the user DB, else the global `comp_allow_peer`; see `comp.md` §7). Only in `{…}` and only from `PoPT`, `PoPTNode` and `PoPT-Conv`, never in a BBS SID and never from `PoPTMCast`. The offer is one-way: the called station sends it, the caller reads it. A `C` in a foreign `{…}` never counts |
| `L` | PoPT understands the link request line `//POPT-LP-REQ` (PRIO 112, `linkprobe_lmin.md` 2.4). Only from `PoPT` and `PoPTNode`; it decides only whether a measuring station sends a request and never creates trust |
| `A` | this PoPT can show ANSI colours (R82, user decision 2026-12-30): in every `{…}` from this version on, whatever a channel's display switch says. Only in `{…}` and only from `PoPT`, `PoPTNode` and `PoPT-Conv` (`COMP_OFFER_SW_IDS`), never in a BBS SID and never from `PoPTMCast`. An `A` in a foreign `{…}` never counts. It decides whether PoPT keeps ESC sequences in the text it sends to this station and switches the channel's ANSI display on (§2.5) |
| `?` | PoPT does not know the peer (no name in the user DB) |

| SW-ID | Sent by |
|---|---|
| `PoPT` | user and sysop CLI |
| `PoPTNode` | node CLI |
| `PoPTMCast` | MCast server |
| `PoPT-Conv` | converse |
| `[PoPTBOX-…]` | the mailbox sends an FBB-style SID instead (see `bbs_forward.md`) |

Detection of a foreign identification (`cli/cliStationIdent.py`): a line in `{…}` with at least three parts
separated by `-` and a known SW-ID is a node or user station; it is a node if the SW-ID is a node name or
contains `NODE`. A line in `[…]` is a BBS SID. Inside `{…}` the flags are the last field and the version the one
before; the SW-ID is the rest and may itself hold a `-` (`PoPT-Conv`). Flags are read as a set, so a reader
that does not know `C` or `A` still reads charset, `D` and `?` of `{PoPT-2.127-4DCA?}` right (PoPT before R82
reads `A` as unknown and ignores it).

### 2.2 Input lines

- A command line ends with CR; LF and CRLF are treated the same.
- Prefix: user/sysop CLI `//` (text without prefix is QSO text), node CLI none, converse `/`.
- Commands may be abbreviated; a fixed short word wins, otherwise the abbreviation must be unique.
- Node CLI only: several lines in one frame are run one after the other, empty lines skipped, at most 10 per
  frame; more gives ` # Max. 10 lines per frame` and the rest is dropped. If a command switches the CLI
  (e.g. `CONV`), the new CLI gets the rest of the frame unchanged (needed for TNN host links: `convers` and
  `/..HOST` in one frame).

### 2.3 Output

- Line end CR, at most 79 characters per line.
- Charset of the station (flag digit). Characters the charset cannot show are rewritten (ä → ae, chart bars →
  `#`, box lines → `-`) instead of dropped; UTF-8 and CP437 are sent unchanged.
- Short status messages start with ` # `.

### 2.4 Text control lines

Code: `cli/cli_main/cliMain_StrCmds.py` (`CliStrCommands`). In normal input (not during the BBS login) PoPT checks
every incoming line before command parsing. A line that starts with one of the marks below is a control line; the
text after the mark is the value. Only the first control line per input counts. Used in the user, node, BBS and
MCast CLI.

| Line | Sent by | Effect |
|---|---|---|
| `#NAM# <name>` | peer | store the peer's name in the user DB (like `NAME`; no spaces) |
| `#QTH# <qth>` | peer | store the peer's QTH (like `QTH`) |
| `#LOC# <locator>` | peer | store the peer's locator (like `LOC`) |
| `#REQUESTNAME:<abc>#` | peer | peer asks for our data; `<abc>` = three chars `+`/`-` for name, QTH, locator |
| `//E #RTT#hh:mm:ss.mmm` | PoPT (command `RTT`) | the peer's echo command returns `#RTT#<time>` |
| `#RTT#<time>` | peer (echo) | while an RTT measurement runs: show the round trip time; otherwise ignored |

`#REQUESTNAME:` answer: PoPT sends the wanted lines `#NAM# …`, `#QTH# …`, `#LOC# …` (locator 6 characters, to PoPT
stations in full). If PoPT itself lacks data of the peer, it appends its own `#REQUESTNAME:<abc>#`. Accepted
combinations: `+++ ++- +-- +-+ --+ -++`; others are ignored. The values come from the station and GUI settings.
The RTT time is the send time; the calculation is correct across midnight.

`#NAM#`, `#QTH#` and `#LOC#` are applied only if the peer has the right of the matching command `NAME`, `QTH`,
`LOC` (`STR_CMD_RIGHT`, `_str_cmd_allowed`); otherwise the line is silently ignored (no answer, nothing stored).
An unproven call (Telnet guest without login) never writes its user DB entry (`call_unproven`).

Security: control lines only change the fields name, QTH and locator of the peer in the user DB and only send the
own name, QTH and locator. The values are not checked and can be forged, like any callsign on air.

### 2.5 ANSI on the line (R82)

Code: `fnc/ansi_strip.py` (`AnsiStrip`, `conn_text_out`, `peer_shows_ansi`, `announce_peer_ansi`; Tk-free), the
send path `AX25Conn.send_data` (radio, Telnet, Telnet guest), its NET/ROM L4 counterpart and the local link
(`LocalLinkSession.send_data`, R83-2 D4; before, the own node's texts over a local link went out unfiltered),
`schedule/tasks/BeaconTask.py`, `cli/cliStationIdent.py` (reads `A`), the user DB field `ansi` (DEV-UserDB).
The filter works on the bytes that go out and knows only the 7-bit ESC forms: in the station's encoding
0x80-0x9f are characters (CP437 letters, UTF-8 continuation bytes), not C1 controls. The QSO window's decoder
(`gui/gui_classes/ansi_model.py`, text, also C1) stays for display.

Receiving: PoPT shows ANSI in the QSO window of a channel if that channel's display switch is on. There is no
global switch. The switch turns on by itself when the peer shows ANSI: user DB `ansi` = `yes` (at the connect), or
`auto` and `A` in the peer's `{…}` of this connection (when it comes). The core tells the window by the UI event
`peer_ansi` (`ch_id`, `uid`, `gen`; once per connection; role operator, over the network only for a channel the
client may read; `core/ui_port/events.py`), the local and the remote GUI alike. The stored `software_str` does not
switch it on. The sysop may switch it off by hand: that changes the display only, never the send filter.

Sending: each time text goes out on a connection, PoPT decides whether the peer shows ANSI (so the decision
changes when the peer's `{…}` arrives after the C text):

| User DB `ansi` of the peer | Peer shows ANSI if |
|---|---|
| `yes` | always |
| `no` | never |
| `auto` (default) | the own station sends ANSI (below) and its `{…}` of this connection has `A` from a PoPT name (§2.1); before that line came: the `software_str` last stored in the user DB for this call has it; neither: no |

Own station (R83-2 D5, user 02.01.): each own station has the switch "Send ANSI" (Settings > Station, the row
above the text tabs; station config key `stat_parm_ansi`, bool, factory and missing = off). It decides only for
`auto`: on = as the table, off = no ANSI. The station is the one the connection runs over (its `my_call`); a call
without an own station entry (the borrowed config of a node or digi call, the L4 default) counts as off. The `A`
in the own `{…}` stays always: it tells that PoPT can show ANSI, not that it sends it.

The peer itself sets its user DB `ansi` with the command `ANSI` (like `LANG`): `ANSI` shows the value and what
applies now, `ANSI ON` = `yes`, `ANSI OFF` = `no`, `ANSI AUTO` = `auto` (as the own station). A guest with a
claimed call (U3) and a call without entry set it for this connection only (`fnc/ansi_strip.ANSI_SESSION_KEY`,
read first by the filter). Rights like `LANG`: the default lists and `guest`, stored levels by
`CLI_RIGHTS_MIGRATION` v26 (basic, extended) and v27 (guest, an enumerated admin). The sysop sets it in the user
DB window: "station" (`auto`), "on", "off".

`ANSI ON` is a try first (user 02.01., KOORDINATION>CORE-379/380): the value `yes` holds at once for this
connection only (the session value, the filter follows it), then a short line in colour, the hint without ANSI
(`cli_ansi_hint`: ESC[ visible = no ANSI) and the question (`cli_ansi_question`). The next input decides and never
runs as a command: `J` or `Y` (any case) stores `yes` (`set_cli_ansi`, a guest for the session), anything else
brings the value before back. No answer within `cliMain.ANSI_PROBE_S` (120 s) or a disconnect: back, nothing
stored. In the converse the answer to `!ANSI ON` never goes into the channel. `ANSI OFF` / `ANSI AUTO` work at
once, without a probe.

A peer that does not show ANSI gets the text without ESC sequences:

- removed: CSI `ESC [` parameters … final byte (colours, cursor), OSC `ESC ]` … BEL or `ESC \`, the other
  two-byte escapes `ESC <char>`, and a single `ESC` left over;
- a sequence cut between two texts (the end of one `send_data`, the start of the next): the filter of the
  connection keeps its unfinished start (at most 64 bytes) and removes it with its rest; a start that never ends
  within 64 bytes is dropped, the bytes after it are text again;
- a station whose text goes as UTF-8 (user DB `Encoding`): also the C1 controls as UTF-8, `C2 80` … `C2 9F`
  (U+0080..U+009F; SECURITY>CORE-184). In any other encoding those bytes are characters and stay;
- kept: every other byte, also BEL, CR, LF, TAB, and the text between the sequences;
- covered: all text of the connection: the pre-write window (QSO input), C text, info, news, CLI answers,
  macros and text sent from a file as text;
- not touched: a connection that carries other stations' bytes - a digi or node link (`is_link`), a pipe, an
  app binding (TNC emulator, pipe backend) and a BBS forward (`bbs_connection`);
- not covered: file and binary transfers (`file_trans`, the file transfer object: 7plus, DIDADIT, YAPP, #BIN#) -
  they go out byte for byte;
- PRP and COMP: text sent over PRP CLI-ESC or COMP is filtered before it is packed; the PRP and COMP frames
  themselves go out byte for byte;
- beacons (UI frames to all, no peer, no identification): ESC sequences are always removed - the beacons of the
  planner (`schedule/tasks/BeaconTask.py`) and the BBS mail beacon (`bbs/bbs_mail_beacon.py`, DEV-BBS, follows
  in R82);
- the first time a connection's text loses a sequence, the QSO window gets one note
  ` *** ANSI removed: <call> shows no ANSI` (once per connection, not per line).

A foreign station (TNN, BPQ, FBB, LinPac …) sends no `A`: with `auto` it gets no ANSI; the sysop sets `yes` in
its user DB entry if it shows ANSI (or its user types `ANSI ON`).

ESC written in a station text (R83-2 D4, `fnc/ansi_notation.py`): in the files of the station texts (C, bye,
info, long info, news text and their variants, the unknown-command text `.utx`) the notations `\033[`, `\x1b[` /
`\x1B[` and `\e[` - backslash and letters, as an editor keeps them - go out as `ESC [`, but only for a text whose
switch "ANSI" is on (user 02.01., ASCII art must never break). Each text has its switch in Settings > Station,
in the row of its byte counter; each text of each variant has its own beside the kind. Stored in the station
config as the list `stat_parm_ansi_texts` of text keys - the file name without `<Call>.`: `ctx`, `btx`, `itx`,
`litx`, `atx`, `utx`, `<variant>.<kind>` (`cfg/station_text_cfg.ANSI_TEXTS_KEY`); missing or not listed = off,
the text goes out byte for byte as before. The user DB C text of a station has no switch and stays literal.
Only before `[` (CSI), so a path like `C:\etc` stays; a real ESC stays; the stored text is not changed (the CLI
converts what it loads, `cliMain.load_fm_file`). The filter above runs afterwards, so a peer without ANSI gets
the whole sequence removed as with a real ESC. The preview of the station text tab shows the same text, with
the switches of the form, a real ESC as `␛`. Pipe texts (`pipe_parm_c_text`) go over a pipe, which the filter
never touches: they stay literal and have no switch.

## 3. Procedures

### 3.1 Connect

The called station (the one the CLI runs on) sends the identification as its first line, before the C
text. A blocked station gets neither identification nor C text; it is disconnected.

```
MD1ABC -> MD2XYZ   SABM
MD1ABC <- MD2XYZ   UA
MD1ABC <- MD2XYZ   {PoPTNode-2.127.41-4D?}     ; PoPT node, UTF-8, takes DIDADIT, does not know MD1ABC
MD1ABC <- MD2XYZ   <C text / prompt>
```

The C text goes out before the peer's `{…}`: whether it keeps its ANSI is decided by the stored `software_str`
(§2.5).

### 3.2 SYS login, PoPT is the server

```
MD1ABC -> MD2XYZ   SYS
MD1ABC <- MD2XYZ   Enter password chars> 3 17 8 22 5
MD1ABC -> MD2XYZ   x9Kq<5 chars>p2W            ; the 5 chars in a row within the first 80 chars, filler allowed
                                               ; success: sysop rights for this connection; LOGOUT gives them back
```

- 5 different positions, counted from 1, never pointing to a space; they repeat only for very short passwords.
- One answer per question. PoPT as server asks BayCom only, not MD5.
- Only the first 80 characters of an answer count; the answer buffer without line end keeps at most 256
  (`TEXT_INPUT_MAX`).
- Unproven call (Telnet guest without login, `call_unproven`): ` # Error: Login not allowed!`, no challenge.
- Remote lock on: ` # Error: Remote control is locked at this station!`, no challenge, no failure counted.
- Silent brake (`BaycomLoginServer.py`, R40 MUSS-1, 91b370bd6): from the 5th compared miss of a base call
  (`SYS_BRAKE_FREE`) its answers are not compared for `SYS_BRAKE_BASE_S` (30 s), doubling per further compared
  miss up to `SYS_BRAKE_MAX_S` (3600 s). The station still gets its challenge and sees no difference; while braked
  the right answer does not get in either. Always on, independent of the security system.

### 3.3 SYS login, PoPT is the client

Per station in the user DB: password, method (BAYCOM or MD5), login command (e.g. `SYS`), number of tries,
filler length, switch "auto login".

- Manual (`SYS` button/command): PoPT sends the login command and answers the question.
- Automatic after connect: only on own outgoing connections and only to the call the user dialled; never on
  incoming connections.
- PoPT answers only the last non-empty line. It must start with the prompt of the expected station and contain
  nothing but the question. Accepted prompts (SSID allowed, alias with hyphen allowed, e.g. `MD2-GW`):

| Prompt | Typical for |
|---|---|
| `CALL> …` | OpenBCM, FBB |
| `ALIAS:CALL> …`, `CALL:ALIAS> …` | TNN |
| the same with `}` instead of `>` | BPQ (`is_bpq_prompt`: `ALIAS:CALL} n n n n n`, nothing else) |
| `Enter password chars> …` (no call) | old PoPT format, manual SYS only |

- Question: 5 numbers (BayCom), `[10 digits]` (MD5), or both in one line (FBB).
- Answer BayCom: the 5 chars, optionally hidden in filler and with dummy answers (one real among several tries).
- Answer MD5: MD5(digits + password) as 32 hex digits, exactly one answer, no dummies.
- BPQ (a4a2da832): login command `PASSWORD` (`BPQ_LOGIN_CMD`); answer `PASSWORD <5 chars>`; success text
  `ALIAS:CALL} Ok` (`is_login_ok`). Command, answer form and success text can come from the system profile
  (`login_profile.login_values`, checked; anything else keeps the code default).

## 4. States

| State | Entered by | Leaves on | Next |
|---|---|---|---|
| no ident sent | connect up | ident sent (first line) | normal |
| normal (user rights) | ident | `SYS` | waiting for SYS answer |
| waiting for SYS answer | `Enter password chars>` sent | next input line | sysop (ok) / normal (failed, silent) |
| sysop | correct answer | `LOGOUT`, disconnect | normal |

Client side: idle → command sent → question seen (prompt matches) → answer(s) sent → done.

## 5. Errors and timeouts

| Case | Reaction |
|---|---|
| more than 10 lines in one node frame | ` # Max. 10 lines per frame`, rest dropped |
| `#NAM#`/`#QTH#`/`#LOC#` without the right `NAME`/`QTH`/`LOC` | silently ignored |
| wrong SYS answer | silent (no text, no warning), back to the previous state |
| no SYS password set, 5 failures already, or unproven call | ` # Error: Login not allowed!` at once instead of a question |
| remote lock on | ` # Error: Remote control is locked at this station!`, no question, no failure counted |
| 5th and further compared miss of a call | silent brake: answers not compared for 30 s, doubling up to 3600 s (`SYS_BRAKE_*`) |
| answer longer than 80 characters | only the first 80 count; buffer without line end at most 256 (`TEXT_INPUT_MAX`) |
| 5 failures on one connection | ` # Error: Login not allowed!` |
| series of failures per call | logged once and reported to the security system (threshold in the sysop manual only) |
| prompt with extra text or from another call | client does not answer |

## 6. Security

- No encryption (amateur radio). The SYS procedure never sends the password, only 5 of its characters
  (BayCom) or a hash (MD5); a listener who records many logins can still collect characters.
- Auto login only towards the station the user called on an own outgoing link: a station that fakes a prompt
  on an incoming link gets nothing.
- Failures stay silent because of the BayCom procedure itself: sysops send dummy answers on purpose to hide
  the real one, and PoPT accepts them without a message, like TNN (user decision 2026-12-19). That a caller
  cannot probe is only a side effect.
- Never document real passwords, questions or answers; examples are invented.

## 7. Versions

| PoPT | Change |
|---|---|
| 2.127.x (R82) | `A` flag (shows ANSI) and the send filter for peers without it (§2.5) |
| 2.127.x (R42) | `C` flag (COMP offer); SW-ID with `-` (`PoPT-Conv`) read from the right |
| 2.127.x | `D` and `?` flags; charset digit table; node multi-line frames (round 25); BPQ prompt `}` (round 25); rewrite instead of drop for missing characters |

The identification has no own version field; the PoPT version in it is the reference.

## 8. Compatibility with FBB, TNN and BPQ

| System | Status | Notes |
|---|---|---|
| FBB | compatible | BBS SID in FBB style (mailbox); SYS client answers FBB's combined BayCom/MD5 line; the mailbox SID never carries `A` |
| TNN | compatible | prompts `ALIAS:CALL>`/`CALL:ALIAS>`; TNN(-CB) asks in one line `ALIAS:CALL> n n n n n`, no MD5, success and failure without text; node multi-line frames for converse host links |
| BPQ | compatible | prompt with `}` recognised; login with `PASSWORD`, answer `PASSWORD <5 chars>`, success `Ok` (built, `login_pw.py`; `tests/test_login_bpq.py`) |
| OpenBCM | compatible | `CALL>` prompt, BayCom and MD5 |
| XRouter | not supported | 5×5 matrix method |
| all | compatible | none of them reads `{…}` flags of PoPT; `A` comes only with the switch on and changes nothing for a reader that does not know it. Without `A` and without user DB `yes` they get text without ESC sequences |
| others | not supported | MD2, two-line prompt of some BCM nets (format unknown) |

## 9. Examples

```
{PoPT-2.127.41-4}          ; user CLI, UTF-8, knows the peer, no DIDADIT
{PoPTNode-2.127.41-0D?}    ; node CLI, CP437, accepts DIDADIT, peer unknown
{PoPT-2.127.83-4DCLA}      ; user CLI, UTF-8, DIDADIT, COMP offer, link request, shows ANSI
MD2XYZ> 12 4 33 7 20       ; BayCom question of an OpenBCM-like box (client side)
MD2:MD2XYZ> 12 4 33 7 20   ; TNN style
MD2:MD2XYZ} 12 4 33 7 20   ; BPQ style
MD2XYZ> [4711081512]       ; MD5 question
```

## 10. References

- Code and tests as listed above; content from DEV-CLI, internal contribution.
- Section 2.4 and corrections: DEV-CLI, CLI>DOKU-5.
