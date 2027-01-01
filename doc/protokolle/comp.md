# Online text compression: SP `//COMP` and TOP `#HUF#`

| | |
|---|---|
| Status | in use since R41: codec, switching, hooks in the connection, CLI command `COMP`, settings (peer may switch on, method; per station in the UserDB), state in the GUI connection details; monitor display still to come. R42: SP decline (3.1), stricter control lines and bounded answers (Security review, 6) |
| Version | behaviour of SP 9.75 and TOP 1.70b – document 2026-12-22, code R42 `feature/comp-security` (spec first in 6afc6045, first code aa560b84) |
| Kind | foreign-compatible (SP, WinGT, LinKT, MCuT; TOP) |
| Owner | DEV-FileTransfer |
| Code | `ax25/ax25_comp/huff_comp.py` (codec), `ax25/ax25_comp/comp_link.py` (switching, state, monitor helpers), `ax25/ax25_comp/conn_comp.py` (one connection), hooks in `ax25/ax25_l3/ax25Connection.py`, `cli/cli_commands/cli_cmd_comp.py` (CLI command `COMP [ON [SP|TOP]|OFF]`, CLI right `COMP`), `core/ui_port/comp_port.py` (S2: `conn.comp_state` / `conn.comp_set` for the QSO window menu, every switch audited as `comp`), `cfg/ft_cfg.py` / `cfg/schema/ft.py` (`comp_allow_peer`, `comp_family`) |
| Layer | contents of AX.25 I frames (PID F0) of a connected link; for NET/ROM the L4 data |
| Tests | `tests/test_huff_comp.py` (all test vectors), `tests/test_comp_link.py`, `tests/test_conn_comp.py`, `tests/test_comp_conn_hooks.py` (real AX.25 layer 2 simulation), `tests/test_comp_fill.py`, `tests/test_comp_ask_wait.py`, `tests/test_comp_security.py` (Security review R42), `tests/test_ax25_comp_security.py`, `tests/test_comp_sid_conn.py`, `tests/test_comp_ui_port.py`, `tests/test_cli_comp.py`, `tests/test_cli_comp_registered.py`, `tests/test_cli_ident_comp.py`, `tests/test_userdb_comp_peer.py`, `tests/test_gui_qso_comp_menu.py`; DEV-Testwache: `tests/test_proto_funk_comp.py` (radio channel simulator), `tests/test_proto_comp.py` + `tests/comp_ref.py` (`feature/proto-tests` 99c08886) |
| Source | clean-room description `DEV-FileTransfer/berichte/COMP_REINRAUM.md` (2026-12-22) and the SP 9.75 / TOP 1.70b manuals (`AGENTS/spezifikationen/handbuecher_sp_stop_top/`); no foreign source text |

## Kurzfassung (Deutsch)

Zwei alte Terminalprogramme komprimieren Text im QSO mit derselben festen
Huffman-Tabelle. SP (auch WinGT, LinKT, MCuT) packt jedes Info-Frame einzeln und schaltet mit der Zeile
`//COMP 1` bzw. `//COMP 0`. TOP packt einen fortlaufenden Strom in Einheiten und schaltet mit `#HUF:ON#`,
`#HUF:1#`, `#HUF:OFF#`, `#HUF:0#` und `#HUF:NO#`, Senden und Empfangen getrennt. Beide Formate sind
untereinander nicht kompatibel. PoPT spricht beide, je Verbindung höchstens eines. Ein Frame, das die
strenge SP-Prüfung nicht besteht, gilt als Klartext. Bei eingeschalteter Kompression ist PACLEN höchstens 255.
Eine Gegenstation darf die Kompression nur einschalten, wenn sie COMP in ihrer SID auf dieser Verbindung
angeboten hat (Einstellung ab Werk an) oder in der UserDB ausdrücklich auf „an“ steht; „aus“ sperrt immer
(ab R42, Security B1: eine `//COMP`-Zeile kann aus fremdem Text stammen, etwa einem Bulletin auf einer BBS).
Gelesen wird nur die erste Zeile der Gegenstation. Ohne SID darf eine Station einschalten, die in der UserDB
ausdrücklich den Personen-Typ SYSOP hat (ihr Text ist ihr eigener). LinKT, WinGT und MCuT senden im QSO keine SID:
Sie dürfen COMP nur einschalten, wenn der Sysop die Station in der UserDB als Person (SYSOP) führt oder auf „an“
stellt. Das weicht von WinSTOP ab (dort ab Werk erlaubt), weil eine //COMP-Zeile auf einer BBS aus fremdem Text
stammen kann.
Ausschalten darf sie immer. Lehnt PoPT ein `//COMP 1` einer Gegenstation mit Angebot ab, hat sie schon
eingeschaltet (SP kennt keine Antwort); PoPT schickt dann `//COMP 0` gepackt zurück und entpackt bis dahin, höchstens
300 s, die Frames, die die strenge Prüfung bestehen. So sieht keine Seite gepackte Bytes (ab R42). Rechte ändert die Kompression nicht. Eine Station ohne COMP bekommt
kein gepacktes Byte: SP schaltet nur ein, wenn die Gegenstation COMP angekündigt hat (oder der Nutzer es
ausdrücklich will), TOP hält den Text zurück, bis `#HUF:1#` kommt. Auf diese Antwort wartet TOP beliebig
lange (über einen Digi auch Minuten); nach 60 s gibt es nur einen Hinweis. Abbrechen kann der Nutzer mit
`COMP OFF` oder durch Trennen; dann geht `#HUF:NO#` gepackt hinaus. Früher gab PoPT nach 60 s auf und sendete
Klartext, den eine schon eingeschaltete Gegenstation als Huffman entpackte (falsche Daten, Testwache R41).
PoPT füllt jedes Frame: Eine ganze Einheit (SP: ein Frame) bekommt so viel Klartext (bis 255 Bytes), wie gepackt
in PACLEN passt; der Rest wartet als Klartext auf das nächste Frame. Eine Einheit läuft nie über die Frame-Grenze.
Gewartet wird nie auf mehr Text. SP-Steuerzeilen bekommen ein CR davor, wenn der Text davor mitten in einer Zeile
endete.
Mit echten Gegenstellen ist noch nichts getestet, nur mit Testvektoren und dem Reinraum-Orakel.

## 1. Purpose

Less airtime for typed text in a QSO. The gain is small for short lines and grows with longer text (about 20 %
for the test line in 5.1 S13). 8-bit data (umlauts) is usually sent unpacked. There is no check value;
AX.25 delivers the frames of a connection complete and in order.

## 2. Frame format

### 2.1 The code table

One static, prefix-free table with 258 code words of 3 to 15 bits; the sum of 2^-length over all words is
exactly 1, so every bit sequence decodes. Values 0–255 are the bytes, 256 = END, 257 = RAW (TOP only; in SP
both are invalid). The table is `CODES` in `huff_comp.py` (first sent bit left). Short codes: space `110`,
`e` `010`, `i` `0110`, `n` `1000`; CR `1111010` (7 bits), LF 15 bits.

Bit order: code words are appended one after the other, first bit first, into the output bytes from bit 7
down. The last byte is filled up with 0 bits.

### 2.2 SP: one info frame

Plain text of n bytes, 1 ≤ n ≤ 255:

| Form | Bytes | When |
|---|---|---|
| packed | `n-1`, then the bits of the n bytes (K bytes) | 1 + K < n |
| raw | `FF`, then the n bytes | otherwise |

There is no end code; the first byte gives the length. 0xFF is free as raw mark because at most 255 bytes
are packed. Texts of 1–3 bytes always go raw. Example `eeee` → `03 49 20`.

Receiving with compression on (frame length L):

1. L < 2 or L > 256: plain text as it is.
2. First byte `FF`: bytes 1…L−1 are the text.
3. Else decode first byte + 1 characters. The frame is invalid if the bytes run out, END or RAW turn up, a
   whole byte is left over, or the pad bits are not 0. An invalid frame is taken as plain text, without a
   message and without a change of state.

Known gap (documented, not repaired): a plain frame that starts with 0xFF and arrives while compression is
on (moment of switching) loses its first byte.

### 2.3 TOP: a unit in a stream

Plain text of n bytes, 0 ≤ n ≤ 255:

| Form | Bytes | When |
|---|---|---|
| packed | bits of the n bytes, then END, padded | not longer than n bytes |
| raw | `9F E4` (RAW padded), length byte n, the n bytes | otherwise (n + 3 bytes) |

Several units may follow each other in one frame; a unit may run over frame boundaries. The receiver keeps
its state across frames: "bits" (decode; END drops the rest of the byte, RAW goes to "length"), "length"
(the next byte is n; n = 0 means no raw bytes, back to "bits"), "raw bytes" (n bytes unchanged).
Example `eee` → `49 55 62`.

## 3. Procedures

### 3.1 SP

| Step | Line | Sent | Effect |
|---|---|---|---|
| switch on | `//COMP 1` CR | plain | sender: both directions on right after it; receiver: both on, no answer |
| switch off | `//COMP 0` CR | packed | sender: both off after it; receiver: unpacks it, then both off |
| before disconnect | `//COMP 0` CR | packed | as switch off |
| decline | `//COMP 0` CR | packed | answer to a `//COMP 1` this station does not allow (6); peer: both off |

The line is recognised after unpacking, case does not matter, blanks between word and argument. Only a frame
that is the control line itself counts (COMP-T1): the line starts at the start of a frame (at most 2 CR/LF
before it, e.g. ending a prompt of the frame before) and at most 2 CR/LF follow its end in that frame (the CR/LF
that ends it included); it may run over several frames, then its first frame starts with it (R42, Security B1:
a padding of CRs in someone else's text longer than PACLEN made a quoted line start a frame of its own). A line quoted in a mail, a forward header or after other text in the same frame never
switches. The same holds for the TOP lines (3.2) and for the monitor (9). `//COMP ON` / `//COMP OFF` from the peer are remote commands: PoPT then does the steps above
itself. `//COMP 1` while on, or `//COMP 0` while off, does nothing; an answer is not expected and does no
harm (other SP family programs may send one).

Declining (R42): the peer that sent `//COMP 1` has switched both directions on already, so a request that is
only noted would leave it sending packed frames that we show as they are. PoPT therefore answers a `//COMP 1`
it does not allow with `//COMP 0`, packed, but only when the peer offered COMP in its SID on this connection
(Security B1 condition 2: without an offer the line may come from someone else's text, and a BBS without COMP
would get a binary line as a command; then nothing is sent, the refusal is noted once; the unpack window below
applies in both cases, PLAN-PROTOKOLL>FILETRANSFER-9; without an offer the notice says the peer sends packed and
must switch COMP off itself, or the station be set to `on` in the UserDB), as the peer's RX is on: the peer unpacks it and switches off, as
after any `//COMP 0`. Until then, for at most `DECLINE_WINDOW` (300 s), received frames that pass the strict
check are unpacked, all others are taken as they are; our own TX and RX stay off. A peer that reads `//COMP 0`
only in plain text would show one frame of packed bytes and stay on: not seen with PoPT, LinKT not checked yet
(11.2). `//COMP ON` and `#HUF:ON#` / `#HUF:1#` are still only noted: a remote command switches nothing by
itself, and TOP holds the text until its answer.

There is no answer that would tell a failure, so PoPT switches SP on only when the peer has offered it (flag
`C` in its SID, or a `//COMP` line seen: `peer_can`), or when the user says so (`start(force=True)`).
Otherwise a peer without `//COMP` would get packed bytes until someone switches off by hand.

The peer joins lines over frames before it looks for the control line (COMP_REINRAUM.md 2.8). When the user
text sent last ended inside a line, `//COMP 1` / `//COMP 0` would be the end of that line and not seen; PoPT
then sends a CR first (`\r//COMP 0\r`), which ends the user's line: the peer sees a line break there, the
rest of that line comes on the next line. The TOP lines always start with a CR.

### 3.2 TOP

| Line | Sent | Sender | Receiver |
|---|---|---|---|
| `#HUF:ON#` | plain | waits for `#HUF:1#` (state `ask`); the user text waits too | TX and RX on, answers `#HUF:1#` (plain) |
| `#HUF:1#` | plain | – | TX and RX on (it is the answer to its own `#HUF:ON#`) |
| `#HUF:OFF#` | packed | TX off at once | answers `#HUF:0#` (still packed), then TX and RX off |
| `#HUF:0#` | packed | – | RX off |
| `#HUF:NO#` | packed (TX on) | both off | both off, no answer; before a disconnect |

PoPT sends the lines with a CR before and after (as in the TOP manual); the leading CR only makes an empty
line. The lines may come split over frames.

Our TX goes on with the answer, not with `#HUF:ON#`: until `#HUF:1#` comes the connection holds the user text
back, so a peer without TOP never sees a packed byte. PoPT waits for that answer however long it takes and
never falls back to plain text on its own: over a digi the answer may take minutes, and a peer that switched
on with our `#HUF:ON#` unpacks whatever comes, so plain text would arrive there as wrong data (Testwache, long
run R41 204fffb3, TOP over the digi, seed 4: L2 delivered every frame once and in order, the receiver got 5086
wrong bytes for 3000). LinKT never gives up either: its TX goes on with `#HUF:ON#`. After 60 s without an
answer PoPT only tells the user once (state stays `ask`).

The user gives the switch up with `COMP OFF` (or the disconnect). Then `#HUF:NO#` goes out **packed**: a peer
that switched on (its `#HUF:1#` still on the way) unpacks it and goes off, a peer that stayed off (LinKT stays
silent without permission) sees one short packed line. A `#HUF:1#` that comes without an open `#HUF:ON#` of
ours is a late answer and is ignored. Then the held text goes out plain.

**Both sides at the same moment** (rule of DEV-Koordination 2026-12-22, conditions B1–B4 of DEV-Plan-Protokoll;
the clean-room description does not cover the case, so this is PoPT's own rule):

- A collision counts as mutual confirmation. Whoever has its own `#HUF:ON#` open and receives `#HUF:ON#`
  switches TX and RX on and sends no `#HUF:1#`. The same for `#HUF:OFF#`: both off, no `#HUF:0#`.
- A peer that answers anyway (LinKT has no waiting state and answers every ON with a plain `#HUF:1#`): that
  line arrives after the collision, at our RX that is already on. From the collision on, a frame that is
  exactly `#HUF:1#` in plain bytes, CR/LF at its edges allowed (`#HUF:1#` CR from LinKT, CR `#HUF:1#` CR from
  the TOP manual), is taken as a control line and dropped **before the decoder** (B1); frames of CR/LF only
  too. For OFF: a frame that decodes to exactly `#HUF:0#` while our RX is already off.
- The window is a state, not a short time (B2): it opens with the collision and closes when one such frame was
  dropped, at the latest after 60 s (`STRAY_WINDOW`). Over digis and DAMA at 1200 Bd the answer may take more
  than ten seconds, and the peer may send packed text before it; neither closes the window.
- The collision and the answer to our own request act even when the station is not allowed to switch by
  request (B3, section 6). Outside the window such bytes are decoded as usual (B4).

```
            start()                         #HUF:1#  (answer)
   off ──────────────▶ ask (ON sent) ─────────────────────────▶ on
                         │  │                                     ▲
                         │  └── #HUF:ON# (collision) ──▶ on ──────┘
                         │                              + window: drop one plain #HUF:1#
                         ├── 60 s without answer: stays in ask, one notice (slow)
                         └── COMP OFF / disconnect ──▶ off (#HUF:NO# packed, then the held text)

            stop()                          #HUF:0#  (answer)
   on  ──────────────▶ ask (OFF sent, TX off) ─────────────────▶ off
                         └── #HUF:OFF# (collision) ──▶ off + window: drop one packed #HUF:0#
```

Tests for both orders (A's line first at B, or B's first at A), the late answer (30 s), the forms with and
without leading CR, allow_peer off, and a LinKT-like peer: `tests/test_comp_link.py` (`TestTop`).
Whether original TOP behaves like LinKT here is **(open)** (section 11).

### 3.3 In the connection

`AX25Conn.comp` is a `ConnComp` (`conn_comp.py`) with one `CompLink` per family; at most one is on. The
connection calls it at three places:

| Place | Call | Effect |
|---|---|---|
| `_is_tx_buffer` | `comp.tx_waiting()`, `comp.holding()` | control lines wait to be sent; user text waits while TOP's `#HUF:ON#` waits |
| `_get_payload_fm_tx_buffer` | `comp.payload(PACLEN, read_plain)` | a control line goes alone in its frame, before user data; with TX on the frame is filled (3.4). With COMP off it is the old path. |
| `_tx_pending_bytes`, `clear_tx_buff` | `comp.pending_bytes()`, `comp.clear()` | the carry (3.4) and waiting control lines count for the disconnect progress; clearing the TX buffer clears the carry |
| `_process_recv_data` | `comp.rx(data)` | PID F0 only, after the layer 2 order and the duplicate check, after the app binding (a pipe endpoint or the TNC2 emulator gets the frames as they are, R41), after L3 and link/digi (a digi passes the frames on as they are), before BBS forward, FT, CLI and the QSO window |
| `conn_disco` | `comp.stop(before_disconnect=True)` | with compression on, `//COMP 0` / `#HUF:NO#` (packed) goes out before the DISC; the connection already waits until its TX buffer is empty. An open `#HUF:ON#` is given up, the held text goes out plain. |

While TOP waits, `_is_tx_buffer` and `is_tx_buff_empty` say "nothing to send now", so a received I frame is
answered by an RR at once (DEV-AX25). `has_tx_data` counts the held text too; a way that ends the connection
goes through `conn_disco` / `request_conn_disco`, which gives the switch up and sends the held text plain
before the DISC.

A link reset (SABM on an established link, or our own after N2) leaves the COMP state, the TOP decoder and a
started control line as they are: PoPT, like Linux, sends the unacknowledged frames again after the UA, so the
byte stream goes on without a gap. A peer that drops them on a reset would bring TOP out of step; how SP, TOP
and LinKT behave there is **(open)**, section 11.

Switching on request: the CLI command `COMP` typed by the connected station (`COMP` state, `COMP ON [SP|TOP]`,
`COMP OFF`; only its own connection) and the sysop's QSO window menu (`conn.comp_set`, `core/ui_port/comp_port.py`) use the same `ConnComp.start` / `ConnComp.stop`.
Without a name the method is `ft_cfg` `comp_family` (default `sp`, values `sp` / `top`); a peer that switches on
decides it itself. `COMP ON` typed by the peer forces SP also without an offer in the SID; the menu refuses SP
while the peer has not offered `//COMP`, and refuses switching on while a pipe, a BBS forward or a file transfer
runs. Switching off always acts.

The frames from `pack()` go out unchanged; the connection does not cut or join them. A repetition (T1, REJ)
sends the stored frame again and packs nothing anew. Notices (on, off, PACLEN lowered, errors) go to the QSO
window and the logbook.

### 3.4 Filling the frames (COMP-FILL)

DEV-Koordination after the sketch `berichte/COMP_FUELLEN_SKIZZE.md` (DEV-FileTransfer), accepted by
DEV-Plan-Protokoll (PLAN-PROTOKOLL>FILETRANSFER-5). Before, a frame carried at most as much plain text as fits
**unpacked** (PACLEN − 1 / − 3): packed frames were shorter but not fewer, and on air every frame costs
(TXDELAY, header, channel access, ack).

- **One whole unit per frame.** With TX on, `payload()` takes the user text that is there now, up to 255 bytes
  (`FILL_MAX`), and sends one SP frame / one TOP unit with the largest n whose whole info field fits in PACLEN
  (SP with its head byte, TOP with END). n is found on the pure Huffman length, which grows with n; only then
  is it decided as before whether the frame goes packed or raw, and a raw one takes at most PACLEN − 1 / − 3
  bytes (`huff_comp.fill_frame`). This is the form LinKT sends itself (pieces of up to 255 plain bytes, one
  unit per frame; COMP_REINRAUM.md 2.3, 3.3, 3.5); a unit never runs over a frame boundary (not proven
  without a recording: LinKT shows a frame that gives 0 characters as raw bytes, 3.6 there).
- **Never wait for more text.** 20 bytes there, 20 bytes go, even with room in the frame.
- **Carry.** The bytes not taken stay as plain text in `ConnComp` for the next frame, topped up from the TX
  buffer. There is a carry only while our TX sends packed; during TOP's request, a collision or the stray
  window the text goes as before and is not carried.
- **Before a control line** the carry goes first, in its own frames: packed while our TX is on or when we
  switch off ourselves (`stop()`, also before the DISC: the peer's RX is on until our off line); plain when the
  peer switched our TX off (its RX is off). A frame already sent is never packed anew; a repetition sends the
  stored frame.
- `tx_waiting()` (and so `is_tx_buff_empty`, `has_tx_data`) and `pending_bytes()` count the carry: a DISC
  waits for it. `clear()` drops it with the TX buffer.

Measured with German packet text at PACLEN 128: 67 frames instead of 109 (TOP) for 13 kB. At PACLEN 255 there
is no gain, a unit holds at most 255 plain bytes; several whole units per frame (allowed, COMP_REINRAUM.md 3.3)
are left for later.

## 4. States

| `state` in `snapshot()` | Meaning |
|---|---|
| `off` | nothing packed |
| `ask` | TOP: our `#HUF:ON#` / `#HUF:OFF#` waits for the answer; after ON the user text waits (no time limit, after 60 s one notice; `COMP OFF` gives up) |
| `on` | both directions packed |
| `tx` / `rx` | TOP: one direction only (in TOP the key F3 switches only the send side, F4 only the receive side) |
| `err` | the last switch failed; `error` says why (not allowed for this station, peer has not offered `//COMP`, no codec) |

SP has one flag for both directions. A switch acts from the next frame on.

## 5. Errors, edge cases, limits

- PACLEN: while compression is on PoPT uses at most 255 (`limit_paclen()`), and tells the user when it
  had to lower it. The whole info field is at most PACLEN; packed it carries up to 255 plain bytes (3.4), raw
  at most PACLEN − 1 (SP) / PACLEN − 3 (TOP) (LinKT can send 258 bytes here; PoPT does not). Below PACLEN 2 (SP) or 4
  (TOP) the codec refuses (`ValueError`); the connection then uses 4. With min(PACLEN − 1, 255) PACLEN 256
  would still fit; 255 is kept as the limit because LinKT cuts fixed pieces of 255.
- Frames that give 0 characters (e.g. only the start of a TOP raw form) give empty text, not the raw bytes.
- Decoders never raise, work is linear in the input, the bit buffer stays below 24 bits, the control line
  buffer at 33 bytes.
- TOP gets out of step when bytes are lost; switching RX off and on resets the decoder.
- Control lines to send (R42, Security B2, PLAN-PROTOKOLL>FILETRANSFER-7): the same line is not queued again while
  it waits (one answer tells the peer the same); at most 8 wait, then the oldest of the same family gives way, else
  the new one is dropped (DEBUG log, counter `out_dropped`). Clearing the user's TX buffer keeps them: the state
  has switched already.
- State notices (R42, Security B3): at most one per connection every 5 s; a peer that switches on and off quickly
  gets one line `COMP: n switches within 5 s`, then the state it ended in.
- TOP `#HUF:ON#` while TX and RX are on: no answer (a plain `#HUF:1#` would be garbage to the peer, Security N1).
  `#HUF:ON#` always needs the permission of 6, also when RX alone is on (Security B7).

## 6. Security

- May the peer switch on? Decision of DEV-Koordination 2026-12-22: a global setting "peer may switch COMP
  on" (`ft_cfg` `comp_allow_peer`), **on** by default like WinSTOP, overridable per station in the UserDB
  (`comp_peer`: `on` / `off` / empty = global). R42 (Security review B1, DEV-Koordination, SECURITY>FILETRANSFER-12):
  with the global setting the peer may switch on **only after an offer in its SID on this connection** (flag `C`,
  TOP: `H` with the name TOP; `conn_comp.peer_policy` = `offer`); a `//COMP` or `#HUF#` line of the peer is no
  offer, it may come from someone else's text (a bulletin with a padding of CRs read on a BBS switched COMP on
  every time). A station set to `on` may switch on without an offer (for LinKT, WinGT, ... that send no SID in a
  QSO: set the station once in the UserDB); `off` always wins. The offer holds for one connection only.
  Exception (DEV-Koordination, SECURITY>FILETRANSFER-13): a station with an explicit person type in the UserDB
  (`TYP` SYSOP; `conn_comp.peer_policy` = `person`) may switch on with the global setting and without an offer:
  its text is its own. Empty, unknown or other types (OTHER, BBS, NODE, DIGI, ...) and stations not in the UserDB
  count as "not a person": they pass someone else's text. Over a node to a BBS the L2 peer is the node.
  **Consequence:** LinKT, WinGT and MCuT send no SID in a QSO: they may switch COMP on only when the sysop
  enters the station as a person (SYSOP) or sets its COMP `on` in the UserDB; otherwise COMP works with them
  only with our own `COMP ON`. This deviates from WinSTOP (peer may switch on by default). Reason: WinSTOP
  acts on any `//COMP 1` line; on a BBS, a node or a digi that line may come from someone else's text (a
  bulletin), and COMP switched on that way made the session unusable (Security review R42 B1).
  DEV-Koordination decided this with DEV-Security. A refused request gives the operator one notice per connection that names the way: an offer in
  the SID, the station entered as a person (SYSOP) or COMP `on` for it in the UserDB.
  Without permission a request (`//COMP 1`, `//COMP ON`, `#HUF:ON#`, `#HUF:1#`) is only noted (`err`); a
  `//COMP 1` after an offer is also declined with a packed `//COMP 0` (3.1). A setting that cannot be read
  counts as "not allowed".
- While a pipe, a BBS forward or a file transfer runs on the connection, its received text is not looked at
  for requests at all (decision of DEV-Koordination after PLAN-PROTOKOLL>KOORDINATION-65): a `//COMP 1` or
  `#HUF:ON#` line in a mail, a forwarded message or a file never switches, also when it stands alone in a
  frame. Together with the frame rule of 3.1 this closes the way "a text of someone else switches COMP on".
  Tests per way (mail line in a frame, FT text, BBS forward, pipe): `tests/test_comp_conn_hooks.py`.
- The same holds where the CLI serving the peer is not in its command state (GCV-61, decision of DEV-Koordination,
  rule of the user for all file transfer heads): a `//COMP 1` or `#HUF:ON#` line the user types into a mail text
  (state 8), in Converse, a chat, a game or the lobby stays text and switches nothing. Requests are read in the
  command state (1) and on a connection that no CLI serves (the operator's terminal). The SID of the first line
  (7) and switching off stay as they are. The same gate holds the file transfer heads (`#BIN#`/AutoBIN,
  `#DIDADIT#`, YAPP SI/RI; 7PLUS parts come from stored mails, 7plus.md); there an upload grant of an own command
  (FS PUT, UPLOAD) also lets the file start. Tests: `tests/test_rx_trigger_state_gcv61.py`,
  `tests/test_cli_states_ft_trigger_tw.py`.
- Switching off by the peer always acts (`//COMP 0`, `//COMP OFF` while on, `#HUF:OFF#`, `#HUF:0#`,
  `#HUF:NO#`). The answer to our own request (`#HUF:1#`, or the ON/OFF of the other side at the same moment,
  3.2) acts without the permission.
- Compression changes no rights: unpacked text goes the same way as plain text (CLI levels, remote commands,
  FT). The protection is in the hardened decoder (bounded work, strict check, DEV-Security acceptance).
- The decoders get data from outside: no exception on any input, bounded work and memory.
- Compression is no encryption and hides nothing.

## 7. Versions

- TOP 1.70b changed its own protocol; older TOP versions are not compatible.
- Offered in the SID: flag `C` (SP family); in a SID with `$` (the form of a box) only with a name of the SP
  family (SP, WINGT, LINKT, MCUT, POPT), as `C` of other boxes means something else (bbs_forward.md 2.2). Flag
  `H` counts only with the SID name TOP (in FBB SIDs `H` means hierarchical addresses).
- Where the SID is read (R42, PLAN-PROTOKOLL>FILETRANSFER-8): only the first complete line the peer sends on the
  connection (leading empty lines skipped), and only when that line is a SID on its own (`[` … `]`, at most 80
  bytes): its first input when it called us, the first line of its greeting when we called (only before our first
  text: `ConnComp(outgoing=...)`, an unknown direction counts as "we called"). Never again later
  (no SID in a bulletin, a forwarded text or a later line); not when a pipe, a forward or a file transfer runs
  first. The offer holds for this connection (`ConnComp`), a new connection starts without it.
- Second form (R42, PLAN-PROTOKOLL>FILETRANSFER-10): the station ID of PoPT itself,
  `"{" PoPT-name "-" version "-" flags "}"` (cli_station_ident_login.md 2.1, flags = enc-digit [`D`] [`C`] [`?`]).
  PoPT-name is exactly `PoPT`, `PoPTNode` or `PoPT-Conv`; the flags are the last field, the version the one
  before, the name the rest (`PoPT-Conv` holds a '-'). `C` there offers the SP family. `C` in the `{…}` ID of
  other software (WinSTOP, TOP, HSGT, Paxon, PoPTMCast, ...) never counts. PoPT sends `C` in its ID only when
  this station may switch on after the offer (`conn_comp.offers_comp`: not with UserDB `off` or the global
  setting off); never in the BBS SID `[PoPTBOX-…$]`.
- The offer is one-way: from the called station (its greeting). A PoPT terminal that calls sends no ID and offers
  nothing; the called station allows the caller only with the person type or `on` (an ID of the caller: R43).

## 8. Compatibility and tested peers

- SP and TOP are not compatible with each other; per connection at most one of them.
- FBB, TNN and BPQ: none of them speaks `//COMP` or `#HUF#`; they forward the frames unchanged. FBB's own
  compression (B1/B2 forward) is something else.
- Tested peers: **no real peer tested yet** (SP, WinGT, LinKT, MCuT, TOP); test vectors and the clean-room
  oracle only.
- Not checked: whether WinSTOP, TOP, HSGT or Paxon read the flag `C` of our `{PoPT-…}` ID as something of their
  own (their `{…}` flags are not documented here). No risk expected: the ID names PoPT, and a program reads flags
  of names it knows. FBB, BCM and BPQ take only `[ … $]` as a SID (bbs_forward.md 2.3).

## 9. Monitor

Display only; the raw frame stays in the monitor.

- SP: per direction of a connection (`SpMonitor`), from a plain `//COMP 1` of that sender up to the packed
  `//COMP 0`; a frame that passes the strict check of 2.2 is shown unpacked. Without the switch nothing is
  taken for packed (binary YAPP or AutoBIN frames often pass the check). `monitor_sp()` is the same check
  per frame without state.
- TOP: per direction of a connection (`TopMonitor`), from a plain `#HUF:ON#` / `#HUF:1#` of that sender up to
  `#HUF:OFF#` / `#HUF:0#` / `#HUF:NO#`.
- Both follow N(S) like V(R) (modulo 8 or 128): a repetition (T1, Go-back-N block) is skipped. After a gap (a
  frame not heard) the TOP stream is out of step and is shown raw until the next switch-on.

## 10. Examples and test vectors

All vectors of the clean-room description are in `tests/test_huff_comp.py` (DEV-Testwache checks them
again against its own reference `tests/comp_ref.py`): SP encoder S1–S15b, SP decoder
SD1–SD8, TOP encoder T1–T15b, TOP decoder TD1–TD4. Two of them were also checked by hand:
SP `eeee` → `03 49 20`, TOP `eee` → `49 55 62`.

## 11. References and open questions

### 11.1 References

- Code: `ax25/ax25_comp/huff_comp.py`, `ax25/ax25_comp/comp_link.py`, `ax25/ax25_comp/conn_comp.py`
  (`feature/comp` aa560b84).
- Clean-room description: `DEV-FileTransfer/berichte/COMP_REINRAUM.md` (2026-12-22, not in the repository).
- SP 9.75 and TOP 1.70b manuals: `AGENTS/spezifikationen/handbuecher_sp_stop_top/` (not in the repository; not
  reproduced here).
- `bbs_forward.md` (SID and its flags `C`/`H`), `foreign_protocols_ax25.md` (PACLEN).

### 11.2 Open questions (to be settled with recordings)

1. **(open)** Whether SP, WinGT or MCuT answer `//COMP 1` (LinKT does not). Harmless either way.
   Also open: whether they and LinKT take a packed `//COMP 0` as the answer to their `//COMP 1` (decline, 3.1).
2. **(open)** Whether SP sends `//COMP 1` when it switches on by itself (`LEV=…C`, an option per station in
   the SP greeting file that switches compression on automatically).
3. **(open)** How original TOP cuts lines into units (CR inside, lines over 255 bytes). The decoder takes both.
4. **(open)** TOP behaviour with length byte 0 and frames that give 0 characters.
5. **(open)** Whether TOP itself handles switching at the same moment (both `#HUF:ON#` or both `#HUF:OFF#`) as
   PoPT does (3.2). Two cases would still give garbled text: a peer that gives its own TX up after a time
   without telling, and a peer that ignores an ON while its own ON waits.
6. **(open)** Abbreviations of the command word (`//COM 1`): allowed when unique, but which ones are unique
   depends on LinKT's other `//` commands. PoPT knows only `//COMP`.
7. **(open, known gap)** A program that sends the control line in one frame together with plain text typed
   before it is not understood (3.1 frame rule): compression then stays off. No garbled text arises, only the
   gain is lost; the user can switch on with COMP. LinKT and TOP send the line alone.
8. **(open)** Link reset: whether SP, TOP and LinKT send their unacknowledged frames again after a reset (3.3).
9. **(settled R42)** The SID of the peer is read from its first line (7). PoPT announces COMP with `C` in its
   station ID `{PoPT-…}` (7, second form; the flag is set by DEV-CLI). The offer is one-way, from the called
   station; an ID of the caller is a topic for R43. The GUI switch with its question comes with step 4.
