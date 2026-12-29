# PoPT BBS forward negotiation (FWDNEG)

| | |
|---|---|
| Status | **built in R42 (2026-12-22); security review DEV-Security passed (SECURITY>BBS-26).** Section 10.2 was decided by the coordination on 2026-12-22 (easy to change). Content DEV-BBS (BBS>DOKU-10), text DEV-Doku |
| Version | protocol version 1 (`FWDNEG 1`) – document 2026-12-22, code base R39 (integration/2026-12-21-r39, f9087a03) |
| Owner | DEV-BBS |
| Code | `bbs/bbs_fwdneg.py` (line parser and state machine, no Tk, no network), `bbs/bbs_fwdneg_link.py` (side A on the link); side B in `cli/cli_frontends/cliBOX.py`, side A start in `bbs/bbs_main.py` (`fwdneg_start`, `_fwdneg_target`) |
| Layer | AX.25 L7, text lines in I frames (PID 0xF0) on a normal user connection from BBS A to BBS B; also via NET/ROM nodes (L4). Not via AX.25 digipeaters. No own PID, no own port |
| Tests | `tests/test_proto_bbs_fwdneg.py` (DEV-Testwache, section 9.2), `tests/test_bbs_fwdneg*.py`, `tests/test_cfg_bbs_fwdneg.py` |

## Kurzfassung (Deutsch)

FWDNEG ist ein PoPT-eigenes Zeilenprotokoll, mit dem zwei PoPT-BBS einen Forward-Vorschlag aushandeln (PRIO 58e).
Der Sysop von A drückt „Partner aushandeln“; A baut eine normale Benutzerverbindung zu B auf und sendet
`FWDNEG 1` nur, wenn B sich mit der PoPT-SID `[PoPTBOX-<Version>-<Merkmale>$]` meldet. B schickt eine
Herausforderung (10 Zufallsziffern, neu je Verbindung). A antwortet mit MD5(Herausforderung + S&F-Passwort) oder
MD5(Herausforderung + Einmalcode von Sysop B); weder Passwort noch Code gehen im Klartext. Hat B für A ein
BBS-Login-Passwort gesetzt, meldet sich B (ab R44) mit der SID auf einer eigenen Zeile und darauf der Login-Challenge;
genau `FWDNEG <n>` als Antwort startet die Aushandlung statt des Logins. Dann schickt A ein
Angebot (H-Adresse, Weg, Binär-Fähigkeiten, PN, Bulletins, Verteiler, Rubriken, Zeitfenster; keine Ports). B
entscheidet ohne Sysop-Dialog nach eigenen Einstellungen: annehmen, genau ein Gegenangebot oder ablehnen. Es folgen
zwei Zusammenfassungszeilen (`A<B`, `B<A`), B zuerst. Am Ende hat jede Seite nur einen **Entwurf** für ihren
Partnerdialog; gespeichert wird erst mit dem Klick des jeweiligen Sysops. Ab Werk nimmt B keine Aushandlung an.
Fremde Boxen (FBB, OpenBCM, BPQ) sehen nur einen unbekannten Befehl; am FBB-Forward ändert sich nichts. Über
Digipeater wird abgelehnt, über Nodes ist es erlaubt. Gebaut in R42 (`bbs/bbs_fwdneg.py`). Der Entwurf erscheint
im Partner-Reiter als vorbefüllter Dialog (wie 58c); `PATH` steht im Angebot, nur Rufzeichen, mit Schalter (ab Werk an).

## 1. Purpose

- Two PoPT BBS negotiate a forward proposal.
- The sysop of A presses "Partner aushandeln" (negotiate partner).
- At the end each side has a **draft** for its partner dialog. The draft is stored only when the sysop of that side
  clicks.
- No side enters a partner by itself. No side switches forward on by itself.
- Peers: PoPT BBS only. Foreign boxes (FBB, OpenBCM, BPQ, …) see at most an unknown command.
- The FBB forward does not change: SID, FA/FB and FS stay the same (`bbs_forward.md`).
- Basis: DEV-BBS sketch `SKIZZE_PRIO58_AUTO_MODUS.md` §7 (planning, not in the repository).

## 2. Frame format

### 2.1 Connection

- A builds a **normal user connection** to B, with the BBS call of A. Only this connection setup belongs to 58e. It
  happens only on a button press.
- Via digipeaters: if the connection arrives at B with an AX.25 via list (digipeaters), B refuses (`NEG NO digi`).
- Via nodes (NET/ROM, TNN): allowed.
- Port and destination come only from the partner config of B at A (port, destination call, AXIP address), or
  from a port the sysop chose explicitly for this start. A never takes them from the MH list or the user DB
  (port -1 = MH lookup is refused), and never uses an AXIP port without a fixed address in the partner config.
  No partner config and no port: no connection (`bbs_main._fwdneg_target`).

### 2.2 Lines

- A message is one line: ASCII 0x20–0x7E, ended by CR, at most 200 characters.
- The start command is `FWDNEG <version>` (version 1: `FWDNEG 1`).
- Every other line starts with `NEG `, then a keyword and values, separated by spaces.
- Lists are separated by commas, without spaces.
- A block has at most 40 lines. A block ends with `NEG END`. Lines with unknown keywords count towards the 40 lines.
- Unknown keywords are ignored (for later versions).
- Broken lines, more than 40 lines in a block, or a missing mandatory key end the negotiation with `NEG NO proto`.
- Calls and H addresses must pass the rules of `bbs_charset.prop_addr_ok` (printable, at most 40 characters) and,
  in addition, the local call rules.

### 2.3 Keywords

| Line | Sent by | Meaning |
|---|---|---|
| `FWDNEG <version>` | A | start, protocol version |
| `NEG HELLO <version> <challenge>` | B | version accepted, challenge for the access answer |
| `NEG AUTH <md5>` | A | access by S&F password (BBS-28): `<md5>` = MD5(challenge + S&F password) |
| `NEG CODE <md5>` | A | access by one-time code (instead of `NEG AUTH`): `<md5>` = MD5(challenge + one-time code) |
| `NEG AUTH OK` | B | access granted |
| offer lines (2.4), `NEG END` | A, or B as counter offer | offer block |
| `NEG ACCEPT` | B, or A after a counter offer | offer accepted |
| `NEG BADDR <haddr>` | B, right after its `NEG ACCEPT` | the H address of B (R75, PRIO 127 a F5); A checks it and puts it only into the draft; an older A skips it as unknown keyword |
| `NEG COUNTER` + counter offer block | B | counter offer |
| `NEG NO <reason>` | both | refusal or abort, reasons in section 5.1 |
| `NEG SUMMARY <line>`, `NEG END` | both | summary block |

- Challenge: 10 random digits (Python `secrets`), new for every connection.
- Answer: MD5 of the challenge followed by the secret (S&F password or one-time code), written as 32 lowercase hex
  digits, like the MD5 forward password. Neither the password nor the one-time code is ever sent in clear text.

### 2.4 Offer content (version 1)

Every offer line is `NEG <key> <value>`.

| Key | Value | Meaning |
|---|---|---|
| `HADDR` | H address of A, e.g. `MD1BBS.#AB.DEU.EU` | home address |
| `PATH` | path as a list of calls, e.g. `MD7NOD,MD3BBS` | how B reaches A; **calls only, no IP addresses, no host names**; sent only while the switch "send PATH" is on (default on; section 10.2). Side A takes the digis of its partner config for B (`via_calls`, how A reaches B) in reverse order, calls only, at most 8; no partner config or no digis: no `PATH` line (R82, KOORDINATION>BBS-249). A counter offer of B has no `PATH` yet. A missing `PATH` line or an empty `NEG PATH` means "no path given": not an error, no `proto`; the path field in the draft at B stays empty and sysop B fills it in if needed |
| `BIN` | `B`, `B1`, `B2` (list) | binary capabilities |
| `PN` | `yes`/`no` | exchange private mail |
| `BL` | `yes`/`no` | exchange bulletins |
| `DIST` | list of distributors, empty = all | bulletins from A to B |
| `TOPIC` | list of topics, empty = all | bulletins from A to B |
| `WINDOW` | `HH:MM-HH:MM` UTC, empty = always | time window for connection setup |
| `LOC` | 6-character locator of the box, e.g. `AA00AA` | PRIO 153 T4 (R80): public as in the status report; only `[A-R]{2}[0-9]{2}[A-X]{2}`, else dropped (a log line); into the partner config field `loc` (source FWDNEG), never over a value the sysop set; never a user's locator; an older station skips it (bbs_netx.md 3.11.4) |
| `NETX` | list of NETX kinds the box reads, e.g. `status,routes,udb` | PRIO 153 T4 (R80): information only, never switches a NETX kind on here; an older station skips it |

- The counter offer of B has the same keys, seen from B.
- Version 1 has **no** ports key, on purpose (no network information about ports).
- Empty and missing values:

| Case | Meaning |
|---|---|
| key without value (e.g. `NEG DIST`) | empty |
| `DIST`, `TOPIC` or `WINDOW` missing | same as empty (all / always) |
| `PN` or `BL` missing | `no` |
| `HADDR` missing | `NEG NO proto` |

### 2.5 Summary

- `NEG SUMMARY` consists of exactly two lines:
  - `NEG SUMMARY A<B PN=… BL=… DIST=… TOPIC=… WINDOW=…` (what A takes from B)
  - `NEG SUMMARY B<A PN=… BL=… DIST=… TOPIC=… WINDOW=…` (what B takes from A)
- Both lines use the same keys; an empty value means all / always.
- Each side computes the summary itself. If the `NEG SUMMARY` of the other side differs from its own, this counts
  as `NEG NO proto`, and no draft is made.
- The summary has no `HADDR`. After `NEG ACCEPT` B names its H address in `NEG BADDR` instead (R75, see 3.3); a
  counter offer (`NEG COUNTER`) carries the `HADDR` of B.

## 3. Procedures

### 3.1 Start

1. Sysop A presses "Partner aushandeln". A connects to B (2.1).
2. A sends `FWDNEG` only if the greeting of B contains the PoPT SID `[PoPTBOX-<version>-<features>$]`
   (`bbs_fnc.generate_sid`, `BBS_SW_ID`). Check: the SID starts with `[PoPTBOX-` and ends with `$]`. Otherwise A
   disconnects without any further command.
   - A waits at most **90 s** after the connect for the greeting (`GREETING_WAIT_S` in `bbs/bbs_fwdneg_link.py`).
     No PoPT SID by then: A disconnects without a word (`NegA.no_sid`, reason `foreign`, nothing sent).
   - A keeps at most the last **4096 bytes** of the greeting for the SID check (`GREETING_MAX`).
   - **B with a BBS login password for A (R44):** if FWDNEG is on at B ("Aushandlung annehmen"), the login greeting
     has two lines: line 1 the SID of the normal greeting alone, line 2 the login challenge unchanged
     (`foreign_protocols_bbs_login.md` 3). Never both on one line: SID plus challenge on one line is the S&F
     password format of OpenBCM and PoPT (`bbs_forward.md` 3.5). With FWDNEG off, the greeting stays as before
     (challenge alone, no SID), so A sends nothing.
   - At the login challenge, B takes a line for the negotiation only if it is exactly `FWDNEG <1-5 digits>`: upper
     case, no blank before or after, on a fresh line (no login answer begun before it on this connection). This is
     no login try: no fail count, no call lock, no login. Any other line (`FWDNEG 1 x`, `FWDNEGX`, ` FWDNEG 1`) is a
     normal login answer and counts.
   - After a negotiation at the login challenge B disconnects, whatever the result. There is no second challenge
     and no way into the BBS on this connection.
   - A line with a SID is never checked as a login answer, also with an S&F answer behind it: it is refused as a
     forward (`bbs_forward.md` 3.4), without a fail count.
   - A never answers the login challenge itself (auto login exists only for SYS, `foreign_protocols_bbs_login.md`
     2).
3. If B runs no PoPT BBS, or FWDNEG is off, B answers as to any unknown command. A then disconnects.
   Until the first line that starts with `NEG `, A skips other lines (the rest of the greeting may arrive after
   `FWDNEG` left, in further frames). If B sent such lines but no `NEG HELLO` within one step (120 s), or more
   than 40 of them, A disconnects without a word (no `NEG NO`). A B that stays silent gets `NEG NO timeout` (4).

### 3.2 Sequence

```
A: FWDNEG 1                              (version)
B: NEG HELLO 1 <challenge>               (or: NEG NO <reason>)
A: NEG AUTH <md5>                        (MD5(challenge + S&F password), or NEG CODE <md5> with the one-time code)
B: NEG AUTH OK                           (or NEG NO auth, then disconnect)
A: offer (block), NEG END
B: NEG ACCEPT + NEG BADDR <haddr> / NEG COUNTER + counter offer (block) / NEG NO <reason>
   after COUNTER: A: NEG ACCEPT or NEG NO <reason>   (at most one counter round in version 1)
B: NEG SUMMARY A<B …, NEG SUMMARY B<A …, NEG END   (B first)
A: NEG SUMMARY A<B …, NEG SUMMARY B<A …, NEG END, then A disconnects
```

- Version 1 allows at most one counter round.
- In version 1, A always accepts a valid counter offer (`NEG ACCEPT`), because the sysop of A confirms the draft
  anyway. `NEG NO` from A after `NEG COUNTER` only happens on form errors (`proto`).
- Summary order: B sends its `NEG SUMMARY` block (two lines, `NEG END`) first, then A.

### 3.3 Result

- Both sides put the result into a **draft** and send a PN to their own sysop.
- Storing happens only by a click of the sysop of that side.
- If B accepted the offer (`NEG ACCEPT`), B names its H address in `NEG BADDR` before its summary (R75, PRIO 127 a
  F5). A takes it only when it is an H address of B: at most 64 characters, `prop_addr_ok`, first label = the call
  of B (`bbs_fwdneg.baddr_of`), only the first one and only before the summary; else the draft has an empty H
  address and the sysop of A fills it in (2.5). It goes only into the draft, never into the partner settings without
  the click (6.2). An A of R74 skips the line (unknown keyword), so version 1 stays. After a counter offer the
  draft has the `HADDR` from it, and B sends no `NEG BADDR`.
- The draft appears in the partner tab (BS3) as a pre-filled dialog, like 58c "Annehmen" (accept); section 10.2.

### 3.4 Drafts, results and status over a restart (PRIO 127 a, `bbs_netx.md` 3.1 F2-F4)

- **Storage** (F4, `bbs/bbs_fwdneg_store.py`): `data/bbs/bbs_fwdneg.json`, mode 0600, written atomically
  (`write_file_atomic`) in a small daemon thread; the BBS stop writes what is left. Loaded at the BBS start.
- **Contents**, a whitelist, nothing else is kept: a draft has `call, side, haddr, path, bin, pn, bl, dist_out,
  topic_out, window, source, time`, a result `call, side, result, time`. Never an S&F password, a one-time code or
  a challenge. Texts at most 64 characters, lists at most 20 items.
- **Bounds:** at most 20 drafts (one per call, the newest wins), a draft expires after 14 days; the last 50 results;
  the file at most 256 KiB.
- **Damaged file** (not JSON, wrong form, too big): renamed to `bbs_fwdneg.json.broken-<epoch>`, one WARNING, the box
  starts without drafts.
- **Result** of a run (`bbs_fwdneg.result_of`): `done`, `NO <reason>` (5.1, sent or received), `timeout`,
  `foreign` (A: the partner has no FWDNEG), `no connection` (no link at the start, or the link went before the end).
  One result per run and side.
- **Status** (F2): facade `bbs.fwdneg_status` (query, admin, local_only): `running` [{call, side, state, seconds in
  this state}], `results` (the last per call and side, newest first), `auth_tries` {call: wrong accesses at B today}.
- **Hints** (F3): every end gives one BBS log line and one monitor line (`*** FWDNEG <call> (side A|B): <result>`).
  At side B a `NO auth` (a wrong S&F password or code) gives one sysop PN a day per peer call
  (`bbs_spn_fwdneg_auth`), and at most 3 a day over all calls; further cases that day are only counted
  (`auth_tries`, `auth_pn_held`: PNs not sent today). The PN never names the secret. Only checked calls without SSID
  are kept; a received `NEG NO` reason only from the list of 5.1, else `other`; at most 200 calls are counted
  in memory, 50 shown.
- **Transcript** (F6): each run records its lines (`<` in, `>` out, seconds since the start), at most 48 per run
  (`bbs_fwdneg.TRANSCRIPT_LINES`, then `(+n more lines)`). The value of `NEG AUTH` / `NEG CODE` becomes `***`, the
  challenge of `NEG HELLO` `**********`; a line that is no FWDNEG line (C-text, a prompt) is kept only as
  `(other line)`, a broken one as `(broken line)`, an unknown keyword as `(unknown NEG line)`; an IP address in a
  line is masked like in the log. The BBS keeps the last 10 in memory (never in the file); they are
  `transcripts` in `bbs.fwdneg_status`, newest first.

## 4. States

States of one negotiation. A and B each run their own copy.

| State | A (initiator) | B (answerer) |
|---|---|---|
| CONNECT | connection built, waits for the greeting of B | – |
| HELLO | `FWDNEG 1` sent, waits for `NEG HELLO` | `FWDNEG` received, checks switch, digi, rate, busy |
| AUTH | `NEG AUTH`/`NEG CODE` sent, waits for `NEG AUTH OK` | waits for the answer |
| OFFER | sends the offer block | receives the offer block |
| DECIDE | waits for ACCEPT / COUNTER / NO | decides from its own settings (no sysop dialog) |
| COUNTER | decides on the counter offer | waits for ACCEPT / NO |
| SUMMARY | summary exchanged | summary exchanged |
| DONE | draft stored as draft, sysop PN; A disconnects | draft stored as draft, sysop PN |
| ABORT | after `NEG NO`, timeout or bad line: disconnect | same |

- CONNECT at A: at most 90 s for the greeting of B (`GREETING_WAIT_S`, 3.1); then disconnect without a word.
- Timeout: 120 s per step. Then `NEG NO timeout` and disconnect.
- The whole negotiation takes at most 10 minutes.
- `NEG END` of a block not received within 120 s: `NEG NO timeout`.
- Decision at B: there is no sysop dialog during the connection. B answers from its own settings: `NEG ACCEPT` if
  it can do everything offered, otherwise `NEG COUNTER` with what it can do. Whether a partner results from this is
  decided later by sysop B on the draft.
- Reason `sysop` (5.1): sysop B has blocked this call for negotiation.

## 5. Errors, edge cases, limits

### 5.1 Reasons for `NEG NO`

| Reason | Meaning |
|---|---|
| `off` | B accepts no negotiation |
| `auth` | access failed |
| `rate` | too many attempts (6.3) |
| `digi` | connection came via a digipeater |
| `proto` | broken line, more than 40 lines in a block, missing mandatory key (`HADDR`), protocol error |
| `timeout` | step not answered in time; also `NEG END` not received within 120 s |
| `version` | version not supported |
| `busy` | a negotiation with this call is already running |
| `sysop` | sysop B has blocked this call for negotiation |

### 5.2 Limits

| Limit | Value |
|---|---|
| line length | 200 characters, ASCII 0x20–0x7E, CR at the end |
| lines per block | 40 |
| counter rounds (version 1) | 1 |
| time per step | 120 s, from the L2 ack of our own lines (see below) |
| a step waiting for the L2 ack | at most 360 s (3 × 120 s) from queueing our lines (`STEP_HARD_S`) |
| whole negotiation | 10 minutes |
| calls, H addresses | `bbs_charset.prop_addr_ok` (printable, at most 40) plus local call rules |

- Step time and L2 (R75, PRIO 127 a, decision of the coordination): the 120 s of a step start when our own lines
  of that step are acknowledged on L2 (nothing left to send or unacknowledged, `_tx_pending_bytes` of the
  connection; `NegA/NegB.watch_l2`, `l2_check` in the cron of `FwdNegLink` and `cliBOX`), or when the other side
  answers. Before, they started when the lines were queued: on a busy digipeater channel the own sending ate the
  step of the other side (side B timed out while its summary was still on the air, A had its draft, B none).
  A link that hangs ends the step after 360 s from queueing; the 10 minutes in all stay. A connection that cannot
  tell what it still has to send (no number) counts as sent: as before.
- Radio model (`tests/funk_sim.py`, timetable channel): 64 runs (52 seeds over a digipeater, 6 + 6 direct), all
  done, the longest 227 s, on average 84 s (`test_bbs_fwdneg_l2_step_p127a.TestOverTheAir`); with `NEG BADDR`
  231 s and 91 s.

### 5.3 Edge cases

- Unknown keyword: ignored.
- Broken line (control characters, too long, wrong form): `NEG NO proto`.
- More than 40 lines in a block: `NEG NO proto`.
- Missing mandatory key (`HADDR`): `NEG NO proto`.
- `NEG END` not received within 120 s: `NEG NO timeout`.
- No PoPT SID (`[PoPTBOX-…$]`) in the greeting of B: A sends nothing and disconnects.

## 6. Security

### 6.1 Access

Only one of the two ways:

- Challenge: 10 random digits (`secrets`), new for every connection.
- **(a) S&F password:** B knows A in the user DB as a BBS **and** has an S&F password (BBS-28, MD5) for A. Answer
  `NEG AUTH <md5>` = MD5(challenge + password), 32 lowercase hex digits, like the MD5 forward password. The password
  is never sent in plain text.
  Also with a BBS login password for A (`bbs_pw_type` MD5 or BAYCOM): then the greeting has the SID before the
  login challenge, and `FWDNEG <n>` answers the challenge (3.1, R44; before R44 only (b) worked in this case).
- **(b) One-time code:** sysop B releases a code. 8 characters, valid 15 minutes, usable once, bound to one call.
  It is given to sysop A outside the connection. Answer `NEG CODE <md5>` = MD5(challenge + code); the code is never
  sent in plain text either.

### 6.2 No automatic entries

- B **never** enters a partner by itself.
- The result lands at B as a draft with a sysop PN, and the same at A.
- Storing only by a click.

### 6.3 Rate

For every negotiation, also at the login challenge (R44). Days are UTC days. Code: `bbs_fwdneg.RateGuard`.

| Limit | Value | Constant |
|---|---|---|
| per base call | 3 a day | `RATE_PER_DAY` |
| per IP of the caller (Telnet, AXIP; none on radio) | 3 a day | `RATE_IP_DAY` |
| all calls together | 30 a day | `RATE_TOTAL_DAY` |

- An attempt counts on all its limits at once. An attempt refused for one limit (`NEG NO rate`) uses up none.
- After `NEG NO auth`: 1 hour of silence for that call.
- A failed access (`NEG NO auth`) also counts as a failed BBS login of that call and IP for the security system
  (`bbs_login`, `login_fail`, method `FWDNEG`, `via` `fwdneg`). So FWDNEG is no way around the login brake.
- An internal error at B (password lookup, code store and the like) ends the negotiation without `NEG NO`. The
  reason `error` goes to the log only, never to the line. Then B disconnects. It never leads on to the login.

### 6.4 Default and logging

- Off by default: the switch "Aushandlung annehmen" (accept negotiation) at B is off.
- Config keys (area `bbs_main`, `cfg/default_config.py` `getNew_BBS_cfg`; read in `BBS.fwdneg_env`):

| Key | Default | Meaning |
|---|---|---|
| `fwdneg_accept` | `False` | side B accepts a negotiation ("Aushandlung annehmen") |
| `fwdneg_send_path` | `True` | side A sends `PATH` in the offer, calls only (10.2) |
| `fwdneg_block` | `[]` | calls sysop B blocked for the negotiation (base call; reason `sysop`, 5.1) |

- Config transfer (`cfg/cfg_transfer.py`): an import never switches `fwdneg_accept` on (it stays off unless it was
  on locally; `IMPORT_NEVER_SWITCHED_ON`), and never takes `fwdneg_block` from the file (the local list stays;
  `IMPORT_LOCAL_PATHS`, BBS>CONFIG-11). `fwdneg_send_path` is imported like any other key.
- The button at A builds a connection only on a click.
- The switch is a case for the coordination rule PRIO 58.
- The BBS log gets every step (without answer and code) and the result. The result also goes to the monitor and
  to `bbs.fwdneg_status` (3.4).

### 6.5 Routing rules

- The negotiation sets no paths that bypass the R: path check or the heard marks (R37).
- No encryption. The MD5 answer protects only the access.
- Rest risk (MITM): whoever sits on the path (RF, AXIP, node) can read and change the offer, the counter offer and
  the summary, though not the MD5 secret. Because the result is only a draft that sysop A and sysop B check and
  store by hand (6.2), a changed field must get past both sysops. Fixed ports and addresses (2.1) keep A from being
  diverted to a station that the MH list or the user DB only claims to be B.

## 7. Versions

- Version 1: this document.
- A later version 2 starts with `FWDNEG 2`. B answers with the highest common version in `NEG HELLO`.
- If B supports no common version: `NEG NO version`.
- Unknown keywords are ignored, so later versions can add keys.
- An older PoPT without FWDNEG acts like a foreign box (section 8).

## 8. Compatibility with FBB, TNN and BPQ

- FWDNEG is PoPT-own. FBB, OpenBCM, BPQ and others do not know it.
- A sends `FWDNEG` only after the PoPT SID `[PoPTBOX-…$]` in the greeting. So a foreign box normally sees no
  FWDNEG line at all.
- If a foreign box sees `FWDNEG 1`, it treats it as an unknown command. A disconnects after the answer. Nothing else
  happens.
- SID before the login challenge (3.1, R44): the greeting changes only for a user with a BBS login password and
  only with FWDNEG on. Users without a password get the SID first anyway (`bbs_forward.md` 2.1), and registered
  forward partners never get the user login. A foreign box that arrives there answers the SID with its own SID; B
  refuses it as a forward without a fail count, as before R44. FBB and BPQ usually send their SID only after a
  prompt line that ends with `>`; the challenge line does not, so they wait until their timeout, as before.
  Recording against FBB: DEV-TestBBS (open).
- An older PoPT without FWDNEG acts like a foreign box.
- The FBB forward is unchanged (SID, FA/FB, FS).
- Nodes (NET/ROM, TNN) on the way are allowed; digipeaters are not (2.1).
- Tested peers: none yet over the air (unit and protocol tests only).

## 9. Examples and test order

### 9.1 Examples

A = MD1BBS, B = MD2BBS, reached via node MD7NOD. Challenge, answer and code are placeholders.

Accept:

```
A: FWDNEG 1
B: NEG HELLO 1 <challenge>
A: NEG AUTH <md5>
B: NEG AUTH OK
A: NEG HADDR MD1BBS.#AB.DEU.EU
A: NEG PATH MD7NOD
A: NEG BIN B,B1,B2
A: NEG PN yes
A: NEG BL yes
A: NEG WINDOW 22:00-06:00
A: NEG END
B: NEG ACCEPT
B: NEG SUMMARY A<B PN=… BL=… DIST=… TOPIC=… WINDOW=…
B: NEG SUMMARY B<A PN=… BL=… DIST=… TOPIC=… WINDOW=…
B: NEG END
A: NEG SUMMARY A<B …
A: NEG SUMMARY B<A …
A: NEG END
A: (disconnects)
```

Counter offer with one-time code:

```
A: FWDNEG 1
B: NEG HELLO 1 <challenge>
A: NEG CODE <md5>
B: NEG AUTH OK
A: (offer block) NEG END
B: NEG COUNTER
B: NEG HADDR MD2BBS.#AB.DEU.EU
B: NEG BIN B1
B: NEG BL no
B: NEG END
A: NEG ACCEPT
B: NEG SUMMARY …, NEG END   (first)
A: NEG SUMMARY …, NEG END
```

Refusals:

```
B: NEG NO off          (switch "Aushandlung annehmen" off)
B: NEG NO digi         (connection came via a digipeater)
B: NEG NO auth         (then 1 hour of silence for MD1BBS)
```

Foreign box (no `[PoPTBOX-…$]` in the greeting): A sends nothing and disconnects.

### 9.2 Test order to DEV-Testwache (before the code)

- Sequence with two fake boxes: accept, counter offer, refuse, timeout.
- Access: wrong answer, old code, code of another call, same code twice, rate.
- Input: long lines, control characters, unknown keys, too many lines, missing `NEG END`.
- A digipeater in the via list is refused.
- Nothing is stored without a click, on both sides.
- Foreign box (unknown command): A disconnects without consequences.

## 10. References and open questions

### 10.1 References

- `bbs_forward.md` (SID, FBB forward, S&F password, R: path check)
- `foreign_protocols_bbs_login.md` (MD5 passwords, S&F password)
- `cli_station_ident_login.md` (PoPT identification in the greeting)
- `INDEX.md` (protocol index)
- `DEV-BBS/berichte/SKIZZE_PRIO58_AUTO_MODUS.md` §7 and `SPEC_INHALT_FWDNEG.md` (planning, not in the repository)

### 10.2 Former open questions (decided by the coordination, 2026-12-22)

1. **Decided:** the draft lands in the partner tab (BS3) as a pre-filled dialog, like 58c "Annehmen" (accept).
2. **Decided:** `PATH` is in the offer, calls only, no IP addresses or host names. A switch turns it off; default
   on. Without it the offer has no `PATH` line. (Ports are not in version 1, see 2.4.) The switch is the config key
   `fwdneg_send_path` (default `True`, 6.4).

All other points were decided by DEV-BBS on 2026-12-22. The coordination marks both decisions as easy to change.
