# Line ends (CR, CR LF, LF, LF CR)

| | |
|---|---|
| Status | rule binding since 2026-12-31 (KOORDINATION>CORE-287, user's note: old DOS software is still in use) |
| Owner | DEV-Core |
| Code | `fnc/line_end.py` (`to_cr`, `split_lines`, `LineSplitter`): the one helper for new code and fixes |
| Tests | `tests/test_line_end_rule.py`; standard tests 207/213/212 (DEV-Testwache): cases 2-4, all four forms, mixed |

## Kurzfassung (Deutsch)

Empfang: CR ist das Zeilenende im Packet Radio. CR LF (DOS) und LF CR sind EIN Zeilenende, ein LF allein (Unix)
auch. CR CR bzw. CR LF CR LF ist eine Leerzeile, und Leerzeilen sind Daten. Über Frame-Grenzen gilt dasselbe: Ein Frame,
das auf CR endet, und das nächste, das mit LF beginnt, ergeben ein Zeilenende; eine halbe Zeile wartet. Senden: PoPT
sendet CR; CR LF nur, wo ein Protokoll es vorschreibt (Telnet, SMTP, POP3, NNTP, FBB-Inhalt komprimierter
Mails). Binärdaten werden nie umgewandelt. Neue Fixes nehmen `fnc/line_end.py`, keine eigene Variante.
Abweichungen im vorhandenen Code: Abschnitt 4 (gemeldet, nicht stillschweigend geändert).

## 1. Receiving

1. CR (0x0D) is the line end of packet radio.
2. CR LF (DOS) is ONE line end, not two; LF CR too. A bare LF (Unix) is a line end.
3. CR CR, CR LF CR LF, LF LF (and LF CR LF CR) are an empty line. Empty lines are data: a paragraph in a mail,
   "go on" at the side stop (doc/specs/cli_sidestop.md).
4. Across frame borders the same: a frame ending in CR and the next one starting with LF is ONE line end (LF
   then CR alike), not an empty line. A half line at the end of a frame waits for the rest.

Pairing goes from left to right, the first pair wins: `a CR LF CR b` is `a`, an empty line, `b` (CR LF, then a
single CR). A line runs as soon as its CR is there; a LF that follows in the next frame is dropped then
(`LineSplitter`), it does not wait for it.

## 2. Sending

5. On the line PoPT sends CR. Exceptions only where a protocol requires it:
   - Telnet and TCP services by RFC: CR LF (doc/protokolle/telnet_login.md, "Output": CR becomes CR LF; input
     takes CR LF, CR NUL, CR or LF);
   - SMTP, POP3, NNTP: CR LF (bbs_smtp.md, bbs_pop3.md, bbs_nntp.md);
   - the content of a compressed (FA/FB) forward mail: every line CR LF, as FBB sends it (bbs_forward.md
     "Text mail", `bbs_fnc.crlf_lines`; OpenBCM reads it with fgets up to LF, TESTBBS #8).
6. Binary data is NEVER changed: AutoBIN/#BIN#, YAPP, DIDADIT (foreign_protocols_file_transfer.md), 7PLUS raw
   data (7plus.md), COMP packed data (comp.md: the decoder gets the bytes as they are; a control line
   `//COMP 0` / `#HUF:1#` is found with CR/LF around it before the decoder).
7. Mail content in the BBS forward stays as the forward protocol requires it (bbs_forward.md: subject CR,
   header/text, `^Z` or `/EX` on a line of its own; `/EX` only with its line end, a piece without one waits).

## 3. The helper

`fnc/line_end.py`, no Tk, Python 3.8:

- `to_cr(data)`: every line end as one CR - the form PoPT sends and compares.
- `split_lines(data)` -> (complete lines without line end, tail without line end) of one piece.
- `LineSplitter().feed(frame)` -> the complete lines of this frame; keeps the tail and the single CR/LF at the
  end of the last frame (rule 4). `tail`, `reset()`.

Callers hand in text only, never binary data (rule 6); BS/DEL editing (`cliMain.edit_line_bytes`) and line
length limits stay with the caller.

## 4. Deviations found in the code (2026-12-31, reported to DEV-Koordination, not changed here)

1. **LF CR counts as two line ends** wherever the idiom `replace(CR LF, CR).replace(LF, CR)` is used: 21 places
   outside tests, e.g. `bbs_submit._lines`, `bbs_fnc.crlf_lines`, `bbs_mail_import` (header/text lines),
   `bbs_fwdneg_link`, `cliBOX._fwdneg_at_login` and the FWDNEG buffer, `bbs_hold_cli`, `bbs_route_why`; also
   the regex `bbs_submit._LINE_SPLIT` (`\r\n|\r|\n`) and `cliMain.split_frame_lines` / `_split_first_line`.
   Effect: an LF CR line gets an empty line after it (mail text, header block - a header block ends at an
   empty line, bbs_forward.md "Lines are compared after CR LF / LF -> CR"). `split_frame_lines` pairs LF CR as
   one end (checked 2027-01-01). Since TN83-4 (CORE-326) an empty line in a frame of the command state is an
   input (the prompt) like one in a frame of its own; before it was dropped, so a relayed empty line got its
   prompt or not depending on the frame border. The Telnet line editor takes LF CR as one end too (TN83-2).
2. **CR | LF across the frame border:** the node/box line buffer (`cliMain._complete_lines`) splits each frame
   on its own. In the command state the LF that starts the next frame is dropped before (`eol_border`, GCV-67),
   so it makes no empty line there; in a text state (mail body, state 8) it can become an empty line of the mail.
3. **A mail typed with CR LF is stored with LF** (`b'one\ntwo\n'`, seen in the GCV-44/48 tests, box SP from a
   CR LF terminal, state 8). Rule 5 wants CR on the line; whether the store normalizes on the way out is for
   DEV-BBS to check.
4. bbs_forward.md and the telnet output follow rules 5/7 (CR LF by protocol) - no deviation.

## 5. Tests

`tests/test_line_end_rule.py`: each form one line end, empty lines as data, mixed forms, CR LF then CR not
paired, the line end cut by the frame border (CR|LF, LF|CR), an empty line across the border, a half line
waits, the partner only right at the start of the next frame. The old idiom (`replace` CR LF/LF -> CR) fails
the LF CR cases (one empty line too many).
