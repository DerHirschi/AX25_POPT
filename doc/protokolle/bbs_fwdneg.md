# PoPT BBS forward negotiation (FWDNEG)

| | |
|---|---|
| Status | **draft – not built yet.** Spec first, by the protocol rule: code follows only after this spec and the tests of DEV-Testwache. Places marked **(open)** are not decided yet. Content DEV-BBS (BBS>DOKU-10), text DEV-Doku |
| Version | protocol version 1 (`FWDNEG 1`) – document 2026-12-22, code base R39 (integration/2026-12-21-r39, f9087a03) |
| Owner | DEV-BBS |
| Code | none yet. No file names planned yet **(open)** |
| Layer | AX.25 L7, text lines in I frames (PID 0xF0) on a normal user connection from BBS A to BBS B; also via NET/ROM nodes (L4). Not via AX.25 digipeaters. No own PID, no own port |
| Tests | none yet, see section 9 (order to DEV-Testwache) |

## Kurzfassung (Deutsch)

FWDNEG ist ein PoPT-eigenes Zeilenprotokoll, mit dem zwei PoPT-BBS einen Forward-Vorschlag aushandeln (PRIO 58e).
Der Sysop von A drückt „Partner aushandeln“; A baut eine normale Benutzerverbindung zu B auf und sendet
`FWDNEG 1` nur, wenn B sich mit einer PoPT-Kennung `[PoPT-…$]` meldet. Nach dem Zugang (MD5-Antwort wie beim
S&F-Passwort oder Einmalcode von Sysop B) schickt A ein Angebot (H-Adresse, Weg, Binär-Fähigkeiten, PN, Bulletins,
Verteiler, Rubriken, Zeitfenster). B nimmt an, macht genau ein Gegenangebot oder lehnt ab. Am Ende hat jede Seite
nur einen **Entwurf** für ihren Partnerdialog; gespeichert wird erst mit dem Klick des jeweiligen Sysops. Ab Werk
nimmt B keine Aushandlung an. Fremde Boxen (FBB, OpenBCM, BPQ) sehen nur einen unbekannten Befehl; am
FBB-Forward ändert sich nichts. Über Digipeater wird abgelehnt, über Nodes ist es erlaubt. Noch kein Code.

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

### 2.2 Lines

- A message is one line: ASCII 0x20–0x7E, ended by CR, at most 200 characters.
- The start command is `FWDNEG <version>` (version 1: `FWDNEG 1`).
- Every other line starts with `NEG `, then a keyword and values, separated by spaces.
- Lists are separated by commas, without spaces.
- A block has at most 40 lines. A block ends with `NEG END`.
- Unknown keywords are ignored (for later versions).
- Broken lines end the negotiation with `NEG NO proto`.
- Calls and H addresses must pass the rules of `bbs_charset.prop_addr_ok` (printable, at most 40 characters) and,
  in addition, the local call rules.

### 2.3 Keywords

| Line | Sent by | Meaning |
|---|---|---|
| `FWDNEG <version>` | A | start, protocol version |
| `NEG HELLO <version> <challenge>` | B | version accepted, challenge for the access answer |
| `NEG AUTH <answer>` | A | access by MD5 answer, like the S&F password (BBS-28) |
| `NEG CODE <one-time code>` | A | access by one-time code (instead of `NEG AUTH <answer>`) |
| `NEG AUTH OK` | B | access granted |
| offer lines (2.4), `NEG END` | A, or B as counter offer | offer block |
| `NEG ACCEPT` | B, or A after a counter offer | offer accepted |
| `NEG COUNTER` + counter offer block | B | counter offer |
| `NEG NO <reason>` | both | refusal or abort, reasons in section 5.1 |
| `NEG SUMMARY <line>`, `NEG END` | both | summary block |

The exact form of the challenge and of the answer is not fixed beyond "like the S&F password" **(open)**.

### 2.4 Offer content (version 1)

Every offer line is `NEG <key> <value>`.

| Key | Value | Meaning |
|---|---|---|
| `HADDR` | H address of A, e.g. `MD1BBS.#AB.DEU.EU` | home address |
| `PATH` | path as a list of calls, e.g. `MD7NOD,MD3BBS` | how B reaches A; **no IP addresses, no host names** (see open question 2 in section 10) |
| `BIN` | `B`, `B1`, `B2` (list) | binary capabilities |
| `PN` | `yes`/`no` | exchange private mail |
| `BL` | `yes`/`no` | exchange bulletins |
| `DIST` | list of distributors, empty = all | bulletins from A to B |
| `TOPIC` | list of topics, empty = all | bulletins from A to B |
| `WINDOW` | `HH:MM-HH:MM` UTC, empty = always | time window for connection setup |

- The counter offer of B has the same keys, seen from B.
- How an empty value is written on the line (key without value, or no line at all) is not fixed **(open)**.

### 2.5 Summary

- `NEG SUMMARY` consists of exactly two lines:
  - "A takes from B: …"
  - "B takes from A: …"
- The text after the colon is not fixed further **(open)**.

## 3. Procedures

### 3.1 Start

1. Sysop A presses "Partner aushandeln". A connects to B (2.1).
2. A sends `FWDNEG` only if the greeting of B contains a PoPT identification `[PoPT-…$]`. Otherwise A disconnects
   without any further command.
3. If B runs no PoPT BBS, or FWDNEG is off, B answers as to any unknown command. A then disconnects.

### 3.2 Sequence

```
A: FWDNEG 1                              (version)
B: NEG HELLO 1 <challenge>               (or: NEG NO <reason>)
A: NEG AUTH <answer>                     (MD5 like S&F password BBS-28, or NEG CODE <one-time code>)
B: NEG AUTH OK                           (or NEG NO auth, then disconnect)
A: offer (block), NEG END
B: NEG ACCEPT / NEG COUNTER + counter offer (block) / NEG NO <reason>
   after COUNTER: A: NEG ACCEPT or NEG NO <reason>   (at most one counter round in version 1)
both: NEG SUMMARY <lines>, NEG END, then A disconnects
```

- Version 1 allows at most one counter round.
- Which side sends its `NEG SUMMARY` block first is not fixed **(open)**.

### 3.3 Result

- Both sides put the result into a **draft** and send a PN to their own sysop.
- Storing happens only by a click of the sysop of that side.
- Where the draft appears in the GUI: see open question 1 in section 10.

## 4. States

States of one negotiation. A and B each run their own copy.

| State | A (initiator) | B (answerer) |
|---|---|---|
| CONNECT | connection built, waits for the greeting of B | – |
| HELLO | `FWDNEG 1` sent, waits for `NEG HELLO` | `FWDNEG` received, checks switch, digi, rate, busy |
| AUTH | `NEG AUTH`/`NEG CODE` sent, waits for `NEG AUTH OK` | waits for the answer |
| OFFER | sends the offer block | receives the offer block |
| DECIDE | waits for ACCEPT / COUNTER / NO | decides (sysop B or rules **(open)**) |
| COUNTER | decides on the counter offer | waits for ACCEPT / NO |
| SUMMARY | summary exchanged | summary exchanged |
| DONE | draft stored as draft, sysop PN; A disconnects | draft stored as draft, sysop PN |
| ABORT | after `NEG NO`, timeout or bad line: disconnect | same |

- Timeout: 120 s per step. Then `NEG NO timeout` and disconnect.
- The whole negotiation takes at most 10 minutes.
- How B decides between ACCEPT, COUNTER and NO (sysop dialog live, or rules) is not fixed **(open)**. The reason
  `sysop` (5.1) shows that sysop B can refuse.

## 5. Errors, edge cases, limits

### 5.1 Reasons for `NEG NO`

| Reason | Meaning |
|---|---|
| `off` | B accepts no negotiation |
| `auth` | access failed |
| `rate` | too many attempts (6.3) |
| `digi` | connection came via a digipeater |
| `proto` | broken line or protocol error |
| `timeout` | step not answered in time |
| `version` | version not supported |
| `busy` | a negotiation with this call is already running |
| `sysop` | sysop B refuses |

### 5.2 Limits

| Limit | Value |
|---|---|
| line length | 200 characters, ASCII 0x20–0x7E, CR at the end |
| lines per block | 40 |
| counter rounds (version 1) | 1 |
| time per step | 120 s |
| whole negotiation | 10 minutes |
| calls, H addresses | `bbs_charset.prop_addr_ok` (printable, at most 40) plus local call rules |

### 5.3 Edge cases

- Unknown keyword: ignored.
- Broken line (control characters, too long, wrong form): `NEG NO proto`.
- Too many lines in a block, or missing `NEG END`: treated as a broken block **(open: `proto` or `timeout`)**.
- No PoPT identification in the greeting of B: A sends nothing and disconnects.

## 6. Security

### 6.1 Access

Only one of the two ways:

- **(a) S&F password:** B knows A in the user DB as a BBS **and** has an S&F password (BBS-28, MD5) for A. The answer
  is computed like the forward password. It is never sent in plain text.
- **(b) One-time code:** sysop B releases a code. 8 characters, valid 15 minutes, usable once, bound to one call.
  It is given to sysop A outside the connection.

### 6.2 No automatic entries

- B **never** enters a partner by itself.
- The result lands at B as a draft with a sysop PN, and the same at A.
- Storing only by a click.

### 6.3 Rate

- At most 3 attempts per call and day.
- After `NEG NO auth`: 1 hour of silence for that call.

### 6.4 Default and logging

- Off by default: the switch "Aushandlung annehmen" (accept negotiation) at B is off.
- The button at A builds a connection only on a click.
- The switch is a case for the coordination rule PRIO 58.
- The BBS log gets every step (without answer and code) and the result.

### 6.5 Routing rules

- The negotiation sets no paths that bypass the R: path check or the heard marks (R37).
- No encryption. The MD5 answer protects only the access.

## 7. Versions

- Version 1: this document.
- A later version 2 starts with `FWDNEG 2`. B answers with the highest common version in `NEG HELLO`.
- If B supports no common version: `NEG NO version`.
- Unknown keywords are ignored, so later versions can add keys.
- An older PoPT without FWDNEG acts like a foreign box (section 8).

## 8. Compatibility with FBB, TNN and BPQ

- FWDNEG is PoPT-own. FBB, OpenBCM, BPQ and others do not know it.
- A sends `FWDNEG` only after a PoPT identification `[PoPT-…$]` in the greeting. So a foreign box normally sees no
  FWDNEG line at all.
- If a foreign box sees `FWDNEG 1`, it treats it as an unknown command. A disconnects after the answer. Nothing else
  happens.
- An older PoPT without FWDNEG acts like a foreign box.
- The FBB forward is unchanged (SID, FA/FB, FS).
- Nodes (NET/ROM, TNN) on the way are allowed; digipeaters are not (2.1).
- Tested peers: none (not built).

## 9. Examples and test order

### 9.1 Examples

A = MD1BBS, B = MD2BBS, reached via node MD7NOD. Challenge, answer and code are placeholders.

Accept:

```
A: FWDNEG 1
B: NEG HELLO 1 <challenge>
A: NEG AUTH <answer>
B: NEG AUTH OK
A: NEG HADDR MD1BBS.#AB.DEU.EU
A: NEG PATH MD7NOD
A: NEG BIN B,B1,B2
A: NEG PN yes
A: NEG BL yes
A: NEG WINDOW 22:00-06:00
A: NEG END
B: NEG ACCEPT
both: NEG SUMMARY A takes from B: …
      NEG SUMMARY B takes from A: …
      NEG END
A: (disconnects)
```

Counter offer with one-time code:

```
A: FWDNEG 1
B: NEG HELLO 1 <challenge>
A: NEG CODE <one-time code>
B: NEG AUTH OK
A: (offer block) NEG END
B: NEG COUNTER
B: NEG HADDR MD2BBS.#AB.DEU.EU
B: NEG BIN B1
B: NEG BL no
B: NEG END
A: NEG ACCEPT
both: NEG SUMMARY …, NEG END
```

Refusals:

```
B: NEG NO off          (switch "Aushandlung annehmen" off)
B: NEG NO digi         (connection came via a digipeater)
B: NEG NO auth         (then 1 hour of silence for MD1BBS)
```

Foreign box (no `[PoPT-…$]` in the greeting): A sends nothing and disconnects.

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

### 10.2 Open questions (decision by coordination / user)

1. **(open)** Where does the draft land in the GUI: in the partner tab (BS3) as a pre-filled dialog, like 58c
   "Annehmen" (accept)?
2. **(open)** Should ports and paths (`PATH`) be in the offer, or is that too much network information for the other
   side?

Further points not fixed in the content (marked **(open)** above): form of challenge and answer (2.3), writing of
empty values (2.4), text of the summary lines (2.5), order of the summary blocks (3.2), how B decides (4),
reason for too many lines or missing `NEG END` (5.3), planned code files (header).
