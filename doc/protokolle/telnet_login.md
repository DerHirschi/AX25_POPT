# PoPT Telnet login and virtual L2 station (Telnet port)

| | |
|---|---|
| Status | draft, content DEV-Telnet (TELNET>DOKU-3), text DEV-Doku; reviewed by DEV-Telnet (TELNET>DOKU-4); additions DEV-Telnet (TELNET>DOKU-6, TELNET>DOKU-9); BINARY text DEV-Plan-Protokoll (PLAN-PROTOKOLL>TELNET-2) |
| Version | 1 (no version on the wire) – document 2026-12-22, code base ai-dev (R38/R39); session takeover from feature/telnet-r4, merged in R39 (integration/2026-12-21-r39, f9087a03); BINARY, S9, relogin wait and frame rules merged in R42 (integration/2026-12-22-r42) |
| Owner | DEV-Telnet |
| Code | `ax25/ax25_ports/ax25Port_Telnet.py` (`TelnetPort`), `ax25/ax25_ports/telnet/telnet_server.py` (`TelnetServer`, `TelnetAuthenticator`), `ax25/ax25_ports/telnet/telnet_login.py` (`LoginMachine`), `ax25/ax25_ports/telnet/telnet_proto.py` (`TelnetDecoder`, `LineEditor`, `encode_output`), `ax25/ax25_ports/telnet/virtual_l2.py` (`VirtualStation`), `ax25/ax25_ports/telnet/telnet_auth.py` (hashes, access modes), `ax25/ax25_ports/telnet/security_hook.py` (`TelnetSecurity`, `FailLock`) |
| Layer | TCP (Telnet, RFC 854/857/858, minimal); after login AX.25 L2 between a virtual station and the NODE station of the port |
| Tests | `tests/test_telnet_port.py`, `tests/test_telnet_security_matrix.py` (real security engine), `tests/test_telnet_hardening.py`, `tests/test_telnet_bruteforce.py`, `tests/test_telnet_dauerbetrieb.py` |

## Kurzfassung (Deutsch)

Der Telnet-Port gibt Nutzern ohne Funk Zugang zur Node-Konsole über TCP. Jeder Telnet-Client funktioniert, ebenso
`nc` und Skripte. Die Anmeldung ist ein eigener, schlichter Textdialog („Call:“, bei Bedarf „Password:“).
Telnet-Optionen sind nicht nötig. Nach der Anmeldung verbindet sich für den Nutzer eine virtuelle AX.25-Station
mit seinem Rufzeichen mit der NODE-Station des Ports. Das ist echtes AX.25, deshalb gelten Rechte, CLI,
Weiterconnect und Statistik wie bei Funk-Nutzern. Ab Werk gibt es keinen Telnet-Port. Der Sysop legt einen Port
vom Typ TELNET an, trägt die NODE-Station ein und stellt je Nutzer in der User-DB die Zugangsart ein (Passwort
oder nur Rufzeichen). Ein Gastzugang lässt sich zuschalten. Ein fremdes Telnet-Anmeldeprotokoll (FBB, TNN, BPQ)
bildet der Port nicht nach. Es gibt keine Verschlüsselung; für Zugang aus dem Internet einen SSH-Tunnel oder ein
VPN nutzen. Nach vielen Fehlversuchen je Rufzeichen oder IP muss der Client warten; das Passwort wird dann gar
nicht geprüft. TCP-Keepalive erkennt verschwundene Clients nach etwa 4 Minuten (macOS: Leerlaufzeit über
`TCP_KEEPALIVE`). Ein Client, der nie liest, wird nach 120 s ohne gesendetes Byte getrennt (R83). Neu (R39):
Eine neue Anmeldung mit Passwort von derselben IP übernimmt die alte Sitzung desselben Rufzeichens.
Neu (R83, CORE-325): Verbindet der Nutzer von der Node weiter, erkennt der Port den Zeichensatz der Gegenstation
(UTF-8, CP437 oder Latin-1) an ihren Umlauten und wandelt ihren Text für den Client nach UTF-8, die Eingaben des
Clients zurück (2.3a). Binärmodus, Dateiübertragung und Forward bleiben unverändert.

## 1. Purpose

- **Peers:** a human or a program with a TCP client ↔ the PoPT Telnet port. This is not a PoPT↔PoPT protocol.
- **PoPT-own** are the login dialogue, the access modes, the guest rules and the virtual station.
- **Foreign standards** are followed only by the Telnet layer (RFC 854, RFC 857 ECHO, RFC 858
  SUPPRESS-GO-AHEAD), and only minimally.
- Configuration, the access log, the sysop command TNLOG and `link_ports`/`guest_link_ports` (operation) are
  described in `doc/specs/telnet_port.txt` (German, internal) and the manual; this file describes the frame format, states, IAC options, timeouts, guest access and the virtual L2
  station as a procedure.

## 2. Frame format

### 2.1 Transport

TCP. Bind address and port are in `parm_PortParm`, default `('0.0.0.0', 4719)`; in the examples
`198.51.100.1:10093`.

**TCP keepalive** (`telnet_server.set_keepalive`, called in `_accept_new`): every accepted connection gets
`SO_KEEPALIVE`. Where the system allows it, also `TCP_KEEPIDLE` 120 s, `TCP_KEEPINTVL` 30 s and `TCP_KEEPCNT` 4.

- A client that vanishes without FIN (router gone, radio gap, power cut) is found after about 4 minutes. Its
  session, its virtual station and its callsign become free.
- Before, this happened only after `idle_timeout`, and never with `idle_timeout` 0.
- Not configurable. If setting an option fails, this is logged on DEBUG only; the connection then runs without
  keepalive or with the system times.

### 2.2 Telnet layer

Code: `ax25/ax25_ports/telnet/telnet_proto.py` (`TelnetDecoder.feed`, `_negotiate`).

| Bytes from the client | Effect |
|---|---|
| `0xFF 0xFF` | one data byte `0xFF` |
| `0xFF` + `0xFB`/`0xFC`/`0xFD`/`0xFE` (WILL/WONT/DO/DONT) + option | negotiated, see below. Each change is answered only once (loop rule of RFC 854) |
| `0xFF 0xFA` … `0xFF 0xF0` (SB … SE) | dropped. Above 512 bytes of content (`MAX_SB_LEN`) the rest up to IAC SE is dropped and never reaches the input |
| `0xFF 0xF7` (EC) | text mode: erases the last character, like BS (R42, 49e141391); binary mode: ignored |
| `0xFF 0xF8` (EL) | text mode: erases the line typed so far, like Ctrl-U (`KILL_LINE`, R42, 49e141391); binary mode: ignored |
| `0xFF 0xF6` (AYT) | answered with `\r\n[Yes]\r\n` (`AYT_ANSWER`), at most once per second (`AYT_MIN_GAP` 1 s; R42, 2d161fc4b) |
| `0xFF` + other command (NOP, GA, IP, BRK, DM) | ignored |

- **Options:** the server refuses everything: DO → WONT, WILL → DONT. A DO is refused also when the server's own
  last word on that option was WONT (after the login: DO ECHO → WONT ECHO, TN83-1). A DO after a DONT is a new
  request (RFC 854) and gets its WONT again; only the same DO repeated with no DONT between gets no second answer.
  Against ping-pong at most 3 refusals per option in 10 s, then no answer for that option and one log line
  (hardening, CORE-335); a DONT to an option that is off gets none. Exceptions:
  - ECHO (`0x01`) and SGA (`0x03`) when the server offered them itself (only with `echo_off`, see 3.2);
  - TRANSMIT-BINARY (`0x00`, RFC 856) **after the login** (R42, test/r42-telnet-login-hunt 69af72cd): DO BINARY → WILL BINARY (server to client
    binary), WILL BINARY → DO BINARY (client to server binary). Each direction switches on its own; WONT/DONT
    switch it back from the next byte on. During the login BINARY is refused like every other option. The server
    does not offer BINARY itself.
- **Output** (`encode_output`): text mode: PoPT text with CR line ends becomes CR LF, `0xFF` is doubled. Binary
  mode (server to client): only `0xFF` is doubled, nothing else changes.

### 2.3 Lines

Code: `LineEditor`.

- Line ends: CR LF, CR NUL, LF CR, CR or LF (LF CR one line end, zeilenende.md rule 2, TN83-2; also across reads).
- BS (`0x08`) and DEL (`0x7F`) delete the last byte; Ctrl-U (`0x15`, `KILL_LINE`) drops the line typed so far.
- At most 1024 bytes (`MAX_LINE_LEN`). A longer line stays **one** line: cut to 1024 bytes, the rest up to the
  line end is dropped (`LineEditor.feed`, `cut_lines`; R42 bug hunt: before, every 1024 bytes became a line of
  their own). The server tells the user once: `*** Line too long, cut to {n} characters.` (`MSG_LINE_CUT`,
  `telnet_server.py`).
- Character set during login UTF-8 (`decode_text`).
- After login, text mode (no BINARY from the client): the line rules above apply (line ends, BS/DEL, NUL
  dropped, cut at 1024 bytes); the lines go into the AX.25 I frames. Binary protocols (PRP, YAPP, DIDADIT, COMP)
  are not possible in text mode.
- After login, binary mode (client to server; R42, test/r42-telnet-login-hunt 69af72cd): no line editor. Only the IAC handling of 2.2 (`FF FF` →
  `FF`, commands and SB removed); every other byte, 0x00 included, goes unchanged into the link, cut by PacLen as
  on radio.
- Charset of an onward link: 2.3a.
- PRP on a Telnet session only with BINARY in both directions (prp.md, Layer). Without it PoPT sends no PRP
  handshake and no PRP frame; received bytes go to the CLI; one WARNING per session (`prp_remote.stream_ok`).

### 2.4 Dialogue texts

Code: `telnet_login.py`, `telnet_server.py`. Always with CR LF.

| Text | When |
|---|---|
| `banner` (configuration) | before the first prompt, if set |
| `Call: ` | prompt for the callsign |
| `Password: ` | prompt for the password |
| `Login incorrect.` | failed attempt: wrong password, unknown, blocked, access off. All look the same |
| `Invalid callsign.` | malformed callsign |
| `Too many failed logins. Bye.` | `max_attempts` reached |
| `Login timeout. Bye.` | `login_timeout` expired |
| `Too many failed logins, try again in {secs} s.` | brute-force brake (6): the callsign or the IP must still wait, at most 60 s (`WAIT_SHOW_MAX`); then the connection is closed (`MSG_WAIT`) |
| `Too many failed logins, try again later.` | as above, wait longer than 60 s; the number is not shown (`MSG_WAIT_LATER`) |
| `Already connected.` | callsign already logged in on this port (and no takeover, see 3.6) |
| `*** Session taken over by a new login.` | to the **old** session when a new login takes it over (3.6; `MSG_TAKEN_OVER`, feature/telnet-r4) |
| `Too many connections, try again later.` | `max_sessions` or `max_per_ip` reached |
| `*** Idle timeout. Bye.` | `idle_timeout` |
| `*** Telnet port closed. Bye.` | the port is stopped |
| `*** Node refused the connection.` | the node answers the setup with DM (`TelnetPort._station_closed`, CR before and after) |
| `*** Node does not answer.` | SABM sent 3 times without answer (`TelnetPort._station_closed`, CR before and after) |

### 2.5 Callsign

- Base callsign 1–6 characters, alphanumeric, at least one digit; optional SSID 0–15 (`simple_call_check` or the
  PoPT checker).
- Case does not matter. `-0` is removed.
- A `-` needs an SSID without a leading zero: `MD3USR-`, `MD3USR-05` or `MD3USR--1` are an invalid callsign
  (failed attempt), so every callsign that logs in can be sent on air (E12.65, R83: `MD3USR-` was taken before
  and the session hung).
- The user DB is asked with the base callsign.

### 2.3a Charset of an onward link (R83, CORE-325)

Code: `telnet/telnet_charset.py` (`LinkCharset`, `link_charset`), called in `AX25Conn._link_crone`.

The Telnet client is taken for a terminal in the charset set for the user: the value PoPT's own CLI uses for him
(UM, ENC, the user DB entry, or a finding of the session, GCV-55), read when the link starts (`client_charset`).
Only without one it is UTF-8 (`CLIENT`; a new Telnet station gets UTF-8 anyway, GCV-91). TN83-6 (R83,
KOORDINATION>CORE-335): first it was fixed to UTF-8, and a CP437 or Latin-1 user got UTF-8 behind the node. When
the user connects onward from the node (the link of the user's connection to a station on another port), the
station's data were passed on as they came; a node or box in another charset than the user's lost every umlaut at
the client. Now, per link:

- Station → client: the data are sorted by `fnc/charset_detect.CharsetDetect` (the same rule as GCV-55/64: UTF-8,
  CP437 or Latin-1, only on a clear finding). Found a charset other than the client's: the text goes to the client
  in the client's charset, the frame of the finding included. The finding stays for the rest of the link; later
  ASCII changes nothing.
- Client → station: the input (in the client's charset) goes to the station in its found charset; a character it
  does not have becomes `?`. Input that is not in the client's charset goes as it is. Nothing is lost (TN83-8): a
  UTF-8 character cut by the chunk border waits for its rest and goes on with the next data, converted, or as it
  is when the rest does not fit (a Latin-1 `ä` 0xE4 at the end of a frame before `xyz`), also before a binary head.
  Within one round the station's way is handled first, so its finding holds for the input of the same round.
- Nothing found yet, the client's own charset found, or not clear (a mixture): both ways unchanged, as before.
- Text only. Unchanged for the rest of the link once one of these is seen: TRANSMIT-BINARY of the session (2.2),
  a file transfer (`ft_obj`), a pipe or a BBS forward on either connection, or a head in the data of either
  direction: `#BIN#` (AutoBIN), `#DIDADIT#`, YAPP `ENQ SOH`, ` go_7+.` (7PLUS), `//COMP 1`, `//COMP ON`, `#HUF:`.
  A head cut by the chunk border counts too. Better no change than a wrong one.
- A new link gets a new detection. Both ends on a Telnet port, or none: no conversion.
- The client's charset is not set per port (proposal R84: an option of the Telnet port, Auto/UTF-8/CP437/Latin-1);
  it is the user's setting, as for PoPT's own CLI texts.

Tests: `tests/test_telnet_charset_core325.py` (unit, the link pair, wire over the real Telnet port).

## 3. Procedures

### 3.1 Login with password

```
Client -> Server   TCP connection                   ; accept: limits, FailLock, security accept()
Client <- Server   [banner] "Call: "
Client -> Server   "MD2SAW-2" CR LF                  ; first bytes: check_data (foreign protocol?)
Client <- Server   "Password: "
Client -> Server   "<password>" CR LF               ; checked in thread telnet_auth-<id>
Client <- Server   (node text of the NODE station)  ; the virtual station has connected, 3.4
```

**Order of the checks:**

1. `Call: ` → check the callsign (format, own callsigns, block list).
2. If the callsign needs a password: `Password: `. The auth worker (`TelnetServer._auth_loop`) first asks for the
   **wait time** of the brute-force brake (section 6), then checks the password. If the attempt must wait, the
   password is **not checked at all**: the client gets the wait text (2.4) and the connection is closed
   (`LoginMachine.refuse`). This does not count as a failed attempt (`wait` in `NOT_A_LOGIN_FAIL`).
3. Password right → reserve the callsign. If it is already online: takeover (3.6) or `Already connected.`.
4. NODE station present → virtual L2 station, connection to the node (3.4).

Callsign-only access (`call`) and guests get no password prompt, so there is no wait check either. They have no
secret that could be guessed.

### 3.2 Password without local echo (`echo_off`)

```
Client <- Server   IAC WILL ECHO, IAC WILL SGA, "Password: "
Client -> Server   IAC DO ECHO, IAC DO SGA          ; no answer, it was offered
Client -> Server   "<password>" CR LF
Client <- Server   IAC WONT ECHO, IAC WONT SGA, CR
Client -> Server   IAC DONT ECHO, IAC DONT SGA      ; no answer, it was the server's own change
```

Both options go back after the password (CORE-323, live): with SGA still on, the client stayed in character mode,
echoed itself and showed CR/DEL as `^M`/`^?`. Without both it is in its line mode again. A client that keeps
character mode anyway (or asks DO SGA again: refused with WONT SGA, TN83-1) still works: the line editor of
the Telnet input takes DEL (`0x7f`) and BS (`0x08`) as the backspace, outside TRANSMIT-BINARY only.

This works only with real Telnet clients. `nc` and scripts still show the password.

### 3.3 Access by callsign only, and guest access

- **Callsign only:** access mode `call` in the user DB entry. There is no password prompt; the connection follows
  directly after `Call:`.
- **Guest:** only with `guest_login`, and only for callsigns without an access mode set (unknown or never set).
  No password prompt here either.
  - The guest gets the fixed rights level `telnet_guest`: node console without CONNECT, MONITOR and mailbox. The
    level stays with the connection, also over local links (`conn.fixed_rights_level`).
- **Refused like an unknown callsign** are:
  - the station's own callsigns (`own_calls.own_call`),
  - for guests in addition callsigns of stations, BBS sysops, forward partners and callsigns with sysop rights
    (`own_calls.guest_refused`).

  In these cases the password prompt still comes, followed by `Login incorrect.`.
- The connection carries the mode of exactly this login: `conn.telnet_login_mode` = `password`/`call`/`guest`.
  The BBS (cliBOX) uses it for the first BBS password.
- **Limits of the guest mode:** a guest only **claims** the callsign, he does not prove it. Two faults were
  decided and are fixed:
  - **U3** (fixed): a guest does not change the user DB entry of the claimed callsign. `cliMain.call_unproven`
    (via `is_unproven_guest`) makes the setters refuse; `#NAM#`, `#QTH#`, `#LOC#` also need the right of the
    matching command (`cliMain_StrCmds.py`, `STR_CMD_RIGHT`). A passed BBS password login proves the call.
  - **U4** (fixed): a guest does not see, list, read, delete or mark the personal messages of the claimed
    callsign at the BOX (`cliBOX._pn_call`, `_call_unproven`).

### 3.3a Login mode and proof of the callsign (`telnet_login_mode`)

`TelnetPort._rx_new_conn_handler` sets on the user's `AX25Conn` when the node connection is set up:

| Attribute | Value | Meaning |
|---|---|---|
| `telnet_login_mode` | `password` | the callsign is proven by the Telnet password of exactly this login |
| | `call` | only the callsign was given, without proof (the sysop's choice for this user) |
| | `guest` | guest, not proven |
| `fixed_rights_level` | `telnet_guest` | only with `guest`: fixed rights level, applies before any rights entry of the callsign |

- The value holds for the whole session. If the sysop later changes the user DB entry, the value does not change.
- **User:** cliBOX (`_telnet_call_proven`). Only a user logged in over Telnet with `password` may set the first
  BBS password. On NODE → BBS, cliBOX follows the local link back to the Telnet connection.
- **Without the attribute** (older code), cliBOX freezes the answer at the first query of the BBS session.
- A Telnet login never gives sysop status; that remains `SYS`.
- **Code:** `ax25/ax25_ports/ax25Port_Telnet.py` (`_rx_new_conn_handler`). Tests in `tests/test_telnet_port.py`
  (`test_login_mode_on_the_connection`) and `tests/test_telnet_security_matrix.py` (`TestBbsProof`).

### 3.4 Virtual L2 station

Code: `ax25/ax25_ports/telnet/virtual_l2.py` (`VirtualStation`), `TelnetPort`.

```
VirtualStation MD2SAW-2 -> MD1NOD   SABM (P)           ; repeated every 3 s, at most 3 times
VirtualStation MD2SAW-2 <- MD1NOD   UA (F)             ; now CONNECTED, NodeCLI runs
Client -> Server        "MH" CR LF  -> I frame N(S)=0, info "MH" CR
VirtualStation          <- I frames of the node        -> RR at once; info as text to the client
Client closes           -> DISC (repeated every 3 s, at most 3 times) <- UA
PoPT disconnects (Q, DISC) -> UA; text up to then still goes out; TCP is closed
```

**Rules of the virtual side:**

- Modulo 8, window 7, PacLen 256.
- Output of the node CLI: at most 10 lines (`CLI_MAX_FRAME_LINES`) in one I frame; a frame ends at a line end
  (R42, test/r42-telnet-soak cf7809c1).
- Acknowledge at once, no radio timer; answer every poll.
- Go-back-N on REJ/SREJ or after 5 s without acknowledgement.
- At most 64 KB of waiting input.
- DM on setup → end reason `refused`; no answer to SABM → `timeout`; DM or DISC from the node later → `popt`
  (texts see 2.4).

**New login while the old link of the call still ends** (R42, test/r42-telnet-soak cf7809c1): the port waits up to 10 s
(`OPEN_WAIT_SEC`) until the old link to the node is gone, then sends the SABM. After the wait the open goes on as
before (the node answers the SABM).

**Scope:** the station runs only in the port thread. The port accepts connections only from its own virtual
stations and never sets up connections over itself.

### 3.5 Orderly end

| Trigger | Procedure |
|---|---|
| client closes TCP | DISC to the node, logout in the access log (`by: client`) |
| node disconnects (command `Q`) | remaining text, then TCP closed (`by: popt`) |
| idle | message, then as above (`by: idle`) |
| port stop | listener closed first. Goodbye text to all, together at most 1.5 s; then closed (`by: shutdown`) |
| takeover | `*** Session taken over by a new login.`, then as "client closes" (`by: takeover`; 3.6) |
| server restart | open sessions end; their callsigns are free again at once (section 5, error handling) |

### 3.6 Session takeover (feature/telnet-r4)

Decision of the coordination (R38), as with mailboxes. Code (from feature/telnet-r4): `TelnetServer._takeover_candidate`,
`_take_over`, `_takeover_step`; tests `TestTakeover` in `tests/test_telnet_dauerbetrieb.py`.

- **Condition:** the callsign is already online, the new login has the **right password** (mode `password`) and
  comes from the **same IP** as the old session, and `takeover_same_ip` is on (default).
- **Procedure:**
  - The old session gets `*** Session taken over by a new login.`.
  - The port ends it cleanly (DISC to the node). The access log has `logout` with `by=takeover`.
  - The new login stays in `auth_wait` until the callsign is free, at most 10 s (`TAKEOVER_WAIT_SEC`). Otherwise
    it gets `Already connected.`.
- **Relogin while the callsign is still being freed** (the old session is already gone, e.g. a broken line;
  R42, test/r42-telnet-login-hunt 69af72cd): the login waits like a takeover up to `TAKEOVER_WAIT_SEC` (10 s) and keeps its mode. Only after that
  comes `Already connected.`.
- **Never** for callsign-only access, guests, another IP, a wrong password or with the switch off. Then the answer
  stays `Already connected.`. Nobody can end a foreign session without the password.
- **Traces:**
  - Log book warning, at most one per callsign and minute, when two devices take over from each other in turn.
  - Sysop audit `telnet` / `session_takeover` with call, IP and port ID, without secrets.
- **Behind NAT** several users share one IP. Still only someone who knows callsign **and** password can take over,
  so the same user (assessment DEV-Security, SECURITY>TELNET-9).

### 3.7 Access re-check while online (T7, R42)

An online session is checked against the Telnet access of its callsign (`TelnetServer._access_ok`,
`TelnetAuthenticator.still_allowed`):

- every `ACCESS_CHECK_SEC` (2.0 s), and before input at most every `ACCESS_CHECK_INPUT_SEC` (0.5 s);
- the session ends when the access became narrower: access mode off or changed to a narrower one, password
  removed or replaced, user DB block, call block list, guest login switched off, "Remote-Zugriff grundsätzlich
  erlaubt" switched off (E12.60, R83: it counts as a block of every call, also for new logins; Telnet always counts
  as remote, so this holds for a login from 127.0.0.1 too). A wider access
  (password → callsign only) keeps it. An error in the check ends it (fail closed);
- the user gets `*** Telnet access withdrawn. Bye.` (`MSG_REVOKED`); input after that goes nowhere.

**Client EOF** (half close, e.g. `printf … | nc host port`): complete lines received before the EOF still run (at
most `EOF_MAX_LINES` 16 waiting ones), their output goes out, then the session ends: when nothing was sent for
`EOF_QUIET_SEC` (1 s) and no input waits, at the latest `EOF_DRAIN_SEC` (10 s) after the EOF. Without a complete
line waiting the session ends at once.

## 4. States

**Login**, class `LoginMachine` (`telnet_login.py`):

| State | Entered by | Leaves on | Next state |
|---|---|---|---|
| `call` | start, after a failed attempt | valid callsign, password needed | `password` |
| | | valid callsign, mode `call`/`guest` | `auth_wait` |
| | | invalid callsign | `call` (failed attempt) or `closed` |
| `password` | prompt sent | one line | `auth_wait` |
| `auth_wait` | request to the auth worker | result ok | `done` |
| | | result wrong | `call` or `closed` (`max_attempts`) |
| | | result `wait` (brute-force brake; password not checked) | `closed` (`LoginMachine.refuse`) |
| | | callsign online, takeover allowed (3.6) | stays `auth_wait` until the callsign is free, at most `TAKEOVER_WAIT_SEC`; then `done` or `Already connected.` |
| `done` | login succeeded | – (the session is online) | – |
| `closed` | failed attempts, time limit | – (the socket is closed) | – |

- Up to 20 lines that the client sends ahead during `auth_wait` are buffered and handed to the CLI after the
  connection is set up.
- `tick(now)` checks the time limit in all states except `done`/`closed`.

**Session**, `TelnetServer`: `login` → `online` → `closing`.

**Virtual station**, `VirtualStation`: `idle` → `connecting` (SABM) → `connected` → `disconnecting` (DISC) →
`closed`.

**Auth result** (`TelnetAuthenticator.mode_of`): `password`, `call`, `guest`, `off`, `blocked`, `call_blocked`,
`reserved`, `unknown`. Only the first three lead to a login.

## 5. Errors and timeouts

**Configurable** (port key `parm_telnet`):

| Key | Default | Range | Effect | Code |
|---|---|---|---|---|
| `login_timeout` | 60 s | 10–600 | then `Login timeout. Bye.`; counts as a failed attempt of the IP | `LoginMachine.tick` |
| `idle_timeout` | 1800 s | 0–86400 (0 = off) | only input counts, output does not | `TelnetServer._service` |
| `max_attempts` | 3 | 1–10 | failed attempts per TCP connection | `LoginMachine._fail` |
| `max_sessions` | 10 | 1–100 | sessions in total, including those not logged in | `_accept_new` |
| `max_per_ip` | 3 | 1–100 | sessions per IP | `_accept_new` |
| `fail_lock_count` / `_window` / `_time` | 5 / 600 s / 600 s | 1–100 / 10–86400 / 10–86400 | own protection without the security system | `FailLock` |
| `log_retention` | 180 days | 1–3650 | access log | `access_log.py` |
| `takeover_same_ip` | on | on/off | a new login with password from the same IP takes over the old session (3.6; feature/telnet-r4). Port settings: checkbox "New login (same address) takes over the session" (DE "Neue Anmeldung (gleiche Adresse) übernimmt die Sitzung", 25d3c1ea) | `TelnetServer._takeover_candidate` |

**Fixed values in the code:**

| Value | Meaning |
|---|---|
| `MAX_LINE_LEN` 1024 | a longer line is cut to 1024 bytes, the rest up to the line end dropped; `*** Line too long, cut to {n} characters.` |
| `AYT_MIN_GAP` 1 s | at most one `[Yes]` answer to IAC AYT per second |
| `ACCESS_CHECK_SEC` 2.0 s / `ACCESS_CHECK_INPUT_SEC` 0.5 s | re-check of the Telnet access of an online session (3.7) |
| `EOF_MAX_LINES` 16 / `EOF_DRAIN_SEC` 10 s / `EOF_QUIET_SEC` 1 s | lines still run after a client EOF (3.7) |
| `MAX_SB_LEN` 512 | longer sub negotiations are dropped |
| `MAX_OUT_BUF` 512 KB | output for a slow client; above it the session ends |
| `SEND_STALL_S` 120 s | output waits and not one byte went out for this long: the session ends (`stalled`, log INFO). For a client that never reads while the server holds its input back (R83, found on macOS, true on every OS) |
| `MAX_INPUT_QUEUED` 64 KB / `RESUME_INPUT` 16 KB | input back pressure |
| `FLUSH_TIMEOUT` 5 s | send the rest before closing |
| `ACCEPT_PAUSE` 1 s | pause after an `accept()` error; warning at most once per minute |
| `SHUTDOWN_SEND_SEC` 0.5 s / `SHUTDOWN_TOTAL_SEC` 1.5 s | goodbye when the port stops |
| L2: repetition 3 s, at most 3; acknowledgement 5 s | virtual station |
| `KEEPALIVE_IDLE` 120 s / `KEEPALIVE_INTVL` 30 s / `KEEPALIVE_CNT` 4 | TCP keepalive (2.1) |
| `WAIT_SHOW_MAX` 60 s | longer brute-force waits are shown without the number |
| `LOCAL_BRAKE_SEC` 600 s | the wait check failed: for this long the own FailLock locks (`fail_lock_*`), also with an active security system (section 6) |
| `LOOP_ERROR_MAX` 20 | errors in a row in the server loop until the server gives up |
| `TAKEOVER_WAIT_SEC` 10 s | a takeover login, or a relogin whose callsign is still being freed, waits this long for the callsign (3.6) |
| `OPEN_WAIT_SEC` 10 s | a new login waits this long for the old link of its callsign to the node (3.4; R42, test/r42-telnet-soak cf7809c1) |
| `CLI_MAX_FRAME_LINES` 10 | node CLI lines per I frame of the virtual station (3.4; R42, test/r42-telnet-soak cf7809c1) |

**Error handling:**

- An exception in one session closes only that session, never the server.
- `Already connected.`, a missing NODE station, `Too many connections, try again later.` and a brute-force wait
  do not count as a failed login (`NOT_A_LOGIN_FAIL` = `busy`, `no_node`, `wait`, `full`; `full` since R42).
  For `busy` (`Already connected.`), `no_node` (`Node not available.`) and `full` the dialogue goes on with
  `Call:` (S9; `NO_ATTEMPT_REASONS` in `telnet_login.py`).
- Passwords are never logged (see section 6).
- **Server loop** (`TelnetServer._loop`):
  - An error outside a session (select, traffic counters) no longer ends the server. It is logged (throttled), and
    the loop goes on after 0.05 s.
  - After 20 errors in a row (`LOOP_ERROR_MAX`) the server gives up. The port reports this like a lost device and
    restarts the server with backoff (same procedure as other ports, X3b).
  - Open sessions end then. Their callsigns are free again at once.
- **Access log:** an entry that cannot be written as JSON is dropped alone and logged. The writer thread goes on.
- **Load**, shown by tests in `tests/test_telnet_dauerbetrieb.py`:
  - 1000 connections of all kinds (login, abort during login, wrong password, connection lost without FIN, IAC
    and CR NUL) leave no sessions, stations, callsigns, AX.25 connections, threads or open files behind.
  - 40 users at the same time work.

## 6. Security

- Passwords are stored only as a hash in the user DB: `pbkdf2_sha256$<iter>$<salt>$<hash>`, 100 000 iterations,
  16 byte salt, compared with `compare_digest`. They are never shown and never logged.
- Unknown, blocked, off and wrong password look the same and take the same time (dummy hash, `dummy_verify`).
- **With PoPT security** (`core.security`, API 1):
  - `accept` on every connection: block and whitelist; not on the list means `not_whitelisted`, refused without
    a block.
  - `check_data` on the first bytes: a foreign protocol leads to `protocol_probe` and a block by default.
  - `allow` on every receive: a block during the session ends it.
  - Reports: `login_fail`/`login_ok` per service `telnet`, `call_blocked`, counters.
  - The own FailLock then only counts, it does not block (no double block).
- **Brute-force brake** (`TelnetSecurity.login_wait`, `TelnetServer._auth_loop`/`_auth_result`,
  `LoginMachine.refuse`; tests `tests/test_telnet_bruteforce.py`, `tests/test_telnet_failclosed.py`):
  - **With PoPT security:** before every password check Telnet asks for two wait times and takes the larger one:
    - `login_wait('telnet', call)` per base callsign: after 5 failed attempts 30 s, then doubled with every
      further failure, at most 900 s; forgotten after one hour without failure.
    - `login_wait_ip('telnet', ip)` per IP: from the 10th failed attempt 10 s, then doubled, at most 300 s;
      forgotten after 15 minutes without failure.

    The larger of the two waits applies. Addresses on the protection list (by default loopback and LAN) never
    wait because of the IP brake; the callsign brake still applies to them. The callsign and IP values are
    constants and cannot be set. The FailLock values are in the port configuration (`fail_lock_count`,
    `fail_lock_window`, `fail_lock_time`, default 5/600/600); without the security system only the FailLock
    brakes.

    The values belong to the security core (`core/security/login_guard.py`, owner DEV-Security). A wait leads
    to no ban. The rule `login_fail` for Telnet stays "warn" (decision of the user).
  - This also stops an attacker who reconnects after every 3 attempts (`max_attempts`). Before, this was
    unlimited with an active security system.
  - The check also runs for unknown callsigns that get a password prompt, so the wait gives no hint whether a
    callsign exists.
  - **Fail-closed:** if the wait check raises or returns a value that is no number, this attempt goes on to the
    password check normally. For the next 600 s (`LOCAL_BRAKE_SEC`) the own FailLock counts and locks by its
    settings (`fail_lock_count`/`_window`/`_time`), as without the security system, also with an active
    security system. It does not lock for a flat 600 s. A throttled log line is written. An error never means "no brake".
  - `wait` is no failed attempt (`NOT_A_LOGIN_FAIL`): a stranger must not be able to extend the wait of another
    user.
  - **Logs:** the log book gets one line per IP and minute while it must wait. The access log has every attempt
    (`login_fail`, `reason=wait`).
- **Session takeover** (3.6): only with the right password and from the same IP. Callsign-only
  access and guests can never end another session. Every takeover is in the sysop audit
  (`telnet`/`session_takeover`).
- **Without the security system:** `FailLock` and a simple protocol detection (TLS; HTTP and SSH only as a
  complete protocol line). The brute-force brake is then the FailLock alone (`fail_lock_*`).
- **Logs:**
  - The client IP appears on INFO only masked (`mask_host`, log book "logged in from host-…").
  - `login failed … from <IP>` (WARNING) stays unmasked as a security event.
  - The full IP is in the access log `data/telnet/`.
- A Telnet login never gives sysop status (see 3.3a). Guests get the fixed level `telnet_guest` (see 3.3).
- Off by default: there is no Telnet port until the sysop creates one; `guest_login` and `echo_off` are off by
  default.
- Password rules: 6–128 characters, no control characters, no space at the start or end; independent of the SYS
  and PRP passwords.
- Known limits: unauthenticated connections occupy a place in `max_sessions`/`max_per_ip` until `login_timeout`;
  a login timeout counts as a failed attempt of the IP; behind NAT many users share one IP (also for the IP wait);
  IPv6 is counted per address, not per /64; a guest only claims the callsign (U3, U4 in 3.3, fixed).
- **No TLS.** Everything, including the password, travels in clear text over TCP. For access from the Internet
  use an SSH tunnel or a VPN.

## 7. Versions

There is no version on the wire. Version "1" is the state since the merge into ai-dev (19 Dec 2026).

| Version | Date | Change | Compatible with |
|---|---|---|---|
| 1 | 2026-12-19 | first state in ai-dev | – |
| 1 | 2026-12-21 | guest rights as the fixed level `telnet_guest`; own callsigns reserved; hardening: SB overflow dropped, error isolation, accept pause, stop deadline; `telnet_login_mode` on the connection. The wire format is unchanged | 1 |
| 1 | 2026-12-22 | brute-force brake per callsign and IP before the password check (two new texts), fail-closed with `LOCAL_BRAKE_SEC`; TCP keepalive; server loop survives errors and is restarted by the port; session takeover with `takeover_same_ip` (feature/telnet-r4, merged in R39). The wire format is unchanged | 1 |
| 1 | 2026-12-22 (R42) | TRANSMIT-BINARY after the login, PRP only with BINARY both ways; `full` and S9 (no failed attempt, dialogue goes on); relogin waits for its callsign; virtual station: 10 lines per frame, new login waits for the old link | 1 |
| 1 | 2027-01-01 (R83) | after the hidden password WONT SGA too (CORE-323); charset of an onward link: CP437 / Latin-1 of the station to UTF-8 and back (CORE-325, 2.3a). The option order and the text bytes change, the framing not | 1 |
| 1 | 2027-01-01 (R83) | the client's charset of an onward link is the user's setting, nothing lost at a frame border (TN83-6/8, 2.3a); a DO after a DONT is answered again, at most 3 per option in 10 s (TN83-1, 2.2) | 1 |

## 8. Compatibility with FBB, TNN and BPQ

| System | Status | Notes |
|---|---|---|
| Telnet clients | compatible | any Telnet client (with or without option negotiation), `nc`/`socat`, terminal programs with TCP, scripts. The login needs no Telnet option. Input sent ahead is buffered; a script can send call, password and commands in one piece |
| FBB | not compatible (not a goal), not tested | has its own Telnet login dialogue; PoPT does not imitate it |
| TNN (TheNetNode) | not compatible (not a goal), not tested | as FBB |
| BPQ | not compatible (not a goal), not tested | as FBB |
| PoPT internal | compatible | after login the user is a normal AX.25 connection to the NODE station; see below |

- What FBB, TNN, BPQ and PoPT share is only the idea "callsign, then password, then console". The prompt texts
  differ. Automated logins written for one of these systems must be adapted to `Call: ` and `Password: `.
- There was no test against these systems; details about them should come from their own documentation, in own
  words.
- Inside PoPT, everything that works with AX.25 works here too, within the port releases `link_ports` and
  `guest_link_ports`: onward connect, local link to BBS/converse, NET/ROM L4.

## 9. Examples

Port on `198.51.100.1:10093`, NODE station MD1NOD, user MD2SAW with access mode `password`:

```
Client -> Server   TCP connect 198.51.100.1:10093
Client <- Server   "Call: "
Client -> Server   "md2saw-2" CR LF                 ; case does not matter; user DB asked with MD2SAW
Client <- Server   "Password: "
Client -> Server   "<password>" CR LF
                   VirtualStation MD2SAW-2 -> MD1NOD SABM, <- UA
Client <- Server   node text of MD1NOD
Client -> Server   "MH" CR LF                       ; -> I frame N(S)=0, info "MH" CR
Client <- Server   MH list of MD1NOD
Client -> Server   "Q" CR LF                        ; node disconnects, rest text, TCP closed (by: popt)
```

Failed login (unknown callsign MD3ABC, no `guest_login`):

```
Client <- Server   "Call: "
Client -> Server   "MD3ABC" CR LF
Client <- Server   "Password: "                     ; asked anyway
Client -> Server   "<password>" CR LF
Client <- Server   "Login incorrect."               ; same text and time as a wrong password
Client <- Server   "Call: "                         ; next attempt, up to max_attempts
```

Brute-force brake (security system active, MD2SAW has had 5 failed attempts):

```
Client -> Server   TCP connect 198.51.100.1:10093   ; from 192.0.2.10
Client <- Server   "Call: "
Client -> Server   "MD2SAW" CR LF
Client <- Server   "Password: "
Client -> Server   "<password>" CR LF               ; not checked: the callsign must still wait
Client <- Server   "Too many failed logins, try again in 30 s."
                   TCP closed                       ; access log: login_fail, reason=wait; no failed attempt
```

Session takeover (feature/telnet-r4): MD2SAW-2 is online from 192.0.2.10, the client reconnects
from 192.0.2.10 after a router restart:

```
Client -> Server   "MD2SAW-2" CR LF, "<password>" CR LF   ; right password, same IP
Old session  <-    "*** Session taken over by a new login."
                   old VirtualStation MD2SAW-2 -> MD1NOD DISC, <- UA   ; access log: logout, by=takeover
                   new VirtualStation MD2SAW-2 -> MD1NOD SABM, <- UA   ; within TAKEOVER_WAIT_SEC (10 s)
Client <- Server   node text of MD1NOD
```

From 192.0.2.20 instead, or with callsign-only access, the answer is `Already connected.`.

## 10. References

- Code: see the header table; tests: `tests/test_telnet_port.py`, `tests/test_telnet_security_matrix.py`,
  `tests/test_telnet_hardening.py`, `tests/test_telnet_bruteforce.py`, `tests/test_telnet_failclosed.py`,
  `tests/test_telnet_dauerbetrieb.py`.
- R42 tests (R42, test/r42-telnet-login-hunt 69af72cd): `tests/test_telnet_binary_r42.py` (256 byte values both ways, BINARY refused during
  login, switch on/off in the stream, PRP blocked without BINARY), `tests/test_telnet_busy_no_attempt_r42.py`
  (S9), `tests/test_telnet_relogin_drop_r42.py`, `tests/test_telnet_auth_flood_r42.py`. R42 tests (R42, test/r42-telnet-soak cf7809c1):
  `tests/test_telnet_frame_lines_r42.py`, `tests/test_telnet_relogin_r42.py`.
- Wait times of the brute-force brake: `core/security/login_guard.py` (DEV-Security).
- Session takeover: branch feature/telnet-r4, commits e276360c and 78cfbf03 (merged in R39, f9087a03).
- `doc/specs/telnet_port.txt` (German) stays as the internal specification for configuration, access log and
  TNLOG; DEV-Telnet shortens the parts now covered here and adds a pointer.
- RFC 854 (Telnet protocol), RFC 857 (ECHO option), RFC 858 (SUPPRESS-GO-AHEAD option).
- Content: DEV-Telnet, internal contribution.
