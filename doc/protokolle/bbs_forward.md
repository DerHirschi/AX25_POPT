# PoPT BBS: SID, forwarding and additions (PoPTBOX)

| | |
|---|---|
| Status | draft, content DEV-BBS (BBS>DOKU-2), text DEV-Doku; reviewed by DEV-BBS (BBS>DOKU-3); content additions DEV-BBS (BBS>DOKU-8); reviewed by DEV-BBS (BBS>DOKU-9) |
| Version | no version field; the SID carries the PoPT version (VER) – document 2026-12-22, code base feature/bbs-rework b6f523fe (R39 merged) |
| Owner | DEV-BBS |
| Code | `bbs/bbs_fnc.py` (`generate_sid`, `fs_answer`, `parse_fs_line`, `build_fwd_proposal`, `encode_fa_header`, `decode_fa_header`, `decode_bin_mail`, `guard_text_eom`), `bbs/bbs_main.py` (`features_flag`, `get_bbs_next_fwd_header_fm_next_q`, `_build_new_fwd_Q_task`, `note_refused_fwd`, `_mail_beacon_task`, `on_ui_frame`, `_on_mail_beacon`), `bbs/bbs_fwd_connection.py` (`BBSConnection`, `_check_feature_flags`, `_is_b1_mode`, `_parse_msg`, `_EOM_RE`, `_check_conn_timeout`), `bbs/bbs_fwd_w0rli.py` (`choose_mode`, `sid_features`), `bbs/bbs_fwd_partner.py` (`why_not_partner`, `_same_host`), `bbs/bbs_fwd_pw.py` (`sf_pw_cfg`, `split_sid_line`, `parse_challenge`, `make_answer`), `bbs/bbs_mail_beacon.py` (`render`), `bbs/bbs_bid.py` (`OwnBids`, `make_fmt`), `bbs/bbs_passive_fwd.py`, `bbs/bbs_status.py` (`format_cli`), `bbs/bbs_main.py` (`get_status_snapshot`), `bbs/bbs_submit.py` (`check_address`, `check_text`), `cli/cli_frontends/cliBOX.py` (`_s0`, `_s9`, `_is_fwd_partner`, `_input_has_bbs_sid`, `_refuse_fwd`, `_fwd_pw_challenge`, `_fwdinfo_status`), `cli/cliStationIdent.py` (`get_station_id_obj`), `cfg/constant.py` (`BBS_SW_ID`, `BBS_FEATURE_FLAGS`, `BBS_REVERS_FWD_CMD`), `bbs/bbs_fwd_backoff.py` (`FwdBackoff`, connect back-off, 5), `bbs/bbs_fwd_window.py` (time windows per partner, 3.14) |
| Layer | AX.25 L7, text and binary data in I frames (PID 0xF0); also over AXIP, Telnet and NET/ROM L4. MAIL beacon: UI frames (PID 0xF0) |
| Tests | `tests/test_bbs_fwd_partner.py`, `tests/test_bbs_fwd_refused.py`, `tests/test_bbs_fwd_w0rli.py`, `tests/test_bbs_fwd_w0rli_flow.py`, `tests/test_bbs_fwd_pw.py`, `tests/test_bbs_fwd_pw_flow.py`, `tests/test_bbs_text_eom_guard.py`, `tests/test_bbs_parse_msg.py`, `tests/test_bbs_dead_conn_timeout.py`, `tests/test_bbs_l4_guard.py`, `tests/test_bbs_mail_beacon.py`, `tests/test_bbs_rx_error_keep.py`, `tests/test_bbs_bid.py`, `tests/test_db_bbs_bid.py`, `tests/test_bbs_passive_fwd.py`, `tests/test_bbs_passive_fwd_port.py`, `tests/test_bbs_passive_held_original_p121.py`, `tests/test_bbs_status.py`, `tests/test_cli_status_fmt.py`, `tests/test_bbs_submit.py`, `tests/test_bbs_fwd_backoff_r63.py`, `tests/test_bbs_fwd_window.py`, `tests/test_gui_bbs_fwdwindow.py`, `tests/test_bbs_hold_reason_events_p119.py` |

## Kurzfassung (Deutsch)

Die PoPT-Mailbox (PoPTBOX) tauscht Mails mit anderen Boxen über das FBB-Forward-Protokoll aus: Textvorschläge
(FB), komprimierte Binärvorschläge (FA), Antwortzeile FS, Gegenrichtung, Ende FF/FQ. Partner ohne `F` in ihrer
SID bekommen das ältere W0RLI/MBL-Verfahren (SP/SB, OK/NO, Text bis ^Z). Die Box meldet sich mit einer SID
`[PoPTBOX-<Version>-<Flags>$]`; ein eigenes PoPT-Zusatzprotokoll gibt es nicht. PoPT-eigen sind die
angebotenen Flags, die Behandlung fremder SIDs, feste Schutzregeln (/EX-Schutz, Größe bei W0RLI, Partner- und
Wegprüfung) sowie das S&F-Passwort und die MAIL-Bake. Ab Werk forwardet PoPT nur mit eingetragenen Partnern;
Binär-Forward nur, wenn global und beim Partner eingeschaltet; S&F-Passwort und MAIL-Bake sind aus. Neue eigene
BIDs haben eine feste Form: Zähler in Basis 36 (erstes Zeichen ein Buchstabe) plus Rufzeichen, zusammen
12 Zeichen. Der passive Forward (ab Werk aus) hört FBB-Forward zwischen zwei eingetragenen Stationen mit und
übernimmt nur lückenlos gehörte Mails für die eigene Box; er sendet nie. `FWDINFO STATUS` zeigt den
Forward-Zustand je Partner. Aus den R:-Zeilen schlägt PoPT dem Sysop Partner vor (3.17, nur Text, kein
Connect). Mit Schalter je Partner (ab Werk aus) geht eine PN an den schnellsten Partner, der nicht ausgefallen
ist (3.18). Bulletin-Gruppen gibt es nur, wenn der Sysop sie bestätigt (3.19). Die Netzsicht des Routen-Audits liest das Forward-Netz über `bbs.fwd_net` (3.20). Ein Connect-Skript (auch über den eigenen Node) bricht bei einer
Fehlerantwort des Nodes sofort ab und wartet je Schritt höchstens `t_o_script` Minuten (ab Werk 5). Die MAIL-Bake schreibt Datum und Uhrzeit in UTC. Getestet gegen eine echte
Gegenstelle sind LinFBB 7.0.15 (Text-Forward, W0RLI, Ablehnung, MAIL-Bake) und der passive Forward zwischen
LinFBB und OpenBCM; die neue BID-Form und vieles andere nur per Unit-Test.

Wegwahl für PNs (3.16, Entwurf für R68): Zuerst zählen der direkte Partner und Call- bzw. BBS-Regeln, erst danach
H-Regeln. Eine Station, deren Post sich dadurch ändert, bekommt beim ersten Mal je Paar eine WARNING und eine
Sysop-PN; den alten Weg behält man mit einer BBS-Regel beim Hub. Ein Schalter ist nicht vorgesehen.

## 1. Purpose

- **Peers:** PoPTBOX ↔ another mailbox (FBB, OpenBCM, XRouter/BPQ, another PoPTBOX). Users of the box are not
  part of this file.
- **Foreign protocol:** the forward itself follows the FBB forward protocol and, for partners without `F`, the
  older W0RLI/MBL procedure. Both are described here only as far as PoPT uses them, in own words.
- **PoPT-own:**
  - which SID flags PoPT offers and how it treats foreign SIDs,
  - protection rules that are always on and cannot be switched off (section 3.4),
  - the S&F password as PoPT implements it (section 3.5),
  - the MAIL beacon (section 8.2),
  - the form of own BIDs (section 2.6),
  - the passive forward: taking mails from a heard FBB forward between two other stations (section 3.6),
  - the status view `FWDINFO STATUS` at the box prompt (section 2.7).
- **Not here:** the `{…}` identification line of the other PoPT CLIs is specified in
  `cli_station_ident_login.md`; this file covers only the mailbox SID in `[…]`.

## 2. Frame format

### 2.1 SID of PoPTBOX

```
sid      = "[" "PoPTBOX" "-" version "-" flags "$]" [ challenge ] CR
prompt   = box-call ">" CR
version  = 1*(DIGIT / ".")            ; PoPT VER, e.g. 2.127.42
flags    = [ "B" ] [ "F" ] "M" "H"    ; the "$" follows as the last character before "]"
```

- Example: `[PoPTBOX-2.127.42-FMH$]`, followed by CR and the prompt `MD1BBS>`.
- With a partner that uses an S&F password, the challenge follows on the same line (section 3.5).
- Code: `bbs/bbs_fnc.py` (`generate_sid`), `cfg/constant.py` (`BBS_SW_ID`).

**When PoPT sends the SID** (`cli/cli_frontends/cliBOX.py`, `_s0`, `_is_fwd_partner`):

- As the called box, at once, if the caller
  - is a registered forward partner (exact callsign with SSID, over the registered way, see 3.4), or
  - a forward is already running on this connection.
- The type in the user DB (BBS, NODE) decides nothing (fix 3fc6b344, coordination decision B2, as with FBB and
  OpenBCM).
- A partner whose first input is text instead of a SID is treated as a human: user BBS with C text and login, if
  set. An empty first line does not count; PoPT keeps waiting for the SID.
- Normal users get the SID line of the box first, then the C text, as with FBB. So a foreign box that arrives as
  a user can still send its SID. Then follow the user prompt and, on first contact, the language menu.
- A user with a BBS login password gets the login challenge instead of the C text, without a SID. Only with FWDNEG
  on does the SID line come first, on its own line (R44, `bbs_fwdneg.md` 3.1).
- As the calling box (auto forward): after the SID of the peer (`bbs/bbs_fwd_connection.py`).

### 2.2 Flags

| Flag | Meaning (own words) | PoPT offers |
|---|---|---|
| `F` | FBB proposal blocks | yes; not when the partner is fixed to W0RLI (`fwd_mode`) |
| `B` | compressed binary transfer | only if `bin_mode` is on globally and for the partner (`fwd_bbs_cfg.<call>.bin_mode`); placed in front; dropped together with `F` |
| `1` | extended binary form with resume (B1) | no |
| `M` | MID in the header lines | yes |
| `H` | hierarchical addresses | yes |
| `$` | BID support; required for forwarding | yes, always at the end |
| `R` | reject / later in the answer | no |
| `A`, `C`, `I`, `L`, `S`, `T`, `U`, `X` | other flags known from foreign boxes | no |

- Base set `F M H` plus `$`: `bbs/bbs_main.py` (`features_flag`); dropping `F`: `bbs/bbs_fwd_w0rli.py`
  (`sid_features`).
- The SID without a partner (greeting of a station that is not a forward partner, FWDNEG before the login:
  `BBS.bbs_id_flag`) is the base set `F M H` plus `$`, never `B` (R66 B20).
- `cfg/constant.py` (`BBS_FEATURE_FLAGS`) is only the list of known flags, not what PoPT offers.

### 2.3 Foreign SIDs

- A line in `[...]` whose last field ends with `$]` is a SID. Software, version and flags are split
  (`cli/cliStationIdent.py`, `get_station_id_obj`).
- If a S&F password answer or a challenge follows on the same line, the SID is cut off from it
  (`bbs/bbs_fwd_pw.py`, `split_sid_line`). Such a line is at most 118 characters.
- The common flags are the intersection of both SIDs. Without `$` there is no forward
  (`bbs/bbs_fwd_connection.py`, `_check_feature_flags`).

### 2.4 Proposal and answer lines (FBB mode)

- Proposal: `FB <type> <from> <at-box> <to> <BID> <size>` (example in section 9):
  - `<type>`: `P` private, `B` bulletin, `T` NTS traffic,
  - `<from>`: sender callsign, `<at-box>`: destination box in hierarchical form, `<to>`: recipient,
  - `<BID>`: bulletin/message ID (own BIDs: section 2.6), `<size>`: size of the mail.
- Several proposals form a block, closed with `F>` and a checksum over the block lines. Code: `bbs/bbs_fnc.py` (`build_fwd_proposal`),
  `bbs/bbs_main.py` (`get_bbs_next_fwd_header_fm_next_q`).
- Answer: `FS` with one character per proposal. Without B1 only `+` (take), `-` (already have), `=` (later).
  Code: `bbs/bbs_fnc.py` (`fs_answer`, `parse_fs_line`).
- Text mail: subject, CR LF, header (R: lines, From/To) and text, then `^Z` on its own line
  (`bbs/bbs_main.py`, `_build_new_fwd_Q_task`).
- Binary mail (FA): compressed; a header and blocks of 256 bytes with checksum
  (`bbs/bbs_fnc.py`, `encode_fa_header`, `decode_fa_header`, `decode_bin_mail`).
  - The compressed content ends every line with CR LF (`crlf_lines`), as FBB sends it. OpenBCM stores the
    unpacked mail line by line up to LF; text lines with a bare CR were cut there (TESTBBS #8, 2026-12-22).
- End:
  - `FF`: I have nothing more, it is your turn; if both sides have nothing, the session ends.
  - `FQ`: end the session and disconnect.
- Reverse direction towards BayCom boxes: `F>` (`cfg/constant.py`, `BBS_REVERS_FWD_CMD`).

### 2.5 W0RLI/MBL lines

- Proposal: `SP` or `SB <to> @ <box> < <from> $<BID>`; answer `OK` or `NO`.
- Then the text up to `^Z` (or `/EX` on its own line), then the prompt `>`.
- Code: `bbs/bbs_fwd_w0rli.py`.

### 2.6 Own BIDs

```
bid      = counter call                    ; exactly 12 characters
counter  = ALPHA *(ALPHA / DIGIT)          ; base 36, width 12 - length of call, first character A-Z
call     = base callsign of the BBS, without SSID
```

- Example for MD4BBS (6 characters): counter of 6 positions, BID `A0001KMD4BBS`.
- Only `A`–`Z` and `0`–`9`, at most 12 characters. FBB, OpenBCM and BayBox take such a BID unchanged; they only
  compare BIDs for equality.
- The first character is always a letter. Older PoPT BIDs were decimal (`000123MD4BBS`), so a new BID can never
  equal an old one. The counter starts at `A00…0`.
- **Unique against all known BIDs:**
  - The table `bbs_bid` (DB layer, DEV-DB) holds own and foreign BIDs. A foreign BID is entered when it is
    received, also when the mail was refused.
  - A new BID counts on and skips every known BID. Row and counter are written in one transaction, so no number
    is given twice, also not after a restart or an abort.
- **Change-over:** on first use the table is filled once from the stored mails. Existing mails and BIDs stay as
  they are.
- **Fallback:** if the DB layer has no `bbs_bid` table (older version), PoPT uses the old decimal form.
- **MID and BID are separate.** `#:` in the R: line stays the decimal MID.
- **Overflow:** only when the whole range is used up the counter starts again at `A00…`, still skipping known
  BIDs. With a 6-character call and 100 own mails a day this takes about 43 000 years.
- Code: `bbs/bbs_bid.py` (`OwnBids`, `make_fmt`, `bid_width`), `bbs/bbs_main.py`.
- Test status: unit tests only. The new form is **not yet** tested against a real peer; all test network runs up
  to round 37 used the old decimal form.

### 2.7 FWDINFO STATUS (box prompt)

Not a forward line, but the read-only view of the forward state. Agreed with DEV-CLI.

```
command  = "FWDINFO" SP "STATUS" [ SP ( "ALL" / call ) ]    ; "ST" or any start of STATUS from 2 characters
head     = "BBS" SP h-address "  FWD " ( "on" / "off" ) [ " (paused)" ] [ "  new " n ] [ "  hold " n ] [ "  rej " n ] "  Q " n
                                                                                     ; time on the right
columns  = "Partner  Port State          Q PN/BL  Last          Next      Err"
speed    = "  Speed " ( n " B/s (median of " m ")" / "-" ) ", aborts " a "/" r     ; only for FWDINFO STATUS <call>
```

- `FWDINFO` alone works as before.
- ` (paused)` after `FWD off`: the sysop paused the forward with the quick switch "FWD active" (`fwd_paused`,
  `BBS.set_fwd_enabled`); `FWD` is then `off` even with `enable_fwd` on.
- `FWDINFO STATUS <call>` adds one line under the partner row: the median speed in bytes/s over the measured
  sessions (`m` of them), and the aborts `a` of the last `r` runs (at most 20 sessions, `SPEED_SESSIONS`;
  `bbs_status.speed_text`, 58d). Without a measurement the speed is `-`. Example:
  `  Speed 312 B/s (median of 14), aborts 2/20`.
- One line per partner: callsign; port `P<n>`; state with an ASCII symbol (idle, wait, off, conn, nego, send,
  recv, done, error, blocked), with the progress if there is one; queue PN/BL; last run (time with `ok`/`fail`,
  or `running`); next attempt; error count.
- Progress: in the state column, the number of mails already sent or offered in the running session. Only for a
  running session, never `0`. Example: `MD2BBS   P1   >> send 3      2/5    running       -         0`.
- Sysop and users:
  - Only the sysop sees the number of held mails, the offers refused today (`rej`, R70: proposals this box
    refused, answers `R`/`E` (`mail_rx_rej`, not the `-` of a known BID) since local midnight, from the hourly ring in memory, so since the start when that was later; also
    `reject_today` of `bbs.state`), the error reasons and the last 5 events.
  - Held mails notify (B7, R83): notify category `bbs_held` (factory off). When the 60-s count shows more held
    mails than at the last notice, one notice "<n> held mail(s) wait for release (BOX LH)", at most once an hour
    (`BBS._held_notify`); a release lowers the mark, so a mail held later notifies again.
  - A user sees states and numbers without reasons.
- ASCII only, lines are cut at 79 characters. With many partners the last line is `+<n> more`.
- Unknown callsign: `<CALL>: no forward partner`. Without a BBS: `BBS: not available`.
- Times are local time (unlike the MAIL beacon, section 8.2).
- Data from memory only, no DB access, cached for 1 s. The command changes nothing.
- Code: `cli/cli_frontends/cliBOX.py` (`_fwdinfo_status`), `bbs/bbs_status.py` (`format_cli`), `bbs/bbs_main.py`
  (`get_status_snapshot`), symbols in `cli/cli_status_fmt.py`.

## 3. Procedures

### 3.1 Choice of mode

`bbs/bbs_fwd_w0rli.py` (`choose_mode`), partner key `fwd_bbs_cfg.<call>.fwd_mode`, default `AUTO`:

| `fwd_mode` | Peer SID has `F` | Peer SID without `F` |
|---|---|---|
| `AUTO` | FBB | W0RLI/MBL |
| `FBB` | FBB | no forward, error |
| `W0RLI` | W0RLI/MBL (PoPT offers no `F`) | W0RLI/MBL |

- Binary only if `bin_mode` is on globally (default `True`) and for the partner
  (`fwd_bbs_cfg.<call>.bin_mode`, default `False`), and both SIDs have `B`.
- B1 only if both have `B` and `1`. This never happens today, because PoPT sends no `1`
  (`bbs/bbs_fwd_connection.py`, `_is_b1_mode`).

### 3.2 Forward session (FBB mode)

```
MD2BBS -> MD1BBS   [PoPTBOX-2.127.42-FMH$]        ; MD2BBS (PoPT) is called
MD2BBS -> MD1BBS   MD2BBS>
MD2BBS <- MD1BBS   <SID of the caller with F and $>
MD2BBS <- MD1BBS   FB … (one or more proposals)
MD2BBS <- MD1BBS   F> <checksum>
MD2BBS -> MD1BBS   FS +                            ; + take, - have, = later
MD2BBS <- MD1BBS   <subject> CR <header/text> CR ^Z CR
MD2BBS -> MD1BBS   FB … / FF / FQ                  ; reverse direction, then end
```

### 3.3 Forward session (W0RLI/MBL)

```
MD2BBS <- MD1BBS   SB <to> @ <box> < <from> $<BID>
MD2BBS -> MD1BBS   OK                              ; or NO
MD2BBS <- MD1BBS   <subject> CR <text> CR ^Z CR    ; or /EX on its own line
MD2BBS -> MD1BBS   >
```

### 3.4 PoPT deviations and protection rules

These rules are always on and cannot be switched off.

**/EX protection (since 2.127.42):**

- Problem: in text forwarding (FB without B, and W0RLI) foreign boxes end a mail at every line that starts with
  `/EX` (any case); some also at `^Z`.
- Sending: PoPT puts a space in front of such text lines; a `^Z` inside the text is dropped. Binary mails are
  sent unchanged.
- Receiving: only a line that is exactly `/EX`, or `^Z` with a line end, ends the mail.
- Code: `bbs/bbs_fnc.py` (`guard_text_eom`), `bbs/bbs_fwd_connection.py` (`_EOM_RE`).

**No end-of-mail mark in stored mails (user input, prompt and webmail):**

- At the box prompt, input ends as with FBB and OpenBCM: a whole line `/EX` in any case (also with spaces), or a
  `^Z` anywhere. The text before the `^Z` is kept.
- The web (webmail) refuses both, and other control characters too.
- So a stored mail never contains an end-of-mail mark. In the forward it cannot end early, and nothing after it
  can reach the partner as a command.
- If `/EX` and its line end come in two frames, the line waits for the rest. A line without an end never counts as
  `/EX` (fix 6a4eeaa5).
- A whole line `/ABORT` while writing discards the mail, as with FBB. Nothing is stored or sent (b6f523fe).
- Before an address goes into the S line or an FA proposal, the whole address is checked, also one learned from
  the user DB: only `A`–`Z`, `0`–`9`, `.`, `#`, `-`; at most 40 characters; exactly one `@`.
- Code: `bbs/bbs_submit.py` (`check_text`, `check_address`). Reviewed by DEV-Security.

**Size with W0RLI (since 2.127.42):** SP/SB carries no size. PoPT takes the length of the received text.
Before this fix the mail was dropped after `OK`. Code: `bbs/bbs_fwd_connection.py` (`_parse_msg`).

**Partner and path check:**

- A partner is matched by its base callsign, any SSID, on every way (user decision R48, BBS-76: digis and nodes
  change the SSID). It is accepted only over the registered way: port, AXIP address, never Telnet. The accept line
  in the log names the SSID that came.
- Several partner entries with the same base callsign: the exact SSID picks one; without an exact match the
  connection is refused ("several partners ..., SSID not unique"), never the first entry of the list.
- Local link at the own node: the link itself stays exact (node -> box chain, wired by object reference, the same
  call at origin and target); the origin, i.e. the partner, is compared by its base callsign.
- NET/ROM L4 only with the partner key `fwd_in_l4` (default off). An old key `l4_any_ssid` is ignored.
- Only an incoming connection can be an incoming forward partner; one without is_incoming_conn True (missing, or an
  error reading it) is refused (R48, H48-BBS-6). Outgoing, the entered call with its SSID is called unchanged:
  direct, via digis and over the own node ("C <dest_call>").
- Forward over the own node: the onward link the node builds for the box (under the box's call) runs no CLI; the
  forward runs on the box's uplink of the local link (object references: target -> uplink with onward_detect).
- A forward connection sends nothing of its own before the forward (F3, TestBBS R48b): the CLI of a forward task
  connection (AutoConnTask, cli_type `Task: FWD`; also while its connect script or the onward connect over the own
  node still runs), of a connection with a running BBS forward and of a connection linked through sends no name
  (`N ..`), no `//SI` and no PRP handshake on a station ID with `?` (`DefaultCLI._may_send_on_its_own`). Before,
  the node's `{PoPTNode-..?}` came in before the onward connect was taken, the box sent `N <name>`, and the partner
  read it as its first line (no SID) and refused the forward. The station ID itself is still taken.
- AXIP partner without an entered address (user decision N148, R48): accepted by default. A set S&F password must
  be right. Without a password every session logs a WARNING "call not checked". The partner key
  `axip_no_addr_strict` (default off) refuses such a partner unless an S&F password is set.
- Self-loop warning: an AXIP address on this computer (127.x, ::1, 0.0.0.0, ::, localhost, localhost.localdomain).
- An AXIP address given as a host name is resolved in the background. An old address stays valid at most 1 h
  after the last successful resolution.

| Value | Default | Meaning |
|---|---|---|
| `DNS_TTL` | 600 s | a successful resolution is reused this long |
| `DNS_NEG_TTL` | 30 s | a failed resolution is retried after this time |
| `DNS_STALE_MAX` | 3600 s | an old address is accepted at most this long after the last success |
| `DNS_WAIT` | 0.5 s | the caller waits at most this long for the first resolution of a name |

Code: `bbs/bbs_fwd_partner.py` (`why_not_partner`, `_same_host`). Values checked against the code by DEV-BBS.

**A BBS that is not a partner here** sends its SID:

- PoPT answers `*** No forward partner here`, or over NET/ROM L4 without `fwd_in_l4`
  `*** Forward over NET/ROM L4 is not enabled here`, and disconnects.
- The sysop gets one private mail per partner and reason.
- This also works on first contact: the language menu ends with `>` and CR, so that an FBB caller sends its SID
  at all.
- Code: `cli/cli_frontends/cliBOX.py` (`_input_has_bbs_sid`, `_refuse_fwd`, `_s9`), `bbs/bbs_main.py`
  (`note_refused_fwd`).

**Addresses of a received mail (BBS-106, 2026-12-24):**

- The FB/FA proposal decides sender, recipient and @BBS, and with them routing and forward. From:/To: lines in
  the text only add to it: a call or topic cut to 6 characters in the proposal takes the full form from the text
  (B0.13), and a To: @BBS that extends the proposal's (`EU` -> `EU.WW`) is kept.
- A mail without From:/To: lines (WP updates, some box programs) or with a To: line without `@` takes the @BBS of
  the proposal. A mail is never stored with an empty @BBS. Before this fix a bulletin `WP @ EU` without To: line
  was stored as `WP@`, counted as local and never forwarded.
- To: @BBS and proposal differ in another way: the proposal wins, with a log line.
- Sender BBS: From: line, else the lowest R: line, else the BBS of the proposal's BID.
- Code: `bbs/bbs_fwd_connection.py` (`proposal_bbs`, `_parse_msg`).
- Repair of mails stored before the fix, only on an explicit sysop command (`bbs/bbs_empty_at.py`,
  `BBS.empty_at_preview` / `empty_at_apply`):
  - The preview only reads. It lists bulletins with an empty @BBS that did not start here, at most 500, oldest
    first. Own local bulletins are never listed.
  - The proposal is not stored, so the sysop names the @BBS (e.g. `EU`, `WW`) for the mails picked.
  - Only rows still without @BBS change. A mail taken as local goes through the forward check again (`F` -> `$`);
    a held mail stays held. One INFO line in the BBS log with the MSGIDs.
  - Sysop command at the BOX prompt `ATFIX` (KOORDINATION>BBS-111, SYS login only, help `atfix`):
    `ATFIX [<from no>]` shows the preview with number, BID, sender, recipient, area proposal and time received.
    The proposal is the `recipient_bbs` of the `Add : BID-MID` block in the BBS logs (newest first, at most 31
    files / 64 MiB); `-` if no log has it, nothing is guessed. `ATFIX <@BBS> ALL|<no>[,<no>|<from>-<to>]` asks
    J/N (120 s), then sets it. Different areas need separate calls. The numbers are those of the last preview of
    the session; a changed list is shown again and nothing is set. After a run the numbers are used up.

**Title extra line (PRIO 177 F1, R80, KOORDINATION>BBS-231):**

- Some box programs send the title on two lines: line 0 the title, line 1 a second title line, then the `R:`
  lines. Before, the `R:` block had to start at line 1: such a mail had no way (no way learnt, no loop check over
  the own box, no sender box for the user DB/WP). The replay of a real box found 3 mails each in old and new.
- Now **at most one** extra line is accepted: line 1 is not blank, is no `R:` line, and line 2 is a readable `R:`
  line (`@` with a call; a text line that only starts with `R:` is no stamp). With two or more extra lines there
  is no `R:` block, as before.
- The subject is line 0 only. The extra line stays in the stored header (`title_extra` of
  `split_fwd_message`); nothing is lost.
- Forward: the own `R:` line comes **after** the extra line (title, extra line, own `R:`, the old `R:` lines), so
  the next box reads the whole way. A header without extra line: the own `R:` line under the title, as before.
- Only for a mail that **came with** that `R:` block (SECURITY>BBS-113): line 2 must be the top `R:` line of its
  stored way. A header of a mail written here is never read for an extra line - a quoted `R:` line there would
  become a way (a loop at the target, a false way for other boxes). Mails stored before this change (way empty)
  keep the own `R:` line under the title.
- Code: `bbs/bbs_fnc.py` (`title_extra_at`, `split_fwd_message`, `build_msg_header`); tests
  `tests/test_bbs_title_extra_p177.py`, replay `tests/test_bbs_replay_md2bbs_r80.py` (counter 0).

**Raw text on errors:** if a received mail cannot be stored, the raw text is kept in `data/bbs/rx_error/` and
the sysop gets a private mail.

#### 3.4.1 Limit for `=` and a missing FS answer (R83, user finding, KOORDINATION)

- Finding (live, anonymised): a bulletin was offered to three FBB partners in every run (about every 6 min) for
  days, 233 to 490 times each, and never sent. Each session: our proposal, the partner's `FS` gave `=` (or no
  answer for it), PoPT marked it `SW` (`try` + 1), released it to `S=` at the end, and offered it again. There was
  no limit; the `FS` answer was not in the INFO log.
- Log: every `FS` answer is logged on INFO as `FS '<codes>' for <n> proposal(s)` - the answer codes only, no
  BID text beyond the proposal line, no mail content.
- Limit per forward entry (one mail at one partner, `FWDID`), `BBSConnection`:
  - `FWD_LATER_MAX_H` = 24 hours since the first such answer of this run (counted from the 2nd answer on,
    `FWD_LATER_MIN_TRY` = 2), or
  - `FWD_LATER_MAX_TRY` = 120 such answers in all: the column `try` of `pms_fwd_q` is read at the first answer of
    a run (`bbs_fwd_q_tries`), so the count survives a restart (the hours start again). 120 stays below 127, the
    `TINYINT` of MySQL.
  - Both `=` (`FWD_LATER`) and a missing answer (BBS-23) count; any other answer (`+`, `-`, `R`, `E`, `H`, sent)
    ends the count (`ack_next_fwd_q` with a flag other than `SW`).
- At the limit the entry is **given up**: flag `EL`, no `SW`, not released to `S=` at the session end, a WARNING
  (throttled per partner) and a private mail to the sysop (`bbs_spn_later`: BID, FWDID, partner, count, hours).
  The other mails of the block go on as answered. `EL` counts as a transmit error in the statistic, is acked like
  `EO` (`ack_fwd_q`: `S+` of another partner still wins for the mail) and leaves the memory queue.
- **Offer again** (`bbs.fwd_q_reoffer`, admin, local, slow; arguments `fwd_ids` 1..`FWD_IDS_MAX`): entries with
  `EL`, `EO` or `EE` (`BBS.FWD_GIVEN_UP`) get `F`, `try` 0, `tx_time` NULL in one transaction (worker thread,
  `bbs_fwd_q_reoffer`); then, in the core round, their counters end and a given-up memory entry goes, so the next
  queue build loads the row. Other flags are never touched. Result: the rows changed.
- GUI: forward queue (BBS window and the queue window), filter `given up` lists the `EL` / `EO` / `EE` rows; the
  button "Offer again" in a bar under the list (the button column has no room at 1280x720; a row menu may not
  send, GUI rule N5) sends the chosen rows of these flags only.
- A short `=` (the partner receives that mail from another box right now) is over in minutes and never reaches
  either limit.
- PoPT as **receiver** (why a PoPT never answers `=` for good): `=` comes when the BID is in
  `_incoming_fwd_bids` (being received in another session). The BID is taken in `_check_rx_proposal` and now goes
  into the session's header at once, so it is freed in every end:
  - mail received (or failed to store): `_parse_msg_safe`;
  - session end, partner DISC, `**`/error line, dead-link timeout (`_prune_dead_fwd_conns`): `end_fwd_conn` frees
    all header BIDs;
  - a new `F>` block (FBB) or a new `SEND` (W0RLI) while mails of the last block never came: `_release_rx_bids`
    (before, `_parse_header` emptied the header and those BIDs stayed taken until a restart - every later offer
    of that mail from any partner got `=`).
- Code: `bbs/bbs_fwd_connection.py` (`_later_given_up`, `_wait_f_accept_msg`, `_release_rx_bids`,
  `_check_rx_proposal`), `bbs/bbs_main.py` (`note_fwd_later`, `fwd_reoffer_db`, `fwd_reoffer_memory`,
  `ack_next_fwd_q`), `sql_db/db_main.py` (`bbs_fwd_q_tries`, `bbs_fwd_q_reoffer`), `bbs/bbs_ui_port.py`
  (`bbs.fwd_q_reoffer`), `gui/bbs_gui/guiBBS_fwd_q.py` (`_reoffer`, `GIVEN_UP_FILTER`); tests
  `tests/test_bbs_fwd_later_limit_r83.py`, `tests/test_bbs_fwd_later_replay_r83.py`.

### 3.5 Forward with S&F password

- **What it is:** an optional challenge/response between two boxes, so that a box can check that the caller is
  really the registered partner. The password itself never goes over the air, only an answer derived from it.
  The password is `bbs_pw` in the user DB entry of the partner (base callsign, without SSID); the procedure is
  `sf_pw_type` in the partner's forward config (`fwd_bbs_cfg.<call>.sf_pw_type`). Code: `bbs/bbs_fwd_pw.py`
  (`sf_pw_cfg`).
- **When it is used:** only for partners with `fwd_bbs_cfg.<call>.sf_pw_type` = `BAYCOM` or `MD5`; default
  `OFF`. If a procedure is set but no password is stored, the forward is refused (fail closed).
- **PoPT as the called box:**
  - The challenge follows the own SID on the same line: with BAYCOM 5 positions, with MD5 10 digits in square
    brackets.
  - PoPT expects the answer after the partner's SID.
  - Wrong or missing answer: `*** pw failure`, then PoPT disconnects.
- **PoPT as the calling box:** the answer follows the own SID. With BAYCOM it is embedded in 6 blocks of 5
  characters.
- Code: `bbs/bbs_fwd_pw.py` (`sf_pw_cfg`, `parse_challenge`, `make_answer`), `cli/cli_frontends/cliBOX.py`
  (`_fwd_pw_challenge`).

```
MD2BBS -> MD1BBS   [PoPTBOX-2.127.42-FMH$] <challenge>      ; PoPT called, partner with sf_pw_type
MD2BBS <- MD1BBS   <SID of the caller> <answer from <password>>
MD2BBS -> MD1BBS   *** pw failure                           ; only if the answer is wrong; disconnect
```

### 3.6 Passive forward (stage 1)

- **What it is:** PoPT listens to an FBB forward session between two other stations on a shared channel and takes
  complete mails for itself. It gets only copies of heard frames. It builds no connection, uses no port and
  **never sends a frame**.
- **When it is used:** only with `passive_fwd` on (default off) and only for sessions whose two ends are both in
  `passive_fwd_calls` (base callsigns, default empty). Never for own callsigns.
- **Where:** only on KISS ports and on the AXIP port of PoPT's own MCast server, because these are shared media.
  Other AXIP ports and Telnet are point to point and are not heard.
- **Only what was heard without a gap:**
  - N(S) must come in order; repeats are dropped.
  - N(R) of the other side must not confirm a frame PoPT never heard.
  - After a gap the rest of the block is dropped. PoPT starts again at the next proposal block or `FF`/`FQ` of
    the other side.
  - Binary mails (FA) need the block checksum. With B1/B2 (in both SIDs) also the CRC16 of the compressed data.
- **Only mails for this box:**
  - private mail to the own BBS, to local distributors and to local users;
  - bulletins as in the regular forward (reject table);
  - a bulletin the receiving station refused with `FS` (reject) is not taken.
  - Passive mails create no routes and no user DB entries.
- **Holding:**
  - Only B1/B2 mails with a passed CRC16 go on by themselves.
  - Everything else (FB text, plain B), bulletins included, is held until the sysop releases it. A damaged mail
    must never spread.
  - Private mail is held by default (`passive_fwd_hold_p`, default on), because AX.25 senders can be forged.
- **Later regular forward:** if a partner offers the mail later, PoPT answers `-`, because the BID is known.
  Exception (PRIO 121, live log 28.12.): a **held** passive copy (flag `H` and a `PF_HEARD:` mark) never went on and
  may be incomplete or forged. Before, it refused the original as a duplicate, the partner took the `-` for
  delivered and the original never came. Now the proposal of such a BID gets `+` (or `H` by a reject rule); after
  the original is stored, exactly that copy is deleted and its `PF_HEARD:` marks move to the original. If the
  original is not stored, the copy stays. Still `-`: a passive copy that went on or was released, a discarded copy
  (`DL`), a held mail of the regular forward, a BID only in the BID table. The passive forward itself never takes a
  second copy (`is_bid_in_db`). Code: `BBS.passive_held_copy`, `BBS.replace_passive_copy`,
  `BBSConnection._bid_wanted`; tests `tests/test_bbs_passive_held_original_p121.py`.
- **Held mail in the message center** (PRIO 121, R78): the read facade gives a held mail in the shape of the other
  folders (`msg`, `from_call`/`to_call`, `rx_time`), the hold fields stay. Before, the text (`body` of
  `BBSHold.view`) never reached the preview. Code `bbs_center_facade._hold_item`; test
  `tests/test_bbs_center_hold_text_p121.py`.
- **Load:** port threads only copy frames into a bounded queue. The work is done in the BBS cycle (every 2 s).
- **Counters:** the GUI (menu PMS/BBS > BBS settings > Passive forward) shows the totals "taken over" and "dropped"
  (`bbs_pf_stats` from `PassiveForward.stats()`, counters `rx_*` and `drop_*`). Single reasons are only in the
  BBS log, each with the BID. There is no display at the prompt or in `FWDINFO`.
- **Not yet:** the plain ASCII/MBL forward without FBB proposals (stage 1b).
- Code: `bbs/bbs_passive_fwd.py`, hook `PoPTCore.add_monitor_listener`; config in `cfg/default_config.py`.

| Key | Default | Meaning |
|---|---|---|
| `passive_fwd` | `False` | main switch; a config import never switches it on |
| `passive_fwd_calls` | `[]` | listed stations (base callsigns); both ends of a session must be listed |
| `passive_fwd_hold_p` | `True` | hold private mail taken passively until the sysop releases it |

### 3.7 Outgoing forward over the own node (R48)

- **What it is:** node and box run in one PoPT. A partner with `fwd_via_node` (default off) is called the TNN way:
  the box connects its own node over a local link (no frame, no port) and sends the connect script, by default
  `C <dest_call>` (the partner's port only with `fwd_node_port`, see below). The node finds the way (radio, AXIP,
  NET/ROM L4). The box needs neither the neighbour nor an
  AXIP address; `via_calls` and `axip_add` are not used and not checked for the partner.
- **Flow:**
  1. `core/routing/local_link.connect_outgoing(engine, box, channel, port_id)`: a pair of local link sessions.
     The uplink is the box's own outgoing session; the target runs the node CLI with the box as its user
     (proven call, its user DB rights). Refused: no node station, box is no station of this PoPT, box = node,
     node switched off or without CLI.
  2. The forward task (`AutoConnTask`, `via_node`) sends the script steps on the uplink.
  3. The node's answer `*** connected to <call>` (TNN format, also `ALIAS:CALL} Connected to`) moves the uplink to
     the partner: only after our own connect command, inside the window, only the call of that command
     (`fwd_connect` rules, same as an AX.25 link). `reconnected to` takes nothing. An alias as target makes the
     call unproven.
  4. The forward starts on the uplink (`init_tx_fwd`). From then on no line is looked at (`rx_gap`).
  5. When the node's link to the partner ends (object reference, not text), the uplink sends nothing more and is
     closed at once (Security SOLL BBS-40): no forward rest goes into the node CLI under the box's call.
- **Port:** `port_id` of the partner stays mandatory. It is the forward port for the limits per port (block time,
  send limit, connection limit); the local link carries it, no frame goes out on it. The node CLI applies the
  filters of that port (`link_port_allowed`): a Telnet port with `link_ports` would restrict the `C`. Use the
  port the node normally reaches the partner on.
- **Call at the partner:** the node connects on with the user's call, i.e. the box (also over L4 when both ends are
  PoPT: user call in the CONREQ, downlink with that call). A TNN node at the far end may change the SSID on its
  downlink (classic NET/ROM: 15 - SSID); not yet checked with a capture.
- **Incoming:** unchanged. A partner that connects the node and then `C <box>` is followed back over the local
  link to its way at the node (R47, `bbs_fwd_partner.local_origin`).
- **Not:** the user's own local link (node CLI `BBS`) never moves its call by text (`onward_detect` only on the
  uplink of `connect_outgoing`).
- **Connect script step: failure and timeout (R49, KOORDINATION>BBS-84):** each script step (also the default
  `C <dest_call>` over the own node, and a script over a neighbour) watches the node's answers from the moment its
  command goes out until the step is done. Only whole lines count; monitor lines never count (`fwd_connect`).
  - Failure answers end the step at once: the TNN/BPQ forms of WEITER_CONNECT 2.2 (`Busy from`, `Failure with`,
    `Link failure`, `No route`, `Node not available`, `Node busy`, table full, `Port not in use`) and the answers
    of a PoPT node: `*** Failed to connect to <call> …` (L2 retries used up), `*** Link Busy: …` (connect
    refused), `Disconnected fm <call>` (L4), plus TNN's bare `*** DISCONNECTED`. Each may carry `***` or a node
    prefix `ALIAS:CALL}`. Not a failure: `Link Setup to …`, `LOOP DETECTED`, any other text.
  - Reaction: disconnect at once, `connect_fail` counted for the partner, error noted (status, `FWDINFO`), one
    line `Connect Script failed: <call>, step <n>: <answer>` in the BBS log. The task then ends, so a new start
    (scheduler or the sysop) is free again.
  - Timeout: a step that gets neither its `connected to` nor a failure answer ends the same way after
    `fwd_bbs_cfg.<call>.t_o_script` minutes (default 5, 1 to 60; missing or 0 means 5). Before R49 the step waited
    `t_o_dead_conn` (a live partner had 30 min); `t_o_dead_conn` is now only the silence limit of the forward
    session itself. With the failure answers the timeout is only the fallback for a node that does not answer at
    all; a long L2 retry time of the node's port (live: failure after 10 min) needs a higher `t_o_script`.
- **Port of the partner (R49, KOORDINATION>BBS-84), switch `fwd_bbs_cfg.<call>.fwd_node_port`, default off (also
  for entries without the key):**
  - Off: the default script is `C <dest_call>` as before. The node finds the way itself (MH, route) and may take
    NET/ROM L4, as under TNN; several partners run that way.
  - On: `C <dest_call> [<via_calls>] <port_id>` (only when `port_id` >= 0). The PoPT node reads a last word that is
    a number or a port name as the port (TNN form) and connects there directly, it no longer picks the port by MH
    or route (live: AXIP instead of the radio port the partner is heard on). Consequence: no NET/ROM L4 connect for
    this command (the node's routed connect takes only `C <call>`).
  - The switch has an effect only together with `fwd_via_node`; a script of its own (`conn_script`) is sent as it
    is. The onward expectation
  is announced by the script step itself with the exact call, SSID included (step key `expect`,
  `expect_onward_connect`): `fwd_connect.command_target` does not read a trailing port.
- Code: `core/routing/local_link.py`, `ax25/ax25_netrom/local_link.py`, `schedule/tasks/AutoConnTask.py`; tests
  `tests/test_bbs_fwd_via_node.py`, `tests/test_bbs_autoconn_script_fail_r49.py`.

### 3.8 Route explanation and one-time reroute (R50, PRIO 86 stage B)

Message center facade, `bbs/bbs_route_why.py`, `BBS.route_why` / `BBS.reroute`. No protocol change: both act only
on the local forward queue.

`route_why(bid, partner='')` runs the real forward lookup (`_get_fwd_bbs_pn` / `_get_fwd_bbs_bl`) on the stored mail
(`pms_out_msg`: address, R: lines of the header) with a trace list. With a trace:

* every partner of the partner list gets one entry `{partner, reason, arg}` in the order of the list;
* the log lines of the lookup go to DEBUG, the sysop gets no NO ROUTE PN, nothing is written;
* the auto path reads the path table (`fwdPaths`) only.

Result keys: `partner` (default: the first queue entry of the BID, else the lookup's pick), `reason` (`direct`,
`rule`, `auto_path`, `balance`, `manual`), `rule` (the trace reason of the partner), `arg`, `via` / `hops` (auto path),
`learned_at` (always None: the path table is not read with its time), `hold_rule` (index of the matching hold rule
of the reject table or None), `queued` (all queue rows of the BID), `picks` (the partners of the lookup now) and
`candidates` (every other partner with its reason). `{}` if the mail is unknown.

`manual`: the mail waits for a partner the lookup of today's config does not pick (rerouted by hand, moved by
the 58d balance, or the rules changed since it was queued). Partners after the first hit of a PN were not looked at
(`after_pick`): the lookup stops at the first hit, as in the forward.

Trace reasons (text keys `bbs_rw_<reason>`):

| Reason | Meaning |
|---|---|
| direct | the partner is the target BBS |
| rule_call, rule_bbs, rule_h | PN rule: call, BBS, H address (arg: the value) |
| rule_dist, rule_topic, rule_all | BL rule: distributor, topic; rule_all: no partner has distributor/topic rules |
| auto_path | learned route (arg: most current / low hops, via, hops) |
| balance | 58d balance, the fastest partner that is up (arg: the candidates) |
| not_balanced | balance: another partner was faster (arg: the winner) |
| skipped, pn_off, bl_off, on_path | left out, forward type off, already on the R: path / heard passively |
| call_block, bbs_block, h_block, topic_block, dist_block | block rule of the partner |
| global_block | global block list (all partners) |
| no_rule, no_auto_path, auto_off | no rule; route known but auto path off for the partner; auto path off |
| after_pick | not looked at, an earlier partner matched |
| bl_group | BL partner group: another member gets it |

R83-1 C2 (TESTBBS-72): `rule_all` floods - while no partner has a distributor or topic rule, a bulletin goes to
every partner with bulletin forward on that is not on its path, also one with `noConnect` (it gets it when it
calls). One rule at any partner ends this: a partner without rules then gets no bulletins. Queue flag `F` -> `$`
(`bbs_set_fwd_q_fwdActive`) means "taken into the active forward queue", set when the queue is built, without a
session. Test: `tests/test_bbs_bl_flood_rule_all_r83_1.py`.

`reroute(fwd_id, partner) -> (ok, key)`: one waiting entry to another partner, once. No fixed route (stage C).
Checks in this order:

1. the partner is entered (`bbs_reroute_no_partner`);
2. the entry exists (`bbs_reroute_no_entry`) and waits, flag F or $ (`bbs_reroute_not_waiting`);
3. the partner is another one (`bbs_reroute_same`);
4. the partner takes the mail: global blocks, not on the R: path, forward type on, its block rules for call / BBS /
   H address (PN) or topic / distributor (BL). Else the trace reason's key, e.g. `bbs_rw_on_path`. The route rules
   do not matter: the sysop chose the partner;
5. no forward session to the old partner runs (`bbs_reroute_running`): it may be sending the entry.

The move is the one of the 58d balance. An entry loaded into memory leaves the old queue first, then one DB
transaction (`bbs_fwd_q_move`, reserved) hands the row over, else it goes back unchanged. Two results are possible:

* the move worked: `bbs_reroute_ok`;
* the DB did not move it, mostly because the partner has the BID already: `bbs_reroute_not_moved`; a DB error gives
  `bbs_reroute_failed`.

The BBS log gets one INFO line `Reroute (sysop): <bid> moved from <old> to <new>`.

#### 3.8.1 One automatic reroute after a refusal (PRIO 154 T3, R80, sketch P153/P154 3.4, SPEC FIRST)

Status: spec for the Security reading and the tests of DEV-Testwache; no code yet. No protocol change: PoPT acts
only on its own forward queue.

**Trigger** - all of these:

- The answer is a refusal `R`: in the FS line (FBB, B1 too) or the answer code `R` of the W0RLI/MBL forward
  (today's `FWD_REJ` / `FWD_RESP_REJ`). `-` (have it), `=` (later), `H` (held), `E` (error) and a missing answer are no
  refusal and never trigger it.
- It comes in the forward session of a **configured** partner (`fwd_bbs_cfg`), the partner is the session's call
  (`_dest_bbs_call`), never a call from a mail text.
- It answers a proposal **we sent in this session** (SECURITY>BBS-116 SOLL 1): the `R` is matched by its position
  in our proposal block (FBB) or to our open line (W0RLI), never by a BID or a text the partner names. An answer
  without our proposal behind it triggers nothing. Texts of foreign boxes are T6 (3.8.2), not this trigger.
- The mail is a **PN** (type `P`). Bulletins (`B`) and NTS (`T`) never: a refused bulletin is not sent elsewhere.
- The mail has not had its automatic reroute yet (**at most one per BID**, for the life of the mail; it survives a
  restart, see "Memory").

**New way:**

1. The real PN lookup (`_get_fwd_bbs_pn`, the same rules and order as the forward, 3.16 / 3.26) on the stored mail,
   **without**: the refusing partner, every partner on the mail's R: path (`on_path`, as today), every partner that
   already has a queue row of this BID (any flag), every partner that refused this BID before, and every partner
   whose call is blocked now (security ban or `call_block`, SECURITY>BBS-116 SOLL 2).
2. The first hit is the new partner. No hit: no reroute.
3. The refused row keeps flag `R` as today (history: who refused). The BID gets one new queue row for the new
   partner with flag `F` (waiting), its `try` counter 0. One DB transaction: the memory mark and the new row, or
   neither. The mark is an atomic INSERT with the BID as unique key (SECURITY>BBS-116 SOLL 2): when the BID is there
   already the INSERT fails and there is no reroute - two sessions refusing at the same time make one reroute.
4. A reroute never changes a config, a rule or the path table (`fwdPaths`), and never learns a way.

**Undeliverable:** no hit, or the mail had its reroute already (a second refusal, also by the new partner): no new
row, the mail stays refused as today.

**Memory** (`pms_fwd_reroute`, one row per BID): `BID` (key), `from_partner`, `to_partner` ('' when there was no
way), `reason` (`fs_r`; T6 adds `bcm_unknown`), `time` (UTC). A row exists = the BID had its one try. Rows older than
the mail retention go with the mail (or after 90 days at the latest). A config import never writes it.

**Report** (each refusal of a PN that met the trigger):

- Audit (security engine, service `bbs`, action `bbs_fwd_refused`): `call` = the refusing partner, `bid`, `reason`
  (`fs_r`), `rerouted` (`yes`/`no`), `to` (the new partner or ''). No subject, no address, no text.
- BBS log, one INFO line: `Refused by <partner>: <bid> rerouted over <new>` or
  `Refused by <partner>: <bid> no other way (undeliverable)` / `... already rerouted once (undeliverable)`.
- Sysop PN: today's "rejected" PN (`bbs_spn_rejected`) gets one more line: `rerouted over <new>` or `no other way`.
  Throttled as the other forward notes: at most one PN per partner and hour; refusals in between are counted and
  named in the next PN ("and n more").
- Facade (read, for DEV-GUI): the queue rows of the BID carry `refused_by` (the refusing partner) on the `R` row
  and `rerouted_from` on the new row; `route_why` gets `auto_reroute` = `{from, to, time}` or None. The message
  center shows "refused by X, rerouted over Y" / "refused by X, no other way". GUI work: DEV-GUI.
- Route quality (3.5 of the sketch, T5): not in T3.

**Switch:** `fwd_auto_reroute` in the BBS config (user decision N-154-5 with 3.23 / sketch 4.4): **on** for a new
installation, **off** for a taken-over config (a config without the key, after an update or a config import); the
sysop switches it on. Off: refusals as before R80.

**Not:** no reroute of a held mail (`H`), of a local delivery, of a mail of the passive forward, of a sysop PN of
PoPT itself (`*** ... ***`, no loop of notes); never two reroutes; never a reroute to a partner that is not
configured or whose PN forward is off.

Tests (DEV-Testwache, from this text): R -> one new row over the next candidate; an R in a block with a BID we did
not propose -> nothing for that BID; two sessions refusing at once -> one reroute; a blocked partner is no
candidate; second R -> no third row; no
candidate -> undeliverable; bulletin/NTS/H/E/-/= never; refusing partner and R: path partners never candidates;
restart keeps the mark; one transaction (DB error: neither); audit/log/PN texts; throttle of the PN; switch off.

#### 3.8.2 "No route" answers of foreign boxes: pattern 1 (PRIO 154 T6, R80, sketch 3.4, SPEC FIRST)

Status: spec for the Security reading and the tests; no code yet. Texts of foreign boxes are forgeable: they count
only as described here, trigger at most the one reroute of 3.8.1 and never change a config.

**Pattern 1 (OpenBCM, one case in the live data of a real box, anonymised):** a PN that a foreign box makes when it
has no way for a PN of ours.

- Subject: `UNKNOWN:` directly followed by the subject of our PN (no blank in between; the subject compare ignores
  case and blanks at both ends, and our subject may be cut to the length the foreign box allows: a prefix of at
  least 20 characters of ours is enough, or all of ours if shorter).
- In the head block the line `X-Info: This message was generated automatically`.
- The text is empty or only blank lines.
- Both marks (subject **and** X-Info line) are needed; one alone is no pattern.

**Where it counts:** only a mail received in the forward session of a **configured** partner (as 3.8.1), a PN, to
a local user of this box. A mail made here, a passive mail, a bulletin or a mail to a foreign box never counts.

**Matching it to our PN:**

- The reporting box: the call of its `From:` line; its H address from the `From:` line, else from the lowest R: line.
- Candidates: PNs **sent** from this box in the last 30 days (`pms_out_msg`, flag `S+`, a queue row with `S+`) whose
  sender is the recipient of the report (our user) and whose subject matches as above.
- Of those only PNs whose target box is the reporting box, or whose way (the R: line we wrote and the partner it
  went to) can lie behind it: the target box's H address ends with the region of the reporting box (its H address
  without its call), or the reporting box is in the path table on the way to the target box.
- Exactly **one** candidate: a match. None or more than one: only a hint (list, below), never a reroute.

**On a match:** the reroute of 3.8.1 for that BID, reason `bcm_unknown`, with these differences:

- the "refusing partner" left out of the lookup is the partner we sent the PN to (its queue row `S+`), and the
  reporting box is left out too if it is a partner;
- a BID that had its reroute already (3.8.1 or this) gets none: one per mail in all;
- the report mail itself is kept in the user's mailbox as any PN (the user is told); the sysop PN of 3.8.1 says
  "reported as unknown by <box>".

**Hint list (all other possible answers, no automatic step):** a received PN to the sysop or to the sender of one of
our PNs of the last 30 days whose subject holds that PN's subject or BID, and that is not pattern 1. One row in the
list `bbs_noroute_hints` (BID of the hint, BID it may answer, reporting box, time, pattern '' or a later pattern name).
At most 500 rows, the oldest go first; rows older than 30 days go. Read by the message center (DEV-GUI): "possible
answer to <subject> from <box>". New patterns only with a proven case, each in the pattern file with box software,
marks and source.

**Never counts:** the sysop notes of PoPT itself (`*** NO ROUTE ***` and the others); a pattern found in a bulletin;
a report about a mail that was not a PN.

Tests (DEV-Testwache): pattern 1 with both marks -> one reroute; only subject or only X-Info -> nothing; text not
empty -> nothing; cut subject (20 characters) still matches; two candidates -> hint only; reporting box neither
target nor before it -> hint only; not from a configured partner / passive / bulletin -> nothing; a BID that was
rerouted already -> no second; the hint list limits; own sysop notes never.

#### 3.8.3 No-route reports: reaction and own reports [Nutzer 29.12.] (KOORDINATION>BBS-247, SPEC FIRST)

Status: b) built (R82, `bbs/bbs_noroute_react.py`, `bbs/bbs_noroute_block.py`, read by Security first): MUSS 1,
SOLL 1, SOLL 2, block, reroute only with `noroute_reroute`, Hold through `bbs_hold_by_bid` once DEV-DB has it.
Pattern 2 and the NETX ask are not built yet. It extends 3.8.2 (the recognition stays as there, pattern 1 plus the patterns proven by
the DEV-TestBBS captures of FBB and OpenBCM on TEST02/03). The parser is tolerant: a format it does not know is only a
hint (3.8.2 list) plus one INFO line, never guessed.

**a) Own reports (we have no way for a PN that came by forward):**

- Sysop warning: a sysop PN `*** NO ROUTE ***` (existing note) naming the target box, the BID, the sender and the
  partner it came from. Its switch is `noroute_warn` (default on, like the no-route bit of the FBB warning mask in its
  sample config).
- Return to the sender: `bbs_housekeeping.md` 5 (off by default), in the format FBB uses. It goes to the sender's
  box by the normal forward, so mostly back over the partner the PN came from.
- **FBB sends no message of its own to the forward partner** (read in its source and docs, 29.12.): it has only the
  sysop warning and the return to the sender. So there is no extra `*** No route to …` mail to the partner; the
  return is the answer the partner (and the box before it) sees. User 29.12. (KOORDINATION>BBS-248): "the FBB way
  is enough", no own message to the partner.

**Recognised formats** (pattern file with box software, marks and source; new ones only with a proven case):

- pattern 1 (OpenBCM, 3.8.2);
- **pattern 2 (FBB return, read in its documentation and behaviour):**
  - a PN to our user from the reporting box, subject `Undelivered mail in <call of that box>` (case ignored);
  - the text holds, after one blank line, a head line `SP <to> @ <at> < <from>` of our PN and then its subject;
  - the BID comes from that PN found by sender, recipient, target and subject as in 3.8.2 (exactly one
    candidate);
- the OpenBCM forms that the DEV-TestBBS captures show (added after the TEST02/03 run);
- anything else that looks like an answer: hint only, one INFO line, never guessed.

**Captures of DEV-TestBBS (FBB 7.0.15, OpenBCM 1.13 on TEST02/03, 29.12., TESTBBS>BBS-72):**

- FBB takes a PN with an unknown box or H address from its partner with `OK`; nothing is refused in the protocol.
  With bit 16 of its warning mask it writes at once a PN to **its own** sysop (From its own box, subject
  `*** UNKNOWN ROUTE ***`, two lines "Unknown route to …" / "Message #… written by … received …"). Without the bit
  nothing. Nothing goes to the sender or to the forward partner.
- FBB EPURMESS (clock +3 days) archived the PNs without a route but wrote **no** return ("Undelivered mail …").
  Whether the nightly housekeeping of xfbbd writes one is not proven (2 days of real run time needed). Pattern 2
  therefore stays as read in the FBB documentation and is not proven by a capture: its replay test uses a
  constructed sample of that form.
- OpenBCM has no report form of its own. `nounknownroute 0`: `FS +`, delivered locally, no report.
  `nounknownroute 1`: `FS R` in the protocol, no text. That refusal is 3.8.1 (`fs_r`), not a report of this
  section: it never writes a block entry.
- So a report of another box reaches us only as pattern 1 (a real OpenBCM case, 3.8.2) or pattern 2. The FBB
  sysop warning `*** UNKNOWN ROUTE ***` goes to that box's own sysop; when it reaches us at all (a sysop mail
  forwarded to us), it counts as a hint only (its subject is a sysop note, `***…***`).

**b) Reaction to a recognised no-route report of another box:**

**Counts only (SECURITY>BBS-127 MUSS 1):**
- (a) The report came in a forward session from exactly the partner that gets the block. The session partner counts,
  never a call in the text or in an R: line.
- (b) The BID it names is a mail we really handed to that partner: a queue row `S+` to that partner.
- Otherwise it is a hint only (3.8.2 list), with no block and no Hold. So a forger can only block recipients of
  mails that really went over it.

1. **Sysop:** a PoPT sysop PN `bbs_spn_noroute_report`: box, BID, target, what was done (one of the steps below).
   **SOLL 2:** at most one such PN per partner and UTC day, holding all reports of that day (the later ones are
   added to the next day's PN when the day's PN went out).
2. **Block:** the recipient (call@target box of that PN) is blocked **for the forward to that partner**.
   - New per partner list `noroute_block` `{<call@box>: {until, bid, reason, time}}`, at most 200 entries, 30 days
     each (`noroute_block_days`, 1..365).
   - The block works without a sysop confirmation (Security: one recipient, one partner, it expires, it can be
     lifted).
   - The window shows reason, BID and time per entry.
   - **List full (SOLL 1):** nothing new is blocked and no older entry is pushed out. The mail goes to Hold, with a
     sysop hint "block list full" once a day.
   - The PN lookup (3.16 / 3.26) skips that partner for that recipient.
   - The sysop can lift an entry in the BBS window or with the CLI. A config import never writes the list.
   - Stored in `<bbs data>/bbs_noroute_block.json` (0600, atomic), not in the config. The days are the box key
     `noroute_block_days` (K1, 30).
3. **Alternative route:**
   - Only with the switch `noroute_reroute` (box key K1, default **off**, kept and new): the one reroute of 3.8.1,
     without the reporting partner and without every partner with a block entry for that recipient.
   - Switch off, or no other way: the mail is set to **Hold** (`H`, reason `noroute`, held-mail log as R41), so the
     sysop decides. Releasing it (H -> `$`) lets the next forward run route it, the block skipping the reporting
     partner. The DB has no step "hold a mail that is already stored" yet: DEV-DB builds
     `bbs_hold_by_bid(bid, reason, by_call)` (H only from `$`/`S+`, one log row in the same transaction); until
     it is in, the sysop PN says "held: not possible" and nothing else changes.
   - This also changes T6: before it the reroute of 3.8.2 ran without a switch. With the switch off, a pattern 1 match
     now goes to Hold. Default off as the user decided.
4. **Again no route over the alternative:** the same steps for that partner, with its own block entry, and Hold.
   There is no third try (one reroute per BID stays the rule).
5. **NETX:** with NETX on for at least one PoPT partner, PoPT asks the PoPT partners whether they know a route to
   that target (`bbs_netx.md` 3.2.2), at most once per target and day. An answer only gives a suggestion (route
   audit), never a reroute by itself. Not in R82: the kind `ask` has no sender yet (the reader ignores it); the
   received `routes` runs of the partners (`netrep`) already give the route audit what they know.

- **Limits:** at most 20 reports handled per partner and day (more: hint list only, counted), with the rate of 3.8.2
  (T6 day limits) on top.
- **Tests:**
  - b) 1–5 each;
  - MUSS 1: a report from another partner, a report over another session, or a BID we never gave that partner →
    hint only;
  - the full block list → Hold plus one hint a day, no pushing out;
  - one sysop PN per partner and day;
  - the block skips only that partner and that recipient, expires and can be lifted;
  - switch off → Hold with reason;
  - a second report over the alternative → its block + Hold, no third try;
  - NETX ask once a day;
  - unknown format → hint only;
  - Replay tests from the TestBBS captures (FBB, OpenBCM).

### 3.9 File attachments as 7PLUS mails (PRIO 88, stage 1: sending)

`bbs/bbs_attach.py`, message center facade `BbsCenterWrite.send_7plus`. No protocol change: every part is an
ordinary text PN, so every box forwards it (FBB, OpenBCM, BayBox, BPQ). The coding is `doc/protokolle/7plus.md`.

Sending a file:

1. Each file is a regular file; the size is checked before reading and after (read at most limit + 1 bytes).
   The result to be coded has at most 512 KiB (`bbs_attach.MAX_FILE`). Empty: `bbs_7p_empty`; too big:
   `bbs_7p_too_big`; no regular file or not readable: `bbs_7p_no_file`.
2. ZIP (option, on by default; `bbs_attach.pack`): one file becomes `NAME.zip` (deflate, `zipfile`) only when that
   is smaller; a file in a compressed format (`zip`, `gz`, `7z`, `jpg`, `png`, `mp3` … list `PACKED_EXT`) is not
   packed again. Several files (at most 32, `bbs_7p_too_many`) always go in one ZIP, named after the first file,
   also with the option off. Entries: plain names (`safe_name`, a second equal name gets `_2`), no directories,
   rights 0644, no encryption. A ZIP with an encrypted entry, or a file that starts like a ZIP but cannot be read,
   is refused: `bbs_7p_encrypted` (no encryption on the air). At most 8 MiB are read in all; the 512 KiB limit
   holds for the result.
3. Encoding with `sevenplus.encode`, 138 code lines per part (8556 bytes of data, about 9.8 kB of text per mail;
   the 7PLUS manual: some boxes forward only up to 10 kB). Footer time: MS-DOS date/time of the sending.
4. One PN per part with an own BID, stored and queued like a mail written in the PMS (`new_msg`,
   `add_local_msg_to_fwd_by_id`, with the CC table). Body: only the part text, lines end with CR.
5. Subject: `[PREFIX ]NAME.EXT NN/TT 7+`, part numbers with as many digits as the total (at least two),
   at most 80 characters (the title limit of a binary proposal); the name is the plain name of `safe_name`
   (at most 40 characters), the prefix a text of the user (at most 30 characters).
6. PN and bulletins (KOORDINATION>BBS-159, R69). Any other type gives `bbs_7p_bulletin` and stores nothing.

Bulletins with files (R69). A bulletin is copied to every box of its area, so it has its own limits:

* the switch `attach_bl` (R69, KOORDINATION>BBS-168, user: off from the factory). Only `True` opens it; a config
  without the key (older ones) is off. Off: the day limit counts as 0 (`bbs_7p_bl_day`, `compose_cfg`
  `attach_types` `['P']`). Set up in the BBS settings, tab "Files (7PLUS)" (`guiBBS_Attach_Settings`,
  `attach_model`), with the limits below; `bbs.cfg_apply` checks them (`bbs_cfg_check.check_attach`: booleans,
  whole numbers in range - named, never cut silently);

* one bulletin per part, each with its own BID, to `TOPIC @ DISTRIBUTOR`; it goes by the distributor to the BL
  partners like any own bulletin (`add_local_msg_to_fwd_by_id` without home BBS). No BL partner: part 1 is not
  queued, flag `DL`, `bbs_7p_no_route` (the NO ROUTE PN of an own bulletin as for any SB);
* size and parts, set by the sysop in `pms_cfg` (`bbs_attach.BL_LIMITS`; a value that is not a number gives the
  default, every value is kept in its range): `attach_bl_max_kb` (default 64, 1..512) for the coded data after
  the ZIP step, `attach_bl_max_parts` (default 8, 1..64). Over: `bbs_7p_bl_too_big`, nothing stored;
* a day limit per sender (base call, local day): `attach_bl_day_max` sendings (default 3, 0..50; 0 = no bulletin
  files). Over: `bbs_7p_bl_day`, nothing stored. Counted is a sending that queued at least one part (also
  `bbs_7p_partial`); a refused request does not count. The counter is kept in
  `data/bbs/bl_7plus_day.json` (at most 500 senders, the oldest days go first), so it holds over a restart; a
  damaged file (no JSON, not a dict) is put aside as `<file>.bad` with a WARNING (throttled) and the count starts
  empty - never overwritten silently (SECURITY>KOORDINATION-441 KANN 1; the same for the PN counter);
* the role: the facade command needs operator (3.11), as for a PN.

PN with files per sender and day (R71, KOORDINATION>BBS-170, SECURITY KANN 1 of the SMTP files): `attach_pn_day_kb`
(default 2048, 0..65536; 0 = no limit; a config without the key gets the default from `getNew_BBS_cfg`) is the KB of
PN files a sender (base call, local day) may send, whatever the way: the message center (`send_7plus`) and the
SMTP server (`bbs_smtp.md` 5). Counted is the packed file (after the ZIP step) once per PN recipient, when its parts
went to the forward; checked before anything is stored, over the limit `bbs_7p_pn_day` (SMTP `452 4.5.3 day limit of
PN files reached`), nothing stored. The own station (the sysop stations, the box call) and the BBS sysop are neither
limited nor counted. The counter is `data/bbs/pn_7plus_day.json` (bytes, as the bulletin counter). The box prompt
over the air has no way to attach a file (a user's 7PLUS text is a text mail with the text limits).

Remote GUI (SECURITY>KOORDINATION-253 S2): `paths` reads files of the PoPT computer. Over the network that would be a
file browser, so a command for this facade is local only; a network client may only send `files=[(name, bytes)]`.

All checks run before the first mail is stored. Part 1 checks the route: if it is not queued (no route), it gets
flag `DL` and nothing else is stored (`bbs_7p_no_route`). A later part that is not queued (DB error) stops the
sending: `bbs_7p_partial` with the MIDs of the parts that went, one ERROR line in the BBS log. Success:
`bbs_7p_ok` with the MIDs, one INFO line. Any other error: `bbs_7p_failed`.

Receiving: section 3.10. Not yet: `.err`/`.cor`, binary mails (stage 3, only after a test against a real
FBB/OpenBCM).

### 3.10 File attachments: receiving 7PLUS parts (PRIO 88, stage 2)

`bbs/bbs_7plus_rx.py` (`SevenPlusInbox`, one per BBS: `BBS.sevenplus_inbox()`), facade
`BbsCenterRead.attachments()` / `attachments_pending()`. No protocol change.

Taking a mail (`BBS.note_rx_mail`, called after the mail is stored: forward receive, passive forward, local
delivery). This runs in the receive thread and only looks; it never raises:

* a PN (`P`) to an own call (sysop stations, BBS sysop; SSID ignored), or a bulletin (`B`, R69): its topic is the
  receiver (at most 12 characters; an empty topic is not taken). Not held (flag `H` / `hold`). For bulletins
  every limit below holds as for a PN: per sender and in all;
* the text has at most 160 KiB and contains ` go_7+.`;
* the mail goes into a queue of at most 200 entries (full: dropped, one WARNING until it drains) and wakes the
  worker thread `BBS-7plus-RX`. Everything below runs there.

Collecting:

1. The header lines give the file key (8.3 name, size, parts) and the part numbers. They are only grouped here;
   the decoder checks them. A size over 1 MiB (`MAX_RX_FILE`) is not collected (INFO).
2. Each mail text is written to the spool `data/bbs/files/.spool/<SENDER>/<key>/NNNN.7p` with `meta.json`
   (parts found, BIDs, sender, receiver, first time). A BID already there is skipped; a mail without BID is
   recognised by the SHA-1 of its text. The spool survives a restart. Limits: 8 open files per sender, 4 MiB
   spool per sender, 32 MiB in all (over: WARNING, not collected).
3. When every part number is there, all texts of the key are decoded with `sevenplus.decode_mails`. A repair
   needs a token of the sender's `RepairBudget` and of one global budget for all senders (64 per 10 min). The
   table of sender budgets keeps 1000 senders and drops the one used longest ago, never all. Complete: stored,
   spool group removed. Damaged lines: one INFO line, the group waits; a second copy of a part (any BID) is used
   line by line. At most 8 decodes per file without success; after that only a new part number decodes again.
4. Groups older than 14 days are removed (INFO with the missing parts); checked at most once an hour.

Storing: `ax25_ft.ft_rx_guard.RxFile` into `data/bbs/files/`: plain name (`sanitize_filename`, the long name of
the 7PLUS header if sent), created exclusively, never overwritten (`name_1.ext` …), rights 0644, never run or
opened by PoPT. Limits, counted from the disk (files and bytes under `data/bbs/files/` without the spool and the
dot files, unpacked entries included): at most 500 files and 64 MiB; at most 100 files in 24 h from all senders
and 20 per sender. The index `.files.json` keeps the last 500 entries: name, bytes, sender, receiver, BIDs,
time, repaired lines, unpacked names, unzip result; with the file limit it never forgets a stored file.

Bulletin files (R69, SECURITY>KOORDINATION-417): they come from the whole network, from senders that cannot be
trusted, so they have a share of their own. A flood of them never stops the PN files to this station:

* their parts wait in a spool of their own, `data/bbs/files/.spool_bl/<SENDER>/<key>/`, at most 16 MiB
  (`BL_MAX_SPOOL`, half of the 32 MiB that hold for both spools together). The limits per sender (8 open files,
  4 MiB) hold in each spool;
* stored bulletin files take at most half of the folder: 250 files and 32 MiB (`BL_INDEX_MAX`, `BL_MAX_STORED`),
  counted from the disk for the index entries marked `bl` (unpacked entries count; a file the sysop removed no
  longer counts). Unpacking a bulletin ZIP fits the room left in this share;
* at most 50 bulletin files a day (`BL_FILES_PER_DAY`, half of the 100 for all files);
* repairs of bulletin parts take a token of a global budget of their own, not of the one of the PN.

PN files keep every limit for all files together, so they can still use the whole folder.

Trust: the sender is the From of the mail. Whoever writes a mail chooses it, so it is not trusted. The protection
comes from the global limits (spool, disk, files a day, the global repair budget); the limits per sender only
keep one honest sender from taking all of it.

ZIP: stored as it came. Unpacking only with `pms_cfg['attach_unzip'] is True` (default off; set in the tab
"Files (7PLUS)" of the BBS settings, R69). Into the folder `<stem>_zip/` (taken: another unique folder). Refused, and the ZIP stays
packed, with the reason in the index and one WARNING:

* not readable; more than 64 entries; an encrypted entry; a link entry;
* more than 8 MiB declared unpacked (`too big unpacked`);
* declared unpacked more than 100 times the ZIP, or an entry over 64 KiB more than 100 times its packed size
  (`packing ratio too high`);
* an entry gives more bytes than declared (each entry is read with a counter);
* the declared entries do not fit the room left in the file folder (bytes or files): `file folder full`.

Entries are stored with plain names only (folders in the ZIP are dropped), through `RxFile` as above.

### 3.11 File attachments in the S2 facade (PRIO 88, stage 4)

`bbs/bbs_ui_port.py` registers the attachments for the message center (`core/ui_port/REGISTRIEREN.md`). All of
them need the role operator (sender calls are QSO content) and are local only. A network release is DEV-Security's
(S3). `bbs.attach_folder` and the paths of `bbs.attach_send` are places on the PoPT computer, so they stay local.

| Name | Kind | Arguments | Answer / effect |
|---|---|---|---|
| `bbs.attach_files` | snapshot | - | the index of 3.10, newest last; time in epoch seconds; the name as `file`, the unpacked names as `files` |
| `bbs.attach_pending` | snapshot | - | files being collected: sender, receiver, name83, size, total, parts, first, missing (part numbers not found yet), expires (epoch: first + 14 days, then the parts go) |
| `bbs.attach_plan` | query | sizes (bytes of the chosen files), zip (true), typ ('P') | R69: the send window's estimate `{parts, too_big, minutes_1200, bytes}`, see below |
| `bbs.attach_get` | query | name, offset (0), length (32768) | `{file, size, offset, data (base64), eof}` |
| `bbs.attach_folder` | query | - | the folder of the received files |
| `bbs.attach_send` | command, slow | from_call, to_call, paths, to_bbs, zip (true), prefix, home_bbs, typ ('P') | 3.9: typ `P` (PN) or `B` (bulletin: to_call the topic, to_bbs the distributor); else refused |

* The snapshots are built again on the UI event `bbs_attach_changed` (no fields). The inbox's worker publishes it
  after it took a mail or removed an expired group. Without the event they are built every 30 s.
* File names go out only under `file` / `files`. The leak scan of the facade takes values under these keys as
  file names; under `name` a received `logbook.adi` would look like a host name.
* `bbs.attach_get`: only names of the index (a stored name or one of its unpacked names). The path must stay below
  the folder after resolving links, and it is opened without following a link. Length 1..32768, offset >= 0;
  anything else is refused.
* `bbs.attach_plan` (R69, KOORDINATION>BBS-160): 1..32 sizes (int >= 0), so the 7PLUS formula stays in the core
  (`bbs_attach.estimate`). Data: the sum of the sizes, for several files plus 76 + 2 * 40 bytes a ZIP entry and
  22 (always one ZIP). Code lines `ceil(data / 62)`, parts `ceil(lines / 138)` (at least 1), mail text
  `lines * 70 + parts * 140 + 70` bytes (as `sevenplus.encode`), `minutes_1200` that text at 100 bytes a
  second. An upper bound: a ZIP is taken as stored, deflate only makes it smaller. `too_big`: no data, over 512 KiB
  or 255 parts, the sum over 8 MiB; for typ `B` also over `attach_bl_max_kb` / `attach_bl_max_parts`. Bad sizes or
  typ: refused (ValueError). Works with the BBS off (default limits).
* `bbs.attach_send`: 1..32 paths of at most 4096 characters. Sends of different receivers do not wait for each
  other (job key `to_call`). A failure ends the job with the `bbs_7p_*` key as error text. `bbs_7p_partial` adds
  the MIDs of the parts that went: `bbs_7p_partial: 5 6`.
* BBS off: the snapshots answer `[]`, the queries and the command fail with `BBS is off`.

The same module carries the BBS overview of the main window (GUI-294 Q11). Both need the role admin: the
overview has the hold count and error reasons that may name addresses, and the actions are the sysop's.

| Name | Kind | Arguments | Answer / effect |
|---|---|---|---|
| `bbs.state` | snapshot | - | `BBS.get_status_snapshot()` without `ts`, plus `on`; `{'on': false}` when off |
| `bbs.action` | command | action (`block`, `unblock`), call | `fwd_block` / `fwd_unblock`; forward now is `bbs.fwd_start` |

* `bbs.state` is built every second (memory only), at once on `bbs_changed`. The build time is left out, so
  a new version comes only with a real change.
* `bbs.action` publishes `bbs_changed(what='status')`. A failure gives `refused`. The call is taken in
  capitals, 1..9 characters.

### 3.12 Compose window in the S2 facade (Fern-GUI S2 order 6)

Module `bbs/bbs_ui_port_msg.py`. Everything is role operator and local only. The two commands are slow:
the DB is written in the core's worker.

| Name | Kind | Arguments | Answer / effect |
|---|---|---|---|
| `bbs.compose_cfg` | query | - | `{user, regio, home_bbs, attach_on, attach_types}`: the own BBS call, the region, the home BBS choice; R69: attach_on (files can be sent: the BBS is on), attach_types `['P']`, `['P', 'B']` when the sysop allows bulletin files (`attach_bl_day_max` > 0), `[]` when the BBS is off |
| `bbs.msg_save` | command | msg, mid (0), send (false), home_bbs ('') | saves; with send also queues for the forward |
| `bbs.template_save` | command | row, mid (0) | `BbsCenterWrite.save_template` (flag VL) |

* `msg` carries sender, sender_bbs, receiver, recipient_bbs, subject, cc_add, message_type (`P`/`B`),
  encoding and text (lines with CR). The window builds these fields as it did before. The core encodes the text
  and writes it.
* `mid` names an own draft (flag `E` in the outbox); only then is that draft saved again. Any other mid gives a
  new message. This covers a received mail that is answered or forwarded: the old window wrote into the outbox
  row with that number.
* Answer: after saving, `bbs_msg_saved(mid, sent=False)`; after queueing, `bbs_msg_saved(mid, sent=True)`;
  then `job_done`. Slow jobs run one after the other, so the `bbs_msg_saved` right before a job's `job_done`
  belongs to that job.
* Failures: `not saved`, or `not queued` (the draft stays), `unknown home BBS`, `BBS is off`. A field that
  is not known or not text, or that is too long, is refused (subject 200, text 1,000,000 characters).
* The CC copy is a second `bbs.msg_save` with mid 0, which the window sends after the first succeeded.

### 3.13 Message center in the S2 facade (KOORDINATION>BBS-104)

Module `bbs/bbs_ui_port_center.py`. Each name is one method of `BbsCenterRead` / `BbsCenterWrite`; their rules
stay as they are (own calls, fail closed, N5). Everything is local only.

| Name | Kind | Role | Arguments | Answer / effect |
|---|---|---|---|---|
| `bbs.folders` | read | operator | - | `[{folder, new, total}]` |
| `bbs.msg_list` | read | operator | folder, before_id (0), limit (50, max 100), rubric (''), partner (''), query ({}) | `{items, next, total}` |
| `bbs.msg_read` | read | operator | folder, key | one mail or None; an incoming mail has `text_incomplete` (B9, R83: the repair B0.17 marked its text as not complete, `pms_in_mark` `TEXT_INCOMPLETE`) |
| `bbs.rubrics` | read | operator | - | the rubrics with counts |
| `bbs.queue_partners` | read | operator | - | the partners with waiting mail |
| `bbs.route_why` | read | operator | bid, partner ('') | `BBS.route_why`, `{}` when unknown |
| `bbs.center_status` | snapshot | operator | - | `{new, queue, active, hold, fwd_on}` |
| `bbs.msg_flag` | command | admin | bid, mark (`I`/`A`), on | `set_flag` |
| `bbs.msg_set_new` | command | admin | bid, on | `set_new` |
| `bbs.msg_delete` | command | admin | folder, keys (1..50) | `delete` |
| `bbs.msg_restore` | command | admin | keys (1..50, `[mid, 'IN']`) | `restore` |
| `bbs.msg_release` | command | admin | bids (1..50) | `release` |
| `bbs.msg_dequeue` | command | admin | fwd_ids (1..50) | `dequeue` (flag DL) |
| `bbs.msg_reroute` | command | admin | fwd_id, partner | `reroute`; the error is the text key |

* The reads are database queries. They are registered as soon as the facade has slow queries with a result
  (DEV-Core). Until then `READS` holds them, and the tests call them directly as a stand-in. They never run as
  a short job in the core round.
* A key is a mid (int), a bid or fwd_id (text, in `fwd_q` / `hold`), or `[mid, 'IN'/'OUT']` in the trash. query is
  `{subject, from, to}` or `{text, fields}`, as `BbsCenterRead.list` takes it.
* The whole answer, list rows included, is packed as `streams.pack` writes it: bytes (subject, header, msg) as
  `{'__bytes__': hex}`. The window unpacks with `streams.unpack`.
* Times (BBS-107/112): `time`, `rx_time` and `tx_time` of rows and mails are epoch numbers (float) or `None`, never
  text. The DB keeps naive times of two kinds and is not migrated, so each field is converted by its kind:
  `rx_time`, `tx_time` and `time` in the out folders (and trash `OUT`) are local time (`time.mktime`); `time` of
  a received mail comes from its R: line and is UTC (`calendar.timegm`), except for an own local mail in the in
  table (`from_bbs` = own BBS), which has the local time of its out row. Empty or unreadable: `None`.
* The writes are slow. Each one publishes `bbs_changed(what='mail')`. The writer's `(False, text)` becomes
  `JobFailed(text)`.
* The own PMS call is `bbs.compose_cfg`'s `user`, send now is `bbs.fwd_start`, a draft is `bbs.msg_save`, a
  template is `bbs.template_save`, and the attachments are `bbs.attach_*`.

### 3.14 Time windows per partner (Block A)

Per partner, in `fwd_bbs_cfg[CALL]` (`bbs/bbs_fwd_window.py`, KOORDINATION>BBS-44):

| Key | Outside the window |
|---|---|
| `conn_window` | no outgoing connect to the partner for any reason (queue, beacon, schedule) |
| `pn_window` | personal mail is not offered and not taken into the next queue |
| `bl_window` | bulletins: the same |

- Format: `{'window_from': 'HH:MM', 'window_to': 'HH:MM', 'window_days': [0..6]}` (0 = Monday), as the
  scheduler. Empty `window_from` / `window_to` = always (default). `from > to` runs over midnight; `from == to`
  = the whole listed days. Local time. A bad window counts as always (the settings refuse it:
  `bbs_err_window`, `bbs_err_window_days`).
- Mails outside a window stay in the queue (no flag). A partner that calls us is always served; only the types
  outside their window are not offered.
- The schedule of the partner gets its call window (`with_conn_window`), so a scheduled run outside it is
  skipped. A start by the sysop with `force` ignores the window.
- Mails waiting for a window more than 24 h (`OLD_WARN_H`): one warning in the BBS log.

#### 3.14.1 Planned call only with mail in the queue (B38, user decision D5)

- Partner switch `fwd_only_queue` (bool, `getNew_BBS_FWD_cfg`, kept and new `False`). Off: the schedule calls the
  partner always, also to fetch mail (as before). On: a planned call - the scheduler's slot and its catch-up - is
  skipped while no entry of the partner's queue has an open flag (`F`, `S=`, `SW`, `$`; PN and bulletins);
  `H`/`S+`/`S-`/`DL` do not count. Only `True` switches it on.
- The slot is used up (no retry within it); the planner history shows the reason `queue_empty`
  ("no mail in the queue").
- Never asked: the sysop's start (`fwd_now`, "start forward now", all partners), the weekly reachability probe
  (3.24) and the start by a partner's MAIL beacon (`fwd_on_beacon`). The global switch "outgoing calls" and
  `noConnect` stay above it (with `noConnect` the switch is greyed).
- Where: `BBS.fwd_slot_wanted(call)`, asked by `schedule/popt_sched_tasker.py` after the backoff
  (`_fwd_wanted`; a BBS without it, or an error: the call goes). GUI: BBS settings, tab Partner, group Forward,
  one choice "Call: always / with mail / never" over `noConnect` and `fwd_only_queue` (never = `noConnect`,
  the trigger is kept; a check box of its own did not fit the group at 1280x720 with +10 % fonts).
- Tests: `test_bbs_fwd_only_queue_b38`.

### 3.15 R: lines of an imported mail into the forward header (KOORDINATION>BBS-151, PRIO 98)

Status: **built** (spec released by KOORDINATION>BBS-152, 2026-12-26; spec tests of DEV-Testwache
`tests/test_proto_bbs_import_rlines_tw.py`, own tests `tests/test_bbs_import_rlines_r67.py`). Replaces the "stay in
the text" rule of `bbs_mail_import.md` 5. Code: `bbs_mail_import.r_block`, `r_header`, `header_r_lines`,
`R_LINES_MAX`, `R_LINE_CHARS`; `bbs_main._import_r_block`, `add_local_msg_to_fwd_by_id`; `db_main.bbs_insert_new_msg`
(writes `header`).

Today an imported mail keeps the `R:` lines at the start of its text. The forward puts our `R:` line, a blank line
and `From:`/`To:` before it, so a partner sees only this box as path and the old `R:` lines as text. FBB moves
them into the header. PoPT will do the same for the mail import.

Which lines (the "R: block"):

- The text lines from the first text line on that `bbs_net_data.parse_r_line` reads (a call and an address after
  `@`), one after the other. The first line that is not such a line ends the block; a blank line too (the same
  rule as `bbs_mail_import.origin_bbs` today). Lines are compared after CR LF / LF -> CR.
- A moved line is written as a partner reads it: blanks and tabs at its ends cut, tabs inside as blanks, `r:` as
  `R:` (R67 hunt: the path list and FBB take `R:` in column 1 only). A line of blanks right after the block counts
  as the one blank line that is cut.
- A text that starts with a blank line or with anything else has no R: block: nothing changes.
- At most `R_LINES_MAX` = 50 lines, each at most 255 characters, ASCII only. A block beyond one of these limits is
  **not** moved; the mail goes out as today (lines in the text), one line in the BBS log.

What happens at the import (store step, `bbs_main._mail_import_task`):

1. The sender BBS comes from the lowest line of the block, as today (`origin_bbs`).
2. The block is cut out of the text, together with **one** blank line right after it, if there is one. The rest of
   the text stays byte for byte. `message_size` is the size of the rest.
3. The block is stored in the `header` column of `pms_out_msg`, in the form of a received mail's header:
   `<subject> CR LF <R: lines, CR LF each> CR LF From: <sender>@<sender BBS> CR LF To: <receiver>@<BBS> CR LF`.
   No new DB column.
4. A text that is empty after the cut is refused, as an empty text is today (into `.failed`, reason in the PN).

At the forward (`bbs_fnc.build_msg_header`, the branch for a stored header): our `R:` line goes right below the
subject line, above the moved lines, as for a received mail. The partner gets:

```
<subject>
R:<now> @:<this box> #:<MID> $:<BID>      <- ours, on top
R:<line 1 of the block>                   <- the moved lines, in their order
...
<blank line>
From: <sender>@<sender BBS>
To: <receiver>@<BBS>
<blank line>
<rest of the text>
```

Consequences:

- **Path check:** the moved lines are the path of the mail. A partner whose call is in one of them does not get
  the mail ("already on the R: path", 3.8 step 4), the same as for a received mail. The out table has no path
  column: when the mail is queued, the R: lines of its stored header are its path (`header_r_lines`).
- **Own box in the block:** the mail was here already (a loop). Decision of KOORDINATION (BBS-152): the mail goes
  into `.failed`, the reason "own BBS in the R: lines" is in the refused text of the PN, plus a BBS log line. This
  holds for every line of the block, also for a block beyond the limits (it is a loop all the same).
- **Times:** the lines are taken as they are; their dates are not checked and not changed. The message center
  shows the time of the out row (local), as for every own mail.
- **Drafts:** a mail stored but not queued (`bbs_mail_import.md` 4.) keeps the header; sent again from the drafts
  it goes out with it.
- **Local mail:** a mail for this box itself is stored with the header, as a received one; the reader shows the
  text without the R: lines (`display_body`).
- **Other ways of entering mail** (SP/SB in the box, compose window, web) do not change: R: lines typed there
  stay in the text (only the import comes from another box).
- No change to FA (binary): the header goes into the compressed data the same way.

Tests (DEV-Testwache, from this text): block found and cut (one blank line after it, not two); no block (blank
line first, bad line first); limits (51 lines, a line of 256, a non-ASCII line) leave the text alone; sender BBS
unchanged; header form; our R: line on top in the built forward header; a partner on the path left out; empty text
after the cut refused; drafts keep it; the other ways unchanged.

#### 3.15.1 R: lines of a received mail into the way table (KOORDINATION>BBS-202, JAGD_R_ZEILEN_R79)

The way table (`fwdPaths`, `fwdNodes`; pn_auto_path 1/2) and the path check (`get_pathlist_fm_header`) read the R:
lines with one parser, `bbs_fnc.r_hops` on `bbs_net_data.parse_r_line`:

- only lines that start with `R:` (any case); the address is the first field with `@` (`@:` or BPQ `2620@`), never
  an `@` later in the line; upper case; no hop without a call; a box that stamps twice in a row counts once;
- the way table takes at most `HOPS_MAX` (30) hops of a mail, the path check all of them;
- `lastUpdate` is the time of the newest R: line (UTC), never later than now, without one the arrival; a way seen
  again never moves its time back (an old mail arriving late does not make its old way the most current);
- regions: the last two always at the end (`DEU.EU`), the call never in a region; a region over 10 characters
  gives no regions; every value fits its MySQL column (node 10, Address 30, path 300, hops at most 30); an address
  over 30 characters keeps the node with its call only and does not go into the user DB; a failed insert logs one
  warning (throttled) and is never raised;
- a mail whose R: lines hold the own box (a loop) teaches no way: the own box is never a node, never a destBBS and
  never goes into the user DB;
- K1: rows of older versions stay as they are (nothing deleted); the lookups compare calls in upper case and read
  a way that is there in lower and upper case as one.
- route audit B3 (KOORDINATION>BBS-214/215): a row with the own box comes from before R79 and before the BID table
  (PRIO 58a: a mail whose original was gone came in again). Today impossible, so it is no loop: `bbs_routes`
  hides it (no B3, no pair state `loop`, no KPI Loops) and counts it per destination in the detail
  (`ra_d_bbs_own_old`). It is not deleted (the sysop decides on real data). B3 is a foreign box twice in a path
  seen within `window_days`, one suggestion per destination (the newest path, the count, the boxes), risk low.
  The table is never pruned (no age limit): open retention question, PRIO 164.
- route audit B3, twice in a row (KOORDINATION>BBS-295, user): a box that writes two R: lines one under the other
  when it makes a mail (BCM / obcm: `... $:<BID>` and `... obcm ...`) is in the path once. Only the same call with
  other boxes between is a loop. Learning squeezes since R79 (above); rows learned before keep `A>A` and are read
  squeezed (`fwd_route_data._paths`, `bbs_routes.norm_paths` / `squeeze`, one hop less), nothing migrated. The same
  holds for B3, the pair state `loop` and with it bbs_netx_auto, `twice` and `is_loop`.
- copies of the CC list (`CP <call>: `, `BBS._cc_msg`, KOORDINATION>BBS-297): a copy is a new mail of this box with
  its own BID, so its R: block starts with its own stamp only (FBB: a new mail begins with its own creation line).
  Before, the copy kept the original's R: line with the original's BID under its own (the own box twice in a row,
  two BIDs); the text keeps `Original to <call>@<box>`. Live (anonymised) the three forms of one box twice in a row
  were: stamp + software line (same BID, same time), sent again (same BID, 13 min later) and such a copy - all
  three count as one hop (`squeeze`).

- the receive parser (`split_fwd_message`, `parse_path_line`, the stamp check of the forward) reads `R:` in any
  case too (`bbs_path.is_stamp`, KOORDINATION>BBS-285 K3): an `r:` line is no title extra line, its hop is in the
  way, and the own R: line goes above it;
- an R: line is kept **byte for byte** (KOORDINATION>BBS-284 K1): the stored way and the forwarded line are the
  received bytes (Latin-1 lossless), a sign outside ASCII is never dropped; number and host are read as before
  (ASCII). The `$:` BID is read in Latin-1 like the BID of a proposal (`prop_bid_ok`: printable Latin-1, no
  control sign; KOORDINATION>BBS-287), so it matches the proposal and the mail is known by it.

Tests: `tests/test_tw_r_lines_fwd_paths_r79.py` (R1-R9, DEV-Testwache), `tests/test_bbs_rlines_ways_r79.py`,
`tests/test_bbs_rlines_korpus_r82.py` (DEV-TestBBS), `tests/test_bbs_rlines_k123_r82.py`.

### 3.16 Order of the PN route choice: the direct partner before H rules (KOORDINATION, R68, spec first)

Status: **built for R68** (`bbs_main._pn_lookup`, `_route_changed`; route_why reason `h_after_named`). Tests:
`tests/test_proto_bbs_pn_direct_first_tw.py` (DEV-Testwache, from this text).

**Today (up to R67)** `_pn_lookup` walks the partner list once, in list order, and takes the first hit. Per partner,
after its blocks: direct (the partner is the recipient BBS), call rule, BBS rule, H rule. A partner earlier in the
list with an H rule that matches the address (e.g. `DEU`) therefore wins over the direct partner later in the list:
`SP MD3USR @ MD3BBS.#TST.DEU.EU` goes over the hub, although MD3BBS is a partner of its own. After the list:
AutoPath (if on), else NO ROUTE. Since R67 an address without hierarchy (`@ MD3BBS`) is looked up the same way
(H rules cannot match it).

**Why change it.** A rule that names the target (the partner itself, its BBS call, the receiver's call) says more
than a rule for a whole region. A sysop who adds a partner expects its mail to go to it. In FBB the neighbour's own
call is a destination of its block too (`A <call>` plus `B` lines) and H routes are the region fall-back.

**Compared with FBB (DEV-TestBBS case D1, both block orders):** FBB has no rank between its blocks. A PN waits
at every partner whose block matches (`B` or `H` line) and goes out exactly once, to the first of them that gets
a session; then it leaves the other queues. PoPT picks one partner by a fixed rank instead (below), not "who comes
first". Both give one copy only, so a PoPT box and FBB partners never send a PN twice.

**New order (R68).** Global blocks first, as today. Then:

1. **Named pass**, partner list in list order, first hit wins: per partner its blocks (PN off, on the path, call /
   BBS / H block), then direct, call rule, BBS rule (`alt_route` as today: call and BBS rules do not count for an
   alternative-route partner, direct does). H rules are **not** looked at in this pass.
2. **Region pass**, list order, first hit: the H rules, as today (blocks again per partner).
3. AutoPath, then NO ROUTE, as today.

So an explicit call or BBS rule of an earlier partner still wins over a later direct partner (unchanged); only the
H rule moves behind them. BL routing does not change.

**Not silently rerouted.** A station whose H rule lies before the direct partner on purpose (e.g. the direct link is a
slow radio path, the hub is reached over AXIP) would see its PNs move. Therefore:

- **No switch.** The way to keep the old route is already there and is the explicit one: a BBS rule `MD3BBS` at the
  hub, placed before the direct partner (pass 1, list order). A switch for the old order would keep two route
  logics alive and is not needed.
- **First time, per pair:** when pass 1 picks partner X (direct, call or BBS rule) and an earlier partner P had a
  matching H rule (so up to R67 the mail went to P), the box logs one WARNING
  `PN <bid> to X now (direct|rule), up to R67 over P (H <el>); to keep P: BBS rule <recipient BBS call> at P`
  and sends the sysop one PN (`bbs_spn_t_route_changed`, station language, 3.15 rules for subjects). Remembered per
  pair (P, X) across restarts (BBS config `pn_route_change_noted`, at most 50 pairs, the oldest dropped), so the
  sysop hears it once, not per mail.
- **Daily cap (SECURITY>BBS-63, R68):** at most 5 such notes (WARNING + sysop PN) per calendar day, counted across
  restarts (BBS config `pn_route_change_day` = [date, count]). A pair over the cap is not noted, so it is told on a
  later day; instead one throttled log line gives the number of pairs not told today. Reason: a foreign station
  could push pairs out of the 50 list in turn with changing @ addresses and so cause one sysop PN per mail.
  `pn_route_change_noted` and `pn_route_change_day` are state of this station (local only: not exported, not
  imported, not written remotely or by a settings copy).
- **Changelog** (user part): "PNs to a forward partner go to it directly now, also when an earlier partner has a
  matching H rule; see the log / sysop PN on the first such mail."
- route_why (3.8): an earlier partner whose H rule matched but lost gets the new trace reason `h_after_named`
  (text key `bbs_rw_h_after_named`); the picked one keeps `direct` / `rule_call` / `rule_bbs`.

**Tests (DEV-Testwache, from this text):** hub with H `DEU` before the direct partner → direct, WARNING once and one
PN for the pair, not again for the next mail or after a reload of the noted pairs; BBS rule `MD3BBS` at the hub before
the direct partner → hub (no WARNING); call rule of an earlier partner → that partner; direct partner on the path or
PN off → pass 2 picks the hub; no direct partner → H rule as today; address without hierarchy → pass 1 only (R67
behaviour); alt_route partner: direct counts, its call / BBS rules not; BL unchanged; route_why reasons; the 50-pair
limit.

**DEV-TestBBS case D1 (done, R68):** FBB with a hub block (`H DEU`) and a block of the target itself (`B MD3BBS`),
in both orders, `SP MD3USR @ MD3BBS.#TST.DEU.EU`: the PN waits at both and goes out once, to the first session
(see the comparison above).

#### 3.16.1 AutoPath only from PN ways (PRIO 185, plan BBS G, R82)

Bulletins run over flood ways, not over PN ways: a PN route learned from them is often long or one-sided.

- The learned ways (`fwdPaths`) note when a **PN** last came over them (`lastPN`, DEV-DB f0614bbc2; bulletins
  leave it). Old rows (before the column) have none.
- AutoPath (`pn_auto_path` 1 = most current, 2 = fewest hops) with `pn_auto_path_pn_only` (**default on**) asks
  only the ways with a PN within `pn_auto_path_days` (**default 90**, 1..3650; plan G-F1).
- **No such way:** all learned ways as before (G-F2) - a new installation or a box only bulletins came from still
  gets a route.
- The switch off: all ways, as before PRIO 185. An invalid number of days is an error of `bbs_cfg_check`; a value
  in an old file outside the range counts as 90.
- Both are K1 keys (3.23, `bbs_cfg_compat.NEW_KEYS`, old = factory: on, 90): a kept config without them works as a
  new one. GUI: Housekeeping > "Exchange / reroute ..." > group AutoPath (written only when changed).
- The rest of the order (3.16: rules, H, back route before AutoPath, excluded partners, `pn_fwd_auto_path` per
  partner) does not change. Code: `BBS._auto_path_rows`.

### 3.17 Network data and partner suggestions (PRIO 58c)

PoPT reads the R: lines of the mails it gets and suggests forward partners to the sysop. It never connects for this
and never saves a partner on its own: a suggestion is a text, "accept" only fills the partner dialog
(`bbs/bbs_net_data.py`, tables of `sql_db/db_bbs_net.py`).

Collecting (always on, read only, no network traffic):

* every received mail gives the chain of its R: lines, at most `HOPS_MAX` of them (a loop guard). From the chain
  come the edges `from -> to` per UTC day with their count and the median transit time. A negative transit time is
  dropped, the edge still counts;
* per origin box: through which of our partners and with how many hops its mail reaches us;
* a mail heard passively (3.6) gives only the edges between the other boxes: it never reached us;
* the day in progress is kept in memory, at most `DAY_KEYS_MAX` edges or origins and `SAMPLES_MAX` transit times
  per key, and written to the DB every few minutes. After a restart the median of the day from the DB counts as
  `RESEED_SAMPLES` samples;
* the old mails are read once into the tables (import state `done` before the first monthly PN).

Suggestions, over the last `WINDOW_DAYS` days, strongest first:

| kind | when | subject |
|---|---|---|
| `direct` | a box that is no partner sent us at least `DIRECT_MIN_N` mails on at least `DIRECT_MIN_DAYS` days, with a median of at least `DIRECT_MIN_HOPS` boxes on the way or a median transit time of at least `DIRECT_SLOW_S` seconds, **and** it is reachable for us | the box |
| `second` | with two or more partners: a region (from the H address) sent at least `SECOND_MIN_N` mails, all through one partner | the region |
| `partner_bad` | a partner with at least `BAD_MIN_OFFERS` offers (taken, known and refused) of which at least `BAD_DUP_SHARE` were duplicates (`dup`: our `-` answers, `mail_rx_no`; up to R69 the refusals `mail_rx_rej` were counted by mistake), or at least `BAD_MIN_CONN` connects of which at least `BAD_CONN_SHARE` failed (`conn`); from the forward statistic | the partner |

* **Reachable** is a box known without any traffic: a NET/ROM node with quality above 0 (`netrom`), in the MH list
  with any SSID (`mh`), a heard MAIL beacon (`beacon`). Without one of these there is no `direct` suggestion.
  No source of its own for the passive forward (R70, sketch PRIO 58 rest L4, dropped): it hears only stations
  whose frames reach us directly, and those are in the MH list already. AXIP partners are not a source yet.
* **States** per (kind, subject): `accepted` and `declined` keep a suggestion quiet. `declined` ends after
  `DECLINE_DAYS` days; `accepted` stays.
* **On request:** the button "Suggest partners" in the forward settings, the facade `bbs.suggestions` and
  `bbs.suggestion_state`.
* **Monthly PN:** once a calendar month (UTC) a local PN to the sysop with the open suggestions. It is never
  forwarded and changes nothing. The first month only starts the count. No PN without a sysop call, before the
  old mails are read, or without a suggestion.

### 3.18 Speed and PN distribution (PRIO 58d)

Speed (always measured, `bbs/bbs_status.py`):

* a forward session is clean when no error of the partner was noted after its start;
* a clean session with at least `SPEED_MIN_BYTES` bytes (both directions) and at least `SPEED_MIN_S` seconds gives
  one value in bytes per second. The speed of a partner is the median of its last `SPEED_SESSIONS` values, the
  abort rate counts the last `SPEED_SESSIONS` sessions;
* **down** is a partner that has had errors only, no clean session, for at least `fwd_balance_fail_h` hours
  (BBS setting, 1 to 168, default 6) since the first error after its last clean session;
* the values are shown by `bbs.state` and `FWDINFO STATUS <call>` (2.7);
* **over a restart (R70):** the values, the session results, the start of the down time and the last clean session
  of each partner are kept in `data/bbs/fwd_speed.json` (`bbs/bbs_speed_store.py`). The BBS cron writes it
  atomically when something changed, at most every `SAVE_S` seconds, and once at the stop; never the Tk thread.
  It is read once at the start. At most `PARTNERS_MAX` partners (the ones touched last), the file at most
  `FILE_MAX` bytes; a partner not touched for `KEEP_DAYS` days goes when read. A missing, damaged or too big file,
  or one of another form, means: start empty with one log line. Before R70 the values lived in memory only.

PN distribution (off by default: the switch `fwd_balance_pn` per partner):

* the first partner the PN routing finds (3.16) decides. If it has no switch, or it is the target BBS itself, it
  takes the PN as before;
* otherwise the further hits with the switch are collected, at most `BALANCE_MAX` partners in all. Of those that
  are not down the fastest one wins; unmeasured partners come after measured ones, among equals the rule order
  decides. If all are down, the fastest of all wins;
* **moving:** in the worker, at most `BALANCE_MOVE_MAX` PN per run. A PN waiting for a partner with the switch that
  is down goes to the best other partner with the switch that is not down. It is never a PN for the partner
  itself, and never while that partner has a forward session. The entry leaves the memory queue first, then one DB
  update hands the row over; if that does not happen, it goes back unchanged. A BID is always in exactly one queue.
* the route explanation (3.8) names `balance` and `not_balanced`.

### 3.19 Bulletin partner groups (PRIO 58d)

Without a group every matching partner gets a bulletin (flooding like FBB). That stays the default
(`bbs/bbs_bl_group.py`).

* `fwd_bl_group` per partner: a group name of 1 to `NAME_MAX` characters `A-Z0-9_-` (upper case, other text means
  no group). `fwd_bl_groups_ok` (BBS setting): the confirmed names. The sysop confirms that the members forward
  among themselves.
* A group is **active** when it is confirmed and has at least two members. A group that is not active changes
  nothing.
* A bulletin that fits several members of an active group goes to one of them only: the one the PN distribution
  would pick (3.18, the fastest that is not down). The other members get it through their own network.
* A bulletin with a member on its R: path, or heard passively from a member, goes to no member of that group.
* **Warning:** once a day the worker checks the network data (3.17) of the last `WINDOW_DAYS` days. A member that
  never got a bulletin from another member of its group is told to the sysop as a PN (the same warning again after
  7 days at the earliest). Without edge data nothing is said.
* The route explanation (3.8) names `bl_group`.

### 3.20 Forward network in the facade (PRIO 101 c)

The network view of the route audit (owner of the view DEV-GUI-2) reads the network data of 3.17 through the
query `bbs.fwd_net` (`bbs/bbs_ui_port_paths.py`; data `bbs_main.get_fwd_net`, summing up `bbs/bbs_fwd_net.py`).
Role operator, local only, slow (DB); a release for the net is DEV-Security's call.

```
args  days     int 1..DAYS_MAX (90), default DAYS_DEFAULT (30); else refused (ValueError)
      partner  '' = all, else one BBS call (letters/digits, at most 9): only its edges, the origins via it and
               their boxes
->    {own, days, more,
       nodes:    [{call, haddr, region, first, last, partner, reachable, passive}]     at most NODES_MAX
       edges:    [{src, dst, n, n_bl, med_s, last_day}]                                at most EDGES_MAX
       origins:  [{origin, via, n, med_hops}]                                          at most ORIGINS_MAX
       partners: {call: {bps, runs, aborts, down, fail_since, last_good, balance_pn, bl_group, held,
                         queue: {n, oldest}}}}
```

* The days are the last `days` UTC days including today; the day in memory is flushed first.
* `edges` and `origins` summed over the days, most mails first; `med_s` / `med_hops` the median of the day
  values weighted by their mails. `nodes`: own partners first, then the last seen first; `first`/`last` epoch
  (the tables keep UTC), `region` as `region_of`, `partner` = one of the own forward partners, `reachable` as in
  3.17 (`netrom`, `mh`, `beacon`, '' ; asked only for the boxes sent), `passive` = only heard (src `passive`).
* `partners`: every own forward partner – speed, sessions and aborts of 3.18, `down` after
  `fwd_balance_fail_h`, `fail_since`/`last_good` epoch or None, the switch `fwd_balance_pn`, the active bulletin
  group or ''. R71 (GUI-2>BBS-20): `held` = blocked by the sysop (`BBSStatus.is_blocked`, the lock of the
  schema); `queue` = the open forward entries of the partner (flags F, S=, SW, $; the B5 data of
  `fwd_route_data.queue_of`): `n` and `oldest` (epoch of the first sight in the queue since the start, None
  without one). A queue that cannot be read is left out (`n` 0, WARNING throttled).
* `more` is true when anything was left out: by the maxima, or by the byte budget `RESULT_BUDGET` of the JSON
  form (below the 192 KiB of a facade result): first the weakest edges, then origins, then the oldest boxes.
* Only BBS calls, H addresses and numbers: no BID, subject, text or user call (the tables hold none).
* R71: `haddr` is the H address of the node (until R71 `address`: an address key is redacted for a network
  client below admin, `leaks.ADDR_KEY`). Since the key no longer redacts, the value is checked
  (`haddr_of` in bbs/bbs_fwd_net.py): a BBS call with a digit first, then labels of A-Z 0-9 # -, at most 60 characters, no IPv4;
  anything else (an IP, a host name) becomes ''. `region` is taken from `haddr`.
* Without the 58c tables (old DB layer): only `partners`, empty lists. BBS off: the job fails (`BBS is off`).

Constants of 3.17–3.20 (checked by `tests/test_bbs_spec_58cd_r70.py` against the code):

| constant | value |
|---|---|
| `bbs_net_data.HOPS_MAX` | 30 |
| `bbs_net_data.DAY_KEYS_MAX` | 5000 |
| `bbs_net_data.SAMPLES_MAX` | 101 |
| `bbs_net_data.RESEED_SAMPLES` | 15 |
| `bbs_net_data.WINDOW_DAYS` | 30 |
| `bbs_net_data.DIRECT_MIN_N` | 20 |
| `bbs_net_data.DIRECT_MIN_DAYS` | 5 |
| `bbs_net_data.DIRECT_MIN_HOPS` | 2 |
| `bbs_net_data.DIRECT_SLOW_S` | 21600 |
| `bbs_net_data.SECOND_MIN_N` | 20 |
| `bbs_net_data.BAD_MIN_OFFERS` | 50 |
| `bbs_net_data.BAD_DUP_SHARE` | 0.8 |
| `bbs_net_data.BAD_MIN_CONN` | 10 |
| `bbs_net_data.BAD_CONN_SHARE` | 0.5 |
| `bbs_net_data.DECLINE_DAYS` | 91 |
| `bbs_status.SPEED_SESSIONS` | 20 |
| `bbs_status.SPEED_MIN_BYTES` | 2048 |
| `bbs_status.SPEED_MIN_S` | 1.0 |
| `bbs_main.BBS.BALANCE_MAX` | 8 |
| `bbs_main.BBS.BALANCE_MOVE_MAX` | 20 |
| `bbs_main.BBS.BL_GROUP_CHECK_S` | 86400 |
| `bbs_main.BBS.BL_GROUP_REWARN_S` | 604800 |
| `bbs_speed_store.SAVE_S` | 300 |
| `bbs_speed_store.PARTNERS_MAX` | 200 |
| `bbs_speed_store.FILE_MAX` | 262144 |
| `bbs_speed_store.KEEP_DAYS` | 30 |
| `bbs_bl_group.NAME_MAX` | 16 |
| `bbs_bl_group.WINDOW_DAYS` | 30 |
| `bbs_fwd_net.DAYS_DEFAULT` | 30 |
| `bbs_fwd_net.DAYS_MAX` | 90 |
| `bbs_fwd_net.NODES_MAX` | 400 |
| `bbs_fwd_net.EDGES_MAX` | 1200 |
| `bbs_fwd_net.ORIGINS_MAX` | 600 |
| `bbs_fwd_net.RESULT_BUDGET` | 180224 |

### 3.21 Route of a PN to a box (R71, PRIO 101 c, KOORDINATION>BBS-402)

The network view (DEV-GUI-2) and the route audit rules B6–B10 ask which partner a PN to a box would take and
why: query `bbs.route_why_box` (`bbs/bbs_ui_port_paths.py`, data `BBS.route_why_box`). Role operator, local
only, slow. The same role as `route_why` (3.8), but for an address instead of a stored mail: the lookup of
`pn_route` (3.16, address made whole by `submit.full_address`, the real address check, `_get_fwd_bbs_pn` with
its trace) for a PN `SYSOP@address`. Read only: nothing stored, no queue entry, no sysop PN, quiet log.

```
args  address  str, 1..40 characters of A-Z 0-9 . # - (a BBS call or an H address); else refused (ValueError)
->    {at,                            the address made whole (upper case), else the one asked (not
                                      'address': below admin a network client would get it redacted)
       box,                           its BBS call
       kind: 'pn',
       partner,                       the partner the PN would take, '' if none
       reason,                        the trace reason of that partner (direct, rule_call, rule_bbs, rule_h,
                                      auto_path, balance), else local | no_route | retry | bad_address
       refused,                       with bad_address: the text key of the address check, else ''
       steps:        [{partner, reason, arg}]   the trace, in the order of the partner list
       alternatives: [{partner, reason, arg}]   other partners that would take it: from the trace, else reason
                                                'reroute' - not held, not down, no block rule (rw.refuses with
                                                the global blocks, as the reroute of 3.8); only with a partner
       blocked:      [{partner, why}]           why: a block rule of the trace (call_block, bbs_block, h_block,
                                                global_block, pn_off), held (blocked by the sysop) or down
                                                (only errors for fwd_balance_fail_h, 3.18)}
```

* The lookup stops at its first hit like the forward does: partners after it are `after_pick` in `steps`.
* Texts: `get_strTab('bbs_rw_' + reason)` / `('bbs_rw_' + why)`; the keys `bbs_rw_local`, `bbs_rw_no_route`,
  `bbs_rw_retry`, `bbs_rw_bad_address`, `bbs_rw_held`, `bbs_rw_down` and `bbs_rw_reroute` are new in R71 (11
  languages).
* Only BBS calls, H addresses, text keys and numbers: no user call, BID, subject, IP or port (`arg` is the
  matching rule value of the partner settings: a call, BBS or H part, at most 40 characters).
* BBS off: the job fails (`BBS is off`).

### 3.22 Hold reasons in words and the BBS event log (PRIO 119, R75)

- **Log:** a held mail gets one INFO line with the reason in words and the way to the release
  (`bbs_hold.reason_log`), e.g. `501_MD2AAA held: heard in the passive forward without CRC16 (text forward or B
  without B1/B2), never goes on by itself - release by the sysop: message center > Hold (right click) or BOX RE
  <no>`. Before, the passive forward wrote only `stored <BID> (..., held)` and the regular forward `Hold : BID-MID`.
- **GUI:** the way line of a held mail in the message center keeps its short form (`held: heard PN`); its tooltip
  has the reason in plain text, the switch or rule by the name of its tab and the menu item of the release
  (`hold_view.reason_help`, texts `bbs_hold_l_*` in 11 languages).
- **Event log (core part, `bbs/bbs_events.py`):** a ring buffer in memory (`EVENTS_LOG_MAX` 500, gone after a
  restart) next to the 50 events of the overview (2.7). Every entry `{seq, ts, kind, partner, bid, text,
  severity, detail}`; text at most 200, partner and BID at most 12 printable characters. Kinds: `fwd` (start/end),
  `error`, `block` (from the overview events), `hold` (regular and passive forward), `release` / `discard` /
  `restore` (`BBSHold.apply` with `on_event`), `reject` (reject table), `passive` (a mail taken over), `import`.
  `BBS.note_event` never raises; `BBS.get_events(kinds, partner, severity, since_seq, limit<=500)` answers
  `{events (oldest first), last_seq, more, kinds}` and raises `ValueError` for a wrong argument.
- **Facade:** the query `bbs.events` (admin, local_only: a remote admin may, N172), arguments as `get_events`
  plus `before_seq`; answer `{events, last_seq, first_seq, more, kinds}`.
  - A page holds the newest events of the filter. It ends at `EVENTS_PAGE_BYTES` (160 KiB of JSON), well under
    the wire limit: 500 events with 200 umlauts each would be about 375 KB.
  - `more`: older events of the filter were left out; the next page asks `before_seq` = `first_seq`
    ("weiter ab ...").
  - Polling asks `since_seq` = `last_seq`.
  - The view itself comes with the BBS window (PRIO 120, sketch first).
- Constants (the table is checked against the code, `tests/test_bbs_spec_58cd_r70.py`):

| Constant | Value |
|---|---|
| `bbs_events.EVENTS_LOG_MAX` | 500 |
| `bbs_events.QUERY_MAX` | 500 |
| `bbs_events.TEXT_MAX` | 200 |
| `bbs_ui_port.EVENTS_PAGE_BYTES` | 163840 |

- Tests: `tests/test_bbs_hold_reason_events_p119.py`.

### 3.23 Kept settings stay valid (K1, MUSS, user 28.12. KOORDINATION>BBS-198/199)

Binding for every new forward or routing automatic (PRIO 153/154, NETX, route audit):

- Every forward and routing setting of an older version is taken over **unchanged** and stays usable: partner
  config, call, BBS and H rules, `pn_auto_path`/`pn_fwd_auto_path`, `bl_dist_out`/`bl_dist_not_out`, topics,
  BL groups, time windows, `route_auto`. No migration overwrites or deletes an old value; no old switch goes.
  The sysop's rules always win over an automatic.
- **Rule K1 – "missing" means "as before":** a new key that a kept config lacks counts as **off** (or as the
  old behaviour), even when a new installation has it on from the factory. New installations and newly added
  partners get the factory value **written explicitly**; so the loader tells "old, missing" (off) from "new, on"
  without a version field. An import of an old config follows the same rule.
- Helper `bbs/bbs_cfg_compat.py`: `new_key(cfg, key, old)` returns the value of `key` or `old` when it is missing;
  `factory_new_partner(cfg)` / `factory_new_install(cfg)` write the factory values of all new keys. Each new key
  is listed once in `bbs_cfg_compat.NEW_KEYS` with its old and its factory value and the stage that brought it.
- Keys so far (see the stage): `wp_out` (T1, old `off`, factory `off`), `wp_out_interval` (T1, old `daily`,
  factory `daily`). Later: `pn_back_route`, `pn_region_lookup`, `fwd_tiebreak`, `pn_reroute_on_refuse`,
  `wp_server` (old off, factory on, with a one-time sysop note after the update), `bl_region_out`,
  `bl_transit`, `pn_auto_path_max_age_d` (sketch 4.4).
- **Tests (MUSS):** a fixture of an older config (partners `MD1BBS`–`MD4BBS`, rules, AutoPath, `bl_dist_out`,
  windows) loads and gives the same route choice as before for a fixed table of PN and bulletin cases while the
  new keys are missing; load and save keep every old key and value; import old → new: missing keys off; a new
  partner in a kept config gets the factory values written, the old partners not.

### 3.24 Reachability profile and call window suggestion (PRIO 158, R80)

Sketch `DEV-BBS/berichte/SKIZZE_PRIO158_ERREICHBARKEIT.md`, released KOORDINATION>BBS-207, SECURITY>BBS-98. Code
`bbs/bbs_fwd_reach.py` (pure), `BBS.note_fwd_reach` / `reach_profile` / `reach_apply` / `reach_decline` /
`_fwd_reach_task`, `AutoConnTask._reach_note`. No protocol change: it only decides when we call a partner.

- **Data:** every real connect try to a configured partner (`AutoConnTask`: reached = the forward started, failed =
  the task ended before; a task that never went on air is not noted) and every forward session a partner opens
  with us (reached). Starts held back by backoff, window, block or a switch are no try. One state per partner,
  calendar hour (local time) and way (AXIP / radio / own node); reached wins over failed, so the number of tries
  does not bend the profile. 8 weeks, at most 256 partners, `data/bbs/fwd_reach.json` (0600, atomic, at most
  once a minute and at the end); a broken or too big file is set aside as `.bad`, the profile starts empty.
  Partners no longer configured are dropped.
- **Suggestion:** grid weekday x hour; only from 3 weeks and 60 observed hours, never for a partner reached 90 %
  of the time; ONE call window in the block A format (3.14: over midnight, the part after midnight belongs to the
  day it started) with >= 80 % reached inside and <= 20 % outside - the one covering the most reached minus failed
  hours. A pattern that fits no single window gives none. Constants, no config.
- **Taking it over** (`bbs.reach_apply(call, suggestion)`): the client names the suggestion by its key only; the core
  computes the suggestion anew and refuses a key that is not the current one (SECURITY>BBS-98 MUSS 1). It writes
  `conn_window`, `reach_window` (the window taken over) and `reach_probe = True` of that one configured partner
  through the one save path (`apply_cfg`) and nothing else. `bbs.reach_decline` keeps that window quiet 91 days.
  Both are admin and local_only, allowed to a remote admin (N172); network commands are audited by the facade.
- **Weekly probe** (F3, MUSS 2): only while `reach_probe` is on and `conn_window == reach_window` (a window changed
  by hand ends it); at most once a week per partner, the time kept in the file (also over a restart), the first
  one drawn at random in the week. It passes the call window and nothing else: switches, pause, PMS mode, DX /
  shutdown, port send limit, no connect, block, retry time, running session or connect, port limit and backoff
  all hold. A probe counts for the profile.
- **K1:** `reach_probe` / `reach_window` are new partner keys (`bbs_cfg_compat.NEW_KEYS`, `write_new=False`):
  missing = off / nothing taken over; they are written only by taking a suggestion over.
- **View:** BBS settings › partner tab, button "Erreichbarkeit …" with the dialog "Erreichbarkeit von <call>" of the
  partner in the editor (GUI-300; Tk-free model `gui/bbs_gui/bbs_settings/reach_model.py`). CLI for the sysop:
  `FWDINFO <call> REACH [AXIP|RADIO|NODE]` (agreed WEB>BBS-18): weekday x hour, `#` good, `+` mixed, `.` bad,
  `~` outside the call window, blank unknown; 7-bit, <= 79 columns, no address; read only.

Tests: `tests/test_bbs_fwd_reach_p158.py`, `tests/test_bbs_fwd_reach_wiring_p158.py`.

### 3.25 Reply subject counts up: Re: -> Re^2: -> Re^3: (PRIO 174, R79, KOORDINATION>BBS-218)

User wish: answer like other boxes do (seen in received mails, no foreign source read). One pure function
`bbs/bbs_subject.reply_subject` for every way of answering: the message center (`gui/msgcenter/compose_model`),
the window 'New mail' (`guiBBS_newMSG`, reply of a mail) and the box CLI (`SR`, `bbs.bbs_fnc.reply_subject` is the
same function).

- The reply prefixes at the start are counted, any case: `Re:` and `AW:` count 1, `Re^n:`, `Re[n]:` and `Re(n):`
  count n; stacked ones add up (`AW: Re: X` = 2). The answer has one prefix with the sum + 1: `Re: ` for 1,
  `Re^n: ` above, always written `Re`. Spaces around the parts are allowed (`RE :`, `Re^ 2:`).
- Without a prefix: `X` -> `Re: X`; `Re: X` -> `Re^2: X`; `Re^2: X` -> `Re^3: X`; `RE: X` -> `Re^2: X`;
  `Re[2]: X` -> `Re^3: X`.
- A leading copy mark `CP <call>: ` stays in front, the count comes after it:
  `CP MD2ABC: Re: X` -> `CP MD2ABC: Re^2: X`.
- Other prefixes (`Fwd:`, `WG:`, `[RUBRIC] `) belong to the text and stay; an empty subject gives `Re:`.
- At most 79 characters (`SUBJECT_MAX`, as `bbs_submit`): the end of the text is cut, never the prefixes. A count
  over 9999 stays 9999.

| Constant | Value |
|---|---|
| `bbs_subject.SUBJECT_MAX` | 79 |
| `bbs_subject.COUNT_MAX` | 9999 |

Tests: `tests/test_bbs_reply_subject_p174.py`.

### 3.26 PN back route: the partner that delivered a PN from a box (PRIO 154 T2, R79, sketch 3.3, N-154-3)

Status: **built for R79** (`bbs/bbs_back_route.py`, `BBS.note_back_route` / `_back_route_pick`, pass 1b of
`_pn_lookup`); Security read SECURITY>BBS-103 (free, 2 SOLL and the KANN taken in) (KOORDINATION>BBS-197/199). Sketch
`DEV-Plan-Protokoll/berichte/SKIZZE_P153_P154_FWD_ROUTING.md` 3.3, decision N-154-3 (user 28.12.).

**Why.** A PN to a box that is no partner and has no rule goes by the H rules, AutoPath or nowhere. The partner
that brought us PN mail from that box is a good way back: the box reached us over it. AutoPath mode 1 (`fromBBS`
of the newest learned way) comes close, but only with `pn_auto_path` = 1, only for partners with
`pn_fwd_auto_path`, after the H rules, and the way table never ages.

**Learning (receive side).** After a PN (type `P`) of a forward session is stored (not on a refused, duplicate,
held or failed mail, never from the passive forward, a local way, SMTP, NNTP or a guest):

- partner = the call of the **session** (the configured forward partner we are in session with), never a call of
  the mail: R: lines and From: can be written by anyone before the partner;
- origin = the base call of the sender's BBS of that mail (From:, as stored); skipped when it is the own box, the
  partner itself (that is the direct route anyway) or not a valid call;
- plausibility (SECURITY>BBS-103 F2 and KANN): the BBS of the **lowest** R: line must be the origin and the **top**
  R: line must be the partner's own stamp; without R: lines or when they differ nothing is learned (the mail is
  stored as always);
- learned only when the partner is configured, its `pn_back_route` is on (see below) and the partner is not paused
  or blocked; a partner removed from the config loses its entries at the next load.

The store keeps per origin up to 3 partners with `last` (UTC epoch of the last such PN) and `n` (count); one
partner is in at most 1000 origins (SOLL 2: when it is full, its own oldest entry goes, never one of another
partner). When the winning partner of an origin changes, one INFO line `BBS back route: PN to <origin> now over
<new> (before <old>)` is logged (SOLL 1, no sysop PN; at most one line a minute per origin, the next one
with the count left out, SECURITY>BBS-104). One file
`data/bbs/back_route.json`, 0600, written atomically, at most once a minute and at the stop (SD cards: no write per
mail), a broken file goes to `.bad` and the store starts empty. At most 2000 origins; when full, the origin with the
oldest `last` goes. The store is state of this station: never exported, imported, sent or written remotely.

**Decay.** An entry counts for 30 days after its `last`; older entries are dropped at load and before a save.
Only the back route decays; the way table `fwdPaths` and AutoPath stay as they are (retention: PRIO 164).

**Lookup (send side, order of 3.16 extended).** Global blocks; pass 1 named (direct, call rule, BBS rule) as in
3.16; **new pass 1b back route**; pass 2 H rules; AutoPath; NO ROUTE.

- Pass 1b looks up the recipient BBS call (`recipient_bbs_call`). Of its partners (not older than 30 days) the one
  with the newest `last` wins, if it passes the same per-partner checks as pass 1: `pn_fwd` on, not on the mail's
  path, not skipped, no call / BBS / H block for this mail, `pn_back_route` on, not an `alt_route` partner (as
  call and BBS rules). Otherwise the next one, else pass 2.
- An explicit rule of the sysop always wins: pass 1 comes first; a sysop who wants another way sets a BBS rule.
- route_why (3.8): reason `back_route` with the origin and the age in days (text key `bbs_rw_back_route`); a partner
  whose H rule matched but lost to the back route gets `h_after_named` as in 3.16.
- Not silently rerouted: when pass 1b picks X and an earlier partner P had a matching H rule, the note of 3.16
  ("not silently rerouted", WARNING once per pair, sysop PN, daily cap 5) is given with the kind `back route`.
- Later (S4/S5, NETX routes): a way a PoPT partner reports for a PoPT box comes before the back route.

**Switch (K1, 3.23).** `pn_back_route` per partner in `fwd_bbs_cfg.<call>`: old `off` (a kept config without the
key keeps its route choice exactly), factory `on` for new installations and new partners. Settings › Forward ›
partner: one check box "PN back route" with a tooltip, no new tab, no scroll (fit 1280x720, 11 languages). Over
the remote GUI like every other partner setting (audit of fwd_bbs_cfg as today).

**Security points.** A partner can name any origin in the mails it delivers and so draw our PNs to that box through
itself - it could do the same with an H rule claim or AutoPath today, and the sysop chose the partner; the back
route is after the sysop's call and BBS rules, per partner switchable, decays, and is bounded (3 partners per
origin, 2000 origins, one write a minute). Nothing of a mail is executed; only calls are stored (no IP, no text).

**Tests (DEV-Testwache, from this text):** learn only from a stored PN of a configured partner in a forward
session (not BL, refused, duplicate, held, passive, local, SMTP); origin own box / partner itself / invalid
skipped; the newest partner wins; 30 days: at 29 d used, at 31 d not; pass order: direct, call and BBS rule before
the back route, back route before the H rule (with the 3.16 note), AutoPath after it; per-partner checks (pn_fwd
off, on path, blocks, alt_route, switch off); K1: an old config without `pn_back_route` gives the same choices as
before, a new partner gets `on` written; store bounds (3 per origin, 2000 origins, oldest goes), atomic file,
`.bad`, at most one write a minute; route_why reason.

### 3.27 Fixed route of the message center (B39, P86 stage C, plan K S1, R82)

"Mails to this call / this box always over partner X", set from the message center (and the Fern-GUI).

- **No table of its own.** A fixed route is the call rule (`pn_fwd_call_out`) or the BBS rule (`pn_fwd_bbs_out`)
  of one partner: the rules the PN lookup takes in pass 1 (3.16), before the H rules, the back route (3.26) and
  AutoPath. The settings window, the CLI and the message center show and change the same lists; the route
  explanation names them already (`call rule` / `BBS rule`).
- **One fixed way:** setting a value at a partner takes it out of the same list of every other partner (the
  answer names them, `moved_from`). Deleting takes it out of all.
- Values are base calls (the SSID is cut as in the settings); kind `call` (the recipient) or `bbs` (the target box,
  its call without hierarchy).
- Saved over `BBS.apply_cfg`, with all checks of `bbs_cfg_check` (for example the value in the block list of the
  same kind at that partner is an error; nothing is saved then). The BBS reinits as after a settings save.
- Limits as for the rules: a partner with `pn_fwd_alter_path` ignores its call/BBS rules (the list shows
  `alt_path`); a partner with PN forward off, the mail's path or a block rule still win (3.16 order).
- Every change is audited (`bbs_man_route_set` / `_del` with kind, value, partner, moved_from / removed_from,
  RECHTE>BBS-10); a set that changes nothing writes nothing (SECURITY>BBS-131 KANN 1).
- Facades (admin, local only; a network admin reaches them, N172): `bbs.man_routes` -> `[{kind, value, partner,
  alt_path}]`; `bbs.man_route_set(kind, value, partner)` -> `{ok, errors, moved_from}`;
  `bbs.man_route_del(kind, value)` -> `{ok, errors, removed_from}`. Code: `bbs/bbs_man_route.py`.

### 3.28 SWAP: rewrite the address of a mail (PRIO 185, plan BBS B, like FBB swap.sys, R82)

"If type / from / to / @BBS match, then replace to and / or @BBS" - for example complete an address
(`@MD2BBS` -> `@MD2BBS.#SAA.DEU.EU`), unify a distribution (`ALLE@DL` -> `ALLE@DEU`) or send `SYSOP` to a call.

- **Table** `swap_tab` in the BBS config (list, default empty, at most 100 rules). Rule: `msg_typ` (`P` / `B` / ''
  both), `from_call` (sender or the sender's BBS), `to_call`, `via` (recipient BBS), `new_to`, `new_via`,
  `transit`. Code: `bbs/bbs_swap.py` (pure), hooked in by `BBS.swap_msg`.
- **Patterns:** empty (all), a word, or a word with one `*` at its end (prefix, plan B-F2). `via` without a dot
  also matches the first part of a hierarchical address. Upper and lower case are the same.
- **Invalid rules never apply** and are not saved (`bbs_cfg_check`, keys `bbs_err_swap_*`): `*` alone or inside a
  word, no new value, a new value that is no call / distribution / address, or a rule without any condition (it
  would rewrite all traffic), and a control sign anywhere in a rule (also a CR/LF at the end).
- **Conditions on From / the origin BBS are not proven** (SECURITY>BBS-144): the sender of a proposal is what
  the partner says. A forged From that matches a rule only sends the mail where the sysop's rule wants it - no
  gain for the forger. Only the sysop sets rules (config); a partner can only trigger them.
- **The first valid matching rule wins**; a mail is swapped **once** (the ping-pong of two rules cannot loop); a
  result equal to the original is no swap.
- **Only receiver and recipient BBS change.** The BID, the sender, the subject and the R: lines stay; the next
  station sees the new To: line (built from the fields), never a second R: line.
- **Where:**
  1. a received proposal (FBB FA/FB, W0RLI SEND) **before** the reject table: reject and hold see the new address
     (`_check_rx_proposal`); the From:/To: lines of the mail do not undo it later (`parse_rx_mail`, B0.13 would
     prefer a longer To: value);
  2. a local mail (own mails, CLI, system mails) before its forward header is built (`add_local_msg_to_fwd_by_id`).
  Not for passive copies (they are only copies, 3.6).
- **Transit** (plan B-F1): a PN whose recipient BBS (first part) is not ours. A rule with `transit` off leaves
  such mails as they are; bulletins and local mails are never transit.
- **Note:** a local mail gets X-Info `swapped by <own call>` (added to an X-Info it has); the BBS log names
  rule number, BID, old and new address (INFO). A received mail has no X-Info field in the database - only the
  log line.
- A fault in a rule or in the table never stops a forward (no swap, ERROR with the exception type only).
- **GUI** (S3): BBS settings > Reject / Hold > "SWAP rules ..." (a dialog, no new tab): list in order with up /
  down, form for one rule, add / apply / delete. A rule the check refuses is never taken (the note names the
  error); OK writes the list into the window's copy only when it changed, the window saves it over `apply_cfg`.
- **Audit:** every save that changes the table writes one line `bbs swap_tab_set` (who, way, the numbers before /
  after and the rule numbers added / changed / removed, at most 20 each) - **never the patterns or addresses**.
  A refused save writes none.

### 3.29 Hold by hand (BBS-295 b, user, KOORDINATION>BBS-HOLD-FREIGABE / BBS-602, R83)

The sysop holds a mail whose forward is still open: the message center's button **Hold** (All PN, All
bulletins, forward queue) and the same item in its row menu, facade command `bbs.hold_by_hand(bids)` (admin,
1..50 BIDs; a remote admin may, N172: warning and audit). Code: `bbs/bbs_hold_hand.py`, DB step
`bbs_hold_by_hand` (`sql_db/db_bbs_hold.py`).

- **Only with an open forward:** a row of `pms_fwd_q` with flag `F`, `S=` or `$` for the BID. It acts on ALL open
  rows of the BID; rows sent already (`S+`, `S-`, ...) stay, so a partner that has the mail does not get it twice.
- **An offer runs: refused as a whole** (`bbs_hbh_running`, "forward running - try again later"), no partial hold:
  a row `SW`, the BID in the next queue of a partner or a session with one of its partners.
- **One DB transaction:** the check for `SW`, the delete of the open rows, `pms_in_msg` `$` / `S+` -> `H` with the
  reason `by_hand` (`pms_in_hold`), a `hold` log entry per copy and an `unqueue` log entry per deleted row (reason
  `<partner>:<flag>`). A forward run that starts in between finds no open row any more, or this step finds its
  `SW` and changes nothing.
- **Why delete, not `DL`:** a release sets `H` -> `$` and the mail is routed again; `bbs_insert_msg_to_fwd` refuses
  a FWDID that exists, so a `DL` row would keep that partner out for good.
- **Memory:** the BID leaves the memory queues of its partners before the DB step (a session starting now does
  not take it) and goes back when the DB step refuses - the same order as the reroute (3.8.1).
- **Afterwards** a normal held mail: release (routed again; the ways may have changed meanwhile) or discard over
  `bbs.msg_release` / `bbs.msg_delete` (hold), BOX `RE` / `KH`. The audit `bbs_hold_by_hand` names BID, sysop,
  way and the removed rows.
- Refusals (text keys, 11 languages): `bbs_hbh_no_open`, `bbs_hbh_running`, `bbs_hbh_not_in_box` (no incoming
  copy), `bbs_hbh_held`, `bbs_hbh_state`, `bbs_hbh_failed`.

## 4. States

Coarse view of a forward session (`bbs/bbs_fwd_connection.py`, `BBSConnection`). The internal state numbers are
not part of this specification; they change.

- **SID exchange:** both sides send their SID; with `sf_pw_type` set, the S&F password is checked here
  (section 3.5).
- **Sending:** PoPT offers a block (`FB`/`FA` lines, `F>` with checksum) → waits for `FS` → transfers one mail per
  `+` → offers the next block.
- **Receiving:** the reverse direction (`F>` or `FF` from the peer); PoPT checks the proposals, sends `FS` and
  receives the mails.
- **End:** `FF`/`FQ`, then disconnect.
- **Abort:** error line of the peer, `FS` with an offset without B1, or no data for `t_o_dead_conn` → the
  connection is ended.
- **W0RLI/MBL:** `SP`/`SB` → `OK`/`NO` → text up to `^Z` → prompt.
- **Passive forward (section 3.6):** no session of its own. Per heard session: following (frames in order) →
  gap (rest of the block dropped) → in step again at the next proposal block or `FF`/`FQ`. A heard session
  without frames for 10 min is dropped.
- `FWDINFO STATUS` (section 2.7) shows a coarse state per partner: idle, wait, off, conn, nego, send, recv, done,
  error, blocked.

## 5. Errors and timeouts

| Case | Detection | Reaction | Timer / limit (default, config key) |
|---|---|---|---|
| peer silent | no data on the forward connection (a shrinking L2 TX backlog counts as data) | disconnect | `fwd_bbs_cfg.<call>.t_o_dead_conn`, 30 min for a new partner (C9, R82; a saved value stays, 0 or no number = 5); per state group `t_o_state` (below) |
| peer silent, per state group (C9, R82) | as above, by the session state: `login` (until the SID / W0RLI prompt, states 20, 30), `wait` (prompt, proposals, FS, FQ: 1, 3, 5, 11, 31, 33), `rx` (receiving a mail: 4, 34), `tx` (sending: 2) | disconnect | `fwd_bbs_cfg.<call>.t_o_state.<group>`, 1..1440 min; missing or 0 = `t_o_dead_conn`; a bad value never blocks (`bbs_cfg_check.state_timeout_minutes`) |
| no answer to our `FF` | state 11, clear case only: TX buffer empty, every frame acknowledged (L2 unACK, L4 circuit), no frame (also RR/poll) and no data from the partner since | `FQ`, disconnect, no error count, INFO log; any partner frame in the wait: only the dead-connection timeout | `FQ_WAIT_S`, 60 s |
| next attempt | after an end or abort | new connection to the partner | `fwd_bbs_cfg.<call>.t_o_next_conn`, 5 min |
| connect script step without answer | no `connected to` and no failure answer (3.7) | disconnect, `connect_fail` | `fwd_bbs_cfg.<call>.t_o_script`, 5 min |
| connect script failed again (back-off, R63) | `AutoConnTask._script_failed`, failures in a row per partner (`FwdBackoff`) | the next try waits longer (below); one log line per try, WARNING, ERROR from the 3rd failure in a row | `BASE_S` 600 s, `MAX_S` 3600 s, `ERROR_AFTER` 3 |
| outside the call window | `bbs_fwd_window.conn_open` (3.14) | no outgoing connect, mails stay queued | `fwd_bbs_cfg.<call>.conn_window` |
| node failure answer in a script step | `AutoConnTask.is_script_fail` (3.7) | disconnect at once, `connect_fail` | – |
| over the own node, partner port | `fwd_node_port` (3.7) | on: `C <call> <port>`, no NET/ROM L4; off: the node routes | off |
| error of the peer | line starting with `***` | abort, disconnect | – |
| invalid proposal | proposal line cannot be parsed | abort, disconnect | – |
| no `$` in the peer SID | `_check_feature_flags` | no forward | – |
| `fwd_mode` `FBB`, peer without `F` | `choose_mode` | no forward, error | – |
| not a partner / L4 not allowed | `why_not_partner` | refusal text, disconnect, one private mail to the sysop per partner and reason | – |
| S&F password wrong or missing | `_fwd_pw_challenge` | `*** pw failure`, disconnect | – |
| S&F procedure set, no password stored | `sf_pw_cfg` | forward refused | – |
| mail cannot be stored | on receive | raw text kept in `data/bbs/rx_error/`, private mail to the sysop | – |
| no `bbs_bid` table in the DB layer | `OwnBids.available` | old decimal BID form | – |
| passive: gap in N(S)/N(R) | `bbs_passive_fwd` | rest of the block dropped, counted and logged, no sysop mail | – |
| passive: checksum or CRC16 wrong, mail incomplete | `bbs_passive_fwd` | mail dropped, counted and logged | – |
| passive: queue or buffer full | `bbs_passive_fwd` | frames or the heard mail dropped, counted and logged | queue 500 frames, 4 sessions per port, 2 MB buffered |
| passive: heard session silent | `bbs_passive_fwd` | session dropped | 10 min |

- Timers: `bbs/bbs_fwd_connection.py` (`_check_conn_timeout`).
- **Connect back-off** (`bbs/bbs_fwd_backoff.py`, `FwdBackoff`, one module-wide book `BACKOFF`; R63): after the
  1st failed connect script of a partner the next try is the normal plan slot; after the 2nd it waits 10 min,
  then 20, 40, and at most 60 min (`BASE_S * 2 ** (k - 2)` up to `MAX_S`). The scheduler skips the partner until
  then (`popt_sched_tasker`, `BACKOFF.may_start`). A try that reaches the forward resets it (`BACKOFF.ok`). The
  log line says the failure count and the wait. At most 256 partners are kept (`KEYS_MAX`).
  **Every automatic way** asks `BACKOFF.held(call)` (KOORDINATION>BBS-204, live log: tries every 5 min past "next
  try not before 60 min"): the plan slot, the forward queue (`_exec_fwdQ_task`, mail waiting; skipped without an
  error count), the MAIL beacon (`_beacon_fwd_blocker`: "connect script failed, waiting (backoff)"), every
  `start_autoFwd` without `force`, and the planner's catch-up (history reason `backoff`). Only a start by hand
  goes (`fwd_now` / "start forward", the planner's "run now", the scheduler's manual start). The 1st failure
  waits for the plan only, so its log line has no "next try" (wanted).
- Mails after an abort or a refusal:
  - A mail counts as done only after the partner accepted it (`+` and sent completely). `-` means the partner
    already has it.
  - `=` (later), a missing `FS` answer, or `FS` with an offset without B1: the mail is held back for the next
    session. When the BBS starts, all held-back mails are released again. Limits: 3.4.1 (`=` / no answer) and
    `FWD_OFFSET_MAX` (offset, `EO`).
  - Reject/error (`R`/`E`): private mail to the sysop, no new attempt.
  - A mail that was in transit when the connection dropped may be offered again in the next forward; the
    partner refuses duplicates by BID.

**Unpacked size of binary mails** (`feature/lzhuf-fix` b7795bb9, DEV-FileTransfer; in R39): a binary
mail (FA, active and passive forward) unpacks to at most 1 MiB in at most 60 s (`MAX_OUT_MAIL` in `fnc/lzhuf.py`).
Over the limit counts as a decoding error and ends the forward like other decoding errors. The BBS itself has no
upper limit for mails.

## 6. Security

- Forward only with registered partners: exact callsign with SSID over the registered way (section 3.4).
  NET/ROM L4 is off per partner by default.
- Without an S&F password, a forged callsign over the registered way is accepted as the partner.
- The S&F password is never logged, never exported and never readable over PRP.
- BAYCOM does not protect against eavesdropping: the positions asked and the answer travel in clear text and can
  be collected. On amateur radio nothing is encrypted.
- Defaults off: forward to partners only after the sysop registers them, binary forward per partner, `fwd_in_l4`,
  `sf_pw_type`, sending the MAIL beacon, the passive forward.
- Passive forward: never sends; only listed pairs; private mail held by default, because AX.25 senders can be
  forged; text mails and plain B held always; no routes and no user DB entries from passive mails. A config import
  never switches `passive_fwd` on (`cfg/cfg_transfer.py`, `IMPORT_NEVER_SWITCHED_ON`).
- Stored mails contain no end-of-mail mark, and addresses are checked before they reach a forward line
  (section 3.4).
- `FWDINFO STATUS` shows error reasons, held mails and events only to the sysop.

## 7. Versions

There is no version field of its own; the SID carries the PoPT version.

| Version | PoPT version | Change | Compatible with |
|---|---|---|---|
| – | 2.127.42 | /EX protection; size with W0RLI | earlier PoPTBOX, FBB |
| – | feature/bbs-rework (planned round 26) | first contact of a foreign BBS (refusal also from the language menu); DNS limit for old AXIP addresses; MAIL beacon | as above |
| – | feature/bbs-rework ea55d6f6 (rounds 37/38) | new form of own BIDs (base 36, 12 characters); passive forward stage 1; `FWDINFO STATUS`; MAIL beacon date and time in UTC; no end-of-mail mark in stored mails, address check | FBB, OpenBCM and BayBox take the new BID unchanged (not yet tested against a real peer); old decimal BIDs stay valid |
| – | 2.127.55, feature/bbs-rework b6f523fe (R39) | UserDB type no longer triggers the SID, text first means user; SID line before the C text; `/EX` split over two frames; `/ABORT`; progress in `FWDINFO STATUS`; passive forward counters in the GUI; MAIL beacon included | as above |

## 8. Compatibility with FBB, TNN and BPQ

### 8.1 Test status

"tested" means: against a real peer in the test network. "unit test" means: checked only with rebuilt lines.

| Peer | FBB text | FBB binary | W0RLI | S&F password |
|---|---|---|---|---|
| LinFBB 7.0.15 | tested | fixed and confirmed in one test in the test network; off per partner by default (see below) | tested (with the size fix) | not tested |
| OpenBCM 1.13 | unit test (pattern from a recording) | unit test | unit test | unit test (rebuilt); login challenge format taken from a real OpenBCM |
| XRouter / BPQ | – | – | unit test (rebuilt) | not tested |
| TNN | no box (node only) | – | – | – |
| PoPT ↔ PoPT | unit test | unit test | unit test | unit test |

- Binary with FBB: PoPT used to compress with a larger window than FBB decompresses, so binary mails above
  about 2 kB arrived silently corrupted. Fixed (commit 1cb21888) and confirmed in the test network. The
  per-partner default `bin_mode` stays off until the user changes it after further tests.
- W0RLI was tested against LinFBB with the FBB-side forward mode set to W0RLI.
- Refusal of a non-partner BBS: tested against LinFBB, also on first contact; the L4 case only as unit test.
- The S&F password follows the OpenBCM form (rebuilt, unit test). Not tested against a real OpenBCM, XRouter or
  BPQ.
- TNN is a node, not a mailbox; this protocol does not apply to it.

**Tested peers** (all in the test network of DEV-TestBBS, nodes TEST01–03):

| Peer | What | Date, PoPT code | Result |
|---|---|---|---|
| LinFBB 7.0.15 (MD1BBS, MD2BBS, MD3BBS) | FBB forward both ways, private mail and bulletins | 2026-12-21, abc8e6fa (round 27) | ok; duplicates answered `-`, no offer back to the origin |
| LinFBB 7.0.15 | `FF`/`FQ`: end without waiting | 2026-12-21, f2797b05 (round 31) | ok; "both empty" could not be produced; "PoPT calls FBB" as its own setup not covered |
| LinFBB 7.0.15 (SID without `F`) | W0RLI with SP/OK/text/^Z | 2026-12-20, d905c778 | ok |
| LinFBB 7.0.15 | refusal of a foreign BBS (not a partner), first contact | 2026-12-21, 441212b4 / 8be26e5b | ok |
| LinFBB 7.0.15 ↔ OpenBCM 1.13 | passive forward with B1, PoPT listening (section 3.6) | 2026-12-21, 2313ec90 (round 37) | ok, see below |
| LinFBB 7.0.15 | MAIL beacon both ways (section 8.2) | 2026-12-21, 2313ec90 (round 37) | ok with 2 findings (UTC fixed, sysop mail fixed in 6381e57e) |
| OpenBCM 1.13 (MD3BCM) | MD2/MD5 login challenge (format) | 2026-12-20 | format taken over; not tested as a forward partner of PoPT |
| XRouter / BPQ | W0RLI | – | unit test only |

- Passive forward test: LinFBB and OpenBCM forwarded with B1 on a shared KISS channel (TEST03), PoPT listened.
  All results ok:
  - bulletin B1 with CRC taken and not held;
  - bulletin refused by OpenBCM not taken;
  - private mail to the own BBS taken and held;
  - private mail for another station not taken;
  - 0 frames sent by PoPT during the session;
  - afterwards a regular forward FBB → PoPT answered `-` for the passively taken bulletin.
  - The variant over MCast was not run.
- **Not tested against a real peer:** the new BID form (section 2.6); the S&F password against OpenBCM, XRouter and
  BPQ; the FBB binary forward after the window fix beyond a single test. `bin_mode` stays off per partner by
  default.

### 8.2 MAIL beacon (compatibility)

- **Status:** present since round 37, included in R39 (2.127.55). Off by default.
- **Sending:** UI frame to `MAIL`, PID 0xF0, text in the format of the FBB beacon file (BEACONx.SYS). Per port,
  off by default, interval at least 10 min.
  - Content: callsigns with an unread private mail younger than 7 days. The text is cut into frames of PacLen.
  - Without new mail nothing is sent.
  - `$d` (day-month) and `$T` (hh:mm) are in **UTC**, as in the FBB beacon and in the R: lines. Before round 37
    PoPT wrote local time (test finding, fixed in round 37).
  - Further variables as with FBB: `$W` line end; `%O` sysop callsign, `%R` BBS address with hierarchy, `%%` a
    `%`. Unknown `$x` and `%x` stay in the text as they are.
  - DX mode (PRIO 53): no beacon on ports in DX mode. The interval goes on; nothing is sent afterwards for the
    missed beacons.
- **Receiving** foreign beacons to `MAIL` or `MAILS` (FBB, OpenBCM):
  - A note "New mail for <call> at <box>" for own callsigns.
  - By default only from forward partners and from an own list.
  - Optional forward start per partner (`fwd_bbs_cfg.<call>.fwd_on_beacon`), off by default, at least 15 min
    apart.
  - Needs the port hook from DEV-AX25.
- Config (defaults and limits checked against the code by DEV-BBS; `cfg/default_config.py`,
  `getNew_BBS_cfg`; limits in `bbs/bbs_mail_beacon.py`, `RANGES`, `TEXT_MAX`):

| Key | Default | Limit | Meaning |
|---|---|---|---|
| `mail_beacon` | empty (per port: off) | beacon text at most 2000 characters (`TEXT_MAX`) | sending per port |
| `mail_beacon_calls` | 20 | 1–50 | callsigns per beacon at most |
| `mail_beacon_days` | 7 | 1–60 | only unread private mail younger than this |
| `mail_beacon_rx` | `True` | – | note for own callsigns from foreign beacons |
| `mail_beacon_rx_calls` | `[]` | – | stations whose beacons count besides the forward partners |
| `mail_beacon_rx_known_only` | `True` | – | only forward partners and the list above |
| `mail_beacon_fwd_delay` | `[60, 600]` s | 0–3600 s | random delay of a forward started by a partner beacon |
| `fwd_bbs_cfg.<call>.fwd_on_beacon` | `False` | – | start a forward when this partner's beacon lists us |

- Code: `bbs/bbs_mail_beacon.py` (`render`), `bbs/bbs_main.py` (`_mail_beacon_task`, `on_ui_frame`,
  `_on_mail_beacon`).
- Tested against LinFBB 7.0.15 on the same KISS channel (2026-12-21, round 37):
  - FBB beacon → PoPT: the note "New mail for … at …" came exactly once despite repeats; a forward was planned and
    started after 64 s (window 60–90 s). ok.
  - PoPT beacon to `MAIL` every 10 min. FBB does not evaluate it; this is expected.
  - The UTC fix is checked only by unit test since then.
- Solved in round 37 (6381e57e): system messages of the box itself (sender = own BBS call, e.g. "new user login"
  to the own sysop) do not count for the call list of the MAIL beacon.

## 9. Examples

FBB mode, MD2BBS (PoPT, called) and MD1BBS (FBB-style caller), one text mail from MD3ABC to MD4XYZ:

```
MD2BBS -> MD1BBS   [PoPTBOX-2.127.42-FMH$]
MD2BBS -> MD1BBS   MD2BBS>
MD2BBS <- MD1BBS   [FBB-7.0.10-AFHM$]                     ; caller SID; common flags F H M $
MD2BBS <- MD1BBS   FB P MD3ABC MD2BBS MD4XYZ 12_MD1BBS 120
MD2BBS <- MD1BBS   F> 3C                                  ; checksum of the block lines
MD2BBS -> MD1BBS   FS +
MD2BBS <- MD1BBS   <subject> CR <header/text> CR ^Z CR
MD2BBS -> MD1BBS   FF                                     ; nothing to send back
MD2BBS <- MD1BBS   FQ
```

/EX protection, text line in a mail sent by PoPT in text mode:

```
text in the mail   /EXIT is not the end
sent as            " /EXIT is not the end"                ; space in front, the peer does not end the mail
```

Bulletin with hierarchical address, W0RLI/MBL:

```
MD2BBS <- MD1BBS   SB ALL @ MD2BBS.#MUS.DEU.EU < MD3ABC $34_MD1BBS
MD2BBS -> MD1BBS   OK
MD2BBS <- MD1BBS   <subject> CR <text> CR ^Z CR           ; PoPT takes the size from the text
MD2BBS -> MD1BBS   >
```

Own BID of MD4BBS (PoPT) in a proposal, new form next to an old decimal one:

```
MD4BBS -> MD1BBS   FB P MD4ABC MD1BBS MD3XYZ A0001KMD4BBS 240   ; new form: base 36 counter + call, 12 characters
MD4BBS -> MD1BBS   FB B MD4ABC EU ALL 000123MD4BBS 300          ; old decimal form, still valid
```

Passive forward, MD4BBS (PoPT) hears MD1BBS and MD3BBS on a shared KISS channel; both are in `passive_fwd_calls`:

```
MD1BBS -> MD3BBS   FA B MD5ABC EU ALL 56_MD1BBS 812           ; heard; B1 in both SIDs; bulletin for us
MD1BBS -> MD3BBS   F> <checksum>
MD3BBS -> MD1BBS   FS +                                       ; MD4BBS sends nothing
MD1BBS -> MD3BBS   <compressed mail, blocks with checksum>    ; heard without a gap, CRC16 ok -> taken
later:
MD1BBS -> MD4BBS   FA B MD5ABC EU ALL 56_MD1BBS 812           ; regular forward
MD4BBS -> MD1BBS   FS -                                       ; BID known from the passive forward
```

`FWDINFO STATUS` as sysop (user view: no `hold`, no reason, no events):

```
BBS MD4BBS.#MUS.DEU.EU  FWD on  new 3  hold 1  Q 4                        14:05
Partner  Port State          Q PN/BL  Last          Next      Err
MD1BBS   P1   >> send        1/2      running       -         0
MD3BBS   P2   -- idle        0/1      13:40 fail    14:10     2 <reason>
```

## 10. References

- Code and tests: see the header table.
- `cli_station_ident_login.md`: identification line `{…}` of the other PoPT CLIs and detection of foreign
  identifications.
- FBB forward protocol (FBB documentation, chapters on forwarding and compressed transfer); OpenBCM
  documentation on the S&F password (SFPWTYPE); FBB documentation on the beacon file BEACONx.SYS. Described here
  only in own words.
- `bbs_fwd_queue_facade.md`: the forward queue window in pages over the facade (TW-P147-3, R75).
- Content: DEV-BBS, internal contribution.
