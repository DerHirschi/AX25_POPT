# 7PLUS – 7-bit text coding of binary files (PoPT implementation)

| | |
|---|---|
| Status | foreign-compatible – codec built (encode and decode) and **wired into the BBS** (PRIO 88, tests of R53): `bbs/bbs_attach.py` sends a file as 7PLUS part mails, `bbs/bbs_7plus_rx.py` (`SevenPlusInbox`) collects incoming parts, decodes and stores the file (`bbs_forward.md` 3.9, 3.10); message center `send_7plus` in `bbs/bbs_center_write.py`. Still planned: asking for missing parts, `.err`/`.cor` files. Content DEV-FileTransfer, text DEV-Doku |
| Version | format as written by 7plus 2.25 (header text `(7PLUS v2.2)`) – document 2026-12-22, code `feature/7plus` 4ba285f6, grouping fix 9e28dda8 (base R40 `9bc1ecef`), merged (in R42) |
| Owner | DEV-FileTransfer |
| Code | `fnc/sevenplus.py` (`encode()`, `decode_mails()`, `RepairBudget`, `FileResult`, `r16()`, `safe_name()`, `dos_83()`); BBS side `bbs/bbs_attach.py`, `bbs/bbs_7plus_rx.py`, `bbs/bbs_center_write.py` (`send_7plus`) |
| Layer | text inside mails (BBS messages); no link-layer part, no own PID or port. PoPT sends and receives 7PLUS as ordinary BBS mails (PN), see `bbs_forward.md` 3.9/3.10 |
| Tests | `tests/test_sevenplus.py` (49 tests, only self-made data): test vectors (section 9), RADIX216, names, encode/decode, repair, broken input, limits; `tests/test_proto_sevenplus.py` (19 tests, mails from the network as hard input); BBS side `tests/test_bbs_attach_7plus_r53.py`, `tests/test_bbs_7plus_rx_r53.py` |

## Kurzfassung (Deutsch)

7PLUS macht aus einer Binärdatei 7-Bit-Text für Mailboxen; große Dateien werden in Teile zerlegt, jeder Teil
geht als eigene Mail. PoPT kann kodieren und dekodieren (`fnc/sevenplus.py`); die BBS verschickt Dateien als
7PLUS-Mails und setzt empfangene Teile zu Dateien zusammen (PRIO 88). Jede Zeile hat 69 Zeichen aus einem Alphabet von 216 Zeichen; 31 Bytes werden zu 32 Zeichen.
Alle Prüfwerte beruhen auf einer Funktion R (Polynom x¹⁶+x¹²+x⁵+1, ohne Anhängen von 16 Nullbits). Der
Decoder nimmt Mails in beliebiger Reihenfolge und mit beliebigem Text darum, sortiert Zeilen nach ihrer
Nummer, ergänzt Teile aus mehreren Kopien, meldet fehlende Teile und Zeilen und repariert Zeilen mit genau
einem falschen, fehlenden oder überzähligen Zeichen (begrenzt, wegen der CPU). Er schreibt nichts auf die
Platte und reduziert den Dateinamen auf einen einfachen Namen ohne Pfad. Grundlage sind das 7PLUS-Handbuch
und eine Reinraum-Beschreibung der Prüfwerte (aus dem Verhalten von 7plus 2.25, ohne fremden Quelltext).
Reparaturen sind zusätzlich je Absender begrenzt (`RepairBudget`). Offen: Nachfordern fehlender Teile,
`.err`/`.cor`, Test gegen ein echtes 7plus (unsere Kodierung dort dekodieren), andere 7plus-Versionen.

## 1. Purpose

7PLUS turns a binary file into 7-bit-safe text that survives mailbox forwarding. A large file is split into
parts; each part travels as its own mail. The receiver collects the parts and rebuilds the file.

PoPT implements the format so that it can

- decode 7PLUS files found in mails (any order, any text around them, parts from several mails), and
- encode files for sending through a BBS.

The BBS side (sending parts, detecting 7PLUS mails, storing the file) is built in `bbs/bbs_attach.py` and
`bbs/bbs_7plus_rx.py` (`bbs_forward.md` 3.9, 3.10). Not the purpose (yet): asking for missing parts, and the
7PLUS error report (`.err`) and correction file (`.cor`) – see section 5.4.

Sources: the 7PLUS manual (`doc-other/specs/7plus.txt`, section "7PLUS-Theorie") for the character set,
the line types and the limits, and the clean-room description
`DEV-FileTransfer/berichte/7PLUS_PRUEFSUMMEN_REINRAUM.md` (written from the behaviour of 7plus 2.25, no code;
approved by the user, N114 option A) for all check values, field formats, bit order and repair. This
document describes PoPT's implementation in its own words; it does not repeat the manual.

## 2. Format

Conventions: bytes in hex; "line" means the line content **without** line terminator; positions are
0-based; `A[i]` is the i-th character of the alphabet, `val(c)` its index.

### 2.1 Alphabet (216 characters)

The code characters, in ascending byte order: `21–29, 2B–7E, 80–90, 92, 94–FC`
(9 + 84 + 17 + 1 + 105 = 216). `A[0] = 21`, `A[9] = 2B`, `A[93] = 80`, `A[110] = 92`, `A[111] = 94`,
`A[215] = FC`. Every other byte (among them `2A`, `7F`, `91`, `93`, `FD–FF`, all control bytes and space)
is not a code character; a code line containing one fails its check.

Numbers made of several characters are always written **lowest base-216 digit first**.

### 2.2 RADIX216: 31 bytes ↔ 32 characters

1. Take 31 bytes as one 248-bit number, big-endian.
2. Split it into 8 values of 31 bits each, most significant first.
3. Write each value N as 4 characters, lowest digit first:
   `A[N mod 216], A[(N div 216) mod 216], A[(N div 216²) mod 216], A[N div 216³]`.

Decoding reverses this. PoPT rejects a group whose 4-character value is ≥ 2³¹ or that holds a non-code
character. Bytes beyond the end of the file are encoded as `00` and dropped on decoding.

### 2.3 Check function R

Every check value is derived from one 16-bit function:

    R(bytes) = M(x) mod (x^16 + x^12 + x^5 + 1)

M(x) is the byte string as a polynomial, first byte highest, MSB first. Start value 0, no bit reflection,
no final XOR, and **no augmentation** (the message is not multiplied by x¹⁶ first, unlike CRC-16).

For a message of length ≥ 2 this equals `CRC16/XMODEM(all bytes but the last two) XOR (last two bytes as a
16-bit big-endian number)`; for length 0 R = 0, for length 1 R = the byte. PoPT computes it this way with
`binascii.crc_hqx` (`r16()`).

R always runs over **encoded characters** (or text lines), never over the original binary data. There is
no check value over the whole file.

### 2.4 Code line (69 characters)

| Positions | Content |
|---|---|
| 0..63 | 64 data characters = 2 groups of 32 = 62 original bytes |
| 64..66 | inner check: v = n · 2¹⁴ + (R(chars 0..63) AND 3FFF), 3 digits |
| 67..68 | outer check: R(chars 66, 65, …, 0 – reversed) AND 7FFF, 2 digits |

- n = line number **within the part**, 9 bits (0..511). It restarts at 0 in every part; header and
  long-name line are not counted. Byte offset of the line in its part = n · 62.
- A line is accepted when the 14-bit inner check matches. The outer check is used only for repair (5.2).
- The very last code line of the file carries `size mod 62` valid bytes (62 if that is 0), the rest is `00`.

### 2.5 Header, long-name line, footer

All three are 69 characters: 62 characters of text, then the marker block `B0 B1 B2 m`, then the mini check
at position 66, then the outer check (2.4) at positions 67..68.

**Mini check:** find the first `B0 B1`; with p its position, `y = R(line[0 .. p+3]) mod 216` (mod of the full
16-bit value, not a bit mask), check character `A[y]` at position p+4 (normally 66). Without `B0 B1` the
check fails.

**Header text** (positions 0..61):

    " go_7+. " PPP " of " NNN " " NAME12 " " SSSSSSS " " CCCC " " LLL " (7PLUS v2.2) "

| Field | Format | Meaning |
|---|---|---|
| PPP | 3 digits, decimal | part number, from 1 |
| NNN | 3 digits, decimal | number of parts (≤ 255) |
| NAME12 | 8.3 name, upper case, padded with spaces to 12 | |
| SSSSSSS | 7 digits, decimal | size of the whole file, the same in every part |
| CCCC | 4 hex digits, upper case | 64 × code lines **of this part**; ignored by the decoder |
| LLL | 3 hex digits, upper case | lines per part, the same in every part (also the last) |
| version | `(7PLUS v2.2)` | written for compatibility; not interpreted |

Marker m: `*` = a long-name line follows (part 1 only); `DB` = none.

**Long-name line** (part 1 only, after a header with `*`): `/` + name (≤ 60 characters) + `/`, padded with
`/` to 62 characters, marker `*`.

**Footer text**, padded with spaces to 62 characters, marker `DB`:

- several parts: ` stop_7+. (BASE.Pxx/yy) [T]` – xx = part, yy = parts, each **2 hex digits** (the header
  uses decimal);
- one part: ` stop_7+. (BASE.7PL) [T]`.

BASE = 8.3 base name, upper case. T = MS-DOS packed date/time, upper-case hex without leading zeros.

**Derived values:** parts = ceil(size / (62 · L)); code lines in the last part = ceil(size / 62) mod L, or L if
that is 0. Absolute line index = (part − 1) · L + n.

### 2.6 Line terminators

PoPT writes CR after every line (as on packet radio). It reads CR, LF and CR LF. No check includes the
terminator.

## 3. Procedures

### 3.1 Encoding – `encode(data, name, part_lines=138, timestamp=0) -> [bytes]`

1. Check limits (5.1); L = `part_lines`.
2. 8.3 name: `dos_83(name)` – plain name (3.3), upper case, base cut to 8 characters (inner dots become `_`),
   extension to 3.
3. If the plain name (cut to 60) differs from the 8.3 name – even only in upper/lower case – part 1 gets
   marker `*` and a long-name line.
4. For each part: header, optional long-name line, code lines 0 … rows−1, footer. One `bytes` object per
   part, ready to be the body of one mail.
5. Footer time: `timestamp` (32 bits); 0 gives `[0]`.

Default split 138 lines per part = 8556 bytes per part (the manual splits from 8557 bytes).

### 3.2 Decoding – `decode_mails(texts, max_size, max_parts, max_files=256, max_repairs=64, budget=None) -> [FileResult]`

1. Each text may be `bytes` or `str`. A `str` is taken as latin-1, if that fails as cp437, otherwise it is
   skipped.
2. The text is split into lines. Text outside `go_7+.` … `stop_7+.` blocks is ignored.
3. A header counts only with a valid mini check (after repair, 3.4) and valid fields (5.1). A new header
   also ends a part whose footer is missing.
4. After a part-1 header with `*`, a following line starting with `/` is read as long-name line (only with a
   valid mini check; up to 60 non-`/` characters).
5. Lines of 68..70 characters are tried as code lines (inner check, repair). The line number decides where
   the 62 bytes go, so the order of lines does not matter. Line numbers ≥ the rows of the part are dropped
   and counted as bad; a second copy of a line number is ignored.
6. The footer ends the part; its time stamp is taken only with a valid mini check (any hex length, cut to
   32 bits).
7. Parts are grouped into files by **(8.3 name upper case, size, parts, LLL, footer time)** (since `9e28dda8`,
   finding 7P-1). A part without a checked footer joins a file only if there is exactly one version (footer time)
   of it; otherwise it forms its own incomplete file. With several versions the warning
   `several versions of this file (other footer times); kept apart` is given. Several copies of a part (from
   several mails) complement each other line by line. If two copies have the same line number with different
   content, the error `part n: copies differ in lines [...]` is given and the file gets no `data`.
8. Result per file (`FileResult`):

| Field | Meaning |
|---|---|
| `name` | plain name (long name if one passed its check, else the 8.3 name), safe to join to a directory |
| `name83` | 8.3 name of the header, also made plain |
| `size`, `parts_total`, `parts_found` | from the headers |
| `missing` | missing part numbers |
| `missing_lines` | part → line numbers (0-based) missing or damaged |
| `complete`, `verified` | all parts and lines present and checked |
| `data` | the file, **only** when complete; else `None` |
| `timestamp` | from a checked footer |
| `repaired` | lines repaired |
| `errors`, `warnings` | e.g. inconsistent header; footer missing (warning only) |

The decoder writes nothing to disk.

**Repair budget per sender** (`budget: RepairBudget`, DEV-Security review 7PLUS, MUSS): `max_repairs` bounds one
call; a repair also needs a token from `budget` when one is given (`_Budget.take`). `RepairBudget(per_window=64,
window_s=600)` is a token bucket for one source (sender, session) across calls: at most 64 repairs per 600 s,
refilled evenly, thread-safe. The caller keeps one object per sender; `None` = only `max_repairs`. Without a token
a damaged line is not repaired and counts as missing. The BBS (`SevenPlusInbox`) passes one budget per sender
**and** one global budget for all senders (`_TwoBudgets`).

### 3.3 File names

`safe_name()`: keep only the part after the last `/`, `\` or `:`; per dot-separated part replace every
character outside `A–Z a–z 0–9 _ -` with `_`; drop empty parts (so no leading dot, no `..`); at most 64
characters. If nothing is left of the long name, the 8.3 name is used, reduced the same way; if nothing is
left of that either, `unnamed`.

### 3.4 One-character repair

Used for a code line whose inner check fails, and for header, long-name line and footer whose mini check
fails:

| Line length | Assumed damage | Candidates, in this order |
|---|---|---|
| 69 | one wrong character | positions 66 down to 0, every other alphabet character |
| 68 | one character missing | insertion positions 66 down to 0, every alphabet character |
| 70 | one character too many | remove position 67 down to 0 |

A candidate is accepted when its outer check **and** its own check (inner check, or mini check) pass; the
first one wins (search from the end, as 7plus 2.25 does). For text lines the candidate set is the alphabet
with `FC` replaced by space. Damage only in positions 67..68 does not need a repair: the inner check covers
0..66 only.

## 4. States and flow

The codec has no protocol states; one call of `decode_mails()` handles the texts it is given. Collecting
mails over time and re-decoding when a new part arrives belong to the BBS integration: sending
`doc/protokolle/bbs_forward.md` 3.9, receiving 3.10 (`bbs/bbs_attach.py`, `bbs/bbs_7plus_rx.py`). Asking for
missing parts (`.err`/`.cor`) is **(open)**.

Flow inside one call: mail text → lines → part blocks (header … footer) → grouping by file key → per file:
merge copies, list missing parts and lines, join data only if complete.

## 5. Errors and limits

### 5.1 Limits

| Limit | Value | Where |
|---|---|---|
| lines per part (LLL) | 1..512 (9-bit line number) | encoder (`SevenPlusError`), decoder (header error) |
| parts | 1..255; part ≤ parts | encoder, decoder; `max_parts` can lower it |
| file size | 1..8 094 720 bytes (255 · 512 · 62); 0 is invalid | encoder, decoder; `max_size` can lower it |
| files per call | `max_files` = 256 | further files are skipped |
| repairs per call | `max_repairs` = 64 (about 25 ms per line) | further damaged lines count as missing |
| repairs per sender | 64 per 600 s (`RepairBudget`, token bucket) | only when `budget` is given; further damaged lines count as missing |
| long name | 60 characters on the line, 64 after `safe_name()` | |

### 5.2 Error handling in the decoder

- Header with failed mini check (also after repair) or wrong field syntax: not a header; its part is
  missing.
- Header fields out of range: the part is kept with an error; the file gets no `data`.
- Number of parts not matching size and LLL: error "parts announced".
- Code line with failed check, a non-code character, an out-of-range group or a line number beyond the
  part: bad line, listed in `missing_lines` unless another copy supplies it.
- Footer missing: warning only; the data is still delivered if complete (grouping of such a part: 3.2 step 7).
- Two copies of a part with different content on the same line number: error `part n: copies differ in lines [...]`,
  no `data`.
- Several versions (other footer times): warning `several versions of this file (other footer times); kept apart`;
  each version is its own file.
- Decoded length differs from the header size: error, no `data`.
- Text that contains no valid 7PLUS header: no result.

### 5.3 Differences to 7plus 2.25 (as far as known)

- 7plus compares the header fields of parts > 1 with part 1 and rejects differences; PoPT instead groups by
  (name, size, parts, LLL, footer time), so a differing part becomes a separate (incomplete) file; this also
  holds for other footer times.
- PoPT bounds the repair work (`max_repairs`); 7plus does not need to, it runs on local files.
- PoPT takes the file name from the long-name line only after reducing it to a plain name (3.3).
- PoPT reads the footer time with any hex length (a 64-bit 7plus build wrote 11 digits) and keeps 32 bits.

### 5.4 Not implemented

- `.err` (error report) and `.cor` (correction file). Their CRC is described in the clean-room report
  (R over the report lines, each followed by `0A`); test vectors E1, E2, C1 are already in the test
  (section 9.4). The rest follows on request **(open)**.
- The 2.25 quirk for report lines longer than 79 characters in the report CRC.
- Asking a sender for missing parts (BBS side). Sending and receiving parts is built (`bbs_forward.md` 3.9, 3.10).

## 6. Security

- Input from the network is treated as hostile: sizes, part counts, files per call and repair work are
  bounded **before** anything is decoded.
- The file name never contains a path, drive or leading dot (3.3); tests cover `../../etc/passwd`,
  `..\..\boot.ini`, `C:\x\y.zip`, `/..\..\.bashrc/` as long name.
- The codec writes nothing; storing files and the rights for that are the job of the caller (BBS).
- 7PLUS has only integrity checks against transmission errors, no authenticity. A file can be forged by
  anyone who can send mail. No encryption (none is allowed over radio anyway).
- **No check value over the whole file.** 7PLUS checks only each code line (14 bits) and the header (mini
  check). So PoPT can detect a mix of two versions of a file only by the footer time and by copies that
  differ (3.2 step 7). A new version of the same length, with the same footer time and without overlapping
  lines, would stay undetected. Checking the file itself (for example the CRC of a ZIP file) is up to the user.

## 7. Versions

- PoPT writes and reads the format of 7plus 2.25 and writes the program text `(7PLUS v2.2)`. The 2.25
  decoder does not interpret it; whether other decoders are stricter is **(open)**.
- Other 7plus versions (< 2.25, ports) have not been checked **(open)**.
- No PoPT-own extension; nothing PoPT-specific is written.

## 8. Compatibility and tested peers

| Peer | Direction | Status |
|---|---|---|
| 7plus 2.25 (clean-room basis) | check values | all check values of the clean-room description were cross-checked against files of an unmodified 7plus 2.25 build |
| real 7PLUS mails | 7plus → PoPT (decode) | the coordination checked the clean-room rules against 148 real mails (46 690 code lines, 0 differences) and then ran `decode_mails()` on the same 148 mails: 24 files, 23 complete; all 10 ZIP files pass the zipfile CRC test (end-to-end proof of decoding and bit order); 1 file correctly found incomplete (11 parts missing); 0 repairs. The data stays with the coordination, so an automatic test with these mails is not possible: **(open)** |
| 7plus (any version) | PoPT → 7plus (decode our encoding there) | **not tested yet (open)** |
| FBB, BayCom/OpenBCM, TNN, BPQ | as transport (mails) | not relevant for the format; BBS integration **(open)** |

## 9. Examples and test vectors

All vectors come from the clean-room description and are checked in `tests/test_sevenplus.py`
(`TestVectors`). Header and footer vectors are syntactically valid but invented; their numbers need not fit
together.

### 9.1 R (7 vectors, `test_r16`)

| Input (hex) | R | CRC16/XMODEM, for contrast |
|---|---|---|
| (empty) | 0000 | 0000 |
| 41 | 0041 | 58E5 |
| 41 42 | 4142 | 567B |
| 41 42 43 | 1AA6 | 3994 |
| 31 32 33 34 35 36 37 38 39 (`123456789`) | BEEF | 31C3 |
| FF FF FF FF | E2F0 | 99CF |
| 80 00 00 | 9188 | 3B5A |

### 9.2 Code lines (4 vectors, `test_code_lines`)

| # | 64 data characters | n | R(data) | c14 | v | chars 64..66 | R(rev 0..66) | c15 | chars 67..68 |
|---|---|---|---|---|---|---|---|---|---|
| L1 | 21 × 64 | 0 | 126C | 126C | 4716 | D9 37 21 | 986B | 186B | F0 3E |
| L2 | A[0] … A[63] (21..29, 2B..61) | 1 | A68A | 268A | 26250 | 97 9E 21 | E653 | 6653 | 5D 9E |
| L3 | A[215] … A[152] (FC down to BD) | 511 (1FF) | 9E8E | 1E8E | 8380046 | 92 A9 D8 | 284B | 284B | C8 51 |
| L4 | (41 42 B0 FC) × 16 | 291 (123) | 3D52 | 3D52 | 4783442 | 9F 96 89 | C69E | 469E | BB 75 |

The test checks the 5 trailing characters (64..68) and that inner and outer check pass.

### 9.3 Mini check (3 vectors, `test_text_lines`)

| # | Line bytes 0..65 | R(0..65) | y | char 66 | chars 67..68 |
|---|---|---|---|---|---|
| H1 | `" go_7+. 001 of 001 HALLO.TXT    0000100 0080 002 (7PLUS v2.2) "` + B0 B1 B2 DB | 0104 | 44 | 4E | D7 A4 |
| H2 | `" go_7+. 003 of 012 ABC.BIN      0031744 8000 200 (7PLUS v2.2) "` + B0 B1 B2 2A | 4890 | 0 | 21 | FC 82 |
| F1 | `" stop_7+. (HALLO.7PL) [5A3C1234]"` + 30 spaces + B0 B1 B2 DB | 4B8F | 119 | 9C | 39 3D |

H1 in full (positions 0..65):

```
20 67 6F 5F 37 2B 2E 20 30 30 31 20 6F 66 20 30 30 31 20 48 41 4C 4C 4F 2E 54 58 54 20 20 20 20
30 30 30 30 31 30 30 20 30 30 38 30 20 30 30 32 20 28 37 50 4C 55 53 20 76 32 2E 32 29 20 B0 B1
B2 DB
```

The test checks characters 66..68, the line length 69, the mini check, and R(0..65) = 0104 for H1.

### 9.4 Report CRC for `.err`/`.cor` (3 vectors, `test_report_crc`; not used by the decoder yet)

Each line is followed by one `0A`; X = R over the concatenation.

| # | Lines | CRC |
|---|---|---|
| E1 | `7PLUS error report: HALLO.TXT 002 100` / `01` / `000 FFF` / `[5A3C1234]` / `00` | A277 |
| E2 | `7P` / `00` | CA98 |
| C1 | `7PLUS correction: HALLO.TXT 100 002 [5A3C1234]` / ` P01:` / ` L000:` / 69 × `!` / ` P00:` | 70A9 |

### 9.5 Reference values without test data (not in the test)

The clean-room description also names values whose input data are not available to PoPT: the report CRC of
a real `.err` (E58A) and `.cor` (2BCD) written by 7plus 2.25, and a 99-character report line (chunked rule
A7EA, naive rule 8939, see 5.4). They are listed for completeness only.

### 9.6 Layout example (from `test_layout`)

200 bytes, name `Test.txt`, 2 lines per part, time stamp 5A3C1234 → 2 parts. Part 2:

```
 go_7+. 002 of 002 TEST.TXT     0000200 0080 002 (7PLUS v2.2) <B0 B1 B2 DB><mini><outer>
<code line n=0>
<code line n=1>
 stop_7+. (TEST.P02/02) [5A3C1234]                            <B0 B1 B2 DB><mini><outer>
```

The name `Test.txt` differs from `TEST.TXT` only in case, so part 1 carries marker `*` and the long-name
line `/Test.txt////…`. A one-part file `one.txt` ends with ` stop_7+. (ONE.7PL) [0]`.

### 9.7 Mail example

A part may stand inside any mail text, with CR LF or LF line ends. The name `pic.jpg` is lower case, so part 1
carries the marker `*` and a long-name line after the head (section 2):

```
From: MD1xxx
Subject: pic.jpg 1

 go_7+. 001 of 005 PIC.JPG      0005000 0500 014 (7PLUS v2.2) ...   (marker '*')
/pic.jpg////...                                                      (long-name line)
...
 stop_7+. (PIC.P01/05) [0] ...
73 de MD1xxx
```

## 10. References

- Code: `fnc/sevenplus.py`; tests: `tests/test_sevenplus.py` (`feature/7plus` 4ba285f6, 9e28dda8).
- 7PLUS manual v2.1, `doc-other/specs/7plus.txt`, section "7PLUS-Theorie" (character set, line types,
  limits). Not reproduced here.
- Clean-room description of the check values: `DEV-FileTransfer/berichte/7PLUS_PRUEFSUMMEN_REINRAUM.md`
  (sections 0–6, appendices A and B).
- Related: `foreign_protocols_file_transfer.md` (AutoBIN, YAPP, DIDADIT on a connection), `bbs_forward.md`
  (mail forwarding that carries 7PLUS parts).
