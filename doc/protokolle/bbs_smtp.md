# PoPT BBS SMTP server (sending PN and bulletins from a mail client)

| | |
|---|---|
| Status | **released by the user with changes (N176, 26.12.); review SECURITY>BBS-65 (no MUSS, 6 SOLL worked in, KANN decided in 13); base server in R70** (PRIO 102, sketch `DEV-BBS/berichte/SKIZZE_PRIO102_SMTP.md`). Questions 4–8 decided by DEV-Koordination, U1–U3 by the user (section 12). Build order: (a) base server SMTP + `mail_submit`, (b) NNTP `POST` on it, (c) attachments as the last step (R70–R71) |
| Version | 1 – draft 2026-12-26, code base R68 |
| Owner | DEV-BBS |
| Code | built R70, attachments R71 (5): `bbs/mail_server/smtp_session.py` (`SmtpSession`, state machine without sockets), `smtp_conn.py` (`SmtpConn(Pop3Conn)`), `smtp_server.py` (`SmtpServer(Pop3Server)`), `mail_submit.py` (shared acceptance of SMTP and NNTP `POST`: MIME, addresses, limits, rights, attachments), config block `smtp` in `cfg/mail_srv_cfg.py` (`check_smtp`) |
| Layer | TCP, RFC 6409 (message submission), RFC 5321 (SMTP, the subset of 2), RFC 3207 (STARTTLS), RFC 4954 (AUTH), RFC 4616 (PLAIN), RFC 3463 / 2034 (enhanced status codes), RFC 1870 (SIZE), RFC 6152 (8BITMIME), RFC 5322 / 2045–2049 (message format); not on radio |
| Pattern | `doc/protokolle/bbs_pop3.md` (built R57) and `bbs_nntp.md` (R58): everything not said here holds as there, with the service key `smtp` |
| Tests | section 11; built: `tests/test_bbs_smtp_r70.py`, `tests/test_bbs_nntp_post_r70.py`, `tests/test_bbs_smtp_attach_r71.py`, `tests/test_bbs_smtp_pn_cb_r74.py` (DEV-BBS), independent tests DEV-Testwache planned |

## Kurzfassung (Deutsch)

Der SMTP-Server lässt einen Mail-Client (Thunderbird u. a.) **PN und Bulletins in die PoPT-BBS schicken**. Er ist
ein **Einlieferungs-Server** (RFC 6409), kein Relay: Er nimmt nur nach Anmeldung an (Mail-Zugang und Mail-Passwort
wie POP3/NNTP), nur für Paketadressen, und liefert nie selbst irgendwohin aus – keine Verbindung nach außen, nie
Internet. Jede angenommene Mail wird eine eigene Mail des angemeldeten Rufzeichens, über denselben Weg wie `SP`/`SB`
an der BOX und die Webmail; danach gelten die Forward-Regeln. Empfänger wie beim BOX-Befehl `S` (eine Regel,
`bbs_submit.mail_type`, R74): ein Rufzeichen mit Ziffer, `SYSOP` oder ein Rufzeichen an eine Paket-BBS gibt eine PN
(`MD2ABC@MD2BBS`, `SYSOP@MD2BBS.#XX.DEU.EU`, im CB-Netz auch ohne Ziffer oder als Zahl, `12@MD2BBS`); ein Bulletin
nur an einen Verteiler aus der Sysop-Liste der Webmail (`AMSAT@WW`). Nur Text; Anhänge über 7plus, wenn die Box sie
erlaubt. Ab Werk aus, nur Loopback, STARTTLS optional, Grenzen je Rufzeichen und Tag (ab Werk 100 PN und 500
Bulletins, 0 = unbegrenzt), Audit ohne Text. So wie Thunderbird es handhabt (N176): Mails – auch an
`Rubrik@Verteiler` – gehen über SMTP; eine Antwort in einer Newsgruppe geht über NNTP `POST`. Beides nutzt dieselbe
Annahme, `POST` hat einen eigenen Schalter. Anhänge kommen als letzter Bauschritt.

## 1. Purpose

- A mail client sends PN and bulletins into the box; reading stays POP3 (PN) and NNTP (bulletins).
- The box stores each accepted mail as an **own mail of the logged-in call** (`BBS.submit_prepared`, the one write
  path of `SP`/`SB` and the webmail; footer PRIO 90 `kind='user'`); the forward follows by the normal rules.
- **Never an open relay, never the Internet.** The server accepts only after `AUTH`, only packet addresses (3),
  and never opens a connection of its own: no MX lookup, no delivery, no queue of foreign mail.
- **Never a bounce or DSN mail**, not even into the own BBS: an error goes back only as the SMTP answer (65 KANN 4).

## 2. Frame format and commands

### 2.1 Transport

- TCP, default off, bind `127.0.0.1`, port 0 (not set; the setup proposes a free one, as POP3). No fixed port
  587 (needs no root, no clash with a system MTA). No implicit TLS (port 465) in version 1 (decided, 6).
- Lines CRLF, at most 512 octets per command line (RFC 5321 4.5.3.1.4) → `500 5.5.6`; text lines of `DATA` at most
  998 + CRLF, longer → the whole mail `554 5.6.0`.
- **STARTTLS (65 SOLL 3):** everything that came in plain text after the `STARTTLS` line and before the handshake is
  dropped (`Pop3Conn` does it, `SmtpConn` inherits it): `STARTTLS\r\nAUTH PLAIN …\r\n` in one packet – the AUTH
  never counts.
- **End of DATA (65 SOLL 5):** only `CRLF . CRLF` ends it. A `.` line after a bare LF or CR ends nothing. A bare LF
  or CR anywhere in the data makes the whole mail `554 5.6.0` (nothing stored; Thunderbird sends CRLF only); the
  dot is unstuffed (`..` → `.`).

### 2.2 Commands

| Command | State | Answer |
|---|---|---|
| `EHLO <host>` / `HELO <host>` | any | `250` with (no `PIPELINING`: one command at a time, simpler limits) `SIZE <max_size>`, `8BITMIME`, `ENHANCEDSTATUSCODES`, `STARTTLS` (if TLS is ready and not active), `AUTH PLAIN LOGIN` (only when a login is possible now: TLS active or a local address or `allow_plain`) |
| `STARTTLS` | before AUTH | `220 2.0.0`, then TLS; state reset to "greeted" (RFC 3207 4.2) |
| `AUTH PLAIN [<b64>]` / `AUTH LOGIN` | greeted | `235 2.7.0` / `535 5.7.8` (same text for every failure); plain text not allowed → `538 5.7.11` |
| `MAIL FROM:<…> [SIZE=n] [BODY=8BITMIME]` | logged in | `250 2.1.0`; `SIZE` above the limit → `552 5.3.4` |
| `RCPT TO:<…>` | after MAIL | `250 2.1.5` or the refusals of 3 |
| `DATA` | after one good RCPT | `354`, then the mail up to `.`; `250 2.0.0 <n> mail(s) stored` or the refusals of 4–6 |
| `RSET`, `NOOP` | any | `250 2.0.0` |
| `QUIT` | any | `221 2.0.0` |
| `VRFY`, `EXPN` | any | `252 2.1.5` / `502 5.5.1` (no address disclosure) |
| `BDAT`, `ETRN`, `TURN`, others | logged in; before `AUTH` see below | `502 5.5.1` |

- Before `AUTH` only `EHLO`/`HELO`, `STARTTLS`, `AUTH`, `NOOP`, `RSET`, `QUIT`, `VRFY`: `MAIL`, `RCPT`, `DATA`,
  `EXPN`, `HELP` and `BDAT` get `530 5.7.0`, any other command (`ETRN`, `TURN`, unknown) `502 5.5.1` (R78,
  KOORDINATION>BBS-192: the spec follows the code).
- **AUTH (65 SOLL 4):** the login call is the authcid (PLAIN) or the user (LOGIN), normalized to the base call and
  checked with `validate_ax25Call`; a PLAIN authzid must be empty or the same call, else `535` with the one text.
  The brake per base call (group `mail`) as POP3.
- `MAIL FROM` is checked for form only. The sender of the BBS mail is **always the logged-in call**; a different
  `MAIL FROM` and the headers `From`, `Sender`, `Reply-To` are not taken (decided, 4: accepted, one INFO line
  "MAIL FROM differs, sender is the login call", no address in the log beyond 40 characters).

## 3. Recipients

Rule of the BOX command `S`, one source for `cliBOX._cmd_box_s` and SMTP: `bbs_submit.mail_type(to, at, dists,
known_bbs, themes)` (R74, user bug 2.127.91: `SYSOP@MD2BBS` was refused). The webmail and NNTP `POST` name the type
themselves. In order:

1. no receiver (the prompt asks), a **call with a digit** in the base call, or the alias **`SYSOP`**
   (`PN_ALIASES`; the CC table copies it to the sysop) → PN, with or without `@BBS` / a full H address;
2. `@` a distributor of the list (one label; SMTP and BOX: `web_bl_dist` and `local_dist`, decision A R75) → bulletin;
3. a **rubric** → bulletin, also `@` a packet BBS (`S ALL@MD2BBS` stays a bulletin as before, no PN to `ALL`;
   KOORDINATION R74): the fixed list `bbs_submit.RUBRICS` (`ALL`, `AMSAT`, `DX`, `HELP`, `INFO`, `KEPS`, `NEWS`,
   `TEST`, `WX`), a topic of `local_theme`, or a rubric the bulletin DB already has (`BBS.is_rubric`, read at most
   every 60 s). A real call of the user DB wins (`BBS.is_user_call`): a user named `INFO` gets a PN (rare). The
   distributor is then the own box / its local distribution as the BOX always did; over SMTP a rubric to the own box
   (also with its H route) becomes a bulletin of the own box (`RUBRIC@<own call>`), only while bulletins over SMTP
   are on (the list not empty), to another box `550 5.7.1 distributor not allowed`. Only a rubric goes that way
   (SECURITY>BBS-86, R75): another name to the own box (`XYZRUBRIK@<own call>`) needs the own call in the list,
   else `550 5.7.1` - it would make a new rubric past the list;
4. a call (`is_call`, ASCII, SSID 0–15) addressed to a **packet BBS** → PN. In the CB net calls often have no digit
   and a number (`12`) is a call too. A packet BBS (`is_packet_bbs`) is the first label of the address: a call with
   a digit, or a call the box knows - its own call or a forward partner (a CB box without a digit). Anything else is
   no packet BBS (fail closed): `GMX` of `GMX.DE` never is;
5. anything else → bulletin (rubric), e.g. `ALL`, `AMSAT` without `@`, an unknown distributor.

| `RCPT TO` | Result | Check |
|---|---|---|
| `MD2ABC@MD2BBS` | PN to MD2ABC @ MD2BBS, the hierarchy added as for `SP` | `bbs_submit.check_address('P', …)` |
| `MD2ABC@MD2BBS.NRW.DEU.EU` | PN with the full hierarchy | the same, `ADDRESS_RE` |
| `MD2ABC`, `MD2ABC@<own BBS>` | local PN | the same |
| `SYSOP`, `SYSOP@MD2BBS`, `SYSOP@MD2BBS.#XX.DEU.EU` | PN to SYSOP (R74) | the same |
| `KARL@MD2BBS`, `12@MD2BBS`, `KARL@<partner without digit>` | PN, CB call without a digit / a number (R74) | the same |
| `ALL@MD2BBS` (own box), `INFO@MD2BBS.#XX.DEU.EU` | bulletin of the own box (R74; only a rubric, the list not empty) | rubric list, bulletin DB, user DB |
| `AMSAT@WW` | bulletin, rubric AMSAT, distributor WW | `check_address('B', …)`, distributor in `web_bl_dist` |
| `AMSAT` | `550 5.1.3` (a bulletin needs a distributor) | – |
| `name@example.org`, `SYSOP@GMX.DE`, `KARL@<unknown BBS without digit>.DEU.EU` | `550 5.7.1 only packet addresses` | refused before anything is stored |
| `a%b@c`, `@a:b@c`, quoted local parts | `550 5.7.1 only packet addresses` | the same |

- **Allow list (65 SOLL 1), nothing else passes:** `RCPT TO:<local[@domain]>`, then only known parameters
  (none in version 1). `local` = `[A-Z0-9]{1,6}` without SSID; `domain` = labels `[A-Z0-9]{1,8}`, a label may
  start with `#`, separated by `.`, the first label a packet BBS (a call with a digit, or the own call / a forward
  partner, R74), at most 40 characters (`ADDRESS_RE`).
  For a PN `validate_ax25Call` must take the call. Everything else → `550 5.7.1`: `!` (UUCP), `%`, a source route
  `@a:`, quotes, comments `(…)`, blanks, NUL and 8 bit, IP literals `[…]`, an empty or second bracket. So
  `name@example.org` fails at its first label; `A1B@A1B.EXAMPLE.COM` is a valid packet address and only goes into
  the packet net (documented edge case, harmless).
- **Bulletins need a distributor:** `RUBRIC@DIST`; a rubric alone → `550 5.1.3 bulletin needs @distributor` (the box
  has no default distributor for user bulletins).
- Case: any; stored in capitals.
- **`#` of the hierarchy:** `MD2BBS.#NRW.DEU.EU` is no valid domain (RFC 5321 4.1.2). The server accepts the
  hierarchy with and without `#`; how Thunderbird sends it is **open** (O1, test before the address rule is
  built, decided 8).
- **Bulletin distributors:** those of the sysop list `web_bl_dist` (the webmail's list, shared, decided 7) and
  the local distributors `local_dist` (KOORDINATION decision A, R75: they stay in the box; default LOCAL, LOKAL,
  HOME). Both empty = no bulletins over SMTP.
- Rights as `SP`/`SB` at the BOX for this call (a call without `SB` gets `550 5.7.1` for a rubric).
- At most `max_rcpt` recipients per mail (default 5) → `452 4.5.3`. Each recipient gets an own BBS mail (the box
  has no mail with several recipients); `Cc`/`Bcc` arrive as `RCPT TO` and count the same.

## 4. Content

- **Limits on the raw bytes before the parser (65 SOLL 2):** while `DATA` is read: `max_size` (more is read up to
  the end and dropped, then `552 5.3.4`), at most 998 characters per line, at most 100 header lines, a header at
  most 4 KiB with its continuation lines, at most 20 boundary lines. The head limits hold for the mail and for
  the head of every MIME part (after each boundary line), all heads together at most 64 KiB (SECURITY>BBS-66
  SOLL 2); boundaries count only in heads, at most 5. Only when all fit, `email.parser.BytesParser`
  (policy `default`) runs, then depth at most 3.
- Every exception of the parser, of a decoding (base64, QP, RFC 2047) or of an unknown charset (`LookupError`) →
  `554 5.6.0`, nothing stored; never "store anyway", never a silent except (B-0318); logs throttled.
- **Text:** one `text/plain` part. `multipart/alternative`: the `text/plain` part, HTML dropped. Only HTML →
  `554 5.6.1 plain text only`. `format=flowed` joined again; quoted-printable / base64 decoded; charset to the
  radio charset of the box (`check_text(normalize=True)`, as the webmail).
- **Subject:** RFC 2047 decoded; longer than 79 characters → cut to 79, one INFO line (decided, 5).
- Text at most 32 KiB (`WEB_MAX_BYTES`) after decoding → `552 5.3.4`; the whole mail at most `max_size` (default
  2 MiB, `SIZE`).
- `Message-ID`, `In-Reply-To`, `References`, `Date` are not taken (the box gives the BID and the time). Version 1
  makes no reply link from `In-Reply-To`.

## 5. Attachments (7plus)

Built in R71 on the R69 state of `bbs_attach` (branch `feature/bbs-r71-smtp-attach`):

- **Which parts:** in `multipart/mixed` the first part is the text (`text/plain`, or a `multipart/alternative` of
  which only `text/plain` is taken - HTML and its inline images in `multipart/related` are dropped with it); every
  other part is a file. A mail of one non-text part is a file without text. A part that is itself multipart (a
  forwarded mail, `message/rfc822` is read as such) → `554 5.6.0 nested attachments not supported`. The name is
  the client's `filename` (else `file<n>`), made plain by `bbs_attach.pack` (`sevenplus.safe_name`: no path, no
  `..`, at most `NAME_MAX`; KANN 5). NNTP `POST` keeps refusing files (`554 5.7.0 attachments not allowed`).
- **The way of the message center** (BBS-160): `bbs_attach.pack` (several files: one ZIP; one file: ZIP only if
  smaller, never for a packed type) → `plan` (7PLUS parts, `MAX_FILE`, at most 255 parts).
- **Checked before anything is stored, for every recipient - the whole mail is refused, never stored without its
  files:** too big / too many (`552 5.3.4 attachment too big`), an encrypted ZIP (`554 5.7.0 encrypted ZIP not
  allowed`), empty or not readable (`554 5.6.0`). With a bulletin among the recipients the bulletin share of the
  box (bbs_forward 3.9): the switch `attach_bl` off or the day limit 0 → `554 5.7.0 attachments not allowed in
  bulletins` (event `cmd_denied`, reason `attach`); over `attach_bl_max_kb` / `attach_bl_max_parts` → `552 5.3.4
  attachment too big for a bulletin`; the files per sender and day (`attach_bl_day_max`, the counter of the
  message center, base call) → `452 4.5.3 day limit of bulletin files reached` (event `day_limit`).
- **Stored:** per recipient first the text mail (`submit_user_msg`), then the parts with
  `BBS.submit_user_7plus` (any thread): the address as `submit_user_msg` (bulletins only into `web_bl_dist`), one
  mail per part (`new_msg`: no footer, no text check - coded data), given to the forward by the BBS task within
  2 s after the text mails (`add_local_msg_to_fwd_by_id`, as `attach.queue`: no CC copy of a part). A mail of
  files only has no text mail. A queue of more than `USER_7P_Q_MAX` (2000) waiting parts refuses the parts
  (nothing stored of them, the recipient counts as failed; the places are taken before storing, BBS-68 KANN 2).
  All parts or none (BBS-68 KANN 3): a part that is not stored takes the stored ones of that recipient back
  (flag `DL`, never in the forward) - never half a 7PLUS set on the air; the recipient counts as failed
  (`250 n of m` / `554 5.0.0`), its text mail stays. A bulletin sending that stored its parts counts in the files
  per day.
- **Audit** `smtp_submit` gets `files`, `parts` (per recipient) and `air_min` (`bbs_attach.estimate`, minutes at
  1200 Bd) - never names or contents.
- The day limits of SMTP (`day_pn`, `day_bl`) count the mail per recipient as before, with or without files.
- **KB of PN files per sender and day** (R71, KOORDINATION>BBS-170; bbs_forward 3.9): the packed file once per PN
  recipient against `attach_pn_day_kb` (default 2048, 0 = no limit), the same counter as the message center; over
  it `452 4.5.3 day limit of PN files reached` (event `day_limit`), nothing stored. Counted when the parts of a
  recipient went to the forward. The own station and the BBS sysop are free.

## 6. Security

As POP3 6 with the service key `smtp`, group `mail`:
- Login with mail access and mail password (`mail_auth`, one password for POP3, NNTP, SMTP); waits per call
  (shared `mail`) and per address (`smtp`); every `AUTH` answer after 1 s; 3 failures end the session.
- Bans, allow and deny lists, rules and events, setup hints of DEV-Security (`mail_plain` / `smtp` on a network
  address without TLS).
- Plain `AUTH` only from a local address unless `allow_plain` (WARNING per start on a network bind, INFO on a
  loopback bind, as POP3 since R68).
- Local fields `on`, `port`, `bind`, `tls_cert`, `tls_key`, `allow_plain`: only at the device (console `MAILSRV
  SMTP …` on the ways `local`/`gui`, local GUI), never over radio, AXIP, NET/ROM, Telnet, PRP or remote `cfg.set`;
  export without bind and TLS paths.
- **Limits per call and calendar day** (U2, N176; 65 SOLL 6): `day_pn` (default 100), `day_bl` (default 500), each
  0 = unlimited, up to 100000 → `452 4.5.3`; sysop not exempt; counted per **stored** BBS mail (every recipient,
  later every 7plus part), together for SMTP and `POST` (one counter per call, type and local day, memory only: a
  restart is the sysop's). `USER_MSG_Q_MAX` and the 7plus bulletin share hold also with 0.
- `day_pn`, `day_bl`, `max_rcpt`, `max_size` live in the local area `bbs_mail_servers` like the listener fields:
  changed only at the device; an import keeps the local values.
- `day_bl` 0: a WARNING at every start ("a stolen mail password could send bulletins without limit") and the setup
  hint `mail_unlimited` (shown once DEV-Security has its text).
- Log and events show the EHLO host, `MAIL FROM` and refused recipients only through `safe_text` (40 characters, no
  control characters, 65 KANN 3). Errors before `AUTH` count as for POP3 (`MAX_ERRORS`, the end report
  `tcp_connect`/`decode_error`, `check_first` for the first line; 65 KANN 2, nothing of its own).
- **Audit** `smtp_submit`: call, type, recipients (at most 5 calls or rubrics), size, number of attachments – never
  subject or text. Security event `cmd_denied` on every refusal of 3 (reason `relay`), a missing right (`right`)
  and the day limit (`day_limit`): it counts for the rule `cmd_probe` and never bans at once – an Internet address
  from the address book is a slip, not an attack (SECURITY>BBS-66 SOLL 1).
- Everything accepted goes on air under the call: the GUI field and the setup hint say so.

## 7. NNTP POST (switch)

- Config `nntp.allow_post`, default off (built in R70). On: `CAPABILITIES` lists `POST`, `LIST ACTIVE` status
  `y`, `POST` takes the article through `mail_submit` with the rules of `bbs_nntp.md` 10 (exactly one offered
  group, distributor from `Distribution`, else the one of the answered article (R74, `bbs_nntp.md` 10), else the
  first entry of the list (`web_bl_dist`, then `local_dist`), only from the list; same limits, rights, audit
  `post`). The refusals of a distributor name the place in the GUI (`DIST_PATH`, Settings > BBS > General >
  Bulletin distributors for the web and mail clients).
- Both ways for bulletins (U1, N176, "as Thunderbird handles it"): a mail to `RUBRIC@DIST` goes over SMTP, a
  reply or a new article in a newsgroup over `POST`. Same acceptance, same checks, same day counter.

## 8. States

`connected` → (`EHLO`) `greeted` → (`STARTTLS`) `greeted` again → (`AUTH`) `logged_in` → (`MAIL`) `mail` →
(`RCPT`+) `rcpt` → (`DATA`) `data` → stored → `logged_in`. `RSET` goes back to `logged_in` (or `greeted` before
`AUTH`). Idle `idle_auth` (before `AUTH`) and `idle_trans` → `421 4.4.2` and close.

## 9. Configuration

```
smtp = {
    'on':          False,           # off by default
    'bind':        '127.0.0.1',
    'port':        0,               # 0 = not set
    'tls_cert':    '', 'tls_key': '',
    'allow_plain': False,
    'max_conn':    4, 'max_conn_ip': 2,
    'max_size':    2 * 1024 * 1024, # SIZE
    'max_rcpt':    5,
    'day_pn':      100, 'day_bl': 500,  # 0 = unlimited (WARNING + hint for day_bl)
    'idle_auth':   60, 'idle_trans': 300,
}
```

- `check_smtp` as `check_pop3`: ports 1024–65535, no port of POP3/NNTP on an overlapping address, numbers in range.
- Export: `smtp` bind and TLS paths in `cfg_transfer.NOT_EXPORTED_PATHS` as for `pop3`/`nntp`.
- GUI (built R70): tab "Mail-Server", a third section "SMTP" (on, address, port, TLS; plain login, PN and
  bulletins per day, recipients, kB per mail; since R79, audit R78 A9, also sessions, per address, idle at login
  and idle); the users moved to the tab "Mail-Zugang" (user decision N179) for
  the room. NNTP got the switch "allow posting" (`allow_post`). No sub-tab, no scroll bar; fit tests
  (`test_gui_bbs_mail_settings_fit`, the real window in `test_gui_bbs_settings_window_fit`).
- Console: `MAILSRV SMTP ON|OFF`, `PORT <n>`, `BIND <addr>`.

## 10. Versions and compatibility

- New service, no change of the forward or of stored mails. TNN and FBB have no SMTP submission for users;
  OpenBCM has an SMTP server (rubric addresses) – PoPT follows the idea, not its address forms.

## 11. Tests (planned)

Own tests of DEV-BBS:
1. State machine without socket: every command in every state, `530` before `AUTH`, `502` for the rest.
2. `AUTH PLAIN`/`LOGIN`: success, wrong password, unknown call, `mail_access` off, no `mail_pw` – one text, about
   one time; plain from a network address `538`; waits and 1 s delay (fake timer).
3. Real socket on 127.0.0.1:10093+n with Python `smtplib`, with and without STARTTLS (certificate made in the test).
4. Recipient table 3 complete, including every relay form → nothing stored.
5. MIME cases: plain, flowed, alternative, HTML only, QP/base64, broken encoding, too many parts, too deep, too
   long line, too big, subject cut.
6. Attachments allowed / not allowed / too big; 7plus parts queued after the text mail.
7. Limits per day, `max_rcpt`, rights `SP`/`SB`, sender always the login call.
8. Audit and events without subject and text.
Each rule with a red counter-check.

DEV-Testwache: fuzz of command lines and MIME, connection load. DEV-TestBBS: real Thunderbird against a test
instance on loopback (also O1), then the forward of the mails made into the test net with a capture.

## 12. Open questions

| | Question | Recommendation | Decided |
|---|---|---|---|
| U1 | Bulletins over SMTP and NNTP `POST`, or only over `POST`? | both, one acceptance | user N176: both, as Thunderbird handles it |
| U2 | Limits per call and day 20 PN / 5 bulletins, sysop not exempt? | yes, adjustable | user N176: 100 PN / 500 bulletins, 0 = unlimited |
| U3 | Attachments (7plus) in version 1? | yes, only with `attach_on` | user N176: yes, as the last build step |
| 4 | Different `MAIL FROM`? | accept, sender is the call, log | KOORD 26.12.: as recommended |
| 5 | Subject over 79 characters? | cut, log | KOORD 26.12.: as recommended |
| 6 | Port 465 (implicit TLS)? | not in version 1 | KOORD 26.12.: as recommended |
| 7 | Distributor list? | shared with `web_bl_dist` | KOORD 26.12.: as recommended |
| O1 | `#` of the hierarchy in a mail address | test with Thunderbird before the address rule | KOORD 26.12.: test |

## 13. KANN points of the security review (SECURITY>BBS-65, decided at the build)

| | Point | Decision |
|---|---|---|
| 1 | last label from a continent list | not built: the allow list of 3 suffices; clear errors come from `check_address` |
| 2 | errors before AUTH to the security as POP3 | built, POP3's way only |
| 3 | `safe_text` for EHLO host, MAIL FROM, refused RCPT | built |
| 4 | never a bounce / DSN | built (1) |
| 5 | file names of attachments through `bbs_attach`, 7plus parts count | built R71 (5): names by `pack`, parts and air time in the audit |
| 6 | a session maximum besides `idle_trans` | `SESSION_MAX` 2 h of `Pop3Conn`; `max_conn` limits the rest |

