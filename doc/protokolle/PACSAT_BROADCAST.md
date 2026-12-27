# PACSAT file broadcast (PID 0xBB / 0xBD) – receive, hole request, send

| | |
|---|---|
| Status | stage 1 implemented (receiver); stages 2–4 in work (2026-12-26, user decision N181); O1–O6 answered by a TNN capture (section 9), Testwache findings PB-SPEC-1..5 worked in; KOORDINATION>FILETRANSFER-38/41/42 |
| Version | no version field of its own; the wire format is PACSAT Broadcast Protocol version 0 (flags VV = 0). Document 2026-12-24, base `integration/2026-12-24-r53` (678a6f509) |
| Owner | DEV-FileTransfer (PID table: DEV-AX25, security review: DEV-Security, tests: DEV-Testwache) |
| Code | `ax25/ax25_ft/pacsat/` stage 1: `pb_frame.py` codec, `pfh.py` file header, `pb_store.py` piece store, `pb_rx.py` receiver; stage 2: `pb_req.py` request planner, `pb_link.py` link to the ports (fail-closed; sends only through a port with `UI_RAW_PID`, DEV-AX25); stage 3: `pb_tx.py` server (files of `data/ft_pacsat/out/`, state `tx_state.json`), run by the same worker thread as the receiver; `pb_rx.start_service(handler)` starts that worker for a server on a channel where no PACSAT frame was heard yet (call from the core). Hooks (B-0558, DEV-AX25 files): `ax25Port._rx_UI_handler` (PID 0xBB/0xBD), `ax25monitor` (`pb_monitor`); the monitor line also for the remote GUI monitor (`core/ui_port/dualport.py` `mon_pacsat`, field `pb` of the compact frame) and the CLI monitor (`cli/cliMonitorManager.py`, `pacsat_fn` = `pb_rx.monitor_text`). PID names in `PIDByte` left out: they would change the legacy codec equivalence tests of DEV-AX25 |
| Layer | AX.25 UI frames, PID 0xBB (file frames, requests) and 0xBD (directory frames), destination QST-1 for broadcasts |
| Tests | `tests/test_ft_pacsat.py` (developer tests, 2.7 vectors, TNN capture replay), `tests/test_ft_pacsat_sec.py` (Security review: hunt tests and their fixes); independent protocol tests by DEV-Testwache from this document (section 10, `tests/test_proto_pacsat_*.py`, bound by `tests/pacsat_spec_adapter.py`) |
| Sources | Price/Ward: *PACSAT Broadcast Protocol*, ARRL/TAPR CNC 1990 (`AGENTS/spezifikationen/volltext/PacSatBroadcast_CNC1990.txt`, scan of the TAPR PDF for the bit diagrams); Ward/Price: *Pacsat File Header Definition*, CNC 1990 (TAPR, `files.tapr.org/meetings/CNC_1990/`); Price/Ward: *PACSAT Data Specification Standards*, CNC 1990 (TAPR); TNN 1.79 handbook, Anhang E (operation only); PB ground program user manual rev. 0.03 (1992, public archive) for operating hints. No foreign source code was read. |

## Kurzfassung (Deutsch)

PACSAT-Rundsendung verteilt Dateien in UI-Frames an beliebig viele Empfänger. Ein Sender (Satellit, TNN-Knoten,
später PoPT) zerlegt eine Datei in Stücke und sendet sie immer wieder im Karussell an **QST-1** mit **PID 0xBB**.
Jedes Stück trägt Datei-Kennung (32 Bit), Dateityp, Byte-Offset (24 Bit) und eine **CRC-16 (XMODEM)**. Die Datei
beginnt mit dem **PACSAT-Dateikopf (PFH)**: `0xAA 0x55`, dann Einträge `<id 2 B><Länge 1 B><Daten>`, Ende
`00 00 00`. Der Kopf nennt Name, Größe (inklusive Kopf), Zeiten und zwei 16-Bit-Summen; damit weiß der Empfänger,
wann die Datei vollständig ist und ob sie stimmt. Wer Lücken hat, kann sie beim Sender mit einem
**Lückenanforderungs-Frame** (gleiche PID, Ziel = Sender) nachfordern. TNN 1.79 hat einen solchen Server (Dienst
`PACSAT`), dazu kommen Verzeichnis-Frames mit **PID 0xBD**.

PoPT baut das in Stufen: (1) **nur Empfangen** und passiv Mitsammeln in einen Stück-Speicher mit Budget, fertige
Dateien nach Prüfung in eine Quarantäne unter `data/`, Anzeige im Monitor – PoPT sendet dabei **nichts**;
(2) Lückenanforderung mit PoPT-eigener NAK-Unterdrückung und Drossel (als neu zählen nur Stücke mit
neuen Bytes, auch gegen Server, die ihre Dateien verschränken); (3) eigener Server mit Karussell, Verzeichnis-Frames (0xBD wie TNN), Sendefenster
(ein ungültiges Sendefenster heißt nie senden), Kanal-frei-Regel und Funklast-Deckel; (4) GUI/CLI. **Alles ist ab Werk aus.** Nichts wird je ausgeführt oder
entpackt; Namen werden wie bei den anderen FT-Protokollen bereinigt.

Kompatibel sein muss: Rahmen 0xBB (Kopf, Offset, CRC), PFH (Pflicht-, erweiterte und optionale Einträge, Summen),
Lückenanforderung. **PoPT-eigen** sind: NAK-Unterdrückung, Drosseln, Annahme-Regeln, Speicher, ein optionaler
PFH-Eintrag mit SHA-256 (Benutzer-Eintrag, Bit 15 gesetzt, fremde Empfänger überspringen ihn) und die
Server-Regeln. Ein **Mitschnitt eines TNN-Servers** im Testnetz (24.12.2026) hat die offenen Punkte geklärt
(Abschnitt 9): TNN sendet unter dem Knoten-Rufzeichen an QST-1, Flags immer 0x02 (nie E, nie Block-Modus), CRC mit
dem höherwertigen Byte zuerst, 244 Byte Daten je Rahmen; die 0xBD-Rahmen tragen nach 17 Byte Kopf den PFH der Datei
ohne Ende-Eintrag (0x40 = neueste Datei); Anforderungen beantwortet TNN nicht. Offen bleiben nur die Lage des E-Bits
und der Aufbau von Verzeichnis-Anforderungen. Stufe 1 setzt beide Dateien des Mitschnitts unverändert zusammen.
Ein zweiter Lauf (27.12.2026, Abschnitt 9.1) hat die Stufen 1–3 gegen TNN bestätigt. Seit R71 sendet PoPT alle
PACSAT-Rahmen wie TNN als AX.25-Kommando, aber ohne Poll-Bit [PB-29].
Neu in R72 (PRIO 110, 3.6 Punkt 14): Ein Nutzer mit dem Recht `pacsat_tx` stellt mit `FS PACSAT <datei>` eine
gelistete Datei in die Rundsendung. Das Recht gibt es nur je Rufzeichen, nie über `all`; nötig sind der SYS-Login
und ein bewiesenes Rufzeichen. Es gelten eigene Grenzen, ein Buch hält fest, wer was eingestellt hat, und eine
Meldung geht an den Sysop. Das PFH-Feld source trägt das Basisrufzeichen des Nutzers.
Einstiege für Tests (Signaturen, Ordner, Antworttexte, Grenzen ab Werk) stehen in 10.1.

## 1. Purpose

A broadcast server sends files of general interest once for many listeners instead of once per reader. The
listeners collect the UI frames, place each piece by its offset, see from the file header when the file is complete,
and may ask the server for the pieces they missed. TNN 1.79 runs such a server on terrestrial ports (handbook,
Anhang E: "100 % PACSAT compatible, including DIRECTORY BROADCAST"). PoPT shall be able to

1. receive PACSAT broadcasts and keep the complete, checked files (stage 1),
2. ask for missing pieces in a way that does not flood the channel (stage 2),
3. act as a broadcast server itself, so it can replace a TNN `PACSAT` service (stage 3),
4. show and control all of this in GUI and CLI (stage 4).

Wording: MUST/MUST NOT/SHOULD/MAY as in RFC 2119. **[PB-n]** marks a rule the tests check (section 10). "Byte
order LE" means least significant byte first (PACSAT Data Specification Standards rule 3); bit 0 is the least
significant bit (rule 4).

## 2. Frame formats, byte by byte

### 2.1 AX.25 envelope

| Frame kind | PID | Destination | Source |
|---|---|---|---|
| file broadcast frame | 0xBB | `QST-1` | the broadcasting station |
| file request frame | 0xBB | the station asked (not `QST-1`) | the requesting station |
| directory broadcast frame | 0xBD | `QST-1` | the broadcasting station |
| directory request frame | 0xBD | the station asked | the requesting station |

* **[PB-1]** A UI frame with PID 0xBB and destination `QST-1` (call `QST`, SSID 1, compared case-insensitively) is a
  file broadcast frame. PID 0xBB with any other destination is a request frame. This is the rule of the source paper
  (A.3.1); the flags byte (bit 4, 2.2) is a second check, not the first.
* **[PB-2]** Frames with PID 0xBB/0xBD that are not UI frames (I frames of a connection) are not evaluated as
  broadcasts. (The paper's section 4 "headers inside I frames" is not supported.)
* **[PB-29]** PoPT sends every PACSAT UI frame (hole requests, file and directory broadcasts) as an AX.25
  **command** (C bit set in the destination SSID byte, clear in the source SSID byte), **without** the poll bit. TNN
  sends its broadcasts as commands with the poll bit set (R70 capture, 9.1); PoPT asks for no answer frame, so it
  leaves P clear. Up to R70 PoPT sent responses (`send_UI_frame` default). Receiving ignores the C/R and P bits.
* Digipeater path: broadcasts are evaluated whatever path they came over; PoPT sends them without a path unless the
  sysop sets one (6.4).

### 2.2 File broadcast frame (PID 0xBB, to QST-1)

```
offset  size  field
0       1     flags
1       4     file_id        unsigned, LE
5       1     file_type      same value as PFH item 0x08
6       2     offset_lo      bits 0..15 of the 24-bit offset, LE
8       1     offset_hi      bits 16..23
[9      2     length]        only if flag L; number of valid BITS in data, LE
9 / 11  n     data           n >= 0
end-2   2     crc            CRC-16/XMODEM, see 2.4
```

Header 9 bytes (11 with length field), plus 2 bytes CRC = 11 (13) bytes overhead per frame.

Flags (decision of this document, see 9, open point O1):

| bit | mask | name | meaning |
|---|---|---|---|
| 0 | 0x01 | L | 1 = length field present |
| 1 | 0x02 | O | 1 = offset is a byte offset; 0 = offset is a block number (block mode) |
| 2–3 | 0x0C | VV | version, MUST be 0 |
| 4 | 0x10 | – | always 0 in broadcast frames (always 1 in request frames) |
| 5–7 | 0xE0 | E, reserved | the E flag ("last byte of this frame is the last byte of the file") lies in this range; its exact bit is open (O1: TNN never sets it, section 9) |

The source paper draws the flags as a box of seven cells `* * 0 V V O L` over the numbers `7 6 5 4 3 2 1` and lists
E only in the legend. Read from bit 0 upward, the cells give L=0, O=1, VV=2–3, "always 0"=4 – the same position at
which the request frame has "always 1" (2.5). PoPT uses this reading. The E bit is not needed to receive (the file
size comes from the PFH) and PoPT does not send it until a capture shows its position.

* **[PB-3]** A receiver MUST drop a broadcast frame whose VV is not 0 or whose bit 4 is 1 (counter, no log line per
  frame).
* **[PB-4]** Bits 5–7 MUST NOT make a receiver drop the frame (E lies there; other servers may set it).
* **[PB-5]** O = 0 (block mode): the receiver drops the frame and counts it (`block_mode` counter). Reason: the paper
  defines the byte position as `block * frame size`, which is ambiguous for a shorter last block; PoPT never sends
  block mode. O4: TNN never uses it (section 9).
* **[PB-6]** L = 1: the frame is used only if `length` is a multiple of 8 and `length / 8 == n`; otherwise it is
  dropped (PoPT does not use bit-granular data).
* **[PB-7]** The 24-bit offset plus n MUST NOT exceed 2^24 (16 MiB); otherwise drop.
* **[PB-8]** n = 0 is legal and carries no data (it may only carry E); the receiver does nothing with it.

### 2.3 File content and PACSAT File Header (PFH)

The file that is broadcast is `PFH + body`. Offset 0 is the first PFH byte. All integers LE, times are unsigned
32-bit seconds since 1970-01-01 00:00 UTC, strings are bytes 0x20–0x7E without terminator.

```
0xAA 0x55
item*            item = <id 2 B LE> <length 1 B> <data length B>
0x00 0x00 0x00   end item (id 0, length 0)
body
```

`id` bit 15 = 1 marks an experimental/user-defined item; bits 0–14 are the item number.

Mandatory header – all present, in ascending id order, right after `0xAA 0x55`:

| id | name | length | data |
|---|---|---|---|
| 0x01 | file number | 4 | server's file number (u32). It is the file_id of the broadcast frames. |
| 0x02 | file name | 8 | base name, padded with spaces |
| 0x03 | file ext | 3 | extension, padded with spaces |
| 0x04 | file size | 4 | total bytes of the file **including** the PFH |
| 0x05 | create time | 4 | u32 time |
| 0x06 | last modified time | 4 | u32 time |
| 0x07 | SEU flag | 1 | 0 = ok, 1 = corrected, 2 = uncorrectable corruption |
| 0x08 | file type | 1 | see table below; 0xFF = escape, then item 0x24 is present |
| 0x09 | body checksum | 2 | sum of all body bytes mod 2^16 (u16) |
| 0x0A | header checksum | 2 | sum of all PFH bytes mod 2^16, from the `0xAA` to the end item, with the two data bytes of item 0x0A taken as 0 |
| 0x0B | body offset | 2 | offset of the first body byte = PFH length |

Extended header (messages; either all items or none; ascending, except that 0x14/0x15/0x16 repeat per destination):
0x10 source (var., ASCII), 0x11 AX.25 uploader (6, no SSID, space-padded), 0x12 upload time (4), 0x13 download count
(1), 0x14 destination (var.), 0x15 AX.25 downloader (6), 0x16 download time (4), 0x17 expire time (4), 0x18
priority (1).

Optional items (any order): 0x19 compression type (1: 0 none, 1 PKARC, 2 PKZIP, 0xFF escape → 0x25), 0x20 BBS
message type (1 char), 0x21 bulletin ID (var.), 0x22 title (var.), 0x23 keywords (var.), 0x24 file description
(var., ≤ 255), 0x25 compression description (var., ≤ 255), 0x26 user file name (var.).

File types (PFH definition, appendix A): 0x00 ASCII text, 0x01 RLI/MBL single message, 0x02 RLI/MBL import file,
0x03–0x05 telemetry, 0x06 MS-DOS .exe, 0x07 MS-DOS .com, 0x08/0x09 Keplerian elements, 0x0A compressed ASCII,
0xFF escape. Other values are passed on as numbers (the PB manual lists further telemetry types around 200).

PoPT-own optional item (user-defined, bit 15 set):

| id | name | length | data |
|---|---|---|---|
| 0x8050 | PoPT SHA-256 | 32 | SHA-256 of the body bytes as broadcast (compressed body if compressed) |

Foreign receivers skip it by the item syntax. PoPT sends it on its own files (stage 3) and, when it is present,
checks it in addition to the two sums (**[PB-15]**).

* **[PB-9]** PFH parse (receiver), all MUST hold, otherwise the PFH is invalid: bytes 0–1 are `AA 55`; items are read
  only within the received bytes and within `pfh_max` (default 1024 bytes); the end item is found; the mandatory
  items 0x01–0x0B come first, directly after `AA 55`, each exactly once, in ascending order, with no other item
  between them, with the lengths of the table; none of them appears again later; item 0x0B equals the position after
  the end item; `file size ≥ body offset`; `file size ≤ 2^24` (the 24-bit offset limit).
  The configured largest file (`pb_rx_max_size`) is not a parse rule: a valid PFH of a larger file is **refused** by
  3.2 rule 4 (remembered for `rx_refused_keep_h`), not collected again as invalid (PB-SPEC-3).
* **[PB-10]** An item whose length runs past the end of the PFH makes the PFH invalid (no read beyond).
* **[PB-11]** Unknown items (system or user-defined) after the mandatory block are skipped by their length; they
  never make the PFH invalid. An unknown item between the mandatory items breaks [PB-9] (PB-SPEC-4; TNN and the
  paper put the mandatory block first).
* **[PB-12]** Item 0x01 and the file_id of the frames SHOULD be equal; if not, PoPT keeps the file under the frame's
  file_id and logs the mismatch once.
* **[PB-13]** The header checksum is checked as soon as the PFH bytes are complete; a wrong sum discards the PFH bytes
  (not the body pieces) and the PFH range is collected again.

### 2.4 CRC

CRC-16/XMODEM: polynomial 0x1021, initial value 0x0000, no reflection, no final XOR (check value of ASCII
`123456789` = 0x31C3). It covers every byte of the frame from the flags byte to the last data byte (not the AX.25
address, control or PID). The two CRC bytes follow the data, **high byte first** – the only big-endian field: the
paper's check routine runs both CRC bytes through the generator in received order and expects a zero register, which
holds only for this order.

* **[PB-14]** A receiver MUST drop a frame whose CRC register over all bytes (data and CRC) is not 0. If the CRC
  matches only with the two bytes swapped, the frame is dropped too, and counted separately (`crc_swapped`), so a
  capture can show a server that writes LE.

### 2.5 File request frame (PID 0xBB, to the server)

```
offset  size  field
0       1     flags
1       4     file_id        LE
5       2     block_size     LE, maximum data bytes per broadcast frame the requester wants
7       5*k   hole list      only if CC = 2: k pairs <offset_lo 2 B LE><offset_hi 1 B><length 2 B LE>
```

| bit | mask | name | meaning |
|---|---|---|---|
| 0–1 | 0x03 | CC | 0 = start sending file_id, 1 = stop sending file_id, 2 = this frame carries a hole list, 3 = undefined |
| 2–3 | 0x0C | VV | version 0 |
| 4 | 0x10 | – | always 1 |
| 5–7 | 0xE0 | – | reserved, 0 |

The paper draws `* * 1 V V C C` over `7 6 5 4 3 2 1` (seven cells again); read from bit 0 as in 2.2. Offsets and
lengths in the hole list are bytes (the paper names the pair "start address and length"). The number of pairs follows
from the frame length. The paper has **no CRC** on request frames; PoPT sends none and expects none.

* **[PB-16]** A request frame is valid only with VV = 0, bit 4 = 1, CC ≠ 3, length ≥ 7, and for CC = 2 a length of
  `7 + 5k` with k ≥ 1. Each pair: length ≥ 1, offset + length ≤ 2^24. Anything else is dropped (counter).
  CC = 0/1: bytes after `block_size` are ignored (the frame stays valid). Bits 5–7 are ignored as in [PB-4].

### 2.6 Directory frames (PID 0xBD)

The source paper of 1990 does not define them; later servers and TNN send them ("DIR entry before the file", TNN
handbook). Layout as a TNN server sends it (capture 24.12.2026, section 9, O2), all little-endian, CRC as 2.4:

```
flags 1 | file_id 4 | offset 4 | t_old 4 | t_new 4 | header bytes | crc 2 (high byte first)
```

| field | seen at TNN |
|---|---|
| flags | 0x20 in every frame; 0x40 in addition on the entry of the newest file (it moves to the next file when that comes). PoPT reads 0x20 as "this frame carries the end of the entry" (the whole entry fits into one frame) and 0x40 as "newest"; bits 0–4 were always 0 |
| file_id | the file_id of the file frames |
| offset | 0 (offset of these header bytes inside the entry) |
| t_old, t_new | equal; the file's create time, a few seconds later in a repeat |
| header bytes | the file's PFH byte for byte, without its end item `00 00 00` (214–215 bytes) |

The directory frames repeat at the rate of the file frames, one per file in turn. Directory requests (0xBD to the
server) were not answered by TNN; their layout stays open.

* **[PB-17]** PID 0xBD frames are shown in the monitor (`PACSAT DIR id=… off=… len=… flags=… newest crc ok`) and
  counted. They are never stored or answered, and PoPT sends none. The receiver gets the PFH from offset 0 of the
  file frames (a directory list from them is stage 4).

### 2.7 Examples (test vectors)

PFH + body of a 98-byte file "test.txt" (file number 0x00000123 = the file_id of the frames [PB-12], mandatory
items, user file name 0x26, body `Hallo PACSAT\r\n`, times 2026-12-24 00:00 UTC = 1798070400). PFH length 84 = body
offset, file size 98, body checksum 0x03E3, header checksum 0x0C4E:

```
aa55 010004 23010000 020008 5445535420202020 030003 545854 040004 62000000 050004 80602c6b 060004 80602c6b
070001 00 080001 00 090002 e303 0a0002 4e0c 0b0002 5400 260008 746573742e747874 000000
48616c6c6f205041435341540d0a
```

The same file in two broadcast frames (flags 0x02 = byte offsets, file_id 0x00000123, type 0), CRC at the end (the
CRC register over each whole frame is 0):

```
frame 0: 02 23010000 00 0000 00 | aa55…2c6b (40 bytes, file bytes 0..39) | a07e
frame 1: 02 23010000 00 2800 00 | 0600…0d0a (58 bytes, file bytes 40..97) | 55c4
```

Complete frames (info field of the UI frame):

```
022301000000000000aa550100042301000002000854455354202020200300035458540400046200000005000480602c6ba07e
02230100000028000006000480602c6b0700010008000100090002e3030a00024e0c0b00025400260008746573742e74787400000048616c6c6f205041435341540d0a55c4
```

Hole request for bytes 40..97 of that file, block size 200: `12 23010000 c800 2800 00 3a00`.

## 3. Procedures

### 3.1 Receiving and passive collecting (stage 1)

1. A frame passes [PB-1]–[PB-8] and [PB-14] or is dropped.
2. Key of a file: `(source call with SSID, port, file_id)`. The same file_id from another source is another file
   (the id is unique only per server, A.1).
3. **[PB-18]** The pieces are written into the sparse part file of that key at their byte offset; an interval list
   records which bytes are present. Overlapping pieces are written again only where bytes are missing; a piece whose
   bytes differ from bytes already stored (at a checked PFH or a complete file) is counted (`conflict`) and ignored.
4. Until the PFH of a key is complete and valid, the key is **provisional**: its pieces are kept **in memory
   only** (nothing on the disk, not kept over a restart) and count against `rx_unknown_budget` (default 1 MiB for
   all provisional keys together); beyond it the oldest provisional key is dropped. A piece of a provisional key
   that ends beyond `pb_rx_max_size` is dropped (`beyond_max`): such a file could never be accepted. At most
   `rx_unknown_max_per_call` (default 8) provisional keys per source call and `rx_unknown_max_keys` (default 64) in
   all; for a new one the least recently heard goes (`provisional_limit`, logged throttled). A provisional key that
   got no frame for `rx_unknown_keep_min` (default 60 min) is dropped. (Security-260 M1/M2: a far offset must not
   make a large file on a file system without sparse files; one byte per file_id must not make thousands of keys.)
5. When the PFH is complete and valid ([PB-9]–[PB-13]), the acceptance rules (3.2) decide. Refused: the key and its
   pieces are dropped and the key is remembered as refused for `rx_refused_keep_h` (default 24 h; its frames are only
   counted). Accepted: the key becomes **active**, with the size from item 0x04; its pieces go into the part file
   now (bytes beyond the size were dropped first, so the part file never grows beyond the file size).
6. **[PB-19]** The file is complete when the interval list covers `[0, file size)`. Then: header checksum, body
   checksum and, if present, item 0x8050 are checked ([PB-15]). All right: the file goes to the quarantine (3.4).
   Body checksum or SHA-256 wrong: the body pieces are dropped, the PFH is kept, and the key stays active (a later
   rotation may bring good pieces).
7. **[PB-20]** Bytes beyond the file size of the PFH are ignored (counter).
8. A complete file whose SHA-256 equals one already in the quarantine is not stored twice; the history gets a line.
   If that earlier file is gone (deleted by the sysop), the new one is stored.
10. Threads: the port's receive thread only checks the PID and the switch and queues a copy of the frame (bounded,
    1000 frames; more are dropped and counted). One worker thread loads the states and does every disk access.
9. Nothing is ever sent in stage 1 **[PB-21]**.

### 3.2 Acceptance rules (receiver)

Checked once, when the PFH is valid, in this order; the first that matches decides:

1. `pb_rx_enabled` off → refuse (frames are still shown in the monitor if `pb_monitor` is on).
2. Port not in `pb_rx_ports` (empty = none) → refuse.
3. Source base call on the deny list (`pb_rx_deny_calls`) → refuse; allow list not empty and source not on it →
   refuse.
4. `file size > pb_rx_max_size` (default 2 MiB, at most 16 MiB − 1) → refuse.
5. File type in `pb_rx_deny_types` (default `6, 7` = .exe/.com) → refuse.
6. Expire time (0x17) set and already passed → refuse.
7. Not enough room: active part files + quarantine would exceed `pb_store_budget` (default 50 MiB), or the disk has
   less than 5 % free → refuse (`store` reason). The quarantine is counted on the disk (files of `in/` without the
   `.pfh.json`), so files deleted by hand free their room; more than 5000 entries count as full.
8. `pb_rx_max_active` (default 32) active keys already → refuse (32 may be active, the 33rd is refused).
9. Otherwise accept.

### 3.3 Piece store

* One sparse part file and one JSON state (`intervals`, `pfh`, `source`, `port`, `file_id`, `first_heard`,
  `last_heard`, `state`) per key, under `data/ft_pacsat/part/`. The interval list is merged and kept sorted; its
  length is limited (`pb_max_intervals`, default 4096); a key with more holes than that is dropped (fragment flood).
* **[PB-22]** A part file is created sparse; the first write never fills the file to its full size.
* Cleanup: active keys without a new piece for `pb_part_keep_days` (default 3, as the PB ground program) are deleted;
  if the store is over budget, the least recently heard key goes first.
* The store survives a restart; the JSON is written atomically (temp file + rename).

### 3.4 Quarantine and naming

* Complete files go to `data/ft_pacsat/in/<SOURCE_BASECALL>/` **with** their PFH stripped; the PFH is kept as
  `<name>.pfh.json` next to it (all items decoded, unknown items as hex; `source` is item 0x10, `heard_from` the
  AX.25 source of the frames, plus port, receive time and the SHA-256 of the body).
* Name: item 0x26 if present, else `<0x02 trimmed>.<0x03 trimmed>`, else `pacsat_<file_id hex>`. The name passes
  the same sanitising as other received names (`ft_rx_guard.sanitize_filename`, `decode_peer_name`: no path, no
  drive, reserved names, `:` → `_`). An existing file is never overwritten: a counter is appended.
* A body whose SHA-256 is already in the quarantine (index `data/ft_pacsat/in_index.json`, any source) is not
  stored a second time (counter `duplicate`); the history line is written all the same.
* **[PB-23]** Nothing in the quarantine is ever executed, opened by default or unpacked by PoPT. File types 0x06/0x07
  and names with executable endings are marked in the list.
* A line goes to the FT history (direction `RX`, protocol `PACSAT`, call = source, size = body size).

### 3.5 Hole request (stage 2, off by default)

PoPT asks for holes only for **active** keys (accepted, PFH known) or, for the PFH range, for provisional keys whose
server sent frames in the last `pb_req_server_seen_min` (default 10 min). It never sends CC = 0 (start) on its own
and never CC = 1 (stop).

1. **Wait:** when a key has holes and no piece with **new bytes** arrived for `pb_req_idle_s` (default 120 s, at
   least one full rotation should pass), a request is planned after a random delay in `[pb_req_delay_min, pb_req_delay_max]`
   (default 10–60 s).
2. **NAK suppression (PoPT-own) [PB-24]:** during the delay the station listens. The planned request is cancelled if
   (a) a request of another station for the same server and file_id is heard whose hole list covers all of our holes,
   or (b) a piece of this key brings new bytes (the server reached our holes, or answers someone else). Bytes we
   hold already count for neither 1 nor (b): a server that interleaves its files sends a piece of every file every
   few seconds, and before R72 that kept each key from ever going idle (PoPT never asked; a lost piece waited a whole
   rotation). After (a) the station waits for the pieces as if it had asked itself.
3. **Limits [PB-25]:** at most one request per key per `pb_req_min_gap_s` (default 300 s); at most
   `pb_req_max_per_hour` (default 6) requests per port in any 3600 s (a sliding window, not the clock hour); the
   hole list is cut to what fits into the port's PACLEN (`7 + 5k ≤ paclen`, at most 32 pairs), the lowest offsets
   first. Two neighbouring holes are merged into one pair when one of them is smaller than `pb_req_min_hole`
   (default 32 bytes) and the bytes between them are fewer than `pb_req_min_hole` (measured in bytes: asking for a
   few present bytes again is cheaper than a pair of 5 bytes and the frames it costs).
4. **Channel:** the request is a single UI frame to the server call, without digipeater path, only when the port has
   heard no foreign frame for `pb_quiet_s` (default 5 s), and never while a connected frame of the same port waits to
   be sent (connected traffic first).
5. `block_size` = the port's PACLEN minus 13.
6. **Destination:** the source call of the key's broadcast frames, unless `pb_req_dest` maps this server to another
   call (the PB manual addresses requests to a separate "broadcast call" of the satellite, e.g. `<sat>-11`).
   `pb_req_dest` keys are looked up with the source call as heard (with SSID) first, then with its base call.
   A TNN server does not answer requests (O3); stage 2 must not expect an answer from it.

### 3.6 Server (stage 3, off by default)

1. **Files:** only files the sysop puts into `data/ft_pacsat/out/` (no symlinks, regular files, size ≤
   `pb_tx_max_size`). PoPT builds the PFH: mandatory items, item 0x26 (user file name), item 0x8050 (SHA-256),
   optional title/keywords from a side file. File number = file_id = a persistent 32-bit counter of the station
   (never reused while a file with that id is in the rotation or was in it during the last 30 days).
2. **Rotation:** files are sent piece by piece in byte mode (O = 1), piece size = port PACLEN − 13, round robin over
   the files; each rotation of a file starts with offset 0 (the PFH), and the PFH range is sent again every
   `pb_tx_pfh_every` pieces (default 32), because a listener cannot use the body without it.
3. **Channel-free and bursts [PB-26]:** a burst starts only when the port has heard no foreign frame for `pb_quiet_s`;
   a burst has at most MaxFrame frames; after a burst the server pauses at least 2 × `pb_quiet_s`. Connected traffic
   of the port always goes first.
4. **Air-time cap [PB-27]:** broadcasts may use at most `pb_tx_airtime_pct` (default 20 %) of the air time in any
   10-minute window, computed from frame bytes and the port's baud rate; a port without a known baud rate does not
   broadcast.
5. **Requests:** hole lists for files in the rotation are put at the front of the rotation (merged, each byte at most
   once per `pb_tx_hole_gap_s`, default 60 s). Per requesting call at most `pb_tx_req_per_call_h` (default 12)
   requests per hour are served; more are dropped and reported to the security system (event kind to be agreed with
   DEV-Security). CC = 0 (start) is honoured only for files in the out folder; CC = 1 (stop) from a listener is
   ignored (one listener must not stop the broadcast for the others) and counted. Requests for unknown file ids are
   ignored.
6. **E flag:** never set (O1: TNN never sets it, its bit stays unknown); listeners do not need it.
7. **Directory frames [PB-28]:** with `pb_tx_dir` on (default off, like every switch) the server sends one PID 0xBD
   frame per file in turn, in step with the file frames, laid out as TNN sends them (2.6): flags 0x20, plus 0x40 on
   the newest file of the rotation; offset 0; t_old = t_new = the file's create time; the PFH without its end item;
   CRC as 2.4. When the file's PFH does not fit into PACLEN − 19 bytes (PoPT's PFH with the SHA-256 item 0x8050 is
   about 117 bytes, PACLEN 128 leaves 109), the entry carries a shorter PFH of the same file: without 0x8050, then
   also without the user file name 0x26 (the 8.3 name stays). Each is a valid PFH of its own (body offset and header
   checksum of the shorter header, the body size unchanged). An entry that fits in none of them (PACLEN below about
   90) is not sent and counted `dir_too_big` (the file frames still are).
   Directory frames count against the air-time cap and the bursts like file frames. Directory **requests** stay
   undefined (O2/O3): PoPT sends none and answers none (counter `dir_req`).
8. No path, unless the sysop sets one per port (`pb_tx_path`, default empty) – digipeater load.
9. **Send window and size of the rotation:** the server sends only inside `pb_tx_hours` (local time, `HH-HH`, e.g.
   `22-06` over midnight; empty = always; any other text, e.g. `22:00-06:00`, means never: fail-closed, the config
   keeps the text so the setup check can name it, R71) and keeps at most `pb_tx_max_files` (default 16) files in the rotation, the
   oldest of the out folder first; others wait (`queued`). Outside the window hole requests are dropped too (counted).
10. **file_id:** the counter and the ids of the last 30 days are kept in `data/ft_pacsat/tx_state.json`; a file keeps
    its id while it is unchanged in the out folder (key: name, size, mtime, SHA-256). A changed file gets a new id.
11. **Title/keywords:** no side file in this version; the PFH carries the user file name (0x26) only.
12. **Request flood:** more than `pb_tx_req_per_call_h` requests of one call in an hour are reported once per call and
    hour to the security system with the existing kind `flood` (detail `pacsat_req`); no new event kind.
13. **Own call:** the server sends under the port's station call (as TNN under the node call); frames heard with our
    own call as source are ignored by the receiver (section 5).
14. **Files of users (R72 PRIO 110, `pb_user.py`):** a connected user with the right `pacsat_tx` puts a listed file
    of the file area (current folder, own `PRIVAT/`, or a complete upload of the own quarantine) into the out folder
    with `FS PACSAT <file>` (`doc/protokolle/file_transfer_popt.md` 2.2). Conditions, fail-closed: the right
    (explicit_only: given per call in the user DB only, never by a level or `all`), SYS login, the call proven
    (`cli_cmd_share.proven_call`: not `call_unproven`, no remote lock, no login brake), the server on with a port.
    No path is ever taken: the file is compared with a listing and opened without links (`ShareOpener`); the bytes go
    in through `pb_tx.out_add_data`. The name on the air is cleaned (printable ASCII, no `/` `\` or control
    characters, at most 64 characters; replaced, not refused). Limits: `pb_tx_user_max_kb` (and
    `pb_tx_max_size_kb`), `pb_tx_user_per_day` per base call (withdrawing gives nothing back), `pb_tx_user_max_files`
    (at most `pb_tx_max_files` − 1) and `pb_tx_user_total_kb` for all user files together. The book
    `data/ft_pacsat/out_owner.json` says who put which file in; a file without an entry is the sysop's. A broken book
    refuses every put (WARNING) and is never reset. The PFH of a user's file carries the user's base call (from the
    proof, never an input) as **source (0x10)**; PoPT sets every other item. Every put and withdraw writes one log line;
    a put sends the notice `pacsat_user` (text without foreign data). The user lists and withdraws the own files
    (`PACSAT LIST`, `PACSAT DEL`), the file sysop any user file; `pacsat.state` shows `owner` per out file, and
    `pacsat.out_remove` drops the entry too. The station is liable for the content: granting `pacsat_tx` allows sending
    without a check before.

## 4. States

Receiver key: `provisional` → (`refused` | `active`) → `complete` | `dropped`.

| State | Entered | Left |
|---|---|---|
| provisional | first valid piece of an unknown key | PFH valid → rules; timeout / budget → dropped |
| refused | rules refused | after `rx_refused_keep_h` (forgotten) |
| active | rules accepted | interval list full + sums right → complete; keep days / budget → dropped |
| complete | moved to quarantine | after `pb_part_keep_days` forgotten (until then a later rotation of the same key is ignored, counted) |
| dropped | timeout, budget, too many holes, 3 invalid PFHs | at once: the key is forgotten (`state` gives none); a later frame of it starts a new provisional key (PB-SPEC-5) |

Request planner per key: `idle` → `waiting` (random delay) → `sent` | `cancelled` → `idle` (after the gap).
Server file: `queued` → `rotating` → `removed` (file deleted, changed or disabled by the sysop).

### 4.1 Stage 4 (GUI, CLI) – content, not layout

S2 facade `core/ui_port`, registered `local_only=True`, no network release and no CLI command in this version
(since R69 a remote admin reaches `local_only` admin names unless `net_admin` lists them, see below):
* queries/snapshots: received files (quarantine, per source call), keys in progress with their state and holes, heard
  servers with their directory (from the PFHs of the file frames and the 0xBD frames), the server's rotation with
  air time used, counters;
* commands (admin): delete a received file, forget a key, add a file to / remove it from the out folder (copy, never
  a link), request holes of one key now (still under the limits of 3.5.3 and the channel rules of 3.5.4).
Built in `ax25/ax25_ft/pacsat/pb_ui_port.py`: snapshot `pacsat.state` (operator; switches, keys,
received, servers with the directory heard in 0xBD frames – memory only, at most 32 servers × 64 files –, out folder,
rotation, air time per port, counters); commands (admin) `pacsat.forget(entry_id)`, `pacsat.delete_received(call,
name)`, `pacsat.request_now(entry_id)` (no idle wait or random delay; gap, hourly limit and channel rules stay),
`pacsat.out_remove(name)`. The snapshot also carries `paths` (`in_dir`, `out_dir`) and `max_size_kb` for the GUI.
GUI (user decision N182): tab "PACSAT" of the FT manager (`gui/ft/ft_pacsat_tab.py`, view model
`gui/ft/ft_pacsat_view.py`), only over this facade; `gui.ft.guiFT_Manager.open_pacsat(gui_root, entry=None)`
opens it and selects a key or a call (double click in the monitor, DEV-GUI). Since R69 `local_only` admin commands are open to a remote admin unless
`core/ui_port/net_admin.py` lists them (DEV-Core): `pacsat.out_add(path)` (copy, `O_EXCL`, never a link, size ≤
`pb_tx_max_size`; `pb_tx.out_add`) is registered only together with its `REMOTE_SYSTEM` entry, proposed for
`pacsat.delete_received` as well (files on the core machine).
Failure texts are keys: `pb_not_running`, `pb_no_key`, `pb_no_file`, `pb_req_off`, `pb_req_gap`, `pb_req_port_off`,
`pb_req_no_holes`, `pb_req_no_link`, `pb_out_link`, `pb_out_missing`, `pb_out_not_regular`, `pb_out_too_large`.
The window layout (tab or own window) is decided by the user before it is built.

## 5. Errors, edge cases, limits

| Case | Behaviour |
|---|---|
| CRC wrong / swapped | drop, counters `crc_bad` / `crc_swapped` [PB-14] |
| VV ≠ 0, bit 4 = 1 on QST-1, block mode, bit-granular length | drop, counter [PB-3] [PB-5] [PB-6] |
| offset + n > 2^24 | drop [PB-7] |
| PFH invalid / header checksum wrong | PFH bytes collected again [PB-13]; after 3 invalid PFHs of one key it is dropped |
| body checksum or SHA-256 wrong | body pieces dropped, key stays active [PB-19] |
| bytes beyond file size | ignored [PB-20] |
| same file_id, different PFH (server reused the id) | new PFH with a different size or create time → old key dropped, new key provisional |
| more than 4096 holes | key dropped |
| store budget / disk < 5 % free | refuse new keys, drop least recently heard |
| request frames from others | evaluated only for NAK suppression (3.5) and, with the server on, as requests |
| frames of our own call (echo over a digipeater, second port) | ignored |

Limits (defaults, all settable within a range): `pfh_max` 1024 B; `pb_rx_max_size` 2 MiB (max 16 MiB − 1);
`pb_store_budget` 50 MiB; `rx_unknown_budget` 1 MiB; `pb_rx_max_active` 32; `pb_max_intervals` 4096;
`pb_part_keep_days` 3; request ≤ 32 pairs, ≤ 6 per hour and port, ≥ 300 s per key.

## 6. Security

6.1 **No execution, no unpacking.** [PB-23]. Compressed bodies (0x19 ≠ 0, file type 0x0A) are stored as received;
PoPT shows the compression type. This removes decompression bombs (plan R-S5) from this protocol.

6.2 **Quarantine and names.** Only below `data/ft_pacsat/in/<call>/`; names sanitised like every received name; the
PFH's 8.3 name, user file name and title are data, never a path.

6.3 **Quotas and sizes.** Section 5 limits; the parser never reads beyond received bytes or `pfh_max`; part files are
sparse and count with their logical size against the budget.

6.4 **Spoofing.** The source of a broadcast is the AX.25 source address and cannot be proven. The list shows it as
"heard from", never as "trusted". The checksums and SHA-256 detect broken pieces, not a malicious server.

6.5 **Load.** Memory never grows with fake calls (a UI source call is not proven): the server remembers at most 1024
requesting calls (silent for an hour: forgotten, else the longest silent first), queues at most 256 hole ranges per
port (more: dropped, `req_holes_dropped`) and 512 served ranges per file; the request planner remembers at most 256
heard sources. The flood report carries `call_unproven=True`: a hint for the sysop, never a reason for a call ban.
`pacsat.out_add` refuses any source inside PoPT's data folder, as given or resolved (`pb_out_data_dir`: user DB,
config and keys never go on the air). Requests are rate-limited on both sides (3.5, 3.6); a flood of requests is a security event; a flood of
fake pieces is bounded by the provisional budget and the hole limit.

6.6 **Radio rules.** No encryption, no hidden content: compression only with published methods (paper, appendix
B.2). The sending station is identified by the AX.25 source address of every frame. Only amateur-radio-related
content (note in the send dialog, stage 4). In CB operation the port's "radio service" setting applies; the protocol
is the same.

6.7 **Off by default.** Receiving, monitor decoding, requests and the server each have their own switch, all off;
requests and the server additionally need the port in their own port list.

## 7. Versions and backward compatibility

Version 0 of the PACSAT Broadcast Protocol only (VV = 0). Frames with another version are dropped [PB-3]. PoPT's
additions are invisible on the wire for foreign stations: item 0x8050 is a user-defined PFH item, the NAK suppression
and all limits are behaviour, not format. A PoPT without this feature ignores PID 0xBB/0xBD frames as before (they
are UI frames with an unknown PID).

## 8. Compatibility (TNN, PACSAT ground programs, FBB, BPQ)

| Part | Must match TNN/PACSAT | PoPT-own |
|---|---|---|
| PID 0xBB, destination QST-1, frame header, 24-bit offset, CRC-16/XMODEM | yes | – |
| PFH syntax, mandatory/extended/optional items, sums | yes | item 0x8050 (skipped by others) |
| Request frame (flags, file_id, block size, hole list) | yes | when and how often PoPT asks (3.5) |
| Directory frames 0xBD | yes, once O2 is known | – |
| Acceptance rules, store, quarantine | – | yes |
| Server rotation, channel-free, air-time cap, request limits | wire as above | yes |

* **TNN 1.79** (handbook, Anhang E): server only, fed by DieBox-compatible S&F with mail; sends "DIR entry before the
  file", RLI message format with optional and extended header; parameters Timer/Frames/MaxMail per node; the server
  call set with `PAC C` is "never sent on the air" (open point O3: from which call TNN broadcasts and whether it takes
  requests).
* **PACSAT ground programs** (PB, WiSP): receive and request; a PoPT server is meant to be usable by them unchanged.
* **SP (DigiCom)**, release notes: receives a "subset" of PACSAT broadcasts used by a few German BBS and stores files
  by topic; uses the user file name item if present.
* **FBB, BPQ:** no PACSAT broadcast known in their documentation; not affected.

Interop status: **loopback only** until DEV-TestBBS has captures from TEST02/03 (plan R-B4).

## 9. Open points, answered by a capture

O1–O6 were answered by a capture of a TNN PACSAT server in the testnet (DEV-TestBBS, 24.12.2026, KISS port of its
own, nothing on the live net; report TESTBBS>KOORDINATION-120): 1304 file frames and 265 directory frames of two files
(289 and 1920 bytes), plus 8 requests of a test station. Replay excerpt (the 23 different frames and the order of all
1577 heard, node call renamed MD3TNN in the AX.25 header only): `tests/replay_pacsat_tnn_excerpt.json.gz`, used by
`tests/test_ft_pacsat.py` (TestTnnCapture). PoPT's stage 1 receiver puts both files together unchanged.

| # | Question | Answer (TNN) | Consequence |
|---|---|---|---|
| O1 | Bit of the E flag (5, 6 or 7) | flags are 0x02 in every file frame, the last one too: TNN never sets E | the bit stays unknown; receiver ignores bits 5–7 [PB-4]; PoPT never sets E |
| O2 | Layout of the 0xBD directory frames | see 2.6: header 17 bytes, then the PFH without its end item, CRC; 0x20 always, 0x40 = newest | monitor describes them [PB-17]; directory requests stay open (not answered) |
| O3 | Call TNN broadcasts from; requests | sent under the **node call** to QST-1, not under the PAC server call; requests (0xBB and 0xBD, to the node call and to the server call, with and without CRC) got no answer, the rotation did not change | key = node call; stage 2 must not expect an answer from TNN (3.5.6); `pb_req_dest` kept for other servers |
| O4 | Block mode (O = 0) | never, O = 1 in every frame | [PB-5] unchanged |
| O5 | Byte order of the CRC | CRC-16/XMODEM over flags … last data byte, high byte first, in all 1569 frames | 2.4 confirmed; `crc_swapped` stays as a counter |
| O6 | Status frames | none; the node sent to QST-1 only | not used, not sent |

Further data of the capture: 244 bytes of data per file frame (header 9 bytes, CRC 2; the last frame shorter), file
type 0, the PFH with the extended items 0x10–0x18, BID (0x21), title (0x22) and the server's path as user file name
(0x26: PoPT keeps only the last element), a frame every ~2 s per burst, the directory entry of a file in step with its
file frames. Still open, not needed for stage 1: the position of E, the layout of directory requests.

### 9.1 R70 run (stages 1–3 against TNN)

A second run in the testnet (DEV-TestBBS, 27.12.2026, report pacsat_r70, own KISS port, nothing on the live net):
TNN node and two PoPT test copies (MD9PRX: receiver, requests, server; MD9PRY: receiver). Replay excerpt (29
different frames, the order of all 2898, with the AX.25 command/response and poll bits, node call renamed MD3TNN):
`tests/replay_pacsat_r70_excerpt.json.gz`, used by `tests/test_ft_pacsat_r70_capture.py`.

* Stage 1: the TNN file (3603 bytes; TNN turns CR into CRLF and appends ^Z) complete, SHA-256 as stored by TNN.
* Stage 2: hole request CC = 2 to the node call, `block_size` 147 = PACLEN 160 of the test port − 13 (3.5, item 5).
* Stage 3: PoPT's file collected by the second copy with the same SHA-256; 9.6 % air time in 600 s (cap 10 %).
* TNN's 0xBB/0xBD frames are AX.25 commands with P set; PoPT's were responses → [PB-29] since R71.

## 10. Test rules for DEV-Testwache

The protocol tests are written independently from this document. Each [PB-n] above is a rule; the vectors of 2.7 are
exact. Minimum set:

1. CRC: check value 0x31C3; frames 0 and 1 of 2.7 give register 0; one flipped bit → drop; swapped CRC → drop and
   `crc_swapped` [PB-14].
2. Header: VV ≠ 0, bit 4 set, block mode, bit-granular length, offset overflow → drop [PB-3]–[PB-7]; bits 5–7 set →
   accepted [PB-4].
3. Envelope: PID 0xBB to `QST-1` = broadcast, to another call = request, I frame = ignored [PB-1] [PB-2]. PoPT's own
   requests and broadcasts are AX.25 commands without the poll bit; C/R and P of heard frames change nothing [PB-29].
4. PFH: the 2.7 header parses to the values given; each mandatory item missing, doubled, out of order or with a wrong
   length → invalid; item running past the end → invalid without reading beyond; unknown items skipped; header
   checksum wrong → PFH collected again [PB-9]–[PB-13].
5. Store: frames in random order, duplicates and overlaps give the exact file; bytes beyond the size ignored; body
   checksum wrong → body collected again; sparse part file [PB-18]–[PB-20] [PB-22].
6. Rules: each rule of 3.2 refuses on its own; refused keys are forgotten after their time.
7. Nothing is sent with only the receiver on [PB-21]; nothing executed or unpacked [PB-23].
8. Requests (stage 2): suppression by a covering foreign request and by new pieces; gap and hourly limit; hole list
   cut to PACLEN; never start/stop [PB-24] [PB-25].
9. Server (stage 3): quiet time, burst size, pause, air-time cap; hole requests served first; stop from a listener
   ignored; request flood limited [PB-26] [PB-27]; directory frames as 2.6, none with `pb_tx_dir` off, none for an
   entry that does not fit [PB-28]; nothing outside `pb_tx_hours`.

Contract names for the adapter (`tests/pacsat_spec_adapter.py` BINDINGS), stage 1:
`crc16`, `decode_broadcast`, `encode_broadcast`, `classify`, `decode_request`, `encode_request` in `pb_frame`;
`pfh_fields` in `pfh` (contract `parse_pfh`: None or a dict, `header_sum_ok` a flag, name/ext raw bytes);
`config_defaults`, `make_receiver` in `pb_rx`. Stage 2: `requests` = `pb_req.RequestPlanner` (the gate; the request
tests use `make_receiver` with `pb_req_*` keys, the receiver drives the planner). Stage 3: `make_server` =
`pb_tx.make_server`. In the contract the quiet time of a
port is measured from the frames fed (any PID, not of our own call).

### 10.1 Entry points for FS PACSAT (3.6 point 14, R72 PRIO 110)

Signatures only (TESTWACHE>FILETRANSFER-20); all paths can be put into a temp folder.

**Folders (patch the module constants):** `pb_tx.ROOT` (PACSAT root; out folder `<ROOT>/out`, book
`<ROOT>/out_owner.json`), `share_upload.UPLOAD_ROOT` (quarantine; a complete upload is `<UPLOAD_ROOT>/<BASECALL>/<name>`,
an incomplete one `<name>.popt-part`, never listed), `share_private.PRIVATE_ROOT` (`<PRIVATE_ROOT>/<BASECALL>/<name>`).
The file area is a `share_area.ShareArea(<folder>)`, given to `cli_cmd_share.CliCmdShare(cli, area=...)`.

**CLI (as a user):** `CliCmdShare(cli, area)`; `cli.parameter = [b'PACSAT', b'<file>']` then `cmd_fs()` returns the
answer text (one command, "FS PACSAT <file>"). Mode: `cmd_fs()` without parameters enters FS; then
`cli.raw_input = b'PACSAT <file>\r'` and `share_state()` runs one line of the prompt `FS:/>` (no `FS` before it).
`//<cmd>` leaves the line to the normal CLI. The fake `cli` needs: `_BaycomAuth_srv.is_auth` (True = SYS login),
`call_unproven()` (False = proven), `rights_manager.is_cli_right(call, right, is_auth)` (True only for
`'pacsat_tx'`; `'file_sysop'` for DEL of other users' entries), the connection's `to_call_str` (the call, SSID
allowed; the book uses the base call). Login brake: `cli.cli_main.BaycomLoginServer.login_braked(call)` (anything but
False refuses), remote lock: `UserDB.rights_manager.remote_control_locked()`. The FT config comes from
`tests/ft_loopback.ft_env(dl_dir, **cfg)` (needs `share_enabled`, `pb_tx_enabled`, `pb_tx_ports`; PRIVAT/ also
`share_private_enabled`, UPL/ `share_upload_enabled`). The existing fakes: `tests/test_ft_share.FakeCli`,
`tests/test_ft_upload.Auth`.

Sub commands: `PACSAT <file>` (current folder), `PACSAT PRIVAT/<file>`, `PACSAT UPL/<file>`, `PACSAT` / `PACSAT LIST`,
`PACSAT DEL <name>`. Answers (English, lines start with ` # `): refused without right or proof
`PACSAT: only with the right pacsat_tx after the login (SYS)`; server off `PACSAT broadcast is not enabled`;
`No such file`; `File too large (limit N KB)`; ok `In the PACSAT broadcast as <name> (withdraw: PACSAT DEL <name>)`;
`Withdrawn`; `No broadcasts of yours`; list header `Your PACSAT broadcasts:`.

**`ax25/ax25_ft/pacsat/pb_user.py`:**
`put(call, name, data: bytes, cfg: dict, origin='', root=None, now=None) -> (ok, text)` - text is the cleaned name on
success, else one of `File is empty`, `File too large (limit N KB)`, `Limit per day reached, try again tomorrow`,
`Too many broadcasts of users, try again later`, `Broadcast space of users full, try again later`,
`PACSAT list not readable, ask the sysop` (broken book), `File cannot be stored`.
`withdraw(call, name, sysop=False, root=None, now=None) -> (ok, text)` - `(True, '')` or `No such broadcast`
(also for a sysop file or another user's entry without `sysop`). `files_of(call, root=None) -> [{name, size, time}]`,
`owners(root=None) -> {name: call}`, `owner_of(name, root=None) -> call or ''`, `clean_name(name) -> str`,
exception `BookBroken`. `call` is the base call (the CLI passes the proven one).

**Reading the result:** `pb_tx.out_files(root) -> [{name, size, time}]`; the book is JSON
`{"files": {name: {call, time, size, from}}, "days": {"YYYY-MM-DD": {call: n}}}`. PFH: the server builds it with
`pfh.build_pfh(data, file_number=.., name=.., ext=.., extra_items=PacsatServer._source(name))`; `_source` gives
`((pfh.ID_SOURCE, b'<CALL>'),)` for a user file and `()` for a sysop file; `pfh.parse_pfh(raw)[0].source` is the call.
Security audit: `core.security.get_security().audit('ft', 'pacsat_put' | 'pacsat_withdraw', call=.., **detail)`.

**Limits (cfg keys in `ft_cfg`, defaults):** `pb_tx_user_max_kb` 256 (KB per file; also capped by
`pb_tx_max_size_kb`), `pb_tx_user_per_day` 3 (per base call and day), `pb_tx_user_max_files` 4 (user files together,
at most `pb_tx_max_files` − 1), `pb_tx_user_total_kb` 1024 (KB of all user files together).

## 11. Configuration (all off)

The receiver works with the names below, sizes in **bytes** (`pb_rx.RX_DEFAULTS`, `pb_rx.config_defaults()`; the
Testwache adapter passes them directly). PoPT stores the user-settable ones in the FT section `ft_cfg` (cfg/ft_cfg.py,
schema cfg/schema/ft.py group `ft.pacsat`, owner DEV-FileTransfer; no new section) and converts them
(`pb_rx.effective_cfg`): `pb_rx_max_size_kb` → `pb_rx_max_size` (× 1024), `pb_store_budget_mb` → `pb_store_budget`
(× 2^20); the others have the same name.
Where they are set (R72): the three switches with their ports on the settings page "File transfer"; every other
ft_cfg value of this section in the file transfer manager, tab PACSAT, area "Limits" (own server, requests and
channel, receive); only `pb_tx_pfh_every` and `pb_tx_hole_gap_s` are config-file only (protocol tuning,
gui/settings/ft_model.CONFIG_ONLY gives the reasons).

Stage 1: `pb_rx_enabled` (off), `pb_monitor` (off), `pb_rx_ports` ([]), `pb_rx_allow_calls` ([]), `pb_rx_deny_calls`
([]), `pb_rx_max_size` (2 MiB, at most 16 MiB − 1), `pb_rx_deny_types` ([6, 7]), `pb_rx_max_active` (32),
`pb_store_budget` (50 MiB), `pb_part_keep_days` (3); not in ft_cfg (internal limits, settable only for tests):
`rx_unknown_budget` (1 MiB), `rx_unknown_max_keys` (64), `rx_unknown_max_per_call` (8), `rx_unknown_keep_min` (60),
`rx_refused_keep_h` (24), `pfh_max` (1024),
`pb_max_intervals` (4096); fixed: 3 invalid headers per key, at least 5 % free disk. Stage 2, in ft_cfg:
`pb_req_enabled` (off), `pb_req_ports` ([]), `pb_req_max_per_hour` (6, 1–30), `pb_req_min_gap_s` (300, 60–3600),
`pb_quiet_s` (5, 1–120), `pb_req_dest` ([] – ft_cfg stores entries `SERVER=DEST`, the receiver gets a dict); internal
(tests only): `pb_req_idle_s` (120), `pb_req_delay_min`/`max` (10/60), `pb_req_min_hole` (32),
`pb_req_server_seen_min` (10). Counters of stage 2: `req_sent`, `req_refused` (the port did not take the frame; the
gap applies), `req_suppressed`, `req_cancel_piece`, `req_hour_limit`. Stage 3, in ft_cfg (sizes in KiB: `pb_tx_max_size_kb` → `pb_tx_max_size`): `pb_tx_enabled` (off), `pb_tx_ports` ([]), `pb_tx_max_size` (2 MiB), `pb_tx_pfh_every` (32),
`pb_quiet_s` (5), `pb_tx_airtime_pct` (20), `pb_tx_hole_gap_s` (60), `pb_tx_req_per_call_h` (12), `pb_tx_path` (''), `pb_tx_dir` (off),
`pb_tx_hours` (''), `pb_tx_max_files` (16, 1–64); ranges: `pb_tx_pfh_every` 4–256, `pb_tx_airtime_pct` 1–50,
`pb_tx_hole_gap_s` 10–3600, `pb_tx_req_per_call_h` 1–120, `pb_tx_path` at most 2 calls. Counters of stage 3:
`tx_frames`, `tx_dir`, `tx_airtime`, `tx_no_baud`, `tx_refused`, `tx_not_regular`, `tx_too_large`, `dir_too_big`,
`req_holes`, `req_start`, `req_stop_ignored`, `req_unknown`, `req_flood`, `req_bad`, `req_outside_window`, `dir_req`.
The flood report goes to `get_security().report('pacsat', '', 'flood', port_id, call=…, detail='pacsat_req', call_unproven=True)`;
the contract server of the tests (`make_server`) collects the same reports as `server.reports` = `[(call, port, detail)]`.
Requests and the server need their switch **and** the port in their own
port list; a port without a known baud rate (`parm_baud`) never broadcasts.
