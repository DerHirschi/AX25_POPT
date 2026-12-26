# PoPT mail footer (PRIO 90)

| | |
|---|---|
| Status | **built in R64** (PRIO 90: build, strip, parse, config, hint store; every path of 3.1, reader 3.4, quote; SECURITY>KOORDINATION-329 worked in); R65: footer group in the BBS settings, a forwarded mail drops the old block. User decisions E1–E9 given 2026-12-25 (E4, E5, E7, E8 "for now", keep them easy to change); decisions E10–E13 of KOORDINATION (R64, 2026-12-25). Security reading: DEV-Security (pre-verdict SECURITY>KOORDINATION-317 is worked in) |
| Version | footer format version 1 (`v=1`) – document 2026-12-25, code base R63 (`integration/2026-12-25-r63`, VER 2.127.80); R64 addendum on `feature/bbs-r64-footer` (df74d4198) |
| Owner | DEV-BBS (mail paths, reader), DEV-GUI (quote, preview in the message center), DEV-Config (key `pms_footer`), DEV-UserDB (hint field) |
| Code | `bbs/bbs_mail_footer.py` (`add_footer`, `strip_footer`, `parse_footer`, `check_extra`, `build_block`, `wanted`, `has_7plus_code`; no Tk, no DB, no network), `bbs/bbs_footer_out.py` (`with_footer`, `features`, `cs_digit`, `config`: the station side of `add_footer`), `cfg/pms_footer_cfg.py` (config), `UserDB/userdb_mail_hint.py` (`store_mail_hint`, `mail_hint_of`); sender `BBS.new_own_msg` and reader `BBS.note_rx_footer` in `bbs/bbs_main.py`, message center send in `bbs/bbs_ui_port_msg.py` (`_msg_save`), quote in `gui/msgcenter/compose_model.py`; test interface in `bbs_mail_fusszeile_testschnittstelle.md` (9.3) |
| Layer | text at the end of the body of a BBS mail (PN or bulletin), as stored and forwarded. No own frame, no own PID |
| Tests | `tests/test_proto_bbs_mail_footer.py` (DEV-Testwache, section 9.2), `tests/test_proto_bbs_mail_footer_r64.py`, `tests/test_bbs_mail_footer_r64.py`, `tests/test_bbs_mail_footer_paths_r64.py`, `tests/test_bbs_mail_footer_cli_r64.py`, `tests/test_cfg_pms_footer_key.py`; settings and GUI: `tests/test_bbs_settings_footer_r65.py`, `tests/test_bbs_settings_footer_save_r65.py`, `tests/test_gui_bbs_footer_dialog_fit.py`, `tests/test_gui_footer_preview_r64.py`, `tests/test_gui_msgcenter_forward_footer_r65.py`; hint view `tests/test_userdb_mail_hint_view.py` |

Placeholders: calls `MD1BBS`, `MD2BBS`, `MD3ABC`; addresses only RFC 5737, ports from 10093.

## Kurzfassung (Deutsch)

Jede PR-Mail, die **an dieser PoPT-Station entsteht**, bekommt beim Absenden am Ende einen kurzen Block:

- eine Trennlinie aus 40 Strichen;
- eine Zeile für Menschen, `** This message is generated with PoPT 2.127.80`;
- eine Zeile für Maschinen, `PoPT: v=1 sw=2.127.80 cs=4 f=7N`.

Ab Werk steht die volle Version darin. Ein Schalter reduziert sie auf die Hauptversion (`2.127`).

Welche Mails ihn bekommen:
- Mit Block: Mails aus GUI, Box-CLI und Webmail, die automatischen Mails der Station und die Import-Datei.
- Ohne Block: Mails, die durchgeleitet, empfangen oder kopiert werden. Die ändert PoPT nie, auch nicht ihre BID.
- Ohne Block: 7PLUS-Teile, Mails mit 7PLUS-Code im Text, die Hinweis-PN nach einem Redirect, Entwürfe und
  Vorlagen.
- Der Block steht nach der Signatur, nie im Editor (dort nur als graue Vorschau), und nie doppelt. Beim Zitieren
  fällt er weg.

Was die Maschinenzeile trägt:
- Version, Zeichensatz der Mail, die gebauten Merkmale 7PLUS (`7`) und FWDNEG (`N`), `a=1` für automatische Mails.
- Was SID und FWDNEG schon sagen, wiederholt sie nicht.
- Nie Adressen, Ports, Pfade, Konfigwerte, Locator oder Nutzerdaten.

Was der Empfänger damit macht:
- PoPT liest nur den Block ganz am Ende einer hier gespeicherten Mail, und nur, wenn die Absender-BBS selbst die
  Mail als authentisierter Forward-Partner direkt gebracht hat. Über mehrere Hops, lokal, per Import oder passiv
  gibt es keinen Hinweis; sonst ließe sich die Quelle fälschen.
- Den Wert legt es als **unbestätigten Hinweis** in den UserDB-Eintrag dieses Partners: ein Feld, der letzte Wert
  gilt. Unbekannte Stationen legt es nicht neu an.
- Gelesen wird der Hinweis nur über `mail_hint_of`; angezeigt als „gesehen in Mail, unbestätigt“ mit Datum.
- Der Hinweis gibt nie Rechte, wählt nie ein Format und speist weder `peer_params` noch die Systemprofil-Erkennung.

Jeder kann den Block fälschen; deshalb ist er nur Hinweis. Fremde Boxen (FBB, OpenBCM, BPQ) zeigen ihn als
normalen Text.

## 1. Purpose

- Tell the reader of a mail, also many hops away and on foreign boxes, that PoPT wrote it, and which version.
- Give other PoPT stations a short machine line:
  - the charset of the text (lost on the way otherwise);
  - two built mail features;
  - whether a program wrote the mail.
- This is not a capability exchange. Forward capabilities stay in the SID (`bbs_forward.md` 2), the forward offer
  in FWDNEG (`bbs_fwdneg.md` 2.4). The footer never repeats them (one truth per fact, see 8.2).
- PoPT-own. No foreign box knows the machine line; for them it is three lines of text.

## 2. Frame format

### 2.1 Block

```
footer  = [ CR ] CR sep CR human CR [ machine CR ] [ extra CR ]
sep     = 40 * "-"
human   = "** This message is generated with PoPT " sw
machine = "PoPT: v=1" SP "sw=" sw SP "cs=" cs [ SP "f=" f ] [ SP "a=1" ]
extra   = sysop text, one line that passes check_extra (6.4)
```

- The block follows the body, after the signature if there is one. Exactly one empty line comes before `sep`: if
  the body already ends with an empty line, no second one is added.
- Line end CR, as in the rest of the body (`bbs_submit.check_text`).
- Characters: ASCII 0x20–0x7E only. Every line has at most 79 characters.
- **Order is fixed:**
  - `sep`, `human`, then `machine` if switched on, then `extra` if set.
  - Inside `machine` the keys come in the order `v sw cs f a`.
- The same `sw` value is in `human` and `machine`.
- **Size:**
  - With the defaults the block is about 120 bytes: `sep` 40, `human` 47, `machine` about 31, each plus CR, and the empty line.
  - At most 300 bytes with `extra`.

**Never mistaken for something else.** No line of the block, and no `extra`:

| has the form | because it is |
|---|---|
| `[…$]` | a BBS SID (`get_station_id_obj`, `bbs_fwd_pw.split_sid_line`) |
| `{…}` | a station ident (`cli_station_ident_login.md` 2.1); a mail goes out over the box CLI to other PoPT stations |
| starts with `R:` | a routing header line |
| starts with `***` | an error or abort line in the forward of FBB, OpenBCM and PoPT; `human` therefore starts with two stars |
| starts with `/` | `/EX` and similar end a mail |
| `--` or `-- ` alone | the signature separator (`compose_model.strip_signature`) |

### 2.2 Machine line, fields

| Key | Value | Must | Meaning |
|---|---|---|---|
| `v` | digits, now `1` | yes, always first | format of the line |
| `sw` | `full_version` on (default): VER of `cfg/constant.py`, e.g. `2.127.80`; off: the first two parts of VER, e.g. `2.127`. Form `[0-9]+(\.[0-9]+){0,3}`, at most 20 characters | yes | version of the software that wrote the mail |
| `cs` | one digit as `STATION_ID_ENCODING`: 0 CP437, 1 ASCII, 3 Latin-1, 4 UTF-8, 5 KOI8-R, 6 KOI8-U | yes | charset in which **this body** was stored |
| `f` | letters of table 2.3, sorted, no separator | no; left out when empty | mail features built into the station |
| `a` | `1` | no; only for an automatic mail (3.1) | the mail was written by a program, not a person |

Reader rules:
- Every key at most once; a line with a key twice is ignored as a whole.
- Values only from `[0-9A-Za-z.]`: no blank, no `=`, no comma.
- An unknown key is skipped; the other keys still count.
- An invalid value makes only its field invalid. Without a valid `v`, `sw` and `cs` the line is ignored.
- A line over 79 characters is ignored.
- A higher `v` is read as far as its keys are known (see 7).

### 2.3 Features `f`

| Letter | Meaning | Why not in the SID |
|---|---|---|
| `7` | PoPT puts 7PLUS parts together into attachments by itself (`bbs/bbs_7plus_rx.py`) | the SID has no 7PLUS flag |
| `N` | FWDNEG protocol 1 is built | the SID says only "PoPTBOX"; whether the station *accepts* a negotiation is on purpose not shown |

- The table is closed. A new letter needs this spec and a DEV-Security review first.
- `f` tells what is **built**, never the state of a switch.
- **Never in `f`:** PRP (remote control) and DIDADIT (file intake). They are attack surface, they do not help the
  reader of a mail, and they stay in `{…}` on direct connections only.

## 3. Procedures

### 3.1 Which mails get the footer (sender)

One function builds and adds the block: `bbs_mail_footer.add_footer(body, kind, typ)`. `kind` is `user` or `auto`;
`typ` is `P` or `B`. The station calls it only through `bbs_footer_out.with_footer` (config, version, charset digit
`cs`, features `f`), after the text check and before the store.

There is **one entry** for the BBS paths: `BBS.new_own_msg(msg_struc, kind, enc)` (`bbs/bbs_main.py`) →
`bbs_footer_out.with_footer` → `add_footer`, then `new_msg`. Every row below goes through it, except the
message center send, which calls `with_footer` itself (it may update an own draft instead of a new row).

| Path (R64) | Place | `kind` |
|---|---|---|
| message center (GUI), send | `bbs_ui_port_msg._msg_save` (`send`) → `with_footer`, then `new_msg` or `update_msg` of the draft | `user` |
| box CLI `SP`, `SB`, `SR` | `cliBOX` → `BBS.submit_prepared` → `new_own_msg` | `user` |
| webmail | `web/api_mail` → `BBS.submit_user_msg` → `submit_prepared` → `new_own_msg` | `user` |
| mail import file | `BBS._mail_import_task` → `new_own_msg` | `user` |
| route audit report to SYSOP | `core/route_audit/sysop_report` → `submit_user_msg(origin='route_audit')` (an origin makes it `auto`) | `auto` |
| sysop notes | `BBS.send_sysop_msg` (and its copy `_sysop_copy`) → `new_own_msg` | `auto` |
| system PN to a user | `BBS.send_user_pn`, `BBS._deliver_local_pn` → `new_own_msg` | `auto` |
| local system bulletins | `BBS._deliver_local_bulletin` → `new_own_msg` | `auto` |
| scheduled mails | `BBS.send_scheduled_mail` → `new_own_msg` | `auto` |

- `bbs_center_write` stores only drafts and templates (`new_msg` / `update_msg`, no footer, 3.2) and the 7PLUS parts
  (`send_7plus` → `bbs_attach.queue` → `new_msg`, no footer, 3.2). It is no row of this table.
- A footer that the store refuses: the mail is stored again without it, one log line (`new_own_msg`, the same
  fallback in `_msg_save`; 5.1).
- **A future mail input:** R63 has no mail input over the network (POP3 and NNTP are read only). If one comes
  (SMTP, NNTP POST), it follows the webmail row: `user`, through `submit_user_msg`.
- **Not in `BBS.new_msg`.** The function `new_msg` also stores copies of received mails (`_cc_msg`, `_redir_msg`).
  The call sits at the places above only.
- **Limits:**
  - The size limits for users (`check_text`, `WEB_MAX_BYTES`) apply to the text **without** the block.
  - The block comes after `check_text`, so the `/EX` and Ctrl-Z check never meets it. It holds neither by itself.
- **BID:** The BID is made later from the BID table (`add_*_to_fwd_by_id`), not from the text. The check sum of the
  binary transfer (B/B1/B2) is computed over the stored text. A block added before the store changes neither.

### 3.2 Which mails never get it

- Mails that pass through this station (forward), and mails received and stored here.
- Copies of foreign mails: CC (`_cc_msg`), mails of the passive forward.
- Redirect (`_check_redir_hbbs`), and the note PN to the sender that its mail was redirected (`_redir_msg`,
  subject `*** Redirected to …`; decision E12). The note is made here, but it is a system answer to a foreign mail,
  like the redirect itself; it is not a row of 3.1, also not of `send_user_pn`.
- Drafts and templates. The block comes at sending; a stored draft stays without it.
- 7PLUS part mails (`bbs_attach`; user decision E3). The covering text of a mail with attachments, if it is a mail of
  its own without 7PLUS code, gets the block.
- **A mail with 7PLUS code in its text** (decision E11, security SOLL), on every path of 3.1, also one a user typed or
  pasted:
  - 7PLUS code means a line that, after leading spaces, starts with `go_7+.` or `stop_7+.`, in any case
    (`7plus.md` 3; the same markers as 6.4).
  - The check runs on the text without the block. Such a mail is stored and sent as it is, without a block and
    without a log line; it is not refused.
  - Built so: `add_footer` strips an old block, then `has_7plus_code` → body unchanged. Because every path of 3.1
    goes through `with_footer` → `add_footer`, no path adds a block to such a mail (commit 21d0ab63d, R64).
  - Reason: a 7PLUS reader takes the text after `stop_7+.` as its own; a block there may break the decoding or be
    taken for a part.
- A mail of a switched-off type (6.1: `bl`, `auto`).

### 3.3 Once per mail, no stacking

- `add_footer` is **idempotent**: if the body already ends with a valid block (2.1, any `sw`), it is replaced, not
  added again.
  - Example: `_sysop_copy` of a note with a block.
  - Example: an import file that carries a block of another PoPT.
- **Quote** (`compose_model.reply_quote`, web reply if it quotes):
  - The block at the end of the quoted mail is left out (`strip_footer`: the last block only, with its `extra`).
    With a signature in front, `strip_signature` already cuts from `-- ` on.
  - Quoted blocks (`> ----…`, `> ** This message is generated with PoPT …`, `> PoPT: …`) are left out too, also
    with `cut_old` off. That is the work of `reply_quote`, not of `strip_footer`; `strip_footer` leaves a text
    without a block at its end unchanged.
- **Forward by a user** ("FW", the old text inside the new one): the block of the old mail is left out; the new
  mail gets its own.
- Box CLI `SR` quotes nothing (subject only): nothing to do.

### 3.4 Reading at the receiver

- **When:**
  - When a mail is stored here as a PN to an own user or as a bulletin in the own stock, **and** it came over the
    own forward connection from the connected, authenticated forward partner (S&F login, `bbs_forward.md`), **and**
    the base call of that partner is the sender BBS of the mail (below). Decision E10.
  - Never during forward transit, never on display, never over POP3 or NNTP.
  - **No hint** for (each one: nothing is read, the write brake is not counted):
    - a mail over several hops: the partner that brought it is not its sender BBS;
    - a mail without a sender BBS;
    - local mails (message center, box CLI, webmail, automatic mails) and the mail import file;
    - mails of the passive forward (monitored, not received over an own connection);
    - own mails (sender BBS is this station).
  - Reason: the `@BBS` and the `R:` lines of a mail are text that anyone can write. Only the partner of the own,
    authenticated connection is known for sure; so a forged `@BBS` can never set the hint of another station.
- **What:**
  - Only the last block of the body counts. Empty lines at the end are allowed.
  - It must have exactly the form of 2.1: `sep`, `human`, `machine`, optionally one `extra` line.
  - A line after `machine` counts as `extra` only if it passes `check_extra` (6.4). Any other line after
    `machine`, or more than one line, means the block is not at the end: nothing is read.
  - `human` and `machine` must carry the same `sw`.
  - Anything else is skipped without a message: a block in the middle, a block behind `> `, a block without a
    machine line.
- **About whom:**
  - The values describe the **sender BBS**: the `@BBS` of the sender, base call without SSID and without the
    hierarchy (`MD1BBS.#XX.DEU.EU` → `MD1BBS`). By the rule above it is the same station as the partner.
  - The hint is stored under the **call of the partner** (base call), never under a call taken from the mail head.
  - Never the sender person.
- **Where it goes:** see 3.5.

### 3.5 Store of the hint (UserDB)

- **One field per BBS**, in the user DB entry of the partner that is the sender BBS (3.4): `mail_hint` = `{sw, f, cs, a, ts, src: 'mail'}`,
  marked unconfirmed (user decision E8).
- **Last value wins:**
  - A newer valid block overwrites the field, so a forger cannot hold the real hint for a day.
  - Write brake against load: at most 1 write per BBS and hour. A block above that is dropped; the next one after
    the hour counts again.
  - The brake counts a block only **after** it passed the checks of 2.2 and 3.4 and was written. A broken or
    invalid block, also a forged one, never uses up the hour, so it cannot lock out the real block.
- **No new entries.** A BBS that has no user DB entry gets none; one line in the BBS log at most (throttled). Else
  anyone could fill the user DB with invented `@BBS` values.
- **Never overwrites** values from the SID, from `{…}` or from the sysop. It is a field of its own.
- **Never into:**
  - `peer_params`: passive measurement of own AX.25 links only (`AX25_GEGENSTATION_PARAMETER.md`).
  - The system profile detection (PRIO 62): `UserDB/sysprofile_detect.py` takes only text of the own connection.
    The footer neither chooses a profile nor gives points.
- **Reading (decision E13):** only through `mail_hint_of(ent)` (`UserDB/userdb_mail_hint.py`).
  - It checks the stored field again like a new hint (2.2), because a hand-edited or broken `UserDB.json` is loaded
    as it is. A missing or broken field gives `{}`, and then nothing is shown.
  - No display, export or other function reads the attribute `mail_hint` directly. The field stays out of the user
    DB exchange (`export_changes`, `export_delta`).
- **Display:**
  - The user DB window shows the hint as "seen in mail, unconfirmed", with the date of `ts` (local date of the
    station).
  - Next to a detected profile it may show "mail says: PoPT 2.127.80".
  - Only values that `mail_hint_of` gives are shown, never the raw line.

### 3.6 Display of a mail

- The block stays in the text as it came. The message center may show it in grey.
- `cs` is only a **suggestion** for decoding a mail that has no other charset hint; the user confirms it.
- Storing, forwarding and delivering (POP3, NNTP, box CLI) never switch the charset by themselves.

## 4. States

None. The footer is a text rule; its only state is the hint field (3.5) and the write brake per BBS (in memory,
reset by a restart).

## 5. Errors, edge cases, limits

### 5.1 Sender

| Case | Behaviour |
|---|---|
| config `pms_footer` unreadable or broken | factory values (6.1) after `normalize`; one throttled log line |
| `extra` invalid (6.4) | `extra` = `''`; one throttled log line **without** the text |
| VER not of the form of 2.2 | the mail goes out **without** the block; one throttled ERROR line (fail safe: no broken machine line) |
| body + block over the store limit of the DB | the mail is stored without the block; one log line (a mail is never lost for its footer) |
| body ends with a valid block | it is replaced (3.3) |

### 5.2 Receiver

| Case | Behaviour |
|---|---|
| no block, broken block, block in the middle or quoted | nothing is read, no message |
| `human` and `machine` with different `sw` | nothing is read |
| mail not brought by its sender BBS itself (several hops, no sender BBS, local, import, passive forward) | nothing is read; the brake is not counted (3.4) |
| sender BBS not a valid call | nothing is stored |
| partner (= sender BBS) not in the user DB | nothing is stored (3.5) |
| stored field broken (hand-edited `UserDB.json`) | `mail_hint_of` gives `{}`; nothing is shown (3.5) |
| second valid block within the hour | dropped (3.5) |
| invalid block (2.2, 3.4) | nothing is read and the write brake is **not** counted (3.5) |
| DB error at the store | the mail is stored as usual; the hint is lost; one throttled log line |

### 5.3 Limits

| Value | Limit |
|---|---|
| line length | 79 characters |
| block | 300 bytes |
| `sw` | 20 characters |
| `extra` | 79 characters, one line |
| hint writes | 1 per BBS and hour |

## 6. Security and configuration

### 6.1 Config `pms_footer` (section `bbs`, owner DEV-Config)

| Field | Default | Meaning |
|---|---|---|
| `on` | on | the block at all |
| `full_version` | **on** (user decision E1) | on: `sw` = full VER (`2.127.80`); off: main version (`2.127`), for sysops who want to show less |
| `machine` | on (E2) | the machine line; off: only `sep` and `human` |
| `bl` | on (E4) | also on bulletins |
| `auto` | on | also on automatic mails (3.1) |
| `extra` | `''` | sysop text (6.4) |

- **Who decides:** The settings are per station (one BBS). Users of the box or the webmail cannot switch the block
  off for their mail (E5).
- **Changeable by design:** E4, E5, E7 and E8 are decided "for now".
  - E4 is the switch `bl`.
  - For E5, a later user switch would sit in `add_footer` only.
  - E7 adds no fields; a later field needs this spec and a security review.
  - E8: the store of 3.5 sits behind one call and can be reduced to the log line.
- **Older configs:** They get the factory values (`merge_defaults`).

### 6.2 Forging

- **Anyone can write the block**, by hand under their text, on any box, with any version and any `@BBS`. Nothing
  proves it, and nothing needs to, as long as it is only a hint.
- **Therefore, fixed:**
  - No value of the footer gives rights, switches a function on, chooses a login procedure, a forward format, a
    compression or a charset.
  - It starts no connection and no FWDNEG.
- **Source:** a hint is stored only under the call of the authenticated forward partner, and only when that
  partner is the sender BBS of the mail (3.4). A forged `@BBS` or `R:` line can never set the hint of another
  station; a partner can only set its own.
- **Bounded damage:** one field per BBS, last value wins, 1 write per hour, no new entries (3.5). At worst one false
  "unconfirmed" hint stands there; nothing grows.
- **Foreign input:** Every value passes 2.2 before it reaches the DB or the screen. There is no regex taken from a
  mail and no control character is ever interpreted.
- **`a=1` is never the only loop brake.**
  - A forger can drop or set it.
  - Every automatic function (notification, auto answer, report) keeps its own brakes: a rate per target and time,
    detection of own mails by BID and sender, and no answer to the own station.
  - `a=1` is only an extra hint, and no automatic function answers it.

### 6.3 What every field tells

| Field | Tells | Note |
|---|---|---|
| `sep` | nothing | – |
| `human`, `sw` | PoPT and its version (full by default) | user decision E1. Today the exact version is seen only by those who connect to the box (SID). The mail carries it much farther: bulletins lie for months in foreign archives, so a list "call → version → date" can be built. Sysops who mind switch `full_version` off |
| `v` | nothing | – |
| `cs` | the charset of this mail | harmless; it shows in the text anyway |
| `f` | whether 7PLUS joining and FWDNEG are built | harmless; no switch state, no PRP, no DIDADIT (2.3) |
| `a` | that a program wrote the mail | harmless |
| `extra` | what the sysop writes | the sysop's choice; checked by 6.4 |

**Never in the block** (user decision E7 and privacy): calls (except in `extra`), locator, QTH, names, IP
addresses, host names, ports, paths, config values, partner lists, user data, time or time zone, operating
system, Python version.

### 6.4 Check of `extra`

All of these must hold, case does not matter:

- One line, ASCII 0x20–0x7E, at most 79 characters, no blank at the start or end.
- It **does not start** with `[`, `{`, `R:`, `***`, `**`, `/`, `.`, `#`, `--` or `PoPT:`. Else it could fake the
  own `human` or `machine` line or the signature separator.
- It **contains nowhere**:
  - `$]` (the SID end that `split_sid_line` looks for);
  - `{` or `}` (station ident; the mail goes over the box CLI to other PoPT stations);
  - `go_7+.` or `stop_7+.` (7PLUS readers), in any case (`GO_7+.`, `Stop_7+.` count as well);
  - `/EX` (some boxes take it not only at the line start);
  - `***`.
- It is **not a line of dashes only**, also not with blanks between them.
- Invalid → `''` and one throttled log line without the text (5.1).

### 6.5 Delivery over POP3 and NNTP

- POP3 and NNTP double a dot at the start of **every** line when they deliver (dot-stuffing, RFC 1939 / RFC 3977;
  `maildrop.dot_stuff`). This holds for the whole body, block and `extra` included.
- The footer adds no exception.

## 7. Versions

- **`v=1`:** this document.
- **Additions:** A later version may add keys. A reader of `v=1` reads the keys it knows from a line with a
  higher `v` and skips the others (2.2).
- **Incompatible changes:** A change of the meaning of `v sw cs f a` needs a new `v` and a new spec version. A
  reader then ignores the line unless it knows that `v`.
- **The human line** has no version. Its text is fixed English (E9) and changes only with this spec.

## 8. Compatibility

### 8.1 Foreign boxes

- **What they see:** FBB, OpenBCM, BPQ, TNN boxes and others show the block as three lines of text. Nothing in it
  is a command or a header for them (2.1).
- **The forward is unchanged:**
  - SID, FA/FB/FS, W0RLI SP/SB, `/EX`, Ctrl-Z.
  - The binary transfer and its check sum (the block is part of the stored text before compression).
- **Air time:** about 120 bytes per mail and hop, about 1 s at 1200 Bd. A bulletin pays this on every forward way.
  Next to a body of typically 1–3 kB this is 4–12 %.
- **Tested peers:** none (not built). Recording with FBB and OpenBCM: DEV-TestBBS (9.2 T13).

### 8.2 One truth per fact

| Source | Carries | Seen by |
|---|---|---|
| BBS SID `[PoPTBOX-<VER>-<flags>$]` | version, forward flags F/B/M/H/$ | the direct forward partner, users at the box prompt |
| station ident `{PoPT-<VER>-<cs>DC?}` | version, charset of the link, DIDADIT, COMP, "unknown" | the direct peer |
| FWDNEG offer | H address, path, binary, PN/BL, distributors, topics, window | the negotiation partner after access |
| **mail footer** | version, charset of the mail, `7`, `N`, automatic | every reader of the mail |

- The footer repeats no SID flag and no FWDNEG value.
- If `sw` of a footer differs from a SID that PoPT saw itself, the SID wins: it was seen on the own connection.

## 9. Examples and test order

### 9.1 Examples

PN from the message center, signature chosen, defaults:

```
MD3ABC writes a PN to MD2BBS, stored at MD1BBS:

Hello, the files are on the box now.
-- 
73 de MD3ABC

----------------------------------------
** This message is generated with PoPT 2.127.80
PoPT: v=1 sw=2.127.80 cs=4 f=7N
```

Sysop note, `full_version` off, `extra` set:

```
*** Forward error MD2BBS ***            (subject)
Forward to MD2BBS failed 3 times.

----------------------------------------
** This message is generated with PoPT 2.127
PoPT: v=1 sw=2.127 cs=4 f=7N a=1
QRV 70cm, sysop MD1BBS
```

Reply to the first mail (quote on): the quote has no block, the reply gets its own:

```
MD3ABC wrote:
> Hello, the files are on the box now.

Thanks!

----------------------------------------
** This message is generated with PoPT 2.127.80
PoPT: v=1 sw=2.127.80 cs=4 f=7N
```

Not read at the receiver (block in the middle: two lines follow it, so it is not the last block):

```
Look at this:
----------------------------------------
** This message is generated with PoPT 9.9.9
PoPT: v=1 sw=9.9.9 cs=4
and more text
after it.
```

With only one line after `machine` that passes `check_extra` (for example `QRV 70cm`), the block would be read;
that line is the `extra` of 2.1.

### 9.2 Test order to DEV-Testwache (before the code)

Every rule with a counter test. Example values only RFC 5737 addresses, ports from 10093, calls MD<n>xxx.

| # | Rule | Test | Counter test |
|---|---|---|---|
| T1 | 3.1 paths | every path of the table has exactly one block at the end; `a=1` exactly for `auto` | `_cc_msg`, the redirect note PN of `_redir_msg` (E12), a received forward mail, a passive-forward mail and a draft stay byte-equal |
| T2 | 3.2 7PLUS | 7PLUS part mails have no block; a user mail with a line ` go_7+. …` or ` STOP_7+. …` in its text has no block (3.2, E11) | the covering mail without 7PLUS code has one; a line `x go_7+. y` in the middle of a line is no 7PLUS code |
| T3 | 3.3 idempotent | `add_footer(add_footer(x)) == add_footer(x)`; a block with another `sw` at the end is replaced | a `PoPT: …` line in the middle without `sep` in front stays |
| T4 | 3.3 quote | reply to a mail with block, with and without signature: no block in the quote; with `cut_old` off, quoted blocks go too | a quoted normal line stays |
| T5 | 2.1/2.2 format | all lines ≤ 79, ASCII; `sw` equal in both lines; key order `v sw cs f a`; one empty line before `sep` | a body that ends with an empty line gets no second one |
| T6 | 2.1 no mix-up | `get_station_id_obj`, `split_sid_line` find nothing in the block; no line starts with `R:`, `***`, `/` | a real SID line in the body is still found (the test sees the detector working) |
| T7 | 6.1 `full_version` | on (default): `sw` == VER; off: `sw` == first two parts of VER, in both lines | – |
| T8 | 2.3 `f` | only `7` and `N` | with PRP and DIDADIT built there is no `P` and no `D` |
| T9 | 3.1 limits | a text exactly at the user limit is taken and gets the block; block ≤ 300 bytes | a text one byte over the limit is refused as before |
| T10 | 8.1 forward | FBB forward of a mail with block, with and without B1: BID unchanged, binary check sum right, receiver stores byte-equal | – |
| T11 | 3.4 reading | the last block is read; an unknown key `x=1` is skipped, the others count | block in the middle, behind `> `, line > 79, key twice, `v` missing, different `sw`, control character: nothing is read |
| T12 | 3.5 store | an existing entry gets the hint; a valid block after the hour overwrites it (last value wins) | unknown call → no new entry; second valid block within the hour → dropped; an invalid block first, then a valid one in the same hour → the valid one is written; SID and `{…}` values untouched |
| T12a | 3.4 source (E10) | a mail from the partner `MD1BBS` with sender BBS `MD1BBS.#XX.DEU.EU` → hint in the entry of `MD1BBS` | sender BBS `MD2BBS` brought by `MD1BBS` (several hops or forged): nothing in `MD1BBS` nor `MD2BBS`; no partner (local, import, passive): nothing; the brake is not counted |
| T12b | 3.5 reading (E13) | `mail_hint_of` gives the stored hint; the display shows "seen in mail, unconfirmed" with date | a broken field (`sw` too long, `cs` 12, `ts` not finite, `src` other) → `{}`, nothing shown; `mail_hint` not in `export_changes` and `export_delta` |
| T13 | 8.1 foreign | recording against FBB and OpenBCM (DEV-TestBBS): mail arrives, block shown as text, forward goes on | – |
| T14 | 3.5/6.2 no effect | `peer_params` unchanged; `sysprofile_detect` never gets the block (same profile as without the mail); login, forward format and link charset unchanged | – |
| T15 | 3.6 `cs` | a mail with `cs=0` is stored, forwarded and delivered over POP3/NNTP byte-equal; only the display offers the suggestion | – |
| T16 | 6.2 `a=1` | an automatic function does not answer its own mail **without** `a=1` (its own brake works) | it does not answer a foreign mail with `a=1` either |
| T17 | 6.1 switches | `on` off → no block; `machine` off → 2 lines; `bl` and `auto` off act only on their kind | – |
| T18 | 6.4 `extra` | each rule has its own case giving `''` and a log line without the text: `[x`, `{x`, `R: x`, `PoPT: v=9`, `** x`, `*** x`, `-- x`, `/x`, `. x`, `# x`, `a $] b`, `a {b} c`, `x go_7+. y`, `x GO_7+. y`, `x stop_7+. y`, `x Stop_7+. y`, `x /ex y`, `x *** y`, `- - - -`, ` x`, `x `, 80 characters, a control character | `73 de MD1ABC, QRV 2m` stays |
| T19 | 6.5 dot-stuffing | a line `.` in body, block and `extra` is delivered as `..` over POP3 and NNTP | – |
| T20 | 6.3 leak scan | a block built with a test config full of addresses (RFC 5737 IPs, host name, port from 10093, locator, paths, time zone) contains none of these values; only the fields of 2.2 and `extra` | – |
| T21 | 5.1 errors | VER of a wrong form → mail without block and an ERROR line; broken config → factory values | – |

### 9.3 Test interface

The function names, parameters and return values are fixed in **`bbs_mail_fusszeile_testschnittstelle.md`**
(KOORDINATION with DEV-Testwache, 2026-12-25). That file is the only list of the interface; this spec does not
repeat it.

- `bbs/bbs_mail_footer.py`: `add_footer`, `strip_footer`, `parse_footer`, `check_extra`.
- `cfg/pms_footer_cfg.py`: `default_config`, `normalize`.
- `UserDB/userdb_mail_hint.py`: `store_mail_hint`, `mail_hint_of` (R64).
- `bbs/bbs_main.py`: `BBS.note_rx_footer(msg, partner)` (R64; `partner` is the call of the forward partner, empty
  for every other way).

Rules of this spec that the functions keep (the rule numbers say where):

- **Text, not bytes:**
  - The functions work on the body as text (str) with CR line ends, as the tests give it.
  - The block is pure ASCII. A caller that holds the stored body as bytes decodes and encodes it as Latin-1 around
    the call, so every byte of the body comes back unchanged, whatever its charset.
- **`a=1`:** written for `kind == 'auto'` or `auto=True` (2.2, 3.1). The switch `auto` of 6.1 acts on `kind` only.
- **`parse_footer`:**
  - Returns only the valid fields (2.2). An invalid optional field (`f`, `a`) is missing from the dict.
  - Without a valid `v`, `sw` and `cs` it returns `None`; so does any case of 3.4 and 5.2.
- **`strip_footer`:** removes only the last block with its `extra` (3.3). The quoted blocks are left out by
  `reply_quote`.
- **`check_extra`:** pure, it logs nothing. The throttled log line without the text comes from `normalize` (6.4,
  5.1).
- **`store_mail_hint`:** the write brake counts only a hint that was written (3.5). Its `bbs_call` is the partner's
  call (3.4), never a call from the mail head.
- **`mail_hint_of`:** the only reader; `{}` for a missing or broken field (3.5).

## 10. References and open questions

### 10.1 References

- `bbs_forward.md` (SID, forward, S&F password), `bbs_fwdneg.md` (FWDNEG), `7plus.md` (part markers),
  `cli_station_ident_login.md` (station ident), `bbs_pop3.md`, `bbs_nntp.md` (delivery),
  `AX25_GEGENSTATION_PARAMETER.md` (peer parameters).
- `cfg/pms_compose_cfg.py`, `gui/msgcenter/compose_model.py` (signatures, quote).
- Sketch with the reasons: `DEV-Plan-Protokoll/berichte/SKIZZE_MAIL_FUSSZEILE.md` (draft 2); security pre-verdict
  SECURITY>KOORDINATION-317.
- RFC 1939 (POP3), RFC 3977 (NNTP).

### 10.2 Decisions (user, 2026-12-25)

| # | Question | Decision |
|---|---|---|
| E1 | full version by default? | yes, `full_version` on; off shows the main version only |
| E2 | length | 40 dashes, machine line on |
| E3 | block in 7PLUS parts? | no |
| E4 | block on bulletins? | yes, switch `bl` (for now) |
| E5 | users may switch it off? | no (for now) |
| E6 | preview while writing? | yes, grey and not editable |
| E7 | locator, QTH, name as fields? | no (for now) |
| E8 | store the hint at the receiver? | yes, one field "unconfirmed" per BBS (for now) |
| E9 | text of the human line | fixed English |

Decisions of KOORDINATION (R64, 2026-12-25, after the review USERDB>KOORDINATION-156 and the security SOLL):

| # | Question | Decision |
|---|---|---|
| E10 | from which mails is the hint read? | only from mails that the sender BBS itself brought directly as authenticated forward partner; stored under the partner's call. Not over several hops, not local, import or passive (3.4) |
| E11 | block on a mail with 7PLUS code in its text? | no (3.2, T2) |
| E12 | block on the note PN after a redirect? | no, like the redirect itself (3.2) |
| E13 | how is the hint read? | only through `mail_hint_of`; shown as "seen in mail, unconfirmed" with date (3.5) |
