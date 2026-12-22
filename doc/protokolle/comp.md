# Online text compression: SP `//COMP` and TOP `#HUF#`

| | |
|---|---|
| Status | codec and switching built, not yet hooked into the connection – **not yet merged** (`feature/comp` 5054b283) |
| Version | behaviour of SP 9.75 and TOP 1.70b – document 2026-12-22, code `feature/comp` 5054b283 (spec first in 6afc6045) |
| Kind | foreign-compatible (SP, WinGT, LinKT, MCuT; TOP) |
| Owner | DEV-FileTransfer |
| Code | `ax25/ax25_comp/huff_comp.py` (codec), `ax25/ax25_comp/comp_link.py` (switching, state, monitor helpers) |
| Layer | contents of AX.25 I frames (PID F0) of a connected link; for NET/ROM the L4 data |
| Tests | `tests/test_huff_comp.py` (all test vectors), `tests/test_comp_link.py`; DEV-Testwache: `tests/test_proto_comp.py` + `tests/comp_ref.py` (`feature/proto-tests` da6f3d38) |
| Source | clean-room description `DEV-FileTransfer/berichte/COMP_REINRAUM.md` (2026-12-22) and the SP 9.75 / TOP 1.70b manuals (`AGENTS/spezifikationen/handbuecher_sp_stop_top/`); no foreign source text |

## Kurzfassung (Deutsch)

Zwei alte Terminalprogramme komprimieren Text im QSO mit derselben festen
Huffman-Tabelle. SP (auch WinGT, LinKT, MCuT) packt jedes Info-Frame einzeln und schaltet mit der Zeile
`//COMP 1` bzw. `//COMP 0`. TOP packt einen fortlaufenden Strom in Einheiten und schaltet mit `#HUF:ON#`,
`#HUF:1#`, `#HUF:OFF#`, `#HUF:0#` und `#HUF:NO#`, Senden und Empfangen getrennt. Beide Formate sind
untereinander nicht kompatibel. PoPT spricht beide, je Verbindung höchstens eines. Ein Frame, das die
strenge SP-Prüfung nicht besteht, gilt als Klartext. Bei eingeschalteter Kompression ist PACLEN höchstens 255.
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

The line is recognised at the start of a line after unpacking, case does not matter, blanks between word
and argument. `//COMP ON` / `//COMP OFF` from the peer are remote commands: PoPT then does the steps above
itself. `//COMP 1` while on, or `//COMP 0` while off, does nothing; an answer is not expected and does no
harm (other SP family programs may send one).

### 3.2 TOP

| Line | Sent | Sender | Receiver |
|---|---|---|---|
| `#HUF:ON#` | plain | TX on at once, waits for `#HUF:1#` | TX and RX on, answers `#HUF:1#` (plain) |
| `#HUF:1#` | plain | – | RX on |
| `#HUF:OFF#` | packed | TX off at once | answers `#HUF:0#` (still packed), then TX and RX off |
| `#HUF:0#` | packed | – | RX off |
| `#HUF:NO#` | packed (TX on) | both off | both off, no answer; before a disconnect |

PoPT sends the lines with a CR before and after (as in the TOP manual); the leading CR only makes an empty
line. The lines may come split over frames.

Both sides at the same moment: if both send `#HUF:ON#`, each side takes the ON of the other as the answer
(RX on, no `#HUF:1#`). The same for `#HUF:OFF#` (both off, no `#HUF:0#`). The answer to our own request
acts even when the station is not allowed to switch by request (section 6). Whether TOP itself handles this
case the same way is **(open)** (section 11).

## 4. States

| `state` in `snapshot()` | Meaning |
|---|---|
| `off` | nothing packed |
| `ask` | TOP: our `#HUF:ON#` / `#HUF:OFF#` waits for the answer (60 s, then `err`) |
| `on` | both directions packed |
| `tx` / `rx` | TOP: one direction only (in TOP the key F3 switches only the send side, F4 only the receive side) |
| `err` | the last switch failed; `error` says why (no answer, not allowed for this station, no codec) |

SP has one flag for both directions. A switch acts from the next frame on.

## 5. Errors, edge cases, limits

- PACLEN: while compression is on PoPT uses at most 255 (`limit_paclen()`), and tells the user when it
  had to lower it. SP: plain text per frame at most min(PACLEN − 1, 255). TOP: a unit at most PACLEN − 3
  bytes, so the raw form fits too (LinKT can send 258 bytes here; PoPT does not).
- Frames that give 0 characters (e.g. only the start of a TOP raw form) give empty text, not the raw bytes.
- Decoders never raise, work is linear in the input, the bit buffer stays below 24 bits, the control line
  buffer at 33 bytes.
- TOP gets out of step when bytes are lost; switching RX off and on resets the decoder.

## 6. Security

- Requests of the peer (`//COMP 1`, `//COMP ON/OFF`, `#HUF:ON/1/OFF/NO#`) act only when the station is
  allowed to switch (like remote commands); otherwise the request is noted (`peer_can`, `err`) and nothing
  happens. Switching off by the peer and `#HUF:0#` always act. The answer to our own request
  (`#HUF:1#`, or the ON/OFF of the other side at the same moment, 3.2) acts without that permission.
- The decoders get data from outside: no exception on any input, bounded work and memory.
- Compression is no encryption and hides nothing.

## 7. Versions

- TOP 1.70b changed its own protocol; older TOP versions are not compatible.
- Offered in the SID: flag `C` (SP family). Flag `H` counts only with the SID name TOP (in FBB SIDs `H`
  means hierarchical addresses).

## 8. Compatibility and tested peers

- SP and TOP are not compatible with each other; per connection at most one of them.
- FBB, TNN and BPQ: none of them speaks `//COMP` or `#HUF#`; they forward the frames unchanged. FBB's own
  compression (B1/B2 forward) is something else.
- Tested peers: **no real peer tested yet** (SP, WinGT, LinKT, MCuT, TOP); test vectors and the clean-room
  oracle only.

## 9. Monitor

Display only; the raw frame stays in the monitor.

- SP: per frame, no state (`monitor_sp()`): a frame that passes the strict check of 2.2 is shown unpacked.
  Plain frames rarely pass; frames starting with 0xFF are unsure.
- TOP: per direction of a connection (`TopMonitor`), from a plain `#HUF:ON#` / `#HUF:1#` of that sender up to
  `#HUF:OFF#` / `#HUF:0#` / `#HUF:NO#`; repeated I frames (same N(S)) are skipped.

## 10. Examples and test vectors

All vectors of the clean-room description are in `tests/test_huff_comp.py` (DEV-Testwache checks them
again against its own reference `tests/comp_ref.py`): SP encoder S1–S15b, SP decoder
SD1–SD8, TOP encoder T1–T15b, TOP decoder TD1–TD4. Two of them were also checked by hand:
SP `eeee` → `03 49 20`, TOP `eee` → `49 55 62`.

## 11. References and open questions

### 11.1 References

- Code: `ax25/ax25_comp/huff_comp.py`, `ax25/ax25_comp/comp_link.py` (`feature/comp` 5054b283).
- Clean-room description: `DEV-FileTransfer/berichte/COMP_REINRAUM.md` (2026-12-22, not in the repository).
- SP 9.75 and TOP 1.70b manuals: `AGENTS/spezifikationen/handbuecher_sp_stop_top/` (not in the repository; not
  reproduced here).
- `bbs_forward.md` (SID and its flags `C`/`H`), `foreign_protocols_ax25.md` (PACLEN).

### 11.2 Open questions (to be settled with recordings)

1. **(open)** Whether SP, WinGT or MCuT answer `//COMP 1` (LinKT does not). Harmless either way.
2. **(open)** Whether SP sends `//COMP 1` when it switches on by itself (`LEV=…C`, an option per station in
   the SP greeting file that switches compression on automatically).
3. **(open)** How original TOP cuts lines into units (CR inside, lines over 255 bytes). The decoder takes both.
4. **(open)** TOP behaviour with length byte 0 and frames that give 0 characters.
5. **(open)** Whether TOP itself handles switching at the same moment (both `#HUF:ON#` or both `#HUF:OFF#`) as
   PoPT does (3.2).
