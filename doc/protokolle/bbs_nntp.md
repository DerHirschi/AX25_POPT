# PoPT BBS NNTP server (bulletins over TCP)

| | |
|---|---|
| Status | **built in R58, read only** (KOORDINATION>BBS-141; spec KOORDINATION>BBS-139 after the POP3 pick in R57). Questions 2–5 decided by DEV-Koordination (BBS-139); security review SECURITY>KOORDINATION-280 worked in (BBS-140: N1–N3, S1–S5; KANN points in 13); user decision N164 (BBS-141): version 1 is **read only**; `NEWNEWS` stays planned. **R70 (N176, PRIO 102): posting behind the switch `allow_post` (default off), section 10, through the acceptance of the SMTP server (`bbs_smtp.md` 7)**. **PRIO 163 (R80, KOORDINATION>BBS-212, SECURITY>BBS-101): with bulletin themes the groups are the themes (3.3a), `Keywords`, `[RUBRIC]` before the subject, old rubric groups as aliases; POST rubric in 10** |
| Version | 1 – document 2026-12-25, code base R57 (683d9e407, VER 2.127.75) |
| Owner | DEV-BBS |
| Code | `bbs/mail_server/nntp_session.py` (`NntpSession`, `NntpContext`, state machine without sockets), `bbs/mail_server/nntp_conn.py` (`NntpConn(Pop3Conn)`), `bbs/mail_server/nntp_server.py` (`NntpServer(Pop3Server)`), `bbs/mail_server/newsfeed.py` (`Newsfeed`, rubrics → groups, articles from `pms_in_msg`), context shared with POP3 (`mail_tls`, `mail_auth`, `mail_security`, `manager.MailServers`), DB queries `sql_db/db_bbs_nntp.py`, config check `check_nntp` in `cfg/mail_srv_cfg.py` |
| Layer | TCP, RFC 3977 (NNTP), RFC 4642 (STARTTLS), RFC 4643 (AUTHINFO USER/PASS), RFC 5536 (article format), RFC 6048 (LIST extensions); not on radio |
| Pattern | `doc/protokolle/bbs_pop3.md` (built in R57): everything not said here holds as there, with the service key `nntp` instead of `pop3` |
| Tests | `tests/test_bbs_nntp_*.py` (cfg, feed, manager, session, themes_p163), `tests/test_proto_nntp_*.py` (helpers, integration, security, session, setup), fakes `tests/nntp_spec_fakes.py`; list in section 11 |

## Kurzfassung (Deutsch)

Der NNTP-Server lässt einen Newsreader (Thunderbird, slrn, tin, Pan …) die **Bulletins** der PoPT-BBS lesen. Jede
Rubrik ist eine Newsgroup (`bbs.amsat` für die Rubrik AMSAT). Persönliche Nachrichten gibt es über NNTP nie,
die holt POP3. Der Server ist ab Werk aus und lauscht nach dem Einschalten nur auf 127.0.0.1. Die Anmeldung
läuft mit demselben **Mail-Passwort** wie bei POP3 (AUTHINFO USER/PASS), Zugang nur mit eingeschaltetem
Mail-Zugang. Der Server ist ein Dienst des Security-Systems wie POP3: IP-Sperren, Allow-Listen, Regeln,
Ereignisse, Hinweise, Audit, Drossel je Adresse und die gemeinsame Login-Bremse je Rufzeichen über `mail`.
Lesen ändert nichts in der BBS: kein „gelesen“-Haken, nichts wird gelöscht, der Lesestand liegt beim Newsreader.
Verschlüsselung optional über STARTTLS. Version 1 ist **nur lesen** (Nutzerentscheidung N164): Posten kommt
später mit eigenem Review; Abschnitt 10 hält fest, was es bräuchte.

**Bulletin-Themen (PRIO 163, 3.3a):** Hat der Sysop Themen eingerichtet (`bl_themes`, `bbs_themes.md`), sind die
Gruppen die Themen: `bbs.sat` enthält alle Rubriken des Themas SAT, eine Rubrik ohne Thema landet in der Gruppe
des Default-Themas (`bbs.divers`). Die Rubrik steht im Artikel als `Keywords: AMSAT` und vor dem Betreff
(`[AMSAT] …`, abschaltbar). Alte Abos `bbs.<rubrik>` lesen als Alias weiter (abschaltbar, nicht gelistet).

## 1. Purpose

- **Peers:** a standard newsreader ↔ the PoPT BBS. Not a PoPT↔PoPT protocol (no NNTP feed between boxes, no
  peering, no `IHAVE`), not on radio.
- **Standard:** RFC 3977 reader mode with `OVER` and `LIST OVERVIEW.FMT`, `HDR`, `LIST NEWSGROUPS`,
  `STARTTLS` (RFC 4642), `AUTHINFO USER/PASS` (RFC 4643); `XOVER` as the old name of `OVER` (RFC 2980, many
  readers still send it).
- **PoPT-own** are only: the mapping rubric → newsgroup (3.3), article numbers (3.4), the article format
  from a BBS row (2.3) and the configuration.
- **Not in scope:** personal mail (POP3), sending mail (SMTP, later), server-to-server feed (`IHAVE`,
  `TAKETHIS`, `CHECK`, `MODE STREAM`), `NEWNEWS` in version 1 (decided, 12.5), control messages and cancels
  (never), any relay to or from Usenet or the Internet (B19).
- Fixed decisions of 19.12. as for POP3: **I2** every mail server alone, default off; **I3** the one mail
  password, failures through security; **I5** UTF-8/MIME, line wrap 79; **B19** never mail to the Internet.

## 2. Frame format

### 2.1 Transport

- TCP, one session per connection, the server speaks first (greeting). Plain NNTP on the configured port; TLS
  only after `STARTTLS` (no implicit-TLS port 563 in version 1).
- Bind address default **`127.0.0.1`**, other addresses only by explicit configuration (warnings as POP3 6.11).
- Port: no default; the setup proposes a free one. In this document and in tests only **10093+n** (e.g.
  10095). Port 119 is privileged and never proposed.
- The NNTP server runs in the same server thread and selector as POP3 (one listener per service, one worker),
  so both share the connection count of the host but keep their own limits (5).

### 2.2 Lines

- Commands: ASCII, keyword case-insensitive, arguments separated by SP/TAB, line end CRLF; a bare LF is
  accepted, a bare CR is not (as POP3).
- Max command line **512 bytes** incl. CRLF (RFC 3977 3.1). Longer → `501 line too long`, the rest up to the
  next LF is dropped; three long lines in a row end the session.
- Bytes ≥ 0x80 in a command only in the `AUTHINFO PASS` argument; elsewhere `501`.
- Responses: three-digit code, text, CRLF. Multi-line blocks end with `.` CRLF, dot-stuffing as RFC 3977 3.1.1.

### 2.3 Article format (ARTICLE / HEAD / BODY)

Every article is built from the bulletin row (`pms_in_msg`, `typ='B'`) on each request with the renderer of
POP3 (`maildrop.render`, all its rules: control characters out of every header value before it is used, limits,
RFC 2047, `format=flowed` wrap at 79, charset guess, attachments as `multipart/mixed`, sanitized file names,
mime type only from the fixed list). Only the envelope headers differ:

```
Path: MD1BOX!not-for-mail
Message-ID: <4711_MD2BBS@MD1BOX.popt.invalid>
Newsgroups: bbs.amsat
Date: Fri, 25 Dec 2026 09:58:00 +0100
From: MD2ABC <MD2ABC@MD2BBS.#NRW.DEU.EU>
Subject: =?UTF-8?Q?Gr=C3=BC=C3=9Fe?=
Distribution: ww
MIME-Version: 1.0
Content-Type: text/plain; charset=UTF-8; format=flowed
Content-Transfer-Encoding: 8bit
X-BBS-BID: 4711_MD2BBS
X-BBS-Rubric: AMSAT
X-BBS-Dist: WW
X-BBS-Path: R:261225/0958 @:MD2BBS.#NRW.DEU.EU
X-BBS-Type: B
Lines: 12
```

Since PRIO 163 the head also has **`Keywords: AMSAT`** (RFC 5536 3.2.12, the rubric, always - also without themes),
after `Distribution`. With bulletin themes (3.3a) `Newsgroups` names the theme group (`bbs.sat`) and the subject
starts with **`[AMSAT] `** (switch `subject_rubric`, default on; the stored subject never changes). Both only of a
rubric of the form `[A-Z0-9]{1,8}`: a stored rubric of another form (old data) gives neither (SECURITY>BBS-101
MUSS 1; such a row is not offered anyway, 3.3).

- **Message-ID** is the one of POP3: `<BID@<own BBS call>.popt.invalid>`. The BID is unique in the box and in
  the packet network, so the same bulletin keeps its ID across restarts and in every group it could appear in.
  `.invalid` keeps a reader's answer off the Internet (B19).
- **Newsgroups** names exactly the one group of the row (3.3). No crossposts (a bulletin has one rubric).
- **Path** is the own box and `not-for-mail` (RFC 5536 3.1.5); the packet path stays in `X-BBS-Path`.
- **Distribution** is the distributor (`to_bbs`) in lower case when it is a word of letters/digits (`ww`,
  `eu`, `dl`); otherwise only `X-BBS-Dist`. Readers only show it.
- **No `To:`**, no `Return-Path`; `Reply-To` never (a reply by mail would be a PN, out of scope).
- **Lines** and the size in `OVER` are those of exactly this rendering (CRLF, before dot-stuffing), computed
  once per article per session and cached (as POP3 sizes).
- **No header injection:** the POP3 rule (POP3 2.3, M5) holds unchanged; it is the same function.

## 3. Procedures

### 3.1 Greeting and capabilities

```
S: 201 PoPT NNTP ready, posting not permitted
C: CAPABILITIES
S: 101 Capability list:
S: VERSION 2
S: READER
S: OVER MSGID
S: HDR
S: LIST ACTIVE NEWSGROUPS OVERVIEW.FMT HEADERS
S: STARTTLS                 (only if TLS is configured and not active yet)
S: AUTHINFO USER            (only when a login is allowed on this connection, 6.11 of POP3)
S: IMPLEMENTATION PoPT      (no version number)
S: .
```

- `201` = no posting (version 1, N164); with `allow_post` on (R70) the greeting and `MODE READER` say `200`, and
  `CAPABILITIES` lists `POST` once the session may post (after the login, with TLS or from a local address).
- `MODE READER` → `201` again (the server is a reader server only; no `MODE-READER` capability needed, RFC
  3977 5.3).
- Without a login only `CAPABILITIES`, `MODE READER`, `STARTTLS`, `AUTHINFO`, `DATE`, `HELP` and `QUIT` work;
  every other command answers `480 authentication required` (RFC 4643 2.1). The group list is no public
  information of the box (who reads what).
- `DATE` → `111 yyyymmddhhmmss` (UTC); `HELP` → `100 help text follows` with one line per command
  (`HELP_TEXT` in `nntp_session.py`), then `.`.
- `NEWNEWS` has no handler in version 1 (12.5): after the login it answers `500 unknown command`, before it
  `480` like every reader command.
- After `STARTTLS` and after a successful `AUTHINFO` the client must send `CAPABILITIES` again; the list then
  has no `STARTTLS` and no `AUTHINFO` (RFC 4643 2.2).

### 3.2 Login (AUTHINFO USER/PASS)

```
C: AUTHINFO USER MD1XYZ
S: 381 password required
C: AUTHINFO PASS geheim-beispiel
S: 281 authentication accepted
```

The POP3 login (POP3 3.2) holds point by point, with these codes:

| POP3 | NNTP |
|---|---|
| `USER` always `+OK` | `AUTHINFO USER` always `381` (no user enumeration) |
| `PASS` ok | `281` |
| every refusal `-ERR [AUTH] login failed` | every refusal `481 authentication failed` (same text, same time, dummy hash) |
| plain login not allowed here | `483 encryption required` before `USER` already (RFC 4643 2.3.2) |
| `PASS` before `USER` | `482 authentication commands issued out of sequence` |
| second login after success | `502 command unavailable` |

- Check order, fail closed on every step, the waits `login_wait('mail', call)` and `login_wait_ip('nntp', ip)`,
  the fixed **1 s** delay of every answer to `AUTHINFO PASS`, 3 failures end the session, `mail_access` on and
  `mail_pw` set: all as POP3 3.2 and 6.3.
- Scanner reports with the rule of POP3 3.2 point 6 (KOORDINATION>BBS-138), for the address, at most one per
  connection, `login_fail` always besides:
  - `AUTHINFO USER` with no valid call → `decode_error` `reason='bad_user'`;
  - every end without a login after a valid `AUTHINFO USER` (with or without `PASS`) → `decode_error`
    `reason='no_pass'`; without one → `tcp_connect` `reason='no_login'`;
  - ends by the server itself (shutdown, ban, revocation) and a foreign first line → none.
- The login phase lasts at most `AUTH_MAX` = max(5 min, `idle_auth`) from the connect (`idle_auth` may be up
  to 600 s), also when lines keep coming; `STARTTLS` does not restart it (as POP3).
- There is **no maildrop lock**: several sessions of one call at a time are fine (reading changes nothing),
  but at most **`max_conn_call`** (default 3) per call (280 S5): a stolen mail password could otherwise hold all
  `max_conn` sessions from 8 addresses and keep everybody else out. One more login of that call →
  the answer `400 too many sessions for this call` after the successful password check, and close (it
  tells nothing to a stranger, as `[IN-USE]` of POP3); no login_fail.

### 3.3 Groups = rubrics

- A group is a rubric (`to_call` of the bulletin rows) with at least one visible article. Visible = `typ='B'`
  and a flag other than `DL` (trash) and `H` (held) – the set the BOX and the message center show
  (`IN_HIDDEN`).
- Name: `<prefix>.<rubric in lower case>`, prefix from the config (default `bbs`, letters/digits only, 1–16
  chars): rubric `AMSAT` → `bbs.amsat`. A rubric is `[A-Z0-9]{1,8}` in the box (the web pattern), so the name
  is always a valid RFC 3977 group name; a stored rubric outside this pattern is not offered (counted in the
  server state, logged once with the rubrics, at most 5, as `repr()` and cut to 12 characters, R68).
- **Short name (R68, live case):** `GROUP` and `LISTGROUP` also take the rubric alone, without a dot and in any
  case (`GROUP AFU`, `GROUP afu`): readers subscribed by hand with the rubric names of the box. The answer names
  the group as listed: `211 3 1 3 bbs.afu` (RFC 3977 6.1.1: the response gives the name of the selected group).
  A name with a dot is only the full name. The search ignores the case (`GROUP BBS.AFU` too).
- **Case of the rubric (R68, user decision):** config `group_case`, `lower` by default (`bbs.afu`, as up to R67)
  or `upper` (`bbs.AFU`, the rubric as the box writes it); the prefix stays lower case. Every place that names
  a group follows it (lists, 211, `Newsgroups:`, `Xref:`). The search stays case-blind, so a subscription of
  before a switch goes on reading. Thunderbird (checked in its NNTP client, 153 ESR) keeps its subscriptions
  as exact names and does not take the name of the 211 answer: after a switch the old folders go on working,
  and the subscribe list shows the new names as further groups. Subscribing both gives every article twice
  with two read states; the GUI field says so (tooltip). `LIST ACTIVE <wildmat>` matches the name as listed,
  case-sensitive as RFC 3977 4. The lists (`LIST ACTIVE`, `LIST NEWSGROUPS`, `NEWGROUPS`) and the
  headers (`Newsgroups:`, `Xref:`) always give the full name, so a new subscription gets it. The server never
  gives the short form itself; a reader has it only from its user.
- The distributor (`to_bbs`) is not part of the name: a reader sees `bbs.amsat` once, not once per
  `WW`/`EU`/`DL` (decided, 12.2).
- Rubrics in the config list `hide_rubrics` (default empty) are never offered, e.g. a local sysop rubric. Local
  rubrics of the box (`local_theme`) are offered like the others: they are bulletins of this box.
- **Rights per rubric** (280 S3): the BOX has no rubric with access rights (no sysop or locked rubrics per
  user in R57); every user who may read bulletins sees all rubrics. So the shared group cache holds the one
  list for everybody. If the BOX ever gets such rights, NNTP applies the same check per call: the cache then
  holds only the unfiltered list and every session filters it.
- `LIST ACTIVE [wildmat]` → `bbs.amsat <high> <low> n` (status `n` = no posting, `y` while the session may post,
  R70); `LIST NEWSGROUPS` → the
  group and a fixed description `Rubrik AMSAT (PoPT BBS MD1BOX)`; `NEWGROUPS <date> <time>` → groups whose
  oldest visible article came after that time. At most **500** groups (the web limit), the rest left out and
  logged once.
- The group list is read at most once per **60 s** per server (a short cache shared by the sessions), so many
  readers do not run the `GROUP BY` again and again; the forward keeps the DB lock free.

### 3.3a Groups = bulletin themes (PRIO 163)

With themes set up (`bl_themes`, `bbs_themes.md`; an Assignment of the box through `BBS.get_themes`, rebuilt when
the themes or `local_theme` change):

- **One group per theme** with at least one visible article: `<prefix>.<theme id>` (`bbs.sat`; `group_case
  upper` → `bbs.SAT`). It holds the offered rubrics the theme takes (the first theme that matches, `bbs_themes.md`
  2); a rubric no theme takes is in the group of the **default theme**. A theme without articles is no group.
  The short form takes the theme id (`GROUP SAT`).
- **`hide_rubrics` and the name check come first** (SECURITY>BBS-101 MUSS 2): a hidden rubric is in no theme
  group - not in its count, low/high, `LISTGROUP`, `OVER`/`HDR`, `ARTICLE`, not in `LIST NEWSGROUPS`, no alias.
- **Queries:** a theme group is the tuple of its rubrics as the group list found them (at most 500): `to_call IN
  (...)` with bound values, never `LIKE` per pattern (`sql_db/db_bbs_nntp.py`). A rubric that appears after the
  list was read is in its group with the next read (60 s, as a new group today); changed themes are read at once.
- **Article numbers** stay the `MSGID` (3.4): a theme group is the union of its rubrics with gaps. A rubric that
  moves to another theme takes its numbers along; no number is ever in two groups at once.
- **`LIST NEWSGROUPS`** → `bbs.sat<TAB>Satellit: AMSAT KEPS SATNEWS (PoPT BBS MD1BOX)`: the label (the sysop's or
  the factory name in the language of the program; printable, one line, 24 characters) and the rubrics up to 200
  characters (`...` after). The name and the description come only from checked values (MUSS 1).
- **`Xref` / `Newsgroups`** of an article name its theme group, whichever group it was read in.
- **Old rubric groups as aliases** (switch `rubric_alias`, default on, KOORDINATION>BBS-212): `GROUP` /
  `LISTGROUP` / `POST` still take `bbs.<rubric>` and the short form `<RUBRIC>`; the answer names the alias and it
  holds only that rubric. Aliases are **never listed** (`LIST ACTIVE`, `LIST NEWSGROUPS`, `NEWGROUPS`), so new
  readers see the themes; their articles carry the theme group in `Newsgroups`/`Xref`. A theme of the same name
  wins (theme `DX` and rubric `DX`: `GROUP bbs.dx` is the theme). Switch off: `411`. A hidden rubric: `411`.
- Without themes (an old box, `bl_themes` missing) everything stays as in 3.3, only `Keywords` is new.
- Themes not readable (an error of the box): the groups are the rubrics, a throttled warning.

### 3.4 Article numbers

- Article number = **`MSGID`** of the row in `pms_in_msg`. It is unique in the box, rises with every new mail
  and never changes or comes back, so a newsrc stays valid across sessions, restarts and expiry. Gaps (other
  rubrics, PNs, trash) are allowed by RFC 3977 6.1.1.
- `GROUP g` → `211 count low high g` with count/low/high of the visible articles of that rubric at this moment
  (no snapshot; RFC 3977 allows the numbers to move). Empty group (all expired): `211 0 high+1 high g`.
- `LISTGROUP [g [range]]`, `NEXT`, `LAST`, `ARTICLE/HEAD/BODY/STAT [n|<msgid>]`, `OVER [range|<msgid>]`
  (`XOVER` the same), `HDR field [range|<msgid>]` as RFC 3977, with the current article pointer per session.
  `XHDR field [range|<msgid>]` (RFC 2980 2.6; nntplib, slrn and tin use it) is `HDR` with the answer code `221`
  instead of `225`; same fields, same limits, same errors. Not in `CAPABILITIES` (RFC 3977 lists only `HDR`).
- An article that is trashed, held or expired between `GROUP` and `ARTICLE` → `423 no article with that number`
  (by number) or `430 no article with that message-id`. Never an error of the session.
- A `<msgid>` lookup finds only visible bulletins; a PN BID gives `430`, as if it did not exist (no leak that a
  PN with that BID is in the box).

### 3.5 Reading changes nothing

- No command of the NNTP server writes to the BBS: no `new=0` (that flag is box-wide), no marks, no trash, no
  lifetime change. The read state is the newsrc of the reader.
- The expiry of the BBS (`del_old`, lifetimes per rubric) is the expiry of the news server; there is no own one.

### 3.6 Overview

`LIST OVERVIEW.FMT`:

```
Subject:
From:
Date:
Message-ID:
References:
:bytes
:lines
Xref:full
```

- `References` is always empty (bulletins have no thread headers; a `RE:` subject is not guessed into a thread).
- `Xref` is `<own call> bbs.amsat:4711` (with themes the theme group, `bbs.sat:4711`, 3.3a).
- With themes the `Subject` field has the `[RUBRIC] ` prefix as the article (switch `subject_rubric`).
- Every value in an overview line loses TAB, CR and LF (RFC 3977 8.3.2) – after the control-character rule.
- One `OVER`/`XOVER`/`HDR`/`LISTGROUP` answer gives at most **`max_over`** lines (default 1000); a larger range
  is cut at its start (the newest kept) and the reader asks again.
- **No rendering for the overview** (280 N2): `OVER`/`XOVER` and `HDR` never render an article. The fields come
  from the row: Subject/From/Date/Message-ID as the renderer would write them (the same header functions, only
  the head), `:bytes` from the stored size of the row (`size`, the text as received, attachments not
  decoded), `:lines` from the line count of the stored text. RFC 3977 8.5 lets `:bytes`/`:lines` be an
  estimate; the exact value comes with `ARTICLE`. So one `OVER 1-` costs one DB page, no attachment is read
  from disk.
- `HDR` works only for the fields of `OVERVIEW.FMT` (and `:bytes`, `:lines`); any other field →
  `503 header not in the overview` (RFC 3977 8.5 allows it), so `HDR` never renders a body either.
- **Render budget** (280 N2): `ARTICLE`/`BODY` (and `HEAD` with attachments) render; each session may render at
  most **`render_budget`** (default 32 MiB) per minute. Above it the next such command gets `403 temporarily
  unavailable, try again later` (not counted as an error, no event); the budget fills again with the minute.
  The budget is charged after rendering (the size is known only then), so one article may overshoot it by at
  most `max_size`; this is intended (SECURITY-292 K2): the next rendering command is refused.
  One rendered article is cached for its next command in the session (`HEAD` then `BODY`).

## 4. States

```
            connect
               │ (IP banned → close without greeting)
               ▼
      ┌──── NOT AUTHENTICATED ────┐  AUTHINFO USER/PASS ok
      │  CAPABILITIES MODE READER │ ─────────────────────────► AUTHENTICATED
      │  STARTTLS AUTHINFO DATE   │                            LIST GROUP LISTGROUP NEXT LAST
      │  HELP QUIT                │                            ARTICLE HEAD BODY STAT OVER XOVER HDR
      └────────────┬──────────────┘                            NEWGROUPS DATE HELP CAPABILITIES QUIT
                   │ QUIT / 3 failed logins / deadline / timeout          │ QUIT / timeout / revocation
                   ▼                                                      ▼
                 closed ◄─────────────────────────────────────────────── closed
```

- `STARTTLS` only before `AUTHINFO`; after it the state is NOT AUTHENTICATED again, input buffered before the
  handshake is dropped (command injection, CVE-2011-0411 class), a second `STARTTLS` → `502`.
- Unknown command → `500`; wrong syntax → `501`; not in this state → `480` (before login) or `502`. The error
  count of POP3 3.4 holds (BBS-137): 5 errors end the session; before the login only the successful login resets
  the count, after it every `2xx`/`3xx` answer does. Before the login `CAPABILITIES`, `MODE READER`, `DATE`,
  `HELP`, `STARTTLS` and `381` to `AUTHINFO USER` do not count and do not reset (280 K3).

## 5. Errors, edge cases, limits

| Item | Default | Range | Effect |
|---|---|---|---|
| idle timeout before login | 180 s | 180–600 | RFC 3977 3.1: at least 3 min; close, report by 3.2 |
| login phase in all | 5 min (at least the idle timeout) | – | from the connect, `AUTH_MAX`; close, report by 3.2 |
| idle timeout after login | 600 s | 180–1800 | close |
| max session length | 2 h | – | close (`400 session too long`) |
| waiting for the TLS handshake | 20 s | – | `TLS_WAIT_MAX`, the limits above hold too; close without a plain answer |
| connections total | 8 | 1–64 | above: `400 too many connections` and close |
| connections per IP | 3 | 1–16 | same |
| sessions per call | 3 | 1–8 | `max_conn_call`, 3.2 (280 S5) |
| render budget per session | 32 MiB per minute | 4–256 MiB | `render_budget`, 3.6 (280 N2) |
| `<msgid>` argument | 250 bytes | – | RFC 3977 3.6: printable ASCII, `<` … `>`, no `>` inside; else `501` (280 S2) |
| groups offered | 500 | – | 3.3 |
| lines per OVER/HDR/LISTGROUP | 1000 | 100–10000 | `max_over`, 3.6 |
| size of one rendered article | 2 MiB | 64 KiB–16 MiB | as POP3 (`max_size`): attachments left out with a note |
| wildmat | 64 chars, 8 `*`, 8 list items | – | more → `501`; 6.3 (280 S1) |
| output buffer per session | 256 KiB | – | the server stops reading commands until the client takes the data |
| command line | 512 bytes | – | 2.2 |

- DB off: greeting still `201`; after the login every group/article command answers `403 archive not
  available` (not counted as an error of the client).
- BBS off: the server does not start; the setup shows why.
- Every exception in a session ends only this session, with one ERROR log line (throttled).
- Shutdown: `400 server shutting down` to every session, then close; the listener stops before the BBS DB
  closes (as POP3).

## 6. Security

The NNTP server is a service of the PoPT security system exactly like POP3 (POP3 section 6, user decision for
the mail servers in KOORDINATION>BBS-120). Everything there holds with the service key **`nntp`**; this section
names only what is NNTP-own or what DEV-Security must check again.

### 6.1 Service, group and brake

- Service key **`nntp`** (already in `TCP_SERVICES`, and in `KNOWN_SERVICES` since R57), group **`mail`** in
  the security window; `register_service('nntp', proto='tcp', port_id=-1, local=(bind, port))` when the
  listener opens, `unregister_service` when it closes or moves.
- Login brake per call shared over **`mail`** with POP3 (one mail password, one counter per call: the login
  guard maps `nntp` to `mail`, 6.13 of POP3); waits per address per service (`login_wait_ip('nntp', ip)`).
  Reports only under `nntp`, never `report('mail', …)`.
- Rule `login_fail` per_service default ban **3 / 3600 s** for `nntp` (already agreed for the three servers).

### 6.2 Per connection

The POP3 sequence 6.2 unchanged: `accept` before the greeting, own limits, `check_data('nntp', ip, first,
expect='text')` once on the first line, `count`, `allow`/`allow_tx` before every send and after every receive
(a ban during a session ends it). **The first line given to `check_data`** (280 S4): if it starts with
`AUTHINFO PASS` (a client that pipelines wrongly), only the keywords `AUTHINFO PASS` go to `check_data`,
never the password (`check_data` may write samples into the event). The same must hold for POP3 (`PASS` as
the first line; today POP3 gives the whole line – a POP3 finding, reported with BBS-140).
Events: `tcp_connect`, `protocol_probe`, `flood`, `not_whitelisted`,
`login_fail`, `login_ok`, `decode_error` – no new kinds.

### 6.3 What NNTP adds

- **Read amplification** (280 N1/N2): one short command (`OVER 1-`, `LIST ACTIVE`) can produce a large answer.
  The rule `flood` of the security system measures only **received** packets per address, so it never sees
  this; the protection comes from the server's own limits alone: `max_over` and no rendering in the overview
  (3.6), the render budget (3.6), the group cache (3.3), the output buffer stop and the limits per address
  and per call (5).
- **Counting** (280 N1/N3): `sec.count('nntp', ip, rx=…)` once per **received block** (one socket read, as
  POP3), not per line, and `tx=…` once per **send block** (one buffer handed to the socket), not per line – for
  the traffic statistics. No own `per_service` value for `flood` (answer to question 6): a reader's receive
  side is small, the default 50 pps / 10 s holds. After the integration test with Thunderbird, slrn and Pan
  (Pan pipelines `ARTICLE`) it is measured once; only if a real reader sends more than 20 pps, DEV-Security
  sets a value.
- **Wildmat** (280 S1): only `*`, `?`, `,` (list) and `!` (negation) of RFC 3977 4 are special; `[` and `\`
  are ordinary characters (nothing of `fnmatch`). Matched by an own matcher without recursion and without `re`
  (two pointers with one fall-back point), with the limits of section 5; against at most 500 groups the work
  is bounded. Test with `*a*a*a*a*a*a*a*b` against a long name within a time limit.
- **Message-IDs** (280 S2): checked by 5 before any lookup; the BID is taken out of `<BID@host>` and searched
  only as a bound parameter (`BID = %s`, never `LIKE`).
- **No enumeration of PNs:** `<msgid>` lookups and `HDR`/`OVER` never touch `typ='P'` rows (the query has
  `typ='B'` in its WHERE clause, as the web rule that a PN is selected only with the base call).
- **Who reads what** is no public information: no command before the login lists groups (3.1).
- **Posting:** off by default (`POST` → `440 posting not permitted`, not counted as an error); with `allow_post`
  as section 10 (R70); a client that tries
  `IHAVE`, `TAKETHIS`, `CHECK`, `MODE STREAM` gets `500`, counted as an error (a feed bot, no reader).

### 6.4 Hints in the security window

The checks of POP3 6.6 with the object `nntp`: `mail_plain`, `mail_open`, `mail_key_mode`, `mail_no_rule` –
same texts, same one-click fix for the key mode. No new check kinds.

### 6.5 Audit

As POP3 6.8 with `sec.audit('nntp', …)`: `allow_plain`, `cfg_set` (names of the keys only). There is no
`dele`/`untrash` (reading changes nothing). `mail_access`/`mail_pw` are audited once by the UserDB (shared).

### 6.6 Rights

- Access: the UserDB field **`mail_access`** of POP3 – one switch and one password for POP3 and NNTP (decided,
  12.3); no anonymous reading, also not from localhost (12.4).
- A call with a BBS ban, a security lock, an entry of the global block list or `bbs_locked` never logs in, and a
  running session ends within 30 s (the recheck of POP3 K2) or at once when the UserDB hook `on_revoked`
  fires (6.16 of POP3). The hooks of K2 for bans are built: `notify_blocked` (`UserDB/mail_access.py`) is
  called by the User-DB rights tab (`UserDB/userdb_ui_port.py`) and for the rights block list
  (`core/block_notify.py`, CORE-105); they end NNTP sessions the same way as POP3 ones.
- The own station calls log in like everybody else (no trusted path from localhost).

### 6.7 Plain text, TLS, local-only, without security

As POP3 6.11, 6.12 and 6.15, for the `nntp` block of the config:
- TLS only after `STARTTLS`; a key file of another owner or readable by others switches it off (`tls_problem`);
- plain `AUTHINFO` only from local addresses unless `allow_plain`, then a WARNING per start and the hint. On a
  loopback bind (`127.0.0.1`, `::1`) only this computer reaches the server and its logins are allowed anyway:
  then one INFO line instead, without "from every address" (R68, POP3 and NNTP);
- `on`, `port`, `bind`, `tls_cert`, `tls_key`, `allow_plain` are local fields (refused in PRP `SET_CONFIG`,
  remote `cfg.set`, imports without `--local`); the export must leave `nntp` bind and the TLS paths out as it
  does for `pop3` (`cfg_transfer.NOT_EXPORTED_PATHS`, CONFIG F1: three more entries, DEV-Config);
- changing them only at the device: console (`MAILSRV NNTP …`) or local GUI, never over radio, AXIP, NET/ROM or
  Telnet (M1 of POP3);
- without a running security system the own `FailLock` and the 1 s delay; fail closed on every path.

### 6.8 Never over radio, never to the Internet

- NNTP runs only over TCP on the host. Reading bulletins on radio stays the BOX.
- The read-only server sends nothing anywhere (B19). With posting (section 10) a text from a TCP client would go
  out on radio under the user's call: that is the reason why posting is a question for the coordination.

## 7. Versions and backward compatibility

- Version 1 as above; `CAPABILITIES` lists what is there, so later extensions (posting, `NEWNEWS`, implicit TLS,
  `AUTHINFO SASL PLAIN`) are a line each and old readers keep working.
- Article numbers are `MSGID`: a later version must keep them (a newsrc with other numbers would show everything
  as new). A DB export/import that renumbers `MSGID` invalidates newsrc files; the manual says so.
- No new UserDB field in version 1 (it uses `mail_access`, `mail_pw`).

## 8. Compatibility with FBB, TNN, BPQ, OpenBCM

- TNN and FBB (Linux) have no NNTP. OpenBCM has an NNTP server (rubric = group, read and post); BPQ32 has one
  too. PoPT follows the idea, not their quirks: plain RFC 3977.
- Interop tests only with standard readers (section 11), not with other boxes.

## 9. Configuration

- In `POPT_CFG` area `bbs_mail_servers` (a local area since R57), a second block next to `pop3`:

```
nntp = {
    'on':           False,          # I2: off by default
    'bind':         '127.0.0.1',
    'port':         0,              # 0 = not set; the setup proposes a free one
    'tls_cert':     '', 'tls_key': '',
    'allow_plain':  False,
    'group_prefix': 'bbs',          # bbs.<rubric>
    'group_case':   'lower',        # 'lower' bbs.afu, 'upper' bbs.AFU (R68)
    'hide_rubrics': [],             # never offered
    'rubric_alias':   True,         # PRIO 163: with themes, old groups bbs.<rubric> stay readable (3.3a)
    'subject_rubric': True,         # PRIO 163: with themes, '[RUBRIC] ' before the subject
    'max_conn':     8, 'max_conn_ip': 3, 'max_conn_call': 3, 'max_over': 1000,
    'max_size':     2 * 1024 * 1024, 'render_budget': 32 * 1024 * 1024,
    'idle_auth':    180, 'idle_trans': 600,
}
```

- Checks in `cfg/mail_srv_cfg.py` (`check_nntp`, as `check_pop3`): ports 1024–65535 and not the POP3 port when
  both bind the same address, prefix `[a-z0-9]{1,16}`, rubric list words of the rubric pattern.
- **GUI:** the tab "Mail-Server" gets a second section "NNTP (Bulletins)" under POP3 (the user list stays one, it
  is the mail access of all servers; since R70 in the tab "Mail-Zugang", N179; the NNTP section has the switch
  "allow posting", 10); no sub-tab, no scroll bar; fit test in the
  real window (BBS-134 test). Since R79 (audit R78 A9) `max_size` (kB) and `render_budget` (MB) are in the form too, as the 4th row left. OK / Save
  send one `bbs.mailsrv_apply` per changed server.
- **Console:** `MAILSRV NNTP ON|OFF`, `MAILSRV NNTP PORT <n>`, `MAILSRV NNTP BIND <addr>` – only on the ways
  `local` and `gui` (M1); `MAILSRV` shows both servers.
- Changes take effect without a restart, as POP3.

## 10. Posting – built in R70 behind `allow_post` (N176)

Not part of version 1 (user decision N164: read only); built in R70 after the user's release N176 (both ways for
bulletins: a mail to `RUBRIC@DIST` over SMTP, a reply in a newsgroup over `POST`), behind the switch
`nntp.allow_post` (default off, a local field: an import never opens it). The points below are the rules; how
they are built:

- `POST` → `340`, the article up to `.` alone (dot unstuffed; an article line may have 998 bytes, a command
  keeps 512), then `240 article received` or `441 posting failed: <reason>`. Before the login `480`; switch off or
  no acceptance `440 posting not permitted`; from outside without TLS `440 posting only with TLS or from this
  computer` (also with `allow_plain`); without `SB` `440 posting not permitted for this call` and the event
  `cmd_denied` (reason `right`). `440` is not counted, `441` counts as an error.
- The article goes through `mail_submit` as an SMTP mail: the raw limits before the parser (`max_size` of NNTP),
  only `text/plain` (HTML only or an attachment → `441`), subject and text by the box, the sender is the login
  call, `From`, `Sender`, `Path`, `Message-ID`, `References` and the rest of the client's head are not taken.
- The group: `Newsgroups` names exactly one offered group (also the short form without the prefix, 3.3); more
  than one, a hidden one or an unknown one → `441` and `cmd_denied` (reason `group`). The rubric is the group's
  rubric as it is - never the rule of the BOX `S` (a rubric that looks like a call, `7PLUS`, stays a bulletin).
- The distributor (R74, user bug: a reply took the first entry of the list, not the distributor of the article
  it answers): in this order
  1. a `Distribution` header;
  2. else the distributor (`to_bbs`, first label) of the answered article of the own box: `In-Reply-To`, then
     `References` from the last (the direct parent) back, at most 10 message-ids (`mail_submit.article_refs`);
     only own message-ids (`<BID@OWN.popt.invalid>`) of an offered article count (`Newsfeed.dist_of`; a hidden
     rubric or a foreign id does not);
  3. else the first entry of the list: `web_bl_dist` (the sysop's order), then `local_dist`.
  Only distributors of the list are taken (KOORDINATION decision A, R75: `web_bl_dist` ∪ `local_dist`, the local
  distributors stay in the box; no setting of its own): another one → `441 posting failed: distributor NA not
  allowed for bulletins (Settings > BBS > General > Bulletin distributors for the web and mail clients)`, the list
  empty → `441 ... the sysop list is empty (...)` (no bulletins from outside). The refusal names the place in the GUI
  (`mail_submit.DIST_PATH`), the text of a `441` up to 200 characters.
  The own box call (`user`, without SSID) is a distributor too, like SMTP rule 3 (`bbs_smtp.md`): an SMTP
  `ALL@<own box>` is a bulletin of the own box, and a reply to it from a news client names that call (R75, TW-R75-1);
  only while the list is not empty. Another box call stays refused.
- **Into a theme group** (PRIO 163, 3.3a) the rubric is found in this order:
  1. the one word of a `Keywords` header (split at commas and blanks, 20 words at most) that is a rubric of this
     group - also a new rubric the theme takes by a prefix (`SAT*` → `SATNEU`); two such words → `441 posting
     failed: more than one rubric of bbs.sat in Keywords (...)`;
  2. else the rubric of the answered article (`In-Reply-To` / `References` as for the distributor), if it is in
     this group;
  3. else the exact rubric of the theme if it has **exactly one** (theme `DX` with the entries `DX`, `DX*`);
  4. else `441 posting failed: no rubric: name one in a Keywords header (Keywords: <RUBRIC>), here: ...` -
     a theme of several exact rubrics, only patterns, or the default theme. Decided after SECURITY>BBS-101 KANN:
     a bulletin in a wrong rubric goes to every partner and cannot be taken back.
  A hidden rubric is never taken (MUSS 2), neither from `Keywords` nor from a reply nor as the one exact rubric.
  A word of another theme counts as no rubric. With `subject_rubric` a leading `[RUBRIC] ` of the chosen rubric
  leaves the subject (also after `Re: `). Into an alias group the rubric is the alias, as before.
- The day limit is that of SMTP (`smtp.day_bl`, read live, 0 = unlimited) on one day counter for SMTP and
  `POST` (`bbs_smtp.md` 6); the audit `post` names call, group, recipient and size, never subject or text.

The rules:

1. `POST` only after login, only with TLS or from a local address (the text goes on air under the call).
2. `From` is set by the server to the logged-in call; the client's `From`, `Sender`, `Path`, `Message-ID`,
   `Approved`, `Control`, `Supersedes` are ignored; `Newsgroups` names exactly one offered group (no crosspost,
   no new group).
3. The distributor from a `Distribution` header in a fixed list of the box (e.g. the BOX `SB` choices), else the
   default of the box; address check by `bbs_submit.check_address('B', rubric, dist, …)`.
4. Text by `bbs_submit.check_text(subject, body, max_bytes=32768)` (the web limit): subject 79 chars, no
   end-of-mail mark, plain text only; MIME parts other than one `text/plain` refused (`441`), charset to the
   radio charset of the box.
5. One way into the box: `BBS.submit_user_msg` (as the BOX `SB` and the webmail), BID by the box, forward by the
   normal rules; never a second write path.
6. Limits per call and day (default 5 bulletins), audit `post` (call, group, size – no text), security event
   on a refused post.
7. The same rights as `SB` at the BOX (a guest or a call with `mail_access` off never posts).

## 11. Tests for DEV-Testwache (built, see the Tests row)

Unit (no socket, `NntpSession` with a fake newsfeed):

1. Greeting `201`; `CAPABILITIES` before and after login, with and without TLS configured; no `AUTHINFO` when
   plain is not allowed; no `STARTTLS`/`AUTHINFO` after them.
2. Before login only the commands of 3.1 work, all others `480`.
3. AUTHINFO success; wrong password; unknown call; `mail_access` off; no `mail_pw` – all `481`, same text,
   nearly the same time (dummy hash); `PASS` before `USER` `482`; plain from a non-local address `483`.
4. Waits per call (shared `mail` with POP3) and per address (`nntp`): password not checked during a wait;
   3 failures end the session; the 1 s delay of every `AUTHINFO PASS` answer (fake timer).
5. Scanner reports by POP3 3.2 point 6 (BBS-138): bad user, no_pass after `AUTHINFO USER`, no_login without,
   one per connection, `login_fail` besides, none on shutdown/ban/revocation; `AUTH_MAX` from the connect,
   `STARTTLS` does not restart it; `TLS_WAIT_MAX`.
6. Error count: before login only the login resets it, after it every `2xx`/`3xx` (BBS-137).
7. Groups: only rubrics with visible bulletins (`DL`, `H` out, PNs never), `hide_rubrics`, prefix, lower case,
   a rubric outside `[A-Z0-9]{1,8}` left out; at most 500.
8. Article numbers = `MSGID`, stable over two sessions and a restart; `GROUP` count/low/high; empty group.
9. `ARTICLE/HEAD/BODY/STAT` by number and by message-id; trashed in between → `423`/`430`; a PN BID → `430`.
10. Rendering: the POP3 rendering tests (dot-stuffing, CRLF, flowed 79, charsets, RFC 2047, attachments,
    header injection, file names) once through `ARTICLE`; `Newsgroups`, `Path`, `Distribution`, `Xref`.
11. `OVER`/`XOVER`/`HDR`: fields of `OVERVIEW.FMT`, no TAB/CR/LF in a value, `:bytes`/`:lines` from the row,
    `max_over` cut; `HDR` of another field → `503`. **Gegenprobe (N2):** `OVER 1-` over 1000 articles with a
    7plus attachment each calls the renderer never and reads no attachment file (mock), within a time limit.
12. Wildmat: `bbs.*`, `bbs.*,!bbs.test*` (all but the test groups; RFC 3977 4.2: the right-most matching item
    decides, so `!bbs.test*,bbs.*` gives all groups), `[` and `\` literal, a pathological pattern within a time limit, too
    long, more than 8 `*` or list items → `501`.
12a. Render budget: `ARTICLE` until the budget is used → `403`, not an error; one minute later it works again
    (fake clock).
12b. `<msgid>` of 251 bytes, with a control character or a `>` inside → `501`; `%` and `_` in a BID are
    searched literally (no LIKE).
12c. Sessions per call: the 4th login of one call (from four addresses) → `400`, the other three keep running,
    no login_fail.
12d. A first line `AUTHINFO PASS geheim-beispiel` → `check_data` gets `AUTHINFO PASS` only (mock args).
13. Reading changes nothing: after `ARTICLE` of every article the DB rows (new, flag, marks) are unchanged.
14. `POST` → `440`, not an error (switch off); `IHAVE`/`MODE STREAM` → `500`, counted. With `allow_post`: the
    cases of `tests/test_bbs_nntp_post_r70.py` (R70).
15. Line limits: 513-byte line, bare CR, non-ASCII in a command, three long lines.
16. `STARTTLS`: pipelined input after it dropped (injection test); second `STARTTLS` `502`.
17. Logs: no password, no `AUTHINFO PASS` line, no hash.
18. DB off: `403`, no exception; exception in the newsfeed ends only the session.

Security system (fake with the real API names, then once with the real engine):

19. `register_service('nntp', …)`, line in group `mail`; `accept` false → no greeting; `check_data` once, an
    HTTP first line closes; a ban during a session ends it.
20. Setup checks with object `nntp`; audit `cfg_set`, `allow_plain`, also with the security system off.
21. Fail closed with a raising stub for accept, check_data, allow, allow_tx, login_wait, login_wait_ip, the
    UserDB, verify_password.
22. Revocation: `mail_access` off ends a running NNTP and POP3 session of the call; with the ban hooks of K2
    (DEV-UserDB/Core) also a ban.
23. Local-only and M1: `MAILSRV NNTP ON` refused over radio/AXIP/NET/ROM/Telnet; PRP `SET_CONFIG` refused.

Integration (real socket on 127.0.0.1, port 10093+n, in a test copy, free ports from the Testwache pool):

24. `nntplib` is gone in Python 3.13: an own small client in the test (socket + lines) for login, `LIST`,
    `GROUP`, `OVER`, `ARTICLE`, `QUIT`; on 3.8–3.12 additionally `nntplib`.
25. Connection limits, idle timeout (shortened), shutdown order, config change at runtime (port, on → off),
    POP3 and NNTP at the same time.
26. TLS with a test certificate made in the test: `STARTTLS`, then `CAPABILITIES`, then `AUTHINFO`.

Manual (TestBBS, local machine only): Thunderbird and slrn against 127.0.0.1:10095 – subscribe, read, mark read
in the reader, restart PoPT, the newsrc still fits.

## 12. Questions of the review

1. **Decided by the user (N164, BBS-141):** version 1 is read only; posting later after its own review
   (section 10, 13.1).
2. **Decided (BBS-139):** one group per rubric, `bbs.amsat`; the distributor only in the headers.
3. **Decided (BBS-139):** one switch: `mail_access` holds for POP3 and NNTP, one mail password; no new UserDB
   field.
4. **Decided (BBS-139):** no anonymous reading, also not from localhost.
5. **Decided (BBS-139):** no `NEWNEWS` in version 1 (readers use `GROUP` + `OVER`).
6. **Answered by DEV-Security (280 N3):** no own `per_service` value for `flood`; rx per receive block as POP3;
   one measurement with real readers after the integration test (6.3).

## 13. KANN points of the security review (decided at the build, BBS-140)

1. **K1 posting:** DEV-Security clearly for (a) read only. If posting comes later: only with TLS or from a local
   address, never through `allow_plain`; a review of its own.
2. **K2 help text:** with NNTP the switch `mail_access` also allows the bulletins; the GUI text of the switch and
   the help say "Mail-Zugang (POP3 und NNTP)".
3. **K3 error count before the login:** the commands that neither count nor reset are named in 4; `AUTH_MAX`
   = max(5 min, `idle_auth`) in 3.2 – both already written into this spec.
4. **K4 bans end NNTP sessions:** the ban hooks of POP3 K2 end NNTP sessions too; test 22 includes a ban.
