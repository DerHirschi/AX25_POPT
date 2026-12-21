# PoPT Telnet login and virtual L2 station (Telnet port)

| | |
|---|---|
| Status | draft, content DEV-Telnet (TELNET>DOKU-3), text DEV-Doku; reviewed by DEV-Telnet (TELNET>DOKU-4) |
| Version | 1 (no version on the wire) – document 2026-12-21, code base feature/telnet-r4 |
| Owner | DEV-Telnet |
| Code | `ax25/ax25_ports/ax25Port_Telnet.py` (`TelnetPort`), `ax25/ax25_ports/telnet/telnet_server.py` (`TelnetServer`, `TelnetAuthenticator`), `ax25/ax25_ports/telnet/telnet_login.py` (`LoginMachine`), `ax25/ax25_ports/telnet/telnet_proto.py` (`TelnetDecoder`, `LineEditor`, `encode_output`), `ax25/ax25_ports/telnet/virtual_l2.py` (`VirtualStation`), `ax25/ax25_ports/telnet/telnet_auth.py` (hashes, access modes), `ax25/ax25_ports/telnet/security_hook.py` (`TelnetSecurity`, `FailLock`) |
| Layer | TCP (Telnet, RFC 854/857/858, minimal); after login AX.25 L2 between a virtual station and the NODE station of the port |
| Tests | `tests/test_telnet_port.py`, `tests/test_telnet_security_matrix.py` (real security engine), `tests/test_telnet_hardening.py` |

## Kurzfassung (Deutsch)

Der Telnet-Port gibt Nutzern ohne Funk Zugang zur Node-Konsole über TCP. Jeder Telnet-Client funktioniert, ebenso
`nc` und Skripte. Die Anmeldung ist ein eigener, schlichter Textdialog („Call:“, bei Bedarf „Password:“).
Telnet-Optionen sind nicht nötig. Nach der Anmeldung verbindet sich für den Nutzer eine virtuelle AX.25-Station
mit seinem Rufzeichen mit der NODE-Station des Ports. Das ist echtes AX.25, deshalb gelten Rechte, CLI,
Weiterconnect und Statistik wie bei Funk-Nutzern. Ab Werk gibt es keinen Telnet-Port. Der Sysop legt einen Port
vom Typ TELNET an, trägt die NODE-Station ein und stellt je Nutzer in der User-DB die Zugangsart ein (Passwort
oder nur Rufzeichen). Ein Gastzugang lässt sich zuschalten. Ein fremdes Telnet-Anmeldeprotokoll (FBB, TNN, BPQ)
bildet der Port nicht nach. Es gibt keine Verschlüsselung; für Zugang aus dem Internet einen SSH-Tunnel oder ein
VPN nutzen.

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

### 2.2 Telnet layer

Code: `ax25/ax25_ports/telnet/telnet_proto.py` (`TelnetDecoder.feed`, `_negotiate`).

| Bytes from the client | Effect |
|---|---|
| `0xFF 0xFF` | one data byte `0xFF` |
| `0xFF` + `0xFB`/`0xFC`/`0xFD`/`0xFE` (WILL/WONT/DO/DONT) + option | negotiated, see below. Each change is answered only once (loop rule of RFC 854) |
| `0xFF 0xFA` … `0xFF 0xF0` (SB … SE) | dropped. Above 512 bytes of content (`MAX_SB_LEN`) the rest up to IAC SE is dropped and never reaches the input |
| `0xFF` + other command (NOP, GA, AYT, IP, BRK, EC, EL, DM) | ignored |

- **Options:** the server refuses everything: DO → WONT, WILL → DONT. Exceptions are ECHO (`0x01`) and SGA
  (`0x03`) when the server offered them itself (only with `echo_off`, see 3.2).
- **Output** (`encode_output`): PoPT text with CR line ends becomes CR LF; `0xFF` is doubled.

### 2.3 Lines

Code: `LineEditor`.

- Line ends: CR LF, CR NUL, CR or LF.
- BS (`0x08`) and DEL (`0x7F`) delete the last byte.
- At most 1024 bytes (`MAX_LINE_LEN`); longer lines are split into pieces of 1024 bytes, each piece is one line
  (`LineEditor.feed`; e.g. 3 × 1024 + 5 bytes → 1024, 1024, 1024, 5).
- Character set during login UTF-8 (`decode_text`). After login the bytes go unchanged into the AX.25 I frames,
  as on radio.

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
| `Already connected.` | callsign already logged in on this port |
| `Too many connections, try again later.` | `max_sessions` or `max_per_ip` reached |
| `*** Idle timeout. Bye.` | `idle_timeout` |
| `*** Telnet port closed. Bye.` | the port is stopped |
| `*** Node refused the connection.` | the node answers the setup with DM (`TelnetPort._station_closed`, CR before and after) |
| `*** Node does not answer.` | SABM sent 3 times without answer (`TelnetPort._station_closed`, CR before and after) |

### 2.5 Callsign

- Base callsign 1–6 characters, alphanumeric, at least one digit; optional SSID 0–15 (`simple_call_check` or the
  PoPT checker).
- Case does not matter. `-0` is removed.
- The user DB is asked with the base callsign.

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

### 3.2 Password without local echo (`echo_off`)

```
Client <- Server   IAC WILL ECHO, IAC WILL SGA, "Password: "
Client -> Server   IAC DO ECHO, IAC DO SGA          ; no answer, it was offered
Client -> Server   "<password>" CR LF
Client <- Server   IAC WONT ECHO, CR
```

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
- Acknowledge at once, no radio timer; answer every poll.
- Go-back-N on REJ/SREJ or after 5 s without acknowledgement.
- At most 64 KB of waiting input.
- DM on setup → end reason `refused`; no answer to SABM → `timeout`; DM or DISC from the node later → `popt`
  (texts see 2.4).

**Scope:** the station runs only in the port thread. The port accepts connections only from its own virtual
stations and never sets up connections over itself.

### 3.5 Orderly end

| Trigger | Procedure |
|---|---|
| client closes TCP | DISC to the node, logout in the access log (`by: client`) |
| node disconnects (command `Q`) | remaining text, then TCP closed (`by: popt`) |
| idle | message, then as above (`by: idle`) |
| port stop | listener closed first. Goodbye text to all, together at most 1.5 s; then closed (`by: shutdown`) |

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

**Fixed values in the code:**

| Value | Meaning |
|---|---|
| `MAX_LINE_LEN` 1024 | longer lines are split into 1024-byte lines |
| `MAX_SB_LEN` 512 | longer sub negotiations are dropped |
| `MAX_OUT_BUF` 512 KB | output for a slow client; above it the session ends |
| `MAX_INPUT_QUEUED` 64 KB / `RESUME_INPUT` 16 KB | input back pressure |
| `FLUSH_TIMEOUT` 5 s | send the rest before closing |
| `ACCEPT_PAUSE` 1 s | pause after an `accept()` error; warning at most once per minute |
| `SHUTDOWN_SEND_SEC` 0.5 s / `SHUTDOWN_TOTAL_SEC` 1.5 s | goodbye when the port stops |
| L2: repetition 3 s, at most 3; acknowledgement 5 s | virtual station |

**Error handling:**

- An exception in one session closes only that session, never the server.
- `Already connected.` and a missing NODE station do not count as a failed login (`NOT_A_LOGIN_FAIL`).
- Passwords are never logged (see section 6).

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
- **Without the security system:** `FailLock` and a simple protocol detection (TLS; HTTP and SSH only as a
  complete protocol line).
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
  a login timeout counts as a failed attempt of the IP; behind NAT many users share one IP; IPv6 is counted per
  address, not per /64.
- **No TLS.** Everything, including the password, travels in clear text over TCP. For access from the Internet
  use an SSH tunnel or a VPN.

## 7. Versions

There is no version on the wire. Version "1" is the state since the merge into ai-dev (19 Dec 2026).

| Version | Date | Change | Compatible with |
|---|---|---|---|
| 1 | 2026-12-19 | first state in ai-dev | – |
| 1 | 2026-12-21 | guest rights as the fixed level `telnet_guest`; own callsigns reserved; hardening: SB overflow dropped, error isolation, accept pause, stop deadline; `telnet_login_mode` on the connection. The wire format is unchanged | 1 |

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

## 10. References

- Code: see the header table; tests: `tests/test_telnet_port.py`, `tests/test_telnet_security_matrix.py`,
  `tests/test_telnet_hardening.py`.
- `doc/specs/telnet_port.txt` (German) stays as the internal specification for configuration, access log and
  TNLOG; DEV-Telnet shortens the parts now covered here and adds a pointer.
- RFC 854 (Telnet protocol), RFC 857 (ECHO option), RFC 858 (SUPPRESS-GO-AHEAD option).
- Content: DEV-Telnet, internal contribution.
