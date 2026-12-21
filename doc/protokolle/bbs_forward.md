# PoPT BBS: SID, forwarding and additions (PoPTBOX)

| | |
|---|---|
| Status | draft, content DEV-BBS (BBS>DOKU-2), text DEV-Doku; reviewed by DEV-BBS (BBS>DOKU-3) |
| Version | no version field; the SID carries the PoPT version (VER) – document 2026-12-21, code base feature/bbs-rework 8037e957 |
| Owner | DEV-BBS |
| Code | `bbs/bbs_fnc.py` (`generate_sid`, `fs_answer`, `parse_fs_line`, `build_fwd_proposal`, `encode_fa_header`, `decode_fa_header`, `decode_bin_mail`, `guard_text_eom`), `bbs/bbs_main.py` (`features_flag`, `get_bbs_next_fwd_header_fm_next_q`, `_build_new_fwd_Q_task`, `note_refused_fwd`, `_mail_beacon_task`, `on_ui_frame`, `_on_mail_beacon`), `bbs/bbs_fwd_connection.py` (`BBSConnection`, `_check_feature_flags`, `_is_b1_mode`, `_parse_msg`, `_EOM_RE`, `_check_conn_timeout`), `bbs/bbs_fwd_w0rli.py` (`choose_mode`, `sid_features`), `bbs/bbs_fwd_partner.py` (`why_not_partner`, `_same_host`), `bbs/bbs_fwd_pw.py` (`sf_pw_cfg`, `split_sid_line`, `parse_challenge`, `make_answer`), `bbs/bbs_mail_beacon.py`, `cli/cli_frontends/cliBOX.py` (`_s0`, `_s9`, `_is_fwd_partner`, `_input_has_bbs_sid`, `_refuse_fwd`, `_fwd_pw_challenge`), `cli/cliStationIdent.py` (`get_station_id_obj`), `cfg/constant.py` (`BBS_SW_ID`, `BBS_FEATURE_FLAGS`, `BBS_REVERS_FWD_CMD`) |
| Layer | AX.25 L7, text and binary data in I frames (PID 0xF0); also over AXIP, Telnet and NET/ROM L4. MAIL beacon: UI frames (PID 0xF0) |
| Tests | `tests/test_bbs_fwd_partner.py`, `tests/test_bbs_fwd_refused.py`, `tests/test_bbs_fwd_w0rli.py`, `tests/test_bbs_fwd_w0rli_flow.py`, `tests/test_bbs_fwd_pw.py`, `tests/test_bbs_fwd_pw_flow.py`, `tests/test_bbs_text_eom_guard.py`, `tests/test_bbs_parse_msg.py`, `tests/test_bbs_dead_conn_timeout.py`, `tests/test_bbs_l4_guard.py`, `tests/test_bbs_mail_beacon.py`, `tests/test_bbs_rx_error_keep.py` |

## Kurzfassung (Deutsch)

Die PoPT-Mailbox (PoPTBOX) tauscht Mails mit anderen Boxen über das FBB-Forward-Protokoll aus: Textvorschläge
(FB), komprimierte Binärvorschläge (FA), Antwortzeile FS, Gegenrichtung, Ende FF/FQ. Partner ohne `F` in ihrer
SID bekommen das ältere W0RLI/MBL-Verfahren (SP/SB, OK/NO, Text bis ^Z). Die Box meldet sich mit einer SID
`[PoPTBOX-<Version>-<Flags>$]`; ein eigenes PoPT-Zusatzprotokoll gibt es nicht. PoPT-eigen sind die
angebotenen Flags, die Behandlung fremder SIDs, feste Schutzregeln (/EX-Schutz, Größe bei W0RLI, Partner- und
Wegprüfung) sowie das S&F-Passwort und die MAIL-Bake. Ab Werk forwardet PoPT nur mit eingetragenen Partnern;
Binär-Forward nur, wenn global und beim Partner eingeschaltet; S&F-Passwort und MAIL-Bake sind aus. Getestet
gegen eine echte Gegenstelle ist bisher nur LinFBB (Text-Forward und W0RLI); vieles andere nur per Unit-Test.

## 1. Purpose

- **Peers:** PoPTBOX ↔ another mailbox (FBB, OpenBCM, XRouter/BPQ, another PoPTBOX). Users of the box are not
  part of this file.
- **Foreign protocol:** the forward itself follows the FBB forward protocol and, for partners without `F`, the
  older W0RLI/MBL procedure. Both are described here only as far as PoPT uses them, in own words.
- **PoPT-own:**
  - which SID flags PoPT offers and how it treats foreign SIDs,
  - protection rules that are always on and cannot be switched off (section 3.4),
  - the S&F password as PoPT implements it (section 3.5),
  - the MAIL beacon (section 8.2).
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
  - has the type BBS or NODE in the user DB, or
  - a forward is already running.
- Normal users get the C text, the user prompt and, on first contact, the language menu instead.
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
  - `<BID>`: bulletin/message ID, `<size>`: size of the mail.
- Several proposals form a block, closed with `F>` and a checksum over the block lines. Code: `bbs/bbs_fnc.py` (`build_fwd_proposal`),
  `bbs/bbs_main.py` (`get_bbs_next_fwd_header_fm_next_q`).
- Answer: `FS` with one character per proposal. Without B1 only `+` (take), `-` (already have), `=` (later).
  Code: `bbs/bbs_fnc.py` (`fs_answer`, `parse_fs_line`).
- Text mail: subject, CR LF, header (R: lines, From/To) and text, then `^Z` on its own line
  (`bbs/bbs_main.py`, `_build_new_fwd_Q_task`).
- Binary mail (FA): compressed; a header and blocks of 256 bytes with checksum
  (`bbs/bbs_fnc.py`, `encode_fa_header`, `decode_fa_header`, `decode_bin_mail`).
- End:
  - `FF`: I have nothing more, it is your turn; if both sides have nothing, the session ends.
  - `FQ`: end the session and disconnect.
- Reverse direction towards BayCom boxes: `F>` (`cfg/constant.py`, `BBS_REVERS_FWD_CMD`).

### 2.5 W0RLI/MBL lines

- Proposal: `SP` or `SB <to> @ <box> < <from> $<BID>`; answer `OK` or `NO`.
- Then the text up to `^Z` (or `/EX` on its own line), then the prompt `>`.
- Code: `bbs/bbs_fwd_w0rli.py`.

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

**Size with W0RLI (since 2.127.42):** SP/SB carries no size. PoPT takes the length of the received text.
Before this fix the mail was dropped after `OK`. Code: `bbs/bbs_fwd_connection.py` (`_parse_msg`).

**Partner and path check:**

- A partner is accepted only with the exact callsign and SSID, over the registered way: port, AXIP address or
  Telnet.
- NET/ROM L4 only with the partner key `fwd_in_l4` (default off).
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

**Raw text on errors:** if a received mail cannot be stored, the raw text is kept in `data/bbs/rx_error/` and
the sysop gets a private mail.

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

## 5. Errors and timeouts

| Case | Detection | Reaction | Timer / limit (default, config key) |
|---|---|---|---|
| peer silent | no data on the forward connection | disconnect | `fwd_bbs_cfg.<call>.t_o_dead_conn`, 5 min |
| next attempt | after an end or abort | new connection to the partner | `fwd_bbs_cfg.<call>.t_o_next_conn`, 5 min |
| error of the peer | line starting with `***` | abort, disconnect | – |
| invalid proposal | proposal line cannot be parsed | abort, disconnect | – |
| no `$` in the peer SID | `_check_feature_flags` | no forward | – |
| `fwd_mode` `FBB`, peer without `F` | `choose_mode` | no forward, error | – |
| not a partner / L4 not allowed | `why_not_partner` | refusal text, disconnect, one private mail to the sysop per partner and reason | – |
| S&F password wrong or missing | `_fwd_pw_challenge` | `*** pw failure`, disconnect | – |
| S&F procedure set, no password stored | `sf_pw_cfg` | forward refused | – |
| mail cannot be stored | on receive | raw text kept in `data/bbs/rx_error/`, private mail to the sysop | – |

- Timers: `bbs/bbs_fwd_connection.py` (`_check_conn_timeout`).
- Mails after an abort or a refusal:
  - A mail counts as done only after the partner accepted it (`+` and sent completely). `-` means the partner
    already has it.
  - `=` (later), a missing `FS` answer, or `FS` with an offset without B1: the mail is held back for the next
    session. When the BBS starts, all held-back mails are released again.
  - Reject/error (`R`/`E`): private mail to the sysop, no new attempt.
  - A mail that was in transit when the connection dropped may be offered again in the next forward; the
    partner refuses duplicates by BID.

## 6. Security

- Forward only with registered partners: exact callsign with SSID over the registered way (section 3.4).
  NET/ROM L4 is off per partner by default.
- Without an S&F password, a forged callsign over the registered way is accepted as the partner.
- The S&F password is never logged, never exported and never readable over PRP.
- BAYCOM does not protect against eavesdropping: the positions asked and the answer travel in clear text and can
  be collected. On amateur radio nothing is encrypted.
- Defaults off: forward to partners only after the sysop registers them, binary forward per partner, `fwd_in_l4`,
  `sf_pw_type`, sending the MAIL beacon.

## 7. Versions

There is no version field of its own; the SID carries the PoPT version.

| Version | PoPT version | Change | Compatible with |
|---|---|---|---|
| – | 2.127.42 | /EX protection; size with W0RLI | earlier PoPTBOX, FBB |
| – | feature/bbs-rework (planned round 26) | first contact of a foreign BBS (refusal also from the language menu); DNS limit for old AXIP addresses; MAIL beacon | as above |

## 8. Compatibility with FBB, TNN and BPQ

### 8.1 Test status

"tested" means: against a real peer in the test network. "unit test" means: checked only with rebuilt lines.

| Peer | FBB text | FBB binary | W0RLI | S&F password |
|---|---|---|---|---|
| LinFBB 7.0.x | tested | fixed and confirmed in the test network; off per partner by default (see below) | tested (with the size fix) | not tested |
| OpenBCM | unit test (pattern from a recording) | unit test | unit test | unit test (rebuilt) |
| XRouter / BPQ | – | – | unit test (rebuilt) | not tested |
| TNN | no box (node only) | – | – | – |
| PoPT ↔ PoPT | unit test | unit test | unit test | unit test |

- Binary with FBB: PoPT used to compress with a larger window than FBB decompresses, so binary mails above
  about 2 kB arrived silently corrupted. Fixed (commit 1cb21888) and confirmed in the test network. The
  per-partner default `bin_mode` stays off until the user changes it after further tests.
- W0RLI was tested against LinFBB with the FBB-side forward mode set to W0RLI.
- Refusal of a non-partner BBS: tested against LinFBB; the L4 case and the first-contact case only as unit test.
- The S&F password follows the OpenBCM form (rebuilt, unit test). Not tested against a real OpenBCM, XRouter or
  BPQ.
- TNN is a node, not a mailbox; this protocol does not apply to it.

### 8.2 MAIL beacon (compatibility, planned from 2.128)

- **Sending:** UI frame to `MAIL`, PID 0xF0, text in the format of the FBB beacon file (BEACONx.SYS). Per port,
  off by default, interval at least 10 min.
  - Content: callsigns with an unread private mail younger than 7 days. The text is cut into frames of PacLen.
  - Without new mail nothing is sent.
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

- Code: `bbs/bbs_mail_beacon.py`, `bbs/bbs_main.py` (`_mail_beacon_task`, `on_ui_frame`, `_on_mail_beacon`).
- Not tested against a real FBB; a test is requested.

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

## 10. References

- Code and tests: see the header table.
- `cli_station_ident_login.md`: identification line `{…}` of the other PoPT CLIs and detection of foreign
  identifications.
- FBB forward protocol (FBB documentation, chapters on forwarding and compressed transfer); OpenBCM
  documentation on the S&F password (SFPWTYPE); FBB documentation on the beacon file BEACONx.SYS. Described here
  only in own words.
- Content: DEV-BBS, internal contribution.
