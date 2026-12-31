# Onward connect through a node: recognising the next hop (Weiter-Connect)

| | |
|---|---|
| Status | specification DEV-Plan-Protokoll (DEV-Koordination 2026-12-22), describing the decided rules; built by DEV-AX25 in R42 (`feature/ax25-r42-fwdconnect` 6568d6d3, merged; strict connect command KOORDINATION>AX25-36). Open points for the build: section 8 |
| Version | nothing of PoPT on the wire: PoPT reads the plain-text answers of foreign nodes. Document 2026-12-22, code base `integration/2026-12-22-r42` 9a1a8b2c |
| Owner | DEV-Plan-Protokoll (specification), DEV-AX25 (code) |
| Code | `ax25/ax25_l3/fwd_connect.py` (parsing, expectation, hop stack), `ax25/ax25_l3/ax25Connection.py` `_set_dest_call_fm_data_inp`, `expect_onward_connect`, `_reinit_cli`; `schedule/tasks/AutoConnTask.py` (connect scripts) |
| Layer | text in the data stream of an AX.25 link that PoPT built (outgoing), answers of TNN, TheNet, NET/ROM, BPQ, Xnet, FlexNet |
| Tests | `tests/test_ax25_fwd_connect_r42.py`, `tests/test_ax25_conn_requested_call.py`, `tests/test_ax25_node_connect_line_r34.py`, `tests/test_security_connected_to.py`, `tests/test_bbs_autoconn_onward.py`, `tests/test_ax25_fwd_connect_security_r43.py`, `tests/test_bbs_fwd_node_onward_r48.py`, `tests/test_ax25_onward_nocli_r49.py`, `tests/test_proto_r52_fwd_connect_port.py`, `tests/test_ax25_fwd_typed_r65.py`, `tests/test_ax25_fwd_typed_pipe_r65.py`, `tests/test_ax25_fwd_typed_reconnect_tw.py` |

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

**Neu R65 (Kurzbefehl eines Knotens, z. B. „m“ für seine Box):** Ein „connected to“ nach einer beliebigen
eigenen Zeile ohne Connect-Befehl übernimmt PoPT höchstens 30 s danach, aber nur, wenn die aktuelle Gegenstation
ein Knoten ist, den der Sysop in der User-DB als Typ NODE eingetragen hat. Ein Typ, den PoPT aus der Stationskennung
gelernt hat, genügt nicht. Das Rufzeichen gilt dann als unbestätigt: keine SYS-Anmeldung, CLI-Rechte wie für einen
Fremden, Logbuch mit „(unbestätigt)“. Damit Kurzbefehle wie „m“ übernommen werden, trägt der Sysop den Typ NODE
im User-DB-Eintrag des Knotens ein.

**Neu R83 (Nutzerentscheidung 31.12., CORE-FWDCONN-R83, Abschnitt 3.7):**

- Ein blankes „Connected to X“ ohne „***“ und ohne Knotenpräfix (Linux-NET/ROM, unbekannte Knoten) zählt nur,
  solange unser eigener C wartet.
- „Reconnected to“ und die neuen Endzeilen („Link to X lost“, „Disconnected fm X“, „*** X disconnected“) zählen:
  - am Zeilenanfang des zusammengesetzten Stroms, auch über Frames hinweg;
  - nie zitiert;
  - im Lesefenster (nach unserem R, RN, L, LM … bis zum nächsten Prompt) nur, wenn danach der Prompt des Knotens
    kommt, zu dem sie führen (GCV-103); sonst bleibt alles, wie es ist („nicht eindeutig“).
  - Das Lesefenster endet nur an einem Prompt, der das aktuelle Rufzeichen nennt oder gelernt ist. Ein bloßes
    Frame-Ende mitten im Text (`https:`, `Subject:`) beendet es nicht (GCV-100), der Seitenstopp der Box auch
    nicht (GCV-101).
- Eine Endzeile nimmt nur den aktuellen Hop ab.
- Der Kanal wechselt sofort. Als Route (Live-Kante) zählt der Wechsel erst, wenn der nächste Prompt oder C-Text
  das Rufzeichen nennt. Sonst ist er „nicht eindeutig“ und zählt nicht.
- Prompts lernt PoPT je Verbindung, nur im Speicher und begrenzt:
  - Uhrzeit und Zähler werden als Muster gelernt;
  - ASCII-Art nie.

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
| `Returned to Node [ALIAS:]CALL`, `Returned to [ALIAS:]CALL`, bare `Reconnected to [ALIAS:]CALL` (no `***`, no node prefix; also with them) | BPQ32: only for a connect with the stay flag (`C 1 MD2DIG S`: port, call, `S`), without it BPQ ends the whole link when the far side leaves; TNN, FlexNet and others after the far side left (live report R68) | `Returned to Node NOD:MD2NOD` |

- The node prefix is `ALIAS:CALL` or `CALL` (1–9 characters each, letters, digits, `#`, `_`, `-`), then `}`
  with optional spaces, or `>` **only as `ALIAS:CALL>` followed by at least one space** (built 7fad68e2: a bare
  `CALL>` is the form of chat and converse lines, `NOD:MD2NOD>Connected` without a space is no answer).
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
| `Failed to connect to …`, `Link Busy: …`, `Busy fm …`, `Disconnected fm …` (round 50, BBS-84) | answers of a PoPT node: no answer of the destination (N2), the address is in use, refused, the circuit ended |
| `DISCONNECTED` alone on the line (round 50) | TNN: the connect ended |
| `Link to X lost`, `Node / User unknown! …` (R83, coordinator 31.12.) | XRouter: the link to the destination broke; TNN: no such destination without a port |
| `Downlink connect needs port number …` (LinBPQ), `Port number required …` (XRouter) (GCV-108) | port missing |
| `*** MD5ABC: failure with X`, `*** MD5ABC: link failure with X` (Xnet, its call behind the stars; GCV-112, live) | connect failed |

The round-50 texts are read, like all of 2.2, only while a connect waits for its answer; on a running link they are
normal text.

`LOOP DETECTED` is only a warning in TNN: the connect goes on. It does not end the expectation.

### 2.3 Our connect command

A line PoPT sends over the link (typed by the user, or a step of a connect script) is a connect command only in
this strict form:

```
C | CO | CONN | CONNECT   [port number, 1–2 digits]   destination   [ VIA | V  digi [digi ...] ]   [port]
```

The port number comes before the destination (BPQ `C 2 CALL`) or, since round 50, at the very end (TNN and the PoPT
node: `C CALL 2`, `C CALL VIA DIGI 2`; the default connect script of a forward task sends it so, BBS-84).

The port at the end (R43 01a7235a, R52) is a port number (1–2 digits) or, when the destination is a call, a port
name (`C MD4XXX axip`, `C MD4XXX TestBBS`: letters, digits, `_ -`, at most 10 characters, at least one letter, not
a call (that would be a digi), not a chat word). TNN 1.79 asks for it ("Please specify port ... CONNECT call
axip"). **At most one port word after the destination and its digis, nothing after it** (R52-FWD-1):
`C MD4XXX 2 3`, `C MD4XXX 2 axip`, `C MD4XXX V MD5XXX 2 3` and the chat line `c md4xxx 73 88` are no connect
commands.

- The whole line, case does not matter. Exactly one destination. Digis separated by spaces or commas; every
  digi must look like a destination too. Nothing else on the line: `c u later` is no connect command.
- Destination: a call (letters and at least one digit, optional SSID), `ALIAS:CALL`, or an alias of 2–6
  characters (`A–Z 0–9 # _ -`) with at least one letter and not a chat word (`OK`, `HI`, `CU`, … list
  `fwd_connect._NO_ALIAS`). A line with a non-ASCII byte is never a connect command.
- A connect script step that connects without `C` (a bare node alias) sets the expectation through
  `expect_onward_connect(target)`.

### 2.4 BPQ32 forms of the node command C (R69, user decision 26.12.)

What a user types at the PoPT node (`cliMain._bpq_connect_form`, before the node's own ways: local station,
NET/ROM L4). This is the user's input to our node, not the detection of 2.3.

| Input | Taken as |
|---|---|
| `C <call> [digis] [port] S` | the same without `S`: the last word exactly `S` is the BPQ stay flag. PoPT always brings the user back to the node when the target disconnects (`*** Reconnected to <node>`), so the flag changes nothing |
| `C <port> <call> [digis] [S]` | `C <call> [digis] <port>`: a first word of 1–2 digits is the port when that port exists |
| `C <n> <call> ...`, port `n` not there | a single digit: the answer "invalid port", nothing is connected; a word that is a call (CB `12`): the destination as before |
| `C <n> <call> [digis] <port>` | a port at the end already: the PoPT form, the first word is the destination (a CB call of digits) |

- Only exactly `S` (any case) is the flag, and only as the last of at least two words: `S1`, `SS` stay digis or
  calls; `C S` has the destination `S` (refused, no call). One flag and one port word at most: `C <call> S S`
  refuses the second `S` as a digi.
- Tests: `tests/test_cli_connect_bpq_r69.py`.

## 3. Procedures

### 3.1 Expectation

1. Our connect command (2.3) sets the expectation: target = the typed destination, valid for
   `FWD_CONNECT_WINDOW_S` = 180 s. A later connect command replaces it. Exception: a call set by a connect script
   through `expect_onward_connect` is not replaced by a later command with an alias only (the script knows the
   call, the alias would widen the match). Lines our own CLI sends (`send_data(from_cli=True)`, e.g. an ECHO;
   `cli/cli_send.py`) never set an expectation. Data of an app binding (pipe backend, TNC emulator: `app_bind` of
   the link, `AX25Conn.send_data`) never sets one either; data coming in on such a link goes to the app only and
   is never looked at for an answer (R65, `tests/test_ax25_fwd_typed_pipe_r65.py`).
2. Within the window, the first answer of 2.1 (`connected to`) whose call fits the target is taken (3.2).
   The expectation is used up.
3. An answer of 2.2 within the window ends the expectation; nothing changes.
4. A `connected to` line that does not fit the target is foreign text: ignored (log DEBUG); the expectation
   stays until a fitting answer, an end answer or the end of the window.
5. After 180 s without an answer the expectation is gone; a later `connected to` line is ignored.

### 3.2 Does the answer fit

- Target typed as a call: an answer with the same call fits, SSID exact (`-0` = none). An answer with another call
  is a candidate as below (GCV-107, KOORDINATION>CORE-315 decision A: in the CB net a "call" may be an alias,
  CORE-304); it counts only when its own prompt confirms it.
- Target typed as `ALIAS:CALL`: the call part counts, as above.
- An answer naming the typed word (as call, or as alias in `ALIAS:CALL`) fits.
- GCV-107 (KOORDINATION>CORE-303/304, user decision 31.12.): an answer **without alias** naming another call than
  the typed word. Whether the typed word is an alias is never judged by its look: aliases can be plain words
  (`BOX`, `BBS`) or look like calls (`TNN5`), and in the CB net calls without a digit are valid.
  - The assignment alias -> call is **known**: the routing table (NODES and neighbours, `routing_db.find_alias`) or
    a pair learnt on this link (a taken `connected to ALIAS:CALL` answer, a confirmed candidate; at most
    `ALIASES_PER_LINK` 16, memory only). An answer with exactly that call fits at once, any other is foreign text.
  - **Unknown:** the answer is a **candidate**, nothing changes yet. The prompt naming its call (or the prompt
    learnt for it, 3.7.5) confirms it, also a line that starts with the call (the greeting of a node without prompt,
    LinBPQ `MD5LBQ LinBPQ ...`, also `ALIAS:CALL ...`; only among the first 3 lines after the answer
    (`CAND_GREETING_LINES`, CORE-309), not in the read window, no monitor line; a line that only mentions the call
    does not): it is taken as the answer
    (unproven, `call_by_alias`) and the pair is learnt for the current node.
    A prompt without the call, `ROUTE_CHECK_LINES` lines or `ROUTE_CHECK_S` first:
    `nicht eindeutig` (INFO), not taken.
  - A typed number call (4-6 digits, GCV-73) fits only itself, never a candidate.

### 3.3 Reconnect

- `reconnected to X` counts only when X is an earlier hop of this link (any one below the current call, it may
  jump back over several), compared by call (SSID exact, `-0` = none). An answer that names only an alias counts
  only when that alias is the stored alias of the hop; an answer with `ALIAS:CALL` needs the call to match.
  The hop stack holds every call the link had, the start call at the bottom.
- The link takes the **stored** hop (call and alias from the stack), never the call or alias of the line; the
  hops above it are removed from the stack.
- **No expectation and no leave command of ours is needed** (decision DEV-Plan-Protokoll 2026-12-22, acceptance
  of 13e34829): the most frequent reconnect is the far station leaving on its own; ignoring it keeps a wrong
  call on the link for good and pushes that wrong call onto the stack at the next `connected to`. A forged line
  can only move the link back to a call it really had, and that call is unproven (3.4 step 5a).
- A `reconnected to` a call that is no earlier hop is ignored.
- `Returned to Node …` is the BPQ32 stay case: the user connected with the stay flag (`C <port> <call> S`), so the node
  keeps the link when the far side leaves and reports the way back; without `S` BPQ disconnects the whole link (live
  report R68).
- A `Returned to Node ` without anything behind it (cut by the node, GCV-112 C, live) names no hop: ignored.
- The forms without prefix (`Returned to Node …`, bare `Reconnected to …`, R68) are **only** reconnects: they never
  give a new call, only a hop below on the stack, under the same rules. Their destination must be a call with a
  digit (`Returned to the menu`, a bare alias: no answer). An unknown return text changes nothing.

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
5a. Flags of the link for the CLI (built 3ec17461/a312ae41, CLI af0a7eac): `call_by_line` after every change by
   a line (3.1 or 3.3); `call_by_alias` when the target was typed as an alias; `call_by_reconnect` after 3.3;
   `call_unproven` = `call_by_alias` or `call_by_reconnect` or `call_by_line` (R66, KOORDINATION 26.12., RECHTE-96:
   also an exact typed call without alias; only the node is proven, who is behind it is its word). With
   `call_by_line` the CLI never logs in by itself; with `call_unproven` the call gets the factory level of an
   unknown station, no right above it, no `sysop_right`, and the CLI writes nothing into the user DB for it (TYP,
   private data). `call_by_alias` stays the state of the hop (3.3 stack, 3.6 `hop_is_node`): an exact typed node
   still counts as a node we proved for 3.6. `call_by_line` holds for the whole link: also after a
   `reconnected to` back to the start hop the call stays unproven (fail safe, CORE>RECHTE-5; that line can be
   foreign text too). A new genuine link starts with all flags off.
6. Logbook line (always with `(unbestätigt)`, CORE>RECHTE-5), spoken call, live path in the GUI, channel status.

### 3.5 Which lines are looked at

- Only on a link PoPT built (outgoing). On an incoming link the remote station writes the text: never looked at.
- Only complete lines (ended by CR, LF or CR LF). A line split over two frames is looked at once, when its
  end arrives; complete lines of an earlier frame are not looked at again. The receive line buffer holds at
  most 512 bytes per link; on overflow, and after data that bypasses the recognition (file transfer, PRP, BBS
  forward), the running line counts as no line start.
- Never monitor output of a node, recognised by its head: `fm X to Y …`, a leading time `hh:mm` or `hh:mm:ss`,
  `X>Y` (call `>` call without a space), or ` ctl ` anywhere in the line.
- Every line of a frame is looked at in order; the first change ends the frame (later lines of the same frame
  are not looked at for a second change). After a monitor head, the rest of that frame is skipped, and across a
  frame boundary the one line that continues it.

### 3.6 Answer after a short command of a node (R65, SECURITY>CORE-32/33)

- Any whole line of ours that is no connect command (2.3), not cut and not empty, opens a window of 30 s
  (`FWD_TYPED_WINDOW_S`). Output of our CLI and data of an app binding (pipe, TNC emulator; `note_tx_gap`) open
  none.
- In it, without an expectation (3.1), a `connected to` answer (2.1) is taken without a destination check, but only
  when the current hop is a node the sysop set: user DB TYP `NODE` with source `M`, unchanged since (meta crc). A hop
  taken from a node's line (alias, short command: `call_by_alias`) never counts; a type learned from a station
  ident never counts. A `reconnected to` back to a hop we proved ourselves (its stored `call_by_alias` is False;
  a hop entry without it counts as unproven) does: 'm', 'B', 'm' at a node works (SECURITY>CORE-35). The call
  stays unproven for SYS auto login and CLI rights (`call_by_reconnect`, 3.3); a reconnect uses the window up.
- The call is always unproven (`call_by_alias`, 3.4): no SYS auto login, CLI rights as a stranger, user DB type
  unconfirmed. The previous hop goes on the stack (3.3). Logbook line with `(unbestätigt)`; INFO log line with the
  call through `safe_text`. The channel state carries `call_unproven` for the window (DEV-GUI).
- The window is used up by the first answer, by an end answer (2.2) and by any other non-empty line of the node
  except a progress line (`Link setup`, `Interlink setup`, `Downlink setup`, `Local setup (...)`,
  `Downlink @ ALIAS:CALL` (GCV-111, live), `Trying`, `Connecting`, `wait`) and
  TNN's loop warning (`WARNING: Loop detected`, `*** LOOP DETECTED`), also behind a node prefix (A2E-2, R83).
- An expectation (3.1) goes first: an answer that does not fit it is ignored and never falls back to the window.
- GCV-110 (KOORDINATION>CORE-305, user 31.12.): alias command of a node without C (`ALIAS BOX = C MD2BBS`, the
  user types only `BOX`). On a hop that is no node the sysop set (else the rule above), a line of ours of exactly
  one word (`_ONE_WORD`, 1-9 characters; no read command, 3.7.2) opens a **weak expectation** for the window: the
  word is the target, the node's command list is unknown, so any word counts.
  - Only answers with `***` or node prefix (2.1); a bare `Connected to` (3.7.1) never.
  - The word has a known assignment on this node (3.2: routing table or a pair learnt on this link per node): an
    answer with that call is taken at once, another is ignored.
  - Unknown: the answer is a candidate as in 3.2 (prompt of the call, its learnt prompt or a line starting with the
    call confirms it; else `nicht eindeutig`). Confirmed: taken, unproven, and the pair word -> call is learnt for
    this node: the next `BOX` there fits at once. A word that is the call itself (`BOX` is a station) also waits
    for its prompt and learns nothing.
  - An error answer of the node (`Invalid command`, `?`, any other non-progress line) uses the window up, as above.

### 3.7 Bare answers, read window, end lines, route confirmation, prompts (R83, user decision 31.12.)

CORE-FWDCONN-R83 (`fwd_connect.py` rules 7a-7e). Expectation table of the Testwache:
`tests/fixtures/fwd_connect_expect.json`. Tests: `tests/test_fwd_connect_matrix_r83.py`.

1. **Bare answer.** A `Connected to [ALIAS:]CALL` without `***` and without node prefix (Linux NET/ROM, unknown
   nodes) is an answer (3.1, 3.2) **only while an expectation is open**. Our connect command counts, and so does
   a connect script's `expect_onward_connect`.
   - It never counts in the short command's window (3.6) or on a running link.
   - Its call must be a call (with a digit) or a number call.
   - It takes the expectation as any answer does. A connect script step therefore goes on once: a bare and a
     `***` form in one frame give one hop. A late bare line to an answered step is foreign text.
   - The parser keeps `parse_answer` as before (`None` for the bare form). The bare form is a separate
     `parse_bare_connect`.
2. **Where back and end lines count.**
   - At a line start of the joined receive stream (3.5), so also in the middle of a frame after `Link setup to …`
     and over frames (PacLen 60/80).
   - Never quoted: a line starting with `>` does not match.
   - Not at once in the **read window**. It opens with a line of ours whose first word is a read command
     (`READ_WORDS`: R, RN, RM, RA, READ, L, LM, LN, LL, LB, LR, LA, LIST). It ends at the first of:
     - the next prompt of a hop of the link (this one or one below; a frame ending in a prompt-shaped tail,
       3.7.5). GCV-114 (false hit test F2): only its real prompt - learnt, seen on that hop before the read
       command (the box prompt the read command was typed at), or a prompt that is only its call
       (`is_call_prompt`: `MD4USR> `, `NOA:MD2NOA} `, `MD2NOA 12:03:44>`); a text line that names the call
       (`Msg #12 MD4USR> `, an unseen `(12) MD4USR BBS> `) is none. GCV-100 (Jagd R83 J83-1): a
       bare prompt-shaped frame end in the middle of the text (`see https:`, `Subject:`, `what do you think?` cut
       by paclen) does not end the window and is not learnt. GCV-101 (J83-2): the side stop of a box
       (`(A)=Cancel, (O)=continue …, (Return)=continue -->`, a tail with `(A)=` or ending in `-->`) is no prompt:
       it keeps the window open and is never learnt; the answer to it (Return or one letter: A, O, R) is no
       "other line" of ours. GCV-113 (false hit test F1): a prompt counts only as the whole line - it ends the
       window once its line ended with it (the next data starts a new line) or our next line answered it; a line
       in work that had a prompt-shaped frame end and goes on in a later frame (the mail appended to the open box
       prompt, `(12) MD4USR BBS> From:`) is no prompt, also outside the window (with only a space more it is the
       same prompt, not counted again);
     - our next other line;
     - `READ_WINDOW_S` (600 s).
   - GCV-103 (Jagd R83 J83-3, coordinator decision after the user rule of 31.12. "Reconnect im Lesefenster mit
     Bestätigung"): a back or end line in the read window that would take a hop off (3.3, 2.3) becomes a
     **candidate**; nothing changes yet. When a frame ends with the node prompt of the hop it goes to (as above,
     GCV-114) and that line ends with it (GCV-113), the window ends and the line counts as outside the window: the
     hop goes, the route is confirmed by the same prompt. Our next line after that prompt takes the line first,
     then our line counts (`onward_tx`; a connect command on the node then waits as usual).
     When the window ends another way (the
     box's prompt, our next line, the time), the line stays text: no change, an INFO log line `nicht eindeutig`.
     A line without a hop below (foreign call) is no candidate.
   - Connect answers to an open expectation are not affected by the read window.
3. **End lines.** `Link to X lost`, `Disconnected fm X` and `*** X disconnected` (optionally with `***` or a node
   prefix) count when X is the **current** call and a hop lies below it.
   - The current hop is taken off and the link goes to the hop below. The stored call and alias are used, the
     call is unproven (`call_by_reconnect`), and the steps are those of 3.4.
   - X deeper on the stack, a foreign X, or a bare `*** DISCONNECTED`: nothing.
   - While an expectation is open, such a line is the end answer of 2.2 (`Link to X lost` is in that list now).
   - A `reconnected to` the same hop afterwards changes nothing (it is no hop below any more).
4. **Route confirmation.** The call, the channel and the live path change at once, as before. The live edge
   (NETZ_LAGEBILD 3.3, `learn_livepath(edges=False)`, later `learn_onward_edge`) is learnt only when the change
   is confirmed.
   - **Confirmed:** a following line of the remote side (C text), or the prompt at a frame end, names the
     expected call as a word (SSID exact, `-0` = none), or the prompt learnt for that call comes.
   - **Not clear (`nicht eindeutig`):** one of these comes first:
     - a prompt-shaped frame end without the call, also one naming another node;
     - `ROUTE_CHECK_LINES` (12) lines without the call;
     - `ROUTE_CHECK_S` (60 s);
     - the next change.
     Then there is no edge and an INFO log line. A back or end line learns no edge either way: the path goes
     back.
   - The change line itself confirms nothing.
5. **Prompts.** A frame end without CR is prompt-shaped when all of these hold:
   - it is 2 to `PROMPT_LEN` (80) characters long;
   - it ends with one of `> } ] : # $ ?`;
   - it does not start with `>`;
   - it holds a letter or digit;
   - it is no ASCII art: no run of four equal signs, no line framed by the same sign (`| … |`), and not more
     than half as many signs as letters and digits.

   Each link learns, in memory only, the prompts of its hops (`PromptBook`):
   - A prompt-shaped frame end seen twice on the same hop is learnt. GCV-115 (false hit test F3): never in the
     read window (nothing is counted there), and a frame end with control characters is no prompt at all.
   - Digit fields (time, date, counter, channel number) become variable fields; calls stay fixed
     (`MD2NOA 12:03:44>` → `MD2NOA #:#:#>`).
   - Limits: `PROMPTS_PER_HOP` (4) prompts per hop, `PROMPT_HOPS` (8) hops, at most 8 candidates per hop; the
     oldest goes first.
   - Nothing is written to disk. A new link starts empty.
   - A learnt prompt confirms the route of its hop (3.7.4) and ends a read window.
6. **Proposals decided by the coordinator 31.12., built as follows:**
   - TNN-22: `Node / User unknown! …` ends an open expectation as fail, without a change. `Link to X lost` does
     the same during an expectation (2.2).
   - M-12: a back line (3.3) ends an open expectation. The command went to the hop that is gone. GCV-109 (A2-I,
     Xnet): also a back line naming the hop the link is on now (no hop to take off: the node aborted our connect,
     `*** reconnected to MD5XNT`) ends it, without a change.
   - V-18: only while an expectation is open, an answer may follow a progress text in the same line
     (`Link setup to X ...*** connected to X`, also with a node prefix). The normal destination check (3.2)
     applies. A back line behind a progress text never counts.
   - PR-02: a variable prompt is learnt as a pattern (3.7.5), and the table says so now.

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
  (3.1 step 4). With a typed alias whose call is not known the answer waits for its call in the next line or
  prompt (3.2, GCV-107): foreign text alone moves nothing.
- **Text before the answer:** lines before it are no problem; only the first fitting answer changes the call.
- **Connect aborted by the user:** TNN aborts a running connect on any input (manual, CONNECT). PoPT keeps the
  expectation until an answer, an end answer or 180 s (section 8, point 3).
- **Short forms of TNN/FlexNet** (`C -12` for the node's digicall with SSID 12): no destination in the sense of
  2.3, no expectation, the call does not change (section 8, point 4).
- **One-character alias** (TNN example `H:DB0FD`): `C H` sets no expectation (alias 2–6 characters, to keep chat
  words out). The answer to `C DB0FD` is taken as usual (section 8, point 4).
- **Several hops:** each `connected to` pushes one hop; `reconnected to` may jump back over several (3.3).
- **Line length:** the sent-text tail kept for split command lines is at most 256 bytes.

## 6. Security

- The rule set exists because the answer is plain text anyone on the path can send (finding R17b; Security S1):
  only outgoing links, only after our own strict command, only within 180 s, only a fitting call, only once.
- No automatic SYS login after a change (3.4 step 5). The CLI rights of the new call apply only as far as the
  user DB gives them; nothing is granted by the line itself.
- Nothing is sent because of a recognised line (no answer to the node).
- R49: an onward link our own node builds for a user (`AX25Port.build_new_connection` with `link_conn`, flag
  `is_link_remote`; node CLI `C`, routing connect, NET/ROM L4 -> L2) never runs a CLI of its own
  (`AX25Conn.node_onward()` -> NO_CLI), whatever its call: also under a call of our own (the sysop connects on
  over the own node, the box's forward). Before, such a link kept its station CLI, and every line of the partner
  ran into it (with a USER CLI '//Q' got ' # Connect duration' back). A recognised line there changes the call as
  above; a re-init stays without CLI. Own outgoing connections without a link (terminal, tasks) keep their CLI.
  NET/ROM L4 onward sessions need no such rule (DEV-NetRom NETROM>AX25-48, decision KOORDINATION R49): all three
  ways the node builds them (engine.cli_l4_connect, engine.l2_uplink_to_l4, local_link uplink) set
  `cli_remote = False` before data can flow, and `NetRomL4Session.exec_cli()` returns at once then; the partner's
  data only goes to the user (LINK_rx_buff). They still build the station's CLI object and get `cli_cron()`, which
  sends nothing; not changed only for symmetry.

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
4a. **Acceptance 13e34829 (2026-12-22): points 1–3 done** (7fad68e2, CLI af0a7eac). Open from the acceptance:
   SOLL `reconnected to` without our leave command and back over several hops (3.3) and NIT end answers with a
   word end (`Node busyness` is no end answer): both done in fb99b070/ac6ad409, accepted 2026-12-22. The KANN
   point "the CLI passes `from_cli=True`" (3.1 step 1) is done too (`cli/cli_send.py`, SECURITY>CLI-21).
4. **KANN, not now:** ending the expectation on our next own line (TNN aborts on input); `C -n` short form;
   one-character aliases. Each would widen or narrow recognition; decide on captures, not now.

Tests for points 1–3: one positive and one negative case each (`NOD:MD2NOD> Connected to MD4USR` after
`C MD4USR` → change; the same line without our command → none; each end answer ends the expectation).
