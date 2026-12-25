# PoPT BBS POP3 server (personal mail over TCP)

| | |
|---|---|
| Status | **draft, specification only – nothing is built** (KOORDINATION>BBS-119, user decision N158). Review by DEV-Security and DEV-Koordination; code only after release. Security chapter after KOORDINATION>BBS-120 (user), answers BBS-121 |
| Version | 1 – document 2026-12-25, code base `integration/2026-12-24-r56` (2d0dbd467, VER 2.127.74) |
| Owner | DEV-BBS |
| Code (planned) | `bbs/mail_server/pop3_server.py` (`Pop3Server`, socket and session), `bbs/mail_server/pop3_session.py` (`Pop3Session`, state machine without sockets), `bbs/mail_server/maildrop.py` (`Maildrop`, PN mailbox → RFC 5322 text), `bbs/mail_server/mail_auth.py` (mail password, shared by POP3/NNTP/SMTP later), facade `bbs/bbs_ui_port_mailsrv.py` |
| Layer | TCP, RFC 1939 (POP3), RFC 2449 (CAPA), RFC 2595 (STLS), RFC 5322/2045–2047 (message format); not on radio |
| Tests (planned) | see section 10 |

## Kurzfassung (Deutsch)

Der POP3-Server lässt einen Mailclient (Thunderbird, mutt, fetchmail …) die **persönlichen Nachrichten (PN)** eines
Rufzeichens aus der PoPT-BBS abholen. Bulletins gibt es über POP3 nicht, sie kommen später über NNTP. Der Server ist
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
- **Body:** decoded the same way (`msg_charset.decode_body`, `Auto`), CR/CRLF → CRLF, re-encoded as UTF-8.
  Lines longer than **79** chars are wrapped soft (`format=flowed`, RFC 3676: trailing space), so a client
  rejoins them; short lines stay as they are (I5). The R: lines of the header of the mail go into
  `X-BBS-Path` (first and last only, max 998 bytes) and are cut from the body only if the BBS already shows
  them separately; otherwise the body stays verbatim.
- **Binary content:** a 7plus/AutoBIN attachment that the BBS already decodes (`bbs_attach`) is sent as
  `multipart/mixed` with the text part plus one part `application/octet-stream` (or the mime type of the file
  name), `Content-Transfer-Encoding: base64`, `Content-Disposition: attachment; filename*=` (RFC 2231). A
  7plus block that is not complete stays in the text part (as the BBS shows it).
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
   1. security waits `login_wait` (call) and `login_wait_ip` (address), 6.3 – during a wait the password is
      **not** checked;
   2. server lock of the IP or a ban of the security system (`sec.accept`) → the connection is closed
      before the greeting already;
   3. user entry exists, mail access switched on for it (`mail_access`), mail password set;
   4. password hash matches (`verify_password`, PBKDF2, constant-time compare);
   5. the call is not locked by the BBS (`bbs_user_login.locked_calls`) and not banned in the UserDB.
4. Success: maildrop lock (3.6), then the TRANSACTION state with a snapshot of the maildrop.
5. Failure: `sec.report('pop3', ip, 'login_fail', …)` (6.3); after **3** failures in one session the server
   closes it. The waits rise per (service, call) and per (service, address).
6. The own station calls (sysop) log in like everybody else: POP3 has no trusted path, also not from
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
  end the session.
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
| idle timeout AUTHORIZATION | 60 s | 10–600 | close, counted as failure if after USER |
| idle timeout TRANSACTION | 600 s | 60–1800 | RFC 1939 minimum 10 min; close without UPDATE |
| max session length | 2 h | – | close without UPDATE |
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

- Service key **`pop3`** (later `nntp`, `smtp`): one key per server, so rules, waits and statistics stay apart
  (KOORDINATION>BBS-121 answer 1). The three belong to a new group **`mail`** in the system schema and the
  security window (one place in the overview, filter "Mail-Server"). `pop3`, `nntp`, `smtp` are already in
  `core/security/rules.py` `TCP_SERVICES`; they go into `KNOWN_SERVICES` too (DEV-Security, see 6.11).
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
- A client that sends nothing before the AUTHORIZATION timeout is closed; it is no event of its own (the rule
  `conn_flood` sees it through `tcp_connect`).

### 6.3 Logins, waits and throttle per address

- Before checking `PASS`: `wait = max(sec.login_wait('pop3', call), sec.login_wait_ip('pop3', ip))`. During
  a wait the password is **not** checked and **not** reported; the answer is `-ERR [AUTH] login failed` after
  the wait has been served by the client – the server does not sleep in its thread (it answers at once with the
  same text, so a waiting session cannot hold a thread).
- `login_wait_ip` is the **throttle per address**: it slows down whoever tries many calls or connections from
  one address (from the 10th failure 10 s, doubled, max 5 min). The protection list (localhost, private nets
  if switched on) never waits.
- Failure: `sec.report('pop3', ip, 'login_fail', call=call, attempt=n, reason=r)` with `r` one of `password`,
  `no_access`, `no_password`, `unknown` – the reason only goes to the security system, never to the client.
  Success: `report(…, 'login_ok', call=call)` (resets login_fail of this IP for `pop3`).
- The BBS call lock (`bbs_user_login.locked_calls`) and the security waits are both checked; the call lock
  stays a BBS matter (lock provider `bbs_call`, already in the security window).
- Rule `login_fail`: default values per service to be set by DEV-Security (`per_service`), proposal like
  `web_sys` 3 / 3600 s **ban** – a mail password protects personal mail, and POP3 clients poll with the
  stored password, so a wrong one repeats quickly (proposal of DEV-BBS, to be decided in the review).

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
| `mail_pw_set` / `mail_pw_clear` | sysop sets or removes the mail password of a user | `user` (never the password) |
| `mail_access` | access of a user switched on/off | `user`, `on` |
| `cfg_set` | server switched on/off, bind, port, TLS, `allow_plain`, limits changed | `keys` (names only) |
| `dele` | a session moved mails to the trash at QUIT | `count` (no BIDs, no subjects) |
| `untrash` | the sysop restored mails trashed by POP3 | `count` |

`call` is the sysop's call for setup actions and the user's call for `dele`; `ip` '' for local GUI/console.

### 6.9 Mail password (I3)

- New UserDB field `mail_pw`: a PBKDF2 hash in the format of `telnet_auth.hash_password` (same iterations
  and salt length), never the password itself. It is shared later by NNTP and SMTP (one mail password per
  user), and is **not** the BayCom/MD5 secret `bbs_pw` of the BBS login (that one must be kept in plain for
  the challenge and must not leave the radio side).
- Set **only by the sysop** (KOORDINATION>BBS-121 answer 3, until the user decides otherwise): GUI UserDB
  window, field "Mail-Passwort", shown only as "gesetzt / nicht gesetzt"; console `MAILPW <call>` asks twice
  without echo. Min. 8 chars. A self-service at the BOX is a possible later addition (open question 11.3).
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

- TLS: optional, only by `STLS`; certificate and key files are set by the sysop (paths in the server config,
  key file must be readable only by the PoPT user – hint `mail_key_mode`). Minimum TLS 1.2, Python
  `ssl.create_default_context(Purpose.CLIENT_AUTH)`. No own CA, no generated certificate in version 1.
- Login without TLS is allowed from **127.0.0.1 / ::1** only, by default. Config `allow_plain` (default off)
  allows it for other addresses; then:
  - the setup shows a warning "Passwörter gehen im Klartext über das Netz" and the IP range it listens on;
  - PoPT logs one WARNING per server start; the security window shows hint `mail_plain`;
  - if TLS is configured, `allow_plain` is ignored for clients that sent `STLS` (they are always protected).
- **Never over radio:** POP3 runs only over TCP on the host; there is no radio path for it (no encryption on
  radio, Amateurfunkrecht).

### 6.12 Without a running security system

- `get_security()` missing or the master switch off (`is_active()` false): the server runs with a small own
  protection as the Telnet port (`FailLock`: 5 failed logins of one IP in 10 min lock that IP for 10 min,
  memory only) plus its limits of section 5. With an active security system the own lock only counts, it never
  locks (no double bans). The audit (6.8) is written in both cases.
- Hint for DEV-Security: the server never treats an exception of the security calls as "allowed" for a login
  wait (B-0318): it then refuses the login with `-ERR [SYS/TEMP]`.

### 6.13 Interfaces needed from DEV-Security (to be agreed)

1. `pop3` (and later `nntp`, `smtp`) in `KNOWN_SERVICES`, names and help texts in the security window.
2. A line group **`mail`** in `core/security/lines.py` `GROUPS` and the system schema (today transport, radio,
   login, unwatched) – or the decision that the mail servers stay in `login`.
3. Default `per_service` values of the rule `login_fail` for `pop3` (proposal 6.3).
4. String keys `sec_hint_mail_*` (6.6) and the one-click fix `mail_key_mode`.
5. Nothing else is new: `register_service`, `accept`, `check_data`, `count`, `allow`, `allow_tx`, `report`,
   `login_wait`, `login_wait_ip`, `register_check`, `audit` exist.

### 6.14 Mail to the Internet (B19)

- POP3 only reads. Nothing a POP3 client does sends mail anywhere. The `.invalid` Message-ID and the packet
  addresses keep a client's answer off the Internet unless its user sends it there with an own SMTP server –
  that is outside PoPT. The later SMTP server will accept only packet addresses and forward only into the BBS.

## 7. Versions and backward compatibility

- Version 1 as above. No version on the wire (CAPA lists what is there).
- Possible later: implicit TLS port, `AUTH PLAIN` after STLS, `EXPIRE` from the BBS lifetime. Each one is a
  CAPA line, so old clients keep working.
- New UserDB fields `mail_access` (bool, default False) and `mail_pw` (str, default ''): added by the UserDB
  migration of DEV-UserDB; an old DB without them means "no mail access" for everybody.

## 8. Compatibility with FBB, TNN and BPQ

- TNN has no POP3. FBB (Linux) has no POP3 of its own. BPQ32 and OpenBCM have POP3 servers; PoPT follows the
  same idea (PN of the call = maildrop, UIDL = BID) but no foreign quirk: plain RFC 1939.
- Interop tests are with standard clients only (section 10), not with other boxes.

## 9. Configuration

- In `POPT_CFG` area `bbs_mail_servers` (new, with defaults in `cfg/default_config.py`):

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
- **Console:** sysop commands `MAILSRV` (show state), `MAILSRV POP3 ON|OFF`, `MAILSRV POP3 PORT <n>`,
  `MAILSRV POP3 BIND <addr>`, `MAILPW <call>`, `MAILACC <call> ON|OFF`; the same checks as the facade.
- Changes take effect without a restart: the server stops the listener, keeps the running sessions to their
  end, and listens with the new values (port/bind); `on → off` ends all sessions with `-ERR [SYS/TEMP]`.

## 10. Tests for DEV-Testwache (planned)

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

Integration (real socket on 127.0.0.1, port 10093+n, in a test copy):

33. `poplib` of Python: login, `stat`, `uidl`, `retr`, `dele`, `quit` – then the DB state.
34. Connection limits total/per IP; idle timeout (shortened).
35. TLS with a test certificate made in the test (no key in the repo): `poplib.POP3.stls()`.
36. Shutdown order: running session gets `-ERR`, no UPDATE, listener closed before the DB.
37. Config change at runtime: port change, `on → off`.

Manual (TestBBS, local machine only, not on the testnet): Thunderbird and fetchmail with "keep on server"
and with delete, against 127.0.0.1:10094.

## 11. Open questions for the review

Answered by DEV-Koordination (BBS-121): one service key per server plus a group `mail` (6.1); UserDB fields
`mail_access` / `mail_pw` yes, the order to DEV-UserDB comes with the build; `dele_mode` default `trash`.

1. DEV-Security: the interfaces of 6.13, and the `login_fail` default for `pop3` (ban 3 / 3600 s proposed).
2. User: may users set their mail password themselves at the BOX after a password login? Until then: only the
   sysop (6.9).
