# Onward connect through a node: recognising the next hop (Weiter-Connect)

| | |
|---|---|
| Status | specification DEV-Plan-Protokoll (DEV-Koordination 2026-12-22), describing the decided rules; built by DEV-AX25 in R42 (`feature/ax25-r42-fwdconnect` 6568d6d3, merged; strict connect command KOORDINATION>AX25-36). Open points for the build: section 8 |
| Version | nothing of PoPT on the wire: PoPT reads the plain-text answers of foreign nodes. Document 2026-12-22, code base `integration/2026-12-22-r42` 9a1a8b2c |
| Owner | DEV-Plan-Protokoll (specification), DEV-AX25 (code) |
| Code | `ax25/ax25_l3/fwd_connect.py` (parsing, expectation, hop stack), `ax25/ax25_l3/ax25Connection.py` `_set_dest_call_fm_data_inp`, `expect_onward_connect`, `_reinit_cli`; `schedule/tasks/AutoConnTask.py` (connect scripts) |
| Layer | text in the data stream of an AX.25 link that PoPT built (outgoing), answers of TNN, TheNet, NET/ROM, BPQ, Xnet, FlexNet |
| Tests | `tests/test_ax25_fwd_connect_r42.py`, `tests/test_ax25_conn_requested_call.py`, `tests/test_ax25_node_connect_line_r34.py`, `tests/test_security_connected_to.py`, `tests/test_bbs_autoconn_onward.py` |

Sources: the TheNetNode 1.79 manual (`AGENTS/spezifikationen/tnn179_handbuch/TNN179mh05.txt`, commands CONNECT and
QUIT) and own captures (only their anonymised result). No foreign source code. Example calls: MD1ABC (own
station), MD2NOD (first node, alias NOD), MD3NOD (second node, alias XYZ), MD4USR (destination station).

## Kurzfassung (Deutsch)

Baut PoPT eine Verbindung zu einem Knoten und der Nutzer verbindet von dort weiter („C MD4USR“), meldet der
Knoten den nächsten Hop als Text, etwa „*** connected to MD4USR“ oder „NOD:MD2NOD} Connected to MD4USR“. PoPT
übernimmt dann MD4USR als Gegenstation der Verbindung: UserDB-Eintrag, CLI, Logbuch, Ansage und Live-Pfad.

Weil diese Zeile nur Text ist, kann jede Station sie schreiben. Deshalb gilt:

- Sie zählt nur auf einer Verbindung, die wir selbst aufgebaut haben.
- Sie zählt nur nach unserem eigenen, streng geformten Connect-Befehl, höchstens 180 s danach, und nur die erste
  passende Antwort.
- Ein getipptes Rufzeichen muss genau passen, auch die SSID. Wurde ein Alias getippt, gilt das Rufzeichen, das der
  Knoten meldet.
- „Reconnected“ führt nur zu einem früheren Hop zurück.
- Busy, Failure und ähnliche Meldungen beenden das Warten ohne Wechsel.
- Monitorzeilen werden nie ausgewertet.

**Neu (MUSS, Befund DEV-Security):** Nach einem Rufzeichenwechsel durch eine solche Zeile meldet sich PoPT bei
der neuen Gegenstation nie automatisch mit SYS an. Den SYS-Login startet der Nutzer selbst.

## 1. Purpose

- On a link PoPT built, the user (or a connect script) connects onward through one or more nodes. Without
  recognition the link still shows the first node as the peer: wrong user DB entry, wrong CLI texts, wrong
  logbook line.
- With recognition the link follows the hops. Everything stays on the same AX.25 link: the L2 peer is still the
  first node; only the "remote call" of the link (`to_call_str`) changes.

## 2. Formats

### 2.1 Answers that report the next hop

Case does not matter. Leading spaces are allowed. `[ALIAS:]CALL` is the destination, alias optional.

| Form | Software (manual or captures) | Example |
|---|---|---|
| `*** connected to [ALIAS:]CALL` | TNN (captures), Xnet, FlexNet | `*** connected to MD4USR` |
| `ALIAS:CALL} Connected to [ALIAS:]CALL` | TheNet, NET/ROM, BPQ (captures) | `NOD:MD2NOD} Connected to XYZ:MD3NOD` |
| `ALIAS:CALL> Connected to [ALIAS:]CALL` | TNN 1.79 (manual, CONNECT: "BS:DB0FC> Connected to H:DB0FD") | `NOD:MD2NOD> Connected to MD4USR` |
| `*** reconnected to [ALIAS:]CALL` and the two node-prefix forms with `Reconnected to` | the same software after QUIT/DISC of the far side | `*** reconnected to NOD:MD2NOD` |

- The node prefix is `ALIAS:CALL` or `CALL` (1–9 characters each, letters, digits, `#`, `_`, `-`), then `}`
  or `>`, then optional spaces.
- `CALL` of the destination: 1–6 letters or digits, optional SSID `-0` … `-15`. `-0` is the same as no SSID.
  Trailing `.,;()[]<>` are dropped.
- A line whose destination is not such a call is no answer.

### 2.2 Answers that end the expectation without a change

Same prefixes as in 2.1 (none, `***`, or a node prefix with `}` or `>`). Then:

| Text | Meaning (TNN manual) |
|---|---|
| `Busy from …` | the destination refused |
| `Failure with …` | the destination did not answer |
| `Link failure …` | link to the next node lost (captures) |
| `No route …` | no route (captures) |
| `Node not available` (also the manual's spelling `Node not avilabile`) | destination known, no link now |
| `Node busy`, `Link table full`, `Circuit table full` | the node is overloaded |
| `Port not in use` | the port of the connect is off |

`LOOP DETECTED` is only a warning in TNN: the connect goes on. It does not end the expectation.

### 2.3 Our connect command

A line PoPT sends over the link (typed by the user, or a step of a connect script) is a connect command only in
this strict form:

```
C | CO | CONN | CONNECT   [port number, 1–2 digits]   destination   [ VIA | V  digi [digi ...] ]
```

- The whole line, case does not matter. Exactly one destination. Digis separated by spaces or commas; every
  digi must look like a destination too. Nothing else on the line: `c u later` is no connect command.
- Destination: a call (letters and at least one digit, optional SSID), `ALIAS:CALL`, or an alias of 2–6
  characters (`A–Z 0–9 # _ -`).
- A connect script step that connects without `C` (a bare node alias) sets the expectation through
  `expect_onward_connect(target)`.

## 3. Procedures

### 3.1 Expectation

1. Our connect command (2.3) sets the expectation: target = the typed destination, valid for
   `FWD_CONNECT_WINDOW_S` = 180 s. A later connect command replaces it.
2. Within the window, the first answer of 2.1 (`connected to`) whose call fits the target is taken (3.2).
   The expectation is used up.
3. An answer of 2.2 within the window ends the expectation; nothing changes.
4. A `connected to` line that does not fit the target is foreign text: ignored (log DEBUG); the expectation
   stays until a fitting answer, an end answer or the end of the window.
5. After 180 s without an answer the expectation is gone; a later `connected to` line is ignored.

### 3.2 Does the answer fit

- Target typed as a call: the call of the answer must be the same, SSID exact (`-0` = none).
- Target typed as `ALIAS:CALL`: the call part counts, as above.
- Target typed as an alias: any call of the answer is taken; it is the node's resolution of the alias.

### 3.3 Reconnect

- `reconnected to X` counts only when X is an earlier hop of this link, compared by call (SSID exact, `-0` =
  none) or by alias. The hop stack holds every call the link had, the start call at the bottom.
- The link goes back to that hop; the hops above it are removed from the stack.
- No expectation is needed. A `reconnected to` a call that is no earlier hop is ignored.

### 3.4 What a change does

When an answer is taken (3.1 step 2 or 3.3):

1. The current remote call goes on the hop stack (only for `connected to`).
2. The link's remote call and alias become the answer's.
3. Byte counters and the raw receive buffer of the link start new.
4. The user DB entry of the new call is used (connect counter, last connect, distance).
5. The CLI starts again for the new call **in the normal state (state 1)**. **Never with the automatic SYS login
   (state 6), whatever `sys_pw_autologin` of the new call says (MUSS, DEV-Security finding 2026-12-22).**
   Reason: the new call comes from a text line. A forged or misread line would otherwise make PoPT answer a SYS
   challenge for a call the user never reached; the answer belongs to that call's password. The user starts the
   SYS login by hand when the right station answers.
6. Logbook line, spoken call, live path in the GUI, channel status.

### 3.5 Which lines are looked at

- Only on a link PoPT built (outgoing). On an incoming link the remote station writes the text: never looked at.
- Only complete lines (ended by CR; LF counts as CR). A line split over two frames is looked at once, when its
  end arrives; complete lines of an earlier frame are not looked at again.
- Never monitor output of a node, recognised by its head: `fm X to Y …`, a leading time `hh:mm` or `hh:mm:ss`,
  `X>Y` (call `>` call without a space), or ` ctl ` anywhere in the line.
- Every line of a frame is looked at in order; the first change ends the frame (later lines of the same frame
  are not looked at for a second change).

## 4. States

| State of the link | Entered | Left |
|---|---|---|
| no expectation | link start; expectation used up, ended or expired | our connect command |
| expecting (target, until) | our connect command, or `expect_onward_connect` | fitting answer (change), end answer, 180 s, a new connect command (new target) |

The hop stack lives as long as the link; it starts empty (the start call goes on it with the first change).

## 5. Errors, edge cases, limits

- **Chat line that looks like a command:** only the strict form of 2.3 counts; `c u later`, `connect me` (no
  call-like word) set nothing.
- **Foreign `connected to` in the window** (a mail read, a station's text) with another call than typed: ignored
  (3.1 step 4). With a typed alias any call is taken: the risk is limited to the window after the user's own
  alias connect.
- **Text before the answer:** lines before it are no problem; only the first fitting answer changes the call.
- **Connect aborted by the user:** TNN aborts a running connect on any input (manual, CONNECT). PoPT keeps the
  expectation until an answer, an end answer or 180 s (section 8, point 3).
- **Short forms of TNN/FlexNet** (`C -12` for the node's digicall with SSID 12): no destination in the sense of
  2.3, no expectation, the call does not change (section 8, point 4).
- **One-character alias** (TNN example `H:DB0FD`): `C H` sets no expectation (alias 2–6 characters, to keep chat
  words out). The answer to `C DB0FD` is taken as usual (section 8, point 4).
- **Several hops:** each `connected to` pushes one hop; `reconnected to` may jump back over several.
- **Line length:** the sent-text tail kept for split command lines is at most 256 bytes.

## 6. Security

- The rule set exists because the answer is plain text anyone on the path can send (finding R17b; Security S1):
  only outgoing links, only after our own strict command, only within 180 s, only a fitting call, only once.
- No automatic SYS login after a change (3.4 step 5). The CLI rights of the new call apply only as far as the
  user DB gives them; nothing is granted by the line itself.
- Nothing is sent because of a recognised line (no answer to the node).

## 7. Compatibility

| Software | Answer form | Checked |
|---|---|---|
| TNN 1.79 | `ALIAS:CALL> Connected to …` (manual); `*** connected to …` (captures); Busy/Failure/Node busy/… (manual) | manual, captures |
| TheNet, NET/ROM | `ALIAS:CALL} Connected to …` | captures |
| BPQ | `ALIAS:CALL} Connected to …`, port number in `C 2 CALL` | captures |
| Xnet, FlexNet | `*** connected to …` | captures |

## 8. Open points for the build (DEV-AX25)

1. **MUSS (Security): no SYS auto login after a change.** Code r42: `_reinit_cli` goes to CLI state 6 when the
   new call's entry has `sys_pw_autologin`. Required: state 1 after a change from 3.4. Test: entry with
   `sys_pw_autologin` set, `connected to` it after our command → CLI state 1, no SYS text sent.
2. **SOLL: node prefix with `>`.** Code r42 (`fwd_connect._NODE`) accepts only `}` after `ALIAS:CALL`; the TNN 1.79
   manual shows `BS:DB0FC> Connected to H:DB0FD`. Accept `>` too (2.1), for answers and end answers. The
   monitor rule (`X>Y` without a space) stays: `ALIAS:CALL> ` has a colon before and a space after the `>`.
3. **SOLL: end answers of the TNN manual.** Code r42 knows `busy from`, `failure with`, `link failure`,
   `no route`. Add `node not available` (and the manual spelling `node not avilabile`), `node busy`,
   `link table full`, `circuit table full`, `port not in use` (2.2).
4. **KANN, not now:** ending the expectation on our next own line (TNN aborts on input); `C -n` short form;
   one-character aliases. Each would widen or narrow recognition; decide on captures, not now.

Tests for points 1–3: one positive and one negative case each (`NOD:MD2NOD> Connected to MD4USR` after
`C MD4USR` → change; the same line without our command → none; each end answer ends the expectation).
