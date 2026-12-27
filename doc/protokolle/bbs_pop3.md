# PoPT BBS POP3 server (personal mail over TCP)

| | |
|---|---|
| Status | **built in R57** (KOORDINATION>BBS-126, BBS-128; user decision N158, KOORDINATION>BBS-119); NNTP reuses the same servers since R58 (`bbs_nntp.md`). Security chapter after KOORDINATION>BBS-120 (user), answers BBS-121, review SECURITY>KOORDINATION-273 / SECURITY>BBS-54 / BBS-55 (OK) and N160 (BBS-123, BBS-125) worked in. Still planned: what section 7 calls "possible later" |
| Version | 1 – document 2026-12-25, code base `integration/2026-12-24-r56` (2d0dbd467, VER 2.127.74) |
| Owner | DEV-BBS |
| Code | `bbs/mail_server/pop3_server.py` (`Pop3Server`, listener, limits, STLS, sockets), `bbs/mail_server/pop3_conn.py` (`Pop3Conn`, one connection without a socket: lines, timeouts, recheck), `bbs/mail_server/pop3_session.py` (`Pop3Session`, state machine without sockets), `bbs/mail_server/maildrop.py` (`Maildrop`, PN mailbox → RFC 5322 text), `bbs/mail_server/mail_auth.py` (`MailAuth`, mail password, shared by POP3/NNTP), `bbs/mail_server/mail_security.py` (`MailSecurity`, link to the security system), `bbs/mail_server/mail_tls.py` (certificate and key), `bbs/mail_server/mail_net.py` (addresses, 6.11), `bbs/mail_server/manager.py` (`MailServers`, start/stop by the config), `bbs/mail_server/cfg_apply.py` (checks and saves the settings), facade `bbs/bbs_ui_port_mailsrv.py`, config `cfg/mail_srv_cfg.py`, DB `sql_db/db_bbs_pop3.py`, UserDB fields `UserDB/mail_access.py`, console `cli/cli_frontends/cliBOX.py` |
| Layer | TCP, RFC 1939 (POP3), RFC 2449 (CAPA), RFC 2595 (STLS), RFC 5322/2045–2047 (message format); not on radio |
| Tests | `tests/test_bbs_pop3_*.py` (db, manager, render, server, session), `tests/test_proto_pop3_*.py` (dele, helpers, integration, limits, login, maildrop, rules_r58, security, states), `tests/test_security_mail_r57.py`, `tests/test_userdb_mail_access.py`, `tests/test_userdb_mail_mask.py`, `tests/test_cfg_transfer_mail_srv.py`; fakes `tests/pop3_fakes.py`, `tests/pop3_spec_fakes.py`; list in section 10 |

## Kurzfassung (Deutsch)

Der POP3-Server lässt einen Mailclient (Thunderbird, mutt, fetchmail …) die **persönlichen Nachrichten (PN)** eines
Rufzeichens aus der PoPT-BBS abholen. Bulletins gibt es über POP3 nicht, sie kommen seit R58 über NNTP. Der Server ist
ab Werk aus und lauscht nach dem Einschalten nur auf 127.0.0.1. Jeder Nutzer braucht ein eigenes **Mail-Passwort**.
Es ist nicht das BayCom/MD5-Passwort der BBS-Anmeldung und wird nur als Hash gespeichert. Der Server ist ein Dienst
des Security-Systems wie Telnet: IP-Sperren, Allow-Listen, Regeln, Ereignisse, Hinweise im Security-Fenster, Audit
und die Drossel je Adresse gelten für ihn; Fehlversuche bremsen und sperren. „Löschen“ (DELE) löscht nie hart: die
Mail wird als gelesen markiert und kommt in den Papierkorb der BBS, von wo der Sysop sie zurückholen kann.
Verschlüsselung gibt es optional über STLS (TLS mit eigenem Zertifikat). Ohne TLS ist eine Anmeldung von außerhalb
von localhost nur zulässig, wenn der Sysop das ausdrücklich erlaubt, und dann warnt PoPT im Log und in der
Einrichtung. Mails ins Internet verschickt PoPT nie, POP3 liest nur.

## 1. Purpose

- **Peers:** a standard mail client (MUA or fetchmail) ↔ the PoPT BBS. Not a PoPT↔PoPT protocol, not on radio.
- **Standard:** RFC 1939 with the extensions UIDL, TOP (both in RFC 1939), CAPA (RFC 2449), STLS (RFC 2595),
  optionally `RESP-CODES` and `AUTH-RESP-CODE` (RFC 2449/3206) for clear refusal reasons.
- **PoPT-own** are only: the mapping PN mailbox → maildrop (section 3.3), the meaning of DELE (3.5), the mail
  password (6.9) and the configuration.
- **Not in scope:** bulletins (NNTP, next step of N158), sending (SMTP, after NNTP), IMAP (user: never),
  APOP (section 6.10), SASL `AUTH` (section 6.10), any relay to or from the Internet (B19).
- Fixed decisions of 19.12.: **I2** every mail server can be switched on alone, default off; **I3** own BBS
  password for the servers, failures through security; **I5** UTF-8/MIME, line wrap 79; **B19** never mail to
  the Internet.

## 2. Frame format

### 2.1 Transport

- TCP, one session per connection. Plain POP3 on the configured port; TLS only after `STLS` (no implicit-TLS
  port 995 style in version 1, see 7).
- Bind address default **`127.0.0.1`**. Other addresses (an Ampr-net/LAN interface, `0.0.0.0`) only by
  explicit configuration; the setup shows the warnings of section 6.11.
- Port: no default that collides with system services. The setup proposes a free port; in this document and
  in tests only **10093+n** is used as an example (e.g. 10094). OpenBCM's 8110 is mentioned in the manual as
  the usual value of other boxes.

### 2.2 Lines

- Commands: ASCII, keyword case-insensitive, arguments separated by one SP, line end CRLF. A bare LF is
  accepted as line end (fetchmail scripts, `nc`), a bare CR is not.
- Max command line **255 bytes** incl. CRLF (RFC 2449 allows 255 for the command; argument max 40 chars).
  Longer → `-ERR [SYS/PERM] line too long`, the rest of the line up to the next LF is dropped. Three long
  lines in a row end the session.
- Bytes ≥ 0x80 in a command: accepted only in the PASS argument (UTF-8 password); elsewhere `-ERR`.
- Responses: `+OK` / `-ERR`, optional text, CRLF. Multi-line responses end with `.` CRLF; a line of the body
  that starts with `.` is sent with an extra `.` (dot-stuffing, RFC 1939 §3).

### 2.3 Message format (RETR / TOP)

Every message is built from the PN row (`pms_in_msg`) on each request; nothing is stored twice.

```
Return-Path: <MD2ABC@MD2BBS.#NRW.DEU.EU>
Received: from MD2BBS by MD1BOX (PoPT BBS); Fri, 25 Dec 2026 10:00:00 +0100
Message-ID: <4711_MD2BBS@MD1BOX.popt.invalid>
Date: Fri, 25 Dec 2026 09:58:00 +0100
From: MD2ABC <MD2ABC@MD2BBS.#NRW.DEU.EU>
To: MD1XYZ <MD1XYZ@MD1BOX.#NRW.DEU.EU>
Subject: =?UTF-8?Q?Gr=C3=BC=C3=9Fe?=
MIME-Version: 1.0
Content-Type: text/plain; charset=UTF-8; format=flowed
Content-Transfer-Encoding: 8bit
X-BBS-BID: 4711_MD2BBS
X-BBS-Path: R:261225/0958 @:MD2BBS.#NRW.DEU.EU
X-BBS-Type: P

<body>
```

- **Addresses:** packet H-addresses are not Internet domains. They are passed as written in the BBS
  (`CALL@BBS.#REG.LAND.KONT`); the local part is the call. The `#` is allowed in a domain only when quoted, so
  the header writes the address as-is inside `<>` (mail clients display it; fetchmail does not route it).
  `Message-ID` uses the reserved TLD `.invalid`, so a client can never answer to the Internet from it (B19).
- **Date:** from the BBS time of the mail, local time zone with offset. Missing time → time of receipt.
- **Subject and names:** stored bytes are decoded like the message center (`bbs_charset.display_text`:
  UTF-8 kept, else CP437 / cp1252 / latin-1 guessed) and written as RFC 2047 encoded-words if not ASCII (I5).
- **No header injection** (DEV-Security SECURITY>KOORDINATION-273 M5): every value that comes from a mail
  (subject, names, From/To addresses, BID, X-BBS-Path, file names) loses its control characters (CR, LF, NUL,
  ESC and every other char < 0x20 and 0x7F; a TAB becomes a space) **before** it is put into a header – also a
  pure-ASCII subject. So a sender can never add own header lines (Reply-To, Content-Type, a second From).
  Then each value is cut to its limit (subject 200 chars, address 120, X-BBS-Path 998 bytes) and folded only
  by the mail library. Test: subject `x\r\nReply-To: a@b` gives exactly one Subject line and no Reply-To.
- **Body:** decoded the same way (`msg_charset.decode_body`, `Auto`), CR/CRLF → CRLF, re-encoded as UTF-8.
  Lines longer than **79** chars are wrapped soft (`format=flowed`, RFC 3676: trailing space), so a client
  rejoins them; short lines stay as they are (I5). The R: lines of the header of the mail go into
  `X-BBS-Path` (first and last only, max 998 bytes) and are cut from the body only if the BBS already shows
  them separately; otherwise the body stays verbatim.
- **Binary content:** a 7plus/AutoBIN attachment that the BBS already decodes (`bbs_attach`) is sent as
  `multipart/mixed` with the text part plus one part, `Content-Transfer-Encoding: base64`,
  `Content-Disposition: attachment; filename*=` (RFC 2231). A 7plus block that is not complete stays in the
  text part (as the BBS shows it).
  - The file name comes from radio: it goes through `sanitize_filename` (base name only, no path parts, no
    control characters, max 100 chars; empty → `attachment.bin`) (273 S3).
  - The mime type comes only from a fixed list by the extension (`.txt` text/plain, `.jpg`/`.jpeg` image/jpeg,
    `.png` image/png, `.gif` image/gif, `.pdf` application/pdf, `.zip` application/zip); everything else is
    `application/octet-stream`. Never a type the mail names itself.
- **Size:** `LIST`/`STAT` give the octet size of exactly this rendering (CRLF, before dot-stuffing), as RFC
  1939 requires; the size is computed once per session in the TRANSACTION state and cached for it.

## 3. Procedures

### 3.1 Greeting and capabilities

```
S: +OK PoPT POP3 ready
C: CAPA
S: +OK
S: USER
S: UIDL
S: TOP
S: RESP-CODES
S: AUTH-RESP-CODE
S: PIPELINING
S: STLS                     (only if TLS is configured and not active yet)
S: IMPLEMENTATION PoPT      (no version number: no fingerprinting help)
S: EXPIRE NEVER             (mail is never removed without DELE)
S: LOGIN-DELAY 0
S: .
```

- No APOP timestamp in the greeting (APOP is not offered, 6.10).
- `USER` is announced only when a login is allowed on this connection (6.11); otherwise it is missing and
  `USER` answers `-ERR [AUTH] use STLS first`.

### 3.2 Login (AUTHORIZATION)

```
C: USER MD1XYZ
S: +OK
C: PASS geheim-beispiel
S: +OK 3 messages
```

1. `USER <call>`: call 1–12 chars, letters, digits, `-`; the SSID is cut (base call, like the BBS login).
   Answer is always `+OK`, also for unknown calls (no user enumeration).
2. `PASS <password>`: the rest of the line after one SP, so a password may contain spaces.
3. Check order (every refusal answers the same text `-ERR [AUTH] login failed`, timing kept equal by checking
   against a dummy hash when there is no entry):
   1. security waits `login_wait('mail', call)` (per call, shared by the mail servers) and
      `login_wait_ip('pop3', ip)` (per address), 6.3 – during a wait the password is **not** checked;
   2. server lock of the IP or a ban of the security system (`sec.accept`) → the connection is closed
      before the greeting already;
   3. user entry exists, mail access switched on for it (`mail_access`), mail password set;
   4. password hash matches (`verify_password`, PBKDF2, constant-time compare);
   5. the call is not locked by the BBS (`bbs_user_login.locked_calls`) and not banned in the UserDB.
   Every check fails closed (B-0318, 6.12): if one of them raises (security call, UserDB, hash), the login
   is refused with the same `-ERR [AUTH] login failed`, never let through.
   Every answer to `PASS` is sent after a fixed delay of **1 s** (a timer of the server loop, never a sleep in
   a thread), so a client cannot try fast also when the security system is off (Security 275 S2).
4. Success: maildrop lock (3.6), then the TRANSACTION state with a snapshot of the maildrop.
5. Failure: `sec.report('pop3', ip, 'login_fail', …)` (6.3); after **3** failures in one session the server
   closes it. The waits rise per (service, call) and per (service, address).
6. `USER` with a line that is no valid call (too long, wrong characters, empty) is reported as
   `decode_error` with `reason='bad_user'`, for the address (scanner pattern, like Telnet; Security 273 S5,
   event kinds SECURITY>BBS-56). AUTHORIZATION lasts at most 5 min in all from the connection's start (at least
   the idle timeout; table in 5). For every end without a login - this deadline, the idle timeout, the client
   leaves (`QUIT`, closed line), too many errors or failures - the same rule holds (KOORDINATION>BBS-138): a
   valid `USER` came (with or without `PASS`) → `decode_error` with `reason='no_pass'`; no `USER` →
   `tcp_connect` with `reason='no_login'`. Ends by the server itself (shutdown, ban, revocation) and a foreign
   first line (reported by `check_first`) give none. One connection gives at most **one** of these reports,
   also when invalid and valid `USER` lines alternate; `login_fail` (5) is always reported besides.
7. The own station calls (sysop) log in like everybody else: POP3 has no trusted path, also not from
   localhost (unlike the BBS login at the terminal).

### 3.3 Maildrop = PN mailbox of the call

- Content: the rows of `pms_in_msg` with `typ='P'`, `to_call=<base call>` and a flag other than `DL` (trash)
  and `H` (held) – the same set that the BOX command `L` / the message center show to the user
  (`bbs_get_pn_msg_Tab_by_call`). Mails to `call-SSID` count for the base call.
- Mails of the own station calls: a sysop with several own calls logs in once per call; there is no
  collective maildrop.
- Order: by `MSGID` ascending (oldest first). Message number n = position in the snapshot, 1-based.
- Snapshot: taken at login, it does not change during the session (RFC 1939). New mails arrive with the next
  session.
- Limit: at most **`max_msgs`** (default 500) messages per snapshot, the oldest first; if there are more, the
  login answer says `+OK 500 messages (1234 in the mailbox, the rest later)` – after DELE+QUIT of the old ones
  the next session gets the next ones.
- **UIDL** = the BID of the mail (`4711_MD2BBS`). It is unique in the box and never changes, so "keep on
  server" works across sessions and restarts. Characters outside 0x21–0x7E are not possible in a BID (the
  BBS checks it on receipt); a BID that is longer than 70 chars is replaced by `M<MSGID>` (RFC 1939 limit).

### 3.4 TRANSACTION commands

| Command | Answer | Notes |
|---|---|---|
| `STAT` | `+OK n size` | without messages marked deleted |
| `LIST [n]` | `+OK n size` / list | |
| `UIDL [n]` | `+OK n bid` / list | |
| `RETR n` | `+OK size octets` + message | marks the mail **read** in the BBS (`new=0`) at once, like reading in the BOX |
| `TOP n k` | `+OK` + header + k body lines | does not mark read; k ≤ 10000 |
| `DELE n` | `+OK` | only marked; takes effect at QUIT (3.5) |
| `RSET` | `+OK` | removes the delete marks; read marks set by RETR stay (they are BBS state, like at the BOX) |
| `NOOP` | `+OK` | resets the idle timer |
| `QUIT` | `+OK` | UPDATE state, see 3.5 |

- Unknown command → `-ERR unknown command`; wrong state (e.g. `RETR` before login) → `-ERR`; 5 errors in a row
  end the session. In AUTHORIZATION only the successful login (`+OK` to `PASS`) resets the count: `CAPA`, `NOOP`,
  `USER` or `STLS` in between do not, so 5 errors in all end a session that has not logged in. In TRANSACTION it
  is "in a row": every `+OK` in between resets the count.
- `PIPELINING`: commands are read and answered in order; the server does not read ahead more than 16 lines.

### 3.5 UPDATE state – meaning of DELE

- At `QUIT` in TRANSACTION every mail marked with DELE is **moved to the trash** of the BBS in one transaction:
  `bbs_trash_apply(bids, 'trash', by_call=<call>, via='POP3')` – the flag becomes `DL`, the flag before goes
  into the trash log, the row stays. The mail is also set read (`new=0`). The sysop (and later the user, if
  the BBS offers it) restores it with `untrash`. **Nothing is ever deleted hard** by POP3; the normal
  expiry of the BBS (`del_old`, lifetime settings) acts on trashed mails as on all others.
- Config `dele_mode` (per server, default `trash`, KOORDINATION>BBS-121 answer 4): `read` = DELE only sets
  read and hides the mail from later POP3 sessions (a POP3-own mark `pop3_done`, the mail stays in the BOX list).
  For users who read both at the BOX and with a client. Never a third mode that deletes.
- Connection lost or timeout without `QUIT`: **no** DELE takes effect (RFC 1939); the RETR read marks stay.
- `QUIT` in AUTHORIZATION: just `+OK` and close.
- Answer to QUIT: `+OK n deleted`; if the DB fails: `-ERR [SYS/TEMP] not all mails could be removed`, nothing
  of this session is changed (one transaction).
- New value for `HOLD_VIA` in `sql_db/db_bbs_hold.py`: `'POP3'` (needed for the trash log).

### 3.6 Maildrop lock

- One TRANSACTION session per call at a time (RFC 1939 §8). A second login of the same call gets
  `-ERR [IN-USE] mailbox in use` (the password was checked before, so this tells nothing to a stranger) and
  is closed. The lock lives in memory and ends with the session (also on timeout/disconnect).
- The BOX (radio) and the message center may change the same mails during a POP3 session. RETR of a mail
  that was trashed in the meantime → `-ERR [SYS/TEMP] message no longer available`; DELE of it at QUIT is
  skipped silently (`bbs_trash_apply` returns only the really changed BIDs).

## 4. States

```
            connect
               │ (IP banned → close without greeting)
               ▼
      ┌──── AUTHORIZATION ────┐  USER/PASS ok, lock ok
      │  CAPA STLS USER PASS  │ ───────────────────────► TRANSACTION
      │  QUIT                 │                          STAT LIST UIDL RETR TOP
      └──────────┬────────────┘                          DELE RSET NOOP CAPA QUIT
                 │ QUIT / 3 failed logins / timeout                │ QUIT
                 ▼                                                 ▼
               closed ◄──────────── timeout / error ──────────  UPDATE (3.5) → closed
```

- `STLS` only in AUTHORIZATION, before `USER`; after the TLS handshake the state is AUTHORIZATION again and
  the client must send `CAPA` again (RFC 2595). A second `STLS` → `-ERR`.
- `PIPELINING` must not let a client put `USER` behind `STLS` in the same packet: input buffered before the
  handshake is dropped (STARTTLS command injection, CVE-2011-0411 class).

## 5. Errors, edge cases, limits

| Item | Default | Range | Effect |
|---|---|---|---|
| idle timeout AUTHORIZATION | 60 s | 10–600 | close; after a `USER` `decode_error` `no_pass`, else `tcp_connect` `no_login` (3.2 6) |
| AUTHORIZATION in all | 5 min (at least the idle timeout) | – | from the connection's start, also when lines keep coming: close; after a `USER` `decode_error` `no_pass`, else `tcp_connect` `no_login` (3.2 6) |
| idle timeout TRANSACTION | 600 s | 60–1800 | RFC 1939 minimum 10 min; close without UPDATE |
| max session length | 2 h | – | close without UPDATE |
| waiting for the TLS handshake | – | – | after `+OK Begin TLS` the limits above still hold (idle, AUTHORIZATION in all, session length) and the handshake must be done within 20 s (`TLS_WAIT_MAX` of the session, the server's own handshake limit as well); the close then sends no plain `-ERR` |
| connections total | 8 | 1–64 | above: `-ERR [SYS/TEMP] too many connections` and close |
| connections per IP | 3 | 1–16 | same |
| messages per snapshot | 500 | 10–5000 | 3.3 |
| size of one rendered message | 2 MiB | 64 KiB–16 MiB | larger: header + text part + note `[attachment too large, read it in the BBS]` |
| output buffer per session | 256 KiB | – | the server stops reading commands until the client takes the data |
| login attempts per session | 3 | – | 3.2 |
| command line | 255 bytes | – | 2.2 |

- DB off or not reachable: greeting still `+OK`; login answers `-ERR [SYS/TEMP] mailbox not available`
  (not counted as a failed login); in TRANSACTION a failed read answers `-ERR [SYS/TEMP]`.
- BBS off (no BBS object): the server does not start; the setup shows why.
- Mail body not decodable: the guess of `decode_body` always gives text; never an exception into the session.
- Every exception in a session ends only this session, with one ERROR log line (throttled), never the server.
- Shutdown of PoPT: every session gets `-ERR [SYS/TEMP] server shutting down` and is closed **without**
  UPDATE; the listener stops before the BBS DB closes (`bbs_shutdown` order).

## 6. Security

The POP3 server is a service of the PoPT security system like the Telnet port (user, KOORDINATION>BBS-120:
"Den MailServer dann auch ins security system einbinden"). Interfaces as in `doc/specs/security_api.txt`
(Security API 1); a small own module `bbs/mail_server/mail_security.py` (like `telnet/security_hook.py`) calls
only those names. The same holds later for NNTP and SMTP.

### 6.1 Service and group

- Service key **`pop3`** (later `nntp`, `smtp`): one key per server for lines, logs, rules, events and ban
  reasons (KOORDINATION>BBS-121 answer 1). The **login brake per call** is shared over the key **`mail`**:
  all three servers check the same mail password, separate waits would give an attacker three times the tries
  (SECURITY>KOORDINATION-273 / BBS-54 M1). Per address the waits stay per service. The three belong to a new group
  **`mail`** in the system schema and the
  security window (one place in the overview, filter "Mail-Server"). `pop3`, `nntp`, `smtp` are already in
  `core/security/rules.py` `TCP_SERVICES`; they go into `KNOWN_SERVICES` too (DEV-Security builds it, 6.13).
- `sec.register_service('pop3', proto='tcp', port_id=-1, local=(bind, port))` when the listener opens,
  `unregister_service('pop3', -1)` when it closes (also on `on → off` and a port change: unregister, register
  with the new address). Every report carries the same `port_id` -1 (one listener).
- Registered, the server appears as a line in `security.lines` (group `mail`, its level, alarm, bans and
  whitelist) and counts for `security.icon`; without registration the line would only show after the first
  event.

### 6.2 Per connection

```
conn, addr = listener.accept()
if not sec.accept('pop3', ip):                 # banned IP / whitelist of the service
    close; continue                            # (reports tcp_connect / not_whitelisted itself)
admit by own limits (5: total, per IP)         # over the limit: -ERR [SYS/TEMP] and close
send greeting
first = first command line (≤ 255 bytes)
if not sec.check_data('pop3', ip, first, expect='text'):
    close                                      # HTTP, TLS, SSH … → protocol_probe (ban by default)
sec.count('pop3', ip, rx=…, tx=…)              # per received line / sent response (rule flood)
before every send and after every receive: sec.allow('pop3', ip) and sec.allow_tx('pop3', ip),
    else close the session (a ban during a session ends it)
```

- `check_data` once per session, on the first line (POP3 is a client-speaks-second protocol: after the
  greeting). After `STLS` it is not called again (RFC 2595 starts the plain text again, but the session is
  already known).
- A password line never goes to `check_data`, not even in part (KOORDINATION>BBS-140, SECURITY>KOORDINATION-280
  S4): if the first line is `PASS …` (a client that pipelines wrongly), only the keyword `PASS` is passed;
  `check_data` may store samples in an event (`mail_security.first_sample`, also for `AUTHINFO PASS`, `AUTH`).
- A client that sends nothing before the AUTHORIZATION timeout is closed; it is no event of its own (the rule
  `conn_flood` sees it through `tcp_connect`).

### 6.3 Logins, waits and throttle per address

- Before checking `PASS`: `wait = max(sec.login_wait('mail', call), sec.login_wait_ip('pop3', ip))`. During
  a wait the password is **not** checked and **not** reported; the answer is `-ERR [AUTH] login failed` after
  the wait has been served by the client – the server does not sleep in its thread (it answers at once with the
  same text, so a waiting session cannot hold a thread).
- `login_wait_ip` is the **throttle per address**: it slows down whoever tries many calls or connections from
  one address (from the 10th failure 10 s, doubled, max 5 min). The protection list (localhost, private nets
  if switched on) never waits.
- Failure: `sec.report('pop3', ip, 'login_fail', call=call, attempt=n, reason=r)` with `r` one of `password`,
  `no_access`, `no_password`, `unknown` – the reason only goes to the security system, never to the client.
  Success: `report(…, 'login_ok', call=call)` (resets login_fail of this IP for `pop3`).
- The failure counts per call go to the shared key **without a second report**: the server reports only
  `report('pop3', ip, 'login_fail', call=…)`; the login guard maps `pop3`, `nntp` and `smtp` to the group `mail`
  for its counter per call itself (6.13 point 4), so `login_wait('mail', call)` rises. Never a
  `report('mail', …)`: that would be an event of its own and count twice in rules, statistics and bans
  (SECURITY>BBS-55).
  The brake per call holds for addresses of the protection list too (a local TLS proxy, 6.11).
- The BBS call lock (`bbs_user_login.locked_calls`) and the security waits are both checked; the call lock
  stays a BBS matter (lock provider `bbs_call`, already in the security window).
- Rule `login_fail`: `per_service` default for `pop3` (and `nntp`, `smtp`) **ban 3 / 3600 s** like `web_sys`
  (agreed by DEV-Security, BBS-54): a mail password protects personal mail, and clients poll with the stored
  password, so a wrong one repeats quickly.

### 6.4 Allow and deny lists

- **IP bans** (manual and by rules) and the **protection list** of the security system apply unchanged.
- **Whitelist per service** (`admin` whitelists of the security system): if the sysop switches it on for
  `pop3`, only listed addresses/nets connect (`accept` → `not_whitelisted`). Useful when the server listens on
  a LAN or the Ampr net.
- **Call lists:** the AX.25 call block list (`block_call`) does not apply to TCP; a call is kept out by
  `mail_access` off (6.7) or a BBS ban in the UserDB.

### 6.5 Rules and events

- Events of the server: `tcp_connect`, `protocol_probe`, `flood`, `not_whitelisted`, `login_fail`,
  `login_ok` – the default set `SERVICE_EVENTS` of a TCP service; no new event kinds are needed.
- Rules that act on them: `conn_flood`, `protocol_probe`, `flood`, `login_fail`, `not_whitelisted`, with
  their modes off/warn/ban and per-service values; the window shows them under the line "nur pop3".
- **Not** an event: `-ERR [IN-USE]` (correct password), DB errors, limits of section 5 (they are server
  load, not attacks); they are counted in the server state (`bbs.mailsrv_state`) and logged.

### 6.6 Hints in the security window (setup checks)

`sec.register_check('mail_servers', fnc)` while the BBS runs; `fnc` returns `setup_check.hint(...)` for:

| check / obj | when | severity |
|---|---|---|
| `mail_plain` / `pop3` | listens outside localhost with `allow_plain` and without TLS | warn |
| `mail_open` / `pop3` | listens on all addresses (`0.0.0.0`, `::`) without a whitelist for the service | warn |
| `mail_key_mode` / `pop3` | TLS key file readable by others | warn |
| `mail_no_rule` / `pop3` | rule `login_fail` for `pop3` is off | warn |

- Text keys `sec_hint_mail_*` in the security string table (DEV-Security) or the BBS table (DEV-BBS).
- One-click fix only where it is safe and after confirmation: `mail_key_mode` (rights 0600, like
  `host_key`); the others open the BBS settings tab "Mail-Server".

### 6.7 Rights

- POP3 is a separate service per user: UserDB field `mail_access` (default off). The sysop switches it on per
  user in the UserDB window or at the console. Without it the login fails with the same text as a wrong
  password (reason `no_access` only in the security event).
- A call with a BBS ban or a security lock never logs in.

### 6.8 Audit

`sec.audit('pop3', action, call=…, ip=…, **detail)` – written also when the security system is off:

| action | when | detail |
|---|---|---|
| `mail_pw_set` / `mail_pw_clear` | the mail password of a user set (sysop or the user, 6.9) or removed | `user`, `by` (never a value) |
| `mail_access_set` / `mail_access_clear` | access of a user switched on / off | `user`, `by` |
| `allow_plain` | plain login outside localhost switched on or off (an own entry, so it shows in the window) | `on` |
| `cfg_set` | server switched on/off, bind, port, TLS, limits changed | `keys` (names only) |
| `dele` | a session moved mails to the trash at QUIT | `count` (no BIDs, no subjects) |
| `untrash` | the sysop restored mails trashed by POP3 | `count` |

`call` is the sysop's call for setup actions and the user's call for `dele`; `ip` '' for local GUI/console.

### 6.9 Mail password (I3)

- New UserDB field `mail_pw`: a PBKDF2 hash in the format of `telnet_auth.hash_password` (same iterations
  and salt length), never the password itself. It is shared later by NNTP and SMTP (one mail password per
  user), and is **not** the BayCom/MD5 secret `bbs_pw` of the BBS login (that one must be kept in plain for
  the challenge and must not leave the radio side).
- **Who sets it** (user decision N160 a, KOORDINATION>BBS-125; DEV-Security 273 M2):
  - the sysop, at any time, also to reset it: GUI UserDB window, field "Mail-Passwort", shown only as
    "gesetzt / nicht gesetzt"; console `MAILPW <call>`;
  - the user, with the command `MAILPW` only on a **protected way**: the local console or GUI, or Telnet
    with TLS (as soon as the Telnet port offers TLS; today it has none, so today only console/GUI and the
    sysop). Only after a successful login with password in the same session; a user without a password
    cannot set one this way;
  - **never on a radio or AXIP channel** (also not after a BayCom/MD5 login – that protects the login, not the
    next line, every listener would have the new password): `MAILPW` is refused there with a hint where it
    works (`box_mailpw_not_here`: "Mail-Passwort nur über Konsole/GUI oder Telnet mit TLS, oder beim
    Sysop"). The check uses the kind of the connection (radio, AXIP, NET/ROM, Telnet without TLS), not
    anything the user types.
  - Input twice, no echo, never logged; min. **8** chars, max 64 (`MAIL_PW_MIN`, `MAIL_PW_MAX`).
  - Rules in `UserDB/mail_access.py` `check_mail_pw_rules`; the error keys: `mail_pw_empty` (no password),
    `mail_pw_short` (< 8), `mail_pw_long` (> 64), `mail_pw_ctrl` (a control character < 32 or 127),
    `mail_pw_space` (space at the start or end). `bbs/mail_server/mail_auth.py` `RULE_TEXT` maps them to the
    console texts `box_mailpw_short` / `box_mailpw_long` / `box_mailpw_bad`.
  - A second UserDB field `mail_pw_set` keeps the date the password was set (shown as "set" with the date, never
    the hash); removing the password clears both fields.
- The password goes only through the facade to the core (command `bbs.mailsrv_set_pw`, admin, local_only,
  not logged, result only ok/error).
- Logs never contain the password, the PASS line, or the hash. A login log line: time, masked host, call,
  result (`ok` / `failed` / `locked` / `in-use`), number of messages, number deleted.

### 6.10 APOP and SASL

- **APOP is not offered.** APOP (RFC 1939 §7) needs the shared secret in plain on the server and uses MD5;
  that contradicts 6.9 (hash only). With STLS the plain `USER/PASS` is protected better than by APOP.
- No SASL `AUTH` in version 1 (CRAM-MD5 has the same plain-secret problem; `AUTH PLAIN` brings nothing over
  USER/PASS). Can be added later without breaking clients.

### 6.11 Plain text and TLS

- TLS: optional, only by `STLS`; certificate and key files are set by the sysop (paths in the server config).
  The key file must be readable only by the PoPT user: with rights for group or others **STLS is switched
  off** (not offered in CAPA, `STLS` → `-ERR`) until it is 0600 – fail closed, plus hint `mail_key_mode`
  (273 S4). Certificate and key contents never appear in logs or error texts (only "TLS key not usable"). Minimum
  TLS 1.2, Python
  `ssl.create_default_context(Purpose.CLIENT_AUTH)`. No own CA, no generated certificate in version 1.
- **Local** means: `127.0.0.0/8`, `::1` and the IPv4-mapped `::ffff:127.x.y.z` (dual-stack bind); one test per
  form (273 S2). Login without TLS is allowed from local addresses only, by default. Config `allow_plain` (default off)
  allows it for other addresses; then:
  - the setup shows a warning "Passwörter gehen im Klartext über das Netz" and the IP range it listens on;
  - PoPT logs one WARNING per server start; the security window shows hint `mail_plain`;
  - if TLS is configured, `allow_plain` is ignored for clients that sent `STLS` (they are always protected).
- A local TLS proxy (stunnel …) makes every client local: then the waits per address and bans do not act
  (protection list), only the brake per call (6.3). The manual says so, and the setup shows it as a text next
  to "bind 127.0.0.1" (Security 275 S1).
- **Never over radio:** POP3 runs only over TCP on the host; there is no radio path for it (no encryption on
  radio, Amateurfunkrecht).

### 6.12 Without a running security system

- `get_security()` missing or the master switch off (`is_active()` false): the server runs with a small own
  protection as the Telnet port (`FailLock`: 5 failed logins of one IP in 10 min lock that IP for 10 min,
  and 5 failed logins of one call in 10 min lock that call for 10 min, so spreading over many addresses does
  not help (275 S3); memory only) plus its limits of section 5 and the 1 s delay of 3.2. With an active security
  system the own lock only counts, it never
  locks (no double bans). The audit (6.8) is written in both cases.
- **Fail closed on every path** (B-0318, 273 M3 / 275 M2): if `accept`, `check_data`, `allow`, `allow_tx`,
  `login_wait`, `login_wait_ip`, the UserDB or `verify_password` raises, the connection is closed (before the
  login) or the login is refused with the same `-ERR [AUTH] login failed` (during it) – never "go on". Each such
  error is logged throttled. One test per path with a raising stub.

### 6.13 Interfaces of DEV-Security (agreed, BBS-54)

1. `pop3`, `nntp`, `smtp` in `KNOWN_SERVICES` with names and help texts – DEV-Security (275 S6).
2. Own line group **`mail`** in `core/security/lines.py` `GROUPS` and the system schema (filter "Mail-Server"),
   not under `login` – DEV-Security.
3. `login_fail` `per_service` default ban 3 / 3600 s for `pop3`, `nntp`, `smtp` – DEV-Security.
4. The login guard maps `pop3`, `nntp`, `smtp` to the group `mail` for one counter per call; the servers report
   only under their own key (6.3, SECURITY>BBS-55) – DEV-Security.
5. Hint texts `sec_hint_mail_plain`, `_mail_open`, `_mail_key_mode`, `_mail_no_rule` in the security table and
   the one-click fix `mail_key_mode` – DEV-Security. The fix gets the path from the hint and checks in the core
   that it is exactly the configured `tls_key` (no chmod of any other file). The check function
   (`register_check('mail_servers')`) stays with DEV-BBS, it knows the paths.
6. Nothing else is new. DEV-Security builds its part only after the release of the coordination.

### 6.15 Local-only settings (273 M1)

- `allow_plain`, `bind`, `tls_cert`, `tls_key` (and `on`, `port`) of every mail server are **local fields**
  (N51: "allow_plain aus und aus der Ferne nicht änderbar"):
  - in `cfg_transfer` the area `bbs_mail_servers` is local: an import takes it only with `--local`;
  - refused in PRP `SET_CONFIG` and in every web or remote configuration (`local_only` facade commands, and
    the area in the list of local config areas);
  - changed only at the console or in the local GUI.
- Test: PRP `SET_CONFIG` and a remote `cfg.set` of `bbs_mail_servers.pop3.allow_plain` are refused, the value
  stays; an import without `--local` keeps the local values.

### 6.16 Revocation at once (273 M4, PRIO 67)

- `mail_access` off, `mail_pw` changed or removed: saved **synchronously** (revoke, like the rights of PRIO 67)
  and every running session of that call (all mail servers) ends at once with `-ERR [AUTH] access revoked`
  **without** UPDATE (no DELE takes effect). The audit of 6.8 is written.
- Backstop: a session in TRANSACTION checks access and password again every **30 s** (`RECHECK_EVERY` in
  `bbs/mail_server/pop3_conn.py`, `MailAuth.still_allowed`), also when no revocation was reported; on a change it
  ends the same way. NNTP uses the same value (`nntp_conn.py`).
- Test: a session in TRANSACTION, the sysop switches `mail_access` off → the next command gets the answer and
  the connection closes, the marked DELE did not happen.

### 6.14 Mail to the Internet (B19)

- POP3 only reads. Nothing a POP3 client does sends mail anywhere. The `.invalid` Message-ID and the packet
  addresses keep a client's answer off the Internet unless its user sends it there with an own SMTP server –
  that is outside PoPT. The later SMTP server will accept only packet addresses and forward only into the BBS.

## 7. Versions and backward compatibility

- Version 1 as above. No version on the wire (CAPA lists what is there).
- Possible later: implicit TLS port, `AUTH PLAIN` after STLS, `EXPIRE` from the BBS lifetime. Each one is a
  CAPA line, so old clients keep working.
- New UserDB fields `mail_access` (bool, default False), `mail_pw` (str, default '') and `mail_pw_set` (str, date,
  default ''): added by the UserDB migration of DEV-UserDB; an old DB without them means "no mail access" for
  everybody. All three are local fields (`UserDBmain.LOCAL_ONLY_FIELDS`): never in export, sync or WP.

## 8. Compatibility with FBB, TNN and BPQ

- TNN has no POP3. FBB (Linux) has no POP3 of its own. BPQ32 and OpenBCM have POP3 servers; PoPT follows the
  same idea (PN of the call = maildrop, UIDL = BID) but no foreign quirk: plain RFC 1939.
- Interop tests are with standard clients only (section 10), not with other boxes.

## 9. Configuration

- In `POPT_CFG` area `bbs_mail_servers` (new, with defaults in `cfg/default_config.py`; a local area, 6.15):

```
pop3 = {
    'on':          False,           # I2: off by default
    'bind':        '127.0.0.1',
    'port':        0,               # 0 = not set; the setup proposes a free one
    'tls_cert':    '', 'tls_key': '',
    'allow_plain': False,
    'dele_mode':   'trash',         # 'trash' | 'read'
    'max_conn':    8, 'max_conn_ip': 3, 'max_msgs': 500, 'max_size': 2 * 1024 * 1024,
    'idle_auth':   60, 'idle_trans': 600,
}
```

- **GUI:** BBS settings window, new tab "Mail-Server" (one section per server; POP3 first, NNTP/SMTP later),
  through the facade (`bbs.mailsrv_cfg` query, `bbs.mailsrv_apply` command, admin, local_only); a status
  line "läuft auf 127.0.0.1:10094, 1 Sitzung" from `bbs.mailsrv_state`. No scroll bar, fit test. UserDB
  window: "Mail-Zugang" switch and "Mail-Passwort" (6.9).
- The list "Mail access" (R70, user decision N179: a tab of its own, "Mail-Zugang", next to "Mail-Server"; it
  holds for POP3, NNTP and SMTP, `guiBBS_MailAccess_Settings`; until R70 the lower part of "Mail-Server"): query `bbs.mailsrv_users` (admin, local_only, slow)
  gives `[{call, access, pw}]` of every user with mail access or a mail password (`pw` only true/false, never
  the hash; `MailServers.users`); command `bbs.mailsrv_set_access(call, on)` (admin, local_only, slow) switches
  the access, result `''` or a text key; off ends the running sessions of the call at once (6.16). The password
  goes through `bbs.mailsrv_set_pw(call, password)` (6.9).
- **Console** (`cli/cli_frontends/cliBOX.py`, full command names only, no short form): sysop commands `MAILSRV`
  (show state), `MAILSRV POP3 ON|OFF`, `MAILSRV POP3 PORT <n>`, `MAILSRV POP3 BIND <addr>`,
  `MAILACC <call> ON|OFF`; the same checks as the facade. `MAILPW [<call>]` is no sysop command: without a call
  the user sets the own password (self-service, only on a protected way and after a login, 6.9); with another
  call it needs the sysop right. The input waits at most 120 s (`MAILPW_WAIT_S`) and never reaches the command
  log (`log_args='none'`).
- Changes take effect without a restart: the server stops the listener, keeps the running sessions to their
  end, and listens with the new values (port/bind); `on → off` ends all sessions with `-ERR [SYS/TEMP]`.

### 9a. Over the NET/ROM IP (PRIO 105, R71; SERVER_NETROM_IP.md 5a, 6)

POP3, NNTP and SMTP alike (`bbs/mail_server/radio.py`, `MailServers._radio_start`):

- A running mail server gets a second instance through `core.routing.ip.ip_servers.SecondListener(name)`. It
  binds on `routing['ip']['kernel']['ip']` with the port of `routing['ip']['servers'][name]` once that switch is
  on and `popt0` is there; it waits and tries again every 10 s (core tasker). The mail server off (or not
  started): no second instance. The switch off: the second instance stops, its sessions end.
- Settings of the second instance (`radio_cfg`): the mail server's own, but `bind`/`port` from the listener, no
  TLS (`tls_cert`/`tls_key` empty, so no STLS / STARTTLS in CAPA, CAPABILITIES, EHLO), `allow_plain` fixed on,
  `max_conn` at most 2, `max_conn_ip` at most 1, `idle_auth` at least 180 s, `idle_trans` at least 900 s. NNTP
  POST stays shut there (it needs TLS or loopback). The maildrop locks, NNTP session counts and the day counter
  are shared with the normal instance.
- Before any protocol byte: `ip_servers.peer_allowed` (else `ip_servers.refuse`, closed without a word; loopback
  never) and an `ip_servers.ConnGate` (2 at once, 1 per sender, 6 per sender and minute; over it: closed without a
  word, counted as `busy`, no security event).
- Security (`RadioSecurity`): every report carries `via='netrom_ip'`; it registers no service (the normal
  instance holds the registration); the login brake of the mail server (5 failures in 600 s, locked 600 s) counts
  also with the security system on, because the engine's protect list must not hold for a sender over radio.
- No login with sysop rights (`RadioAuth`, `MailServers._radio_refused` -> `ip_servers.radio_login_refused`,
  DEV-Core's one rule for every server on the NET/ROM IP): an own call (station calls, the box call
  `bbs_main.user`, the BBS sysop `bbs_main.sysop`; base call), the GUI role `admin` (`gui_role_of`; operator may)
  or CLI rights up to `routing_sysop` / `all` (`ip_servers.cli_sysop_check` with the BBS's user DB) are refused
  after the password check with the answer of a wrong password; a check that fails refuses.
- An error between accept and the selector closes the connection and frees its gate place (SECURITY>BBS-73 KANN
  2).
- The idle clock of a session stands still while its answer is not out yet (the server's buffer or the host's
  TCP, `ip_servers.unsent_bytes`): 30 KB take minutes at 1200 Bd.
- Status: `MailServers.state()[name]['radio']` = `{state, reason, port}` of the listener (no address). The warning
  "passwords in plain text over radio" at the start of the instance and in `HELP MAILSRV`.
- Tests: `tests/test_bbs_mailsrv_netrom_ip_r71.py` (a false kernel interface with kernel.ip 127.0.0.1, the real
  server).

## 10. Tests for DEV-Testwache (built, see the Tests row)

Unit (no socket, `Pop3Session` with a fake maildrop):

1. Greeting, CAPA in both states, with and without TLS configured; no `USER` in CAPA when plain is not allowed.
2. USER/PASS success; wrong password; unknown call; `mail_access` off; no `mail_pw` – all four refusals give
   the **same** text and nearly the same time (dummy hash).
3. Waits per call and per address: password not checked during the wait (mock verify not called).
4. 3 failed logins close the session; each failure is `report(pop3, ip, login_fail, call, reason)`; during a
   `login_wait` or `login_wait_ip` the password is not checked and nothing is reported.
5. Lock: second session of the same call gets `[IN-USE]`, the first is not disturbed; lock released on
   timeout and on disconnect.
6. STAT/LIST/UIDL numbers and sizes equal the real rendering (byte count after CRLF, before dot-stuffing).
7. RETR dot-stuffing (body line `.`, `..x`), CRLF everywhere, 79-char flowed wrap, short lines unchanged.
8. Charset: a CP437, cp1252, latin-1 and UTF-8 mail all come out as UTF-8 with the right umlauts; RFC 2047
   subject.
9. TOP does not mark read; RETR marks read at once; RSET keeps read marks, removes delete marks.
10. DELE + QUIT → `bbs_trash_apply(..., via='POP3')`, flag DL, row still there, untrash restores it;
    **Gegenprobe:** no DELE effect without QUIT, after a timeout, after a lost connection.
11. `dele_mode='read'`: mail stays in the BOX list, is not in the next POP3 snapshot.
12. UIDL = BID, stable across two sessions and a restart of the BBS object; long BID → `M<MSGID>`.
13. Maildrop: only typ P to the base call, no DL, no H, no bulletins; mails to `CALL-5` included.
14. Snapshot limit `max_msgs`; text of the login answer.
15. Mail trashed by the BOX during the session: RETR `-ERR`, QUIT skips it.
16. Line limits: 256-byte line, bare CR, non-ASCII in a command, 5 errors in a row.
17. STLS: input pipelined after STLS is dropped (injection test); second STLS `-ERR`; CAPA after TLS.
18. Plain login from a non-local address without `allow_plain` → refused before PASS.
19. Logs: no password, no PASS line, no hash in any log line (assert over all records of a session).
20. DB off: `-ERR [SYS/TEMP]`, not counted as failure; exception in the maildrop ends only the session.

Security system (fake security with the real API names, then once with the real engine like
`test_telnet_security_matrix`):

26. `register_service('pop3', 'tcp', -1, (bind, port))` at start, `unregister_service` at stop and port change;
    the line shows in `security.lines` with group `mail`.
27. `accept` false → closed before the greeting; `check_data` once on the first line (`expect='text'`), an
    HTTP/TLS first line closes the session.
28. A ban during a session (`allow`/`allow_tx` false) ends it at the next line.
29. `login_wait_ip` throttle per address: many calls from one IP wait; protection list never waits.
30. Setup checks: `mail_plain`, `mail_open`, `mail_key_mode`, `mail_no_rule` appear and go away.
31. Audit: `mail_pw_set`, `mail_access`, `cfg_set`, `dele` written, also with the security system off; never
    a password or BID in the audit.
32. Without a security system: own FailLock locks; with an active one it only counts. **Gegenprobe:** an
    exception in `login_wait_ip` refuses the login, never lets it through.

Findings of the security review (273, 275):

33. Header injection: subject `x\r\nReply-To: a@b`, a NUL/ESC in a name, CR in X-BBS-Path → one header line
    each, no extra header (M5).
34. Attachment `../../etc/passwd` and `a\x1bb.exe` → sanitized base name; `.exe`, `.html` → octet-stream.
35. Shared brake: failures at `pop3` raise `login_wait('mail', call)`; the same call waits at the next server
    (with a second fake service); per address the waits stay per service.
36. Fixed 1 s delay of every PASS answer (fake timer), also with the security system off.
37. Fail closed with a raising stub for each of accept, check_data, allow, allow_tx, login_wait,
    login_wait_ip, the UserDB, verify_password: connection closed or same `-ERR`, never TRANSACTION.
38. Local forms 127.0.0.1, 127.5.6.7, ::1, ::ffff:127.0.0.1 count as local; 10.0.0.1 and ::ffff:10.0.0.1
    do not.
39. TLS key with mode 0644: no STLS in CAPA, `STLS` → `-ERR`; with 0600 offered. No key content in any log.
40. `MAILPW` refused on a radio, an AXIP and a NET/ROM channel and on Telnet without TLS, with the hint; accepted
    at the local console after a password login; needs two equal inputs; never in a log (N160).
41. Local-only: PRP SET_CONFIG and remote cfg.set of `allow_plain` refused; import without `--local` keeps it.
42. Revocation: `mail_access` off and `mail_pw` change end a running session without UPDATE.
43. `USER` with a 255-byte line → `decode_error` `reason='bad_user'`; every end without a login after a valid
    `USER` (with or without `PASS`: deadline, timeout, `QUIT`, closed line) → `decode_error` `reason='no_pass'`,
    without `USER` → `tcp_connect` `reason='no_login'`; shutdown/ban/revocation → none; at most one report per
    connection (alternating invalid/valid `USER`), `login_fail` besides; a `USER` every 59 s ends after 5 min
    in all with `no_pass`, a `CAPA` every 59 s with `no_login`.
44. Audit `allow_plain` on/off, `mail_access_set/clear`, `mail_pw_set/clear` with `by`, never a value.

Integration (real socket on 127.0.0.1, port 10093+n, in a test copy):

45. `poplib` of Python: login, `stat`, `uidl`, `retr`, `dele`, `quit` – then the DB state.
46. Connection limits total/per IP; idle timeout (shortened).
47. TLS with a test certificate made in the test (no key in the repo): `poplib.POP3.stls()`.
48. Shutdown order: running session gets `-ERR`, no UPDATE, listener closed before the DB.
49. Config change at runtime: port change, `on → off`.

Manual (TestBBS, local machine only, not on the testnet): Thunderbird and fetchmail with "keep on server"
and with delete, against 127.0.0.1:10094.

## 11. Open questions for the review

All answered: DEV-Koordination (BBS-121, BBS-125) – one service key per server plus a group `mail`, the brake
per call shared over `mail`; UserDB fields `mail_access` / `mail_pw` (order to DEV-UserDB with the build);
`dele_mode` default `trash`; the mail password set by the sysop or by the user only on a protected way (N160 a).
DEV-Security (273, BBS-54): interfaces 6.13, `login_fail` ban 3 / 3600 s, findings M1–M5, S1–S5 worked in
(S6 is DEV-Security's own part). Next: a short second look of DEV-Security, then the release of the build.
