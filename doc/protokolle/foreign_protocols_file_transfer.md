# Foreign protocols: file transfer (AutoBIN, YAPP, DIDADIT)

| | |
|---|---|
| Status | compatibility notes (foreign protocols) – draft, content DEV-FileTransfer (FILETRANSFER>DOKU-2, FILETRANSFER>DOKU-6), text DEV-Doku; reviewed by DEV-FileTransfer (FILETRANSFER>DOKU-3) |
| Version | AutoBIN (#BIN#, SP extension 1994), YAPP 1.1 + TPK/FBB extensions, DIDADIT v0.91 – document 2026-12-22 (R39 `f9087a03`; WinSTOP points `feature/ft-winstop` 06062234) |
| Owner | DEV-FileTransfer |
| Code | `ax25/ax25_ft/ft_bin.py` (#BIN# header/answer), `ax25/ax25_ft/ft_yapp.py` (`YappEngine`), `ax25/ax25_ft/ft_didadit.py` (`DidaditEngine`), `ax25/ax25_ft/ax25FileTransfer.py` (`DefaultMODE`, `YappMODE`, `DidaditMODE`), `ax25/ax25_ft/ft_resume.py`; WinSTOP (`feature/ft-winstop` 06062234): `ax25/ax25_ft/ft_compress.py`, `cfg/ft_cfg.py` `didadit_link_cfg()` |
| Layer | AX.25 L7 (I frames, PID 0xF0) on an existing connection |
| Tests | `tests/test_ft_bin.py`, `tests/test_ft_rx_header.py`, `tests/test_ft_streaming.py`, `tests/test_ft_yapp.py`, `tests/test_ft_yapp_ri.py`, `tests/test_ft_didadit.py`; WinSTOP: `tests/test_ft_winstop.py` (`feature/ft-winstop` 06062234) |

This is the file transfer part of the foreign protocols (category C; the list of all protocols and their specs is
`doc/protokolle/INDEX.md`). PoPT-own additions (share area `FS`, YAPP RI server, success line,
delayed answer, resume rule) are in `file_transfer_popt.md`; the flag `D` is in `cli_station_ident_login.md`.

> **No real interop captures yet.** All three protocols are built from their specifications (DIDADIT: gaps
> decided from the OpenBCM code) and tested only in loopback PoPT↔PoPT, including abort in every state,
> resume, loss and duplication. Captures against FBB, BPQ, TNN, OpenBCM or LinKT are missing
> (planned). Every "compatible" for FBB, OpenBCM, LinKT and BPQ below means
> **"per specification, not measured"**.

## Kurzfassung (Deutsch)

PoPT überträgt Dateien mit drei fremden Protokollen: AutoBIN (#BIN#, versteht fast jede Station), YAPP (mit
den Erweiterungen von TPK/FBB und YappC) und DIDADIT v0.91 (Blöcke mit Wiederholung und Kompression, Auswahl
über das Flag `D` der PoPT-Kennung). PoPT folgt den Spezifikationen; die Abweichungen (DIDADIT-Blockgröße 2048,
strenges Lesen des #BIN#-Kopfs, Erfolgszeile nur außerhalb von BBS/Knoten, verzögerte Antwort bei Rückfrage)
stehen in Abschnitt 3. Gegen LinFBB 7.0.15 im Testnetz gemessen (r42): YAPP hoch und runter (YU/YD) sowie
AutoBIN hoch (BPUT im FBBDOS); vor den #BIN#-Kopf setzt PoPT dafür nur dann ein CR, wenn die eigene letzte Zeile
noch offen ist. AutoBIN runter (BGET): Den Dateinamen nimmt PoPT aus der FBB-Zeile „Ready to send …“. Die FBB
ignoriert ein `#ABORT#` und sendet den Rest trotzdem; nach eigenem Abbruch verwirft PoPT diesen Rest
(`bin_abort_drain_s`). Gegentests mit OpenBCM, LinKT und BPQ fehlen, dort heißt „kompatibel“ nur „nach Spezifikation,
nicht gemessen“. Einstellungen: Zeitgeber und Kompression in `ft_cfg` (Abschnitte 1–3).

WinSTOP-Punkte (`feature/ft-winstop` 06062234): DIDADIT setzt einen AutoBIN-Rest
derselben Station fort (OFFSET/PARTMD5, 512 Bytes zurück, ohne Kompression); YAPP setzt nur dieselbe Datei
fort, sonst CN `resume: other file`; DIDADIT-Blockgröße und Zeitlimit je Funk/IP (2048/4096, 120/60 s), der
Empfänger nimmt das Minimum (Verhaltensänderung); Kompression `COMPRESS=Typ,Länge…`, nur gzip bestätigt und
ab Werk an, LZH und LZMA offen und ab Werk aus.

## 1. AutoBIN / #BIN# (SP extension 1994)

| | |
|---|---|
| Code | `ax25/ax25_ft/ft_bin.py` (header/answer, `build_bin_header`, `is_chat_frame`), `ax25FileTransfer.py` (`DefaultMODE`, AutoBin/Bin) |
| Source | #BIN# protocol, SP extension 1994 |
| Tests | `tests/test_ft_bin.py`, `tests/test_ft_rx_header.py`, `tests/test_ft_streaming.py` |

Frames (own words):

- Header from the sender: CR, `#BIN#`, the length, then optional fields: `#|<crc>`, `#$<dosdate>` with an
  optional `?` (resume offer), `#<name>`; CR at the end.

  ```
  header = CR "#BIN#" len ["#|" crc] ["#$" dosdate ["?"]] ["#" name] CR
  ```

  PoPT always sends `#BIN#<len>#|<crc>#$<8 hex>[?]#<name>` (`build_bin_header`). CRC decimal
  (16 bit, `fnc.crc_fnc.get_crc`), date = DOS ftime as 8 hex digits. The leading CR goes only where our last
  text on the link left the line open, or where PoPT does not know it (links the peer set up)
  (`DefaultMODE.header_lead`): a BBS that waits for the header takes an empty line as input. FBB (`BPUT`)
  then leaves the upload and reads the header as a command (live test r42).
- FBB as sender (`BGET`, live r42) sends only `#BIN#<len>`; the name is in the line right before it:
  `Ready to send <name> with AUTOBIN protocol.`. PoPT takes the name from that line, made safe like any peer
  name (`name_from_ready_line`, `sanitize_filename`: base name only, never replaces a file); without it
  `ft_<time>.dat`.
- FBB as sender ignores the receiver's `#ABORT#` (live r42): it sends the rest of the file, then `BIN-TX OK`, and
  reads `#ABORT#` as a command (`*** Error : [#ABORT#] is not a valid command.`). After its own abort PoPT discards
  at most the announced rest (ft_cfg `bin_abort_drain_s`, default 15 s without data or `BIN-TX OK` ends it), with
  no header detection meanwhile, and shows one note with the number of bytes in the QSO.
- FBB `BGET` cannot resume: it starts sending right after `#BIN#<len>` without waiting for an answer, so there is
  no `#OK#…#$<n>` exchange; after an abort the next `BGET` starts at 0 (live r42: abort at 41 %, then the full
  100 000 bytes with 10 % loss, identical). The `.popt-part` of the aborted run stays in the download folder.
- FBB as receiver (`BPUT`, live r42) ignores the sender's `#ABORT#` as well: it waits for the rest of the announced
  length and takes everything typed afterwards as file data; only a disconnect ends it (the partial file is
  dropped). After its own abort PoPT shows one QSO note with the bytes not sent and this advice.
- Answer from the receiver: `#OK#`, `#OK#<name>`, `#OK#<name>#$<n>#<crc>` (resume), `#NO#<reason>`.
- Abort, both sides: `<CR>#ABORT#<CR>` as a frame of its own.
- Chat while sending: frames that start with `SP\-` and end with CR are text (at most 80 characters). PoPT sends
  a chat frame alone (file data waits). Evaluated only while a #BIN# reception is running.

Timer: `activity_timeout_s` 600 s (0–86400; 0 = never) without progress → abort.

PoPT deviations and notes:

- Strict reading: broken optional fields → no transfer (better QSO text than a wrongly read file).
- Risk: a data frame that by chance starts with `SP\-` and ends with CR is read as text and is missing in
  the file; the CRC reports the damage (`ft_bin.is_chat_frame`).
- Optional success line `BIN-TX OK #<crc>` after the transfer: not part of #BIN#, see `file_transfer_popt.md`
  2.3 (`bin_tx_ok_line`, default `auto`: not to BBS/nodes).
- Resume and delayed answer while the operator decides: `file_transfer_popt.md` 3.2, 3.3.

AutoBIN rest continued by DIDADIT (WinSTOP behaviour, `feature/ft-winstop` 06062234). No new
frame; only the rule when PoPT continues:

- An AutoBIN reception aborts. The sender had offered resume (`#$<dosdate>?`). The rest stays in the resume
  store.
- The same station (base call of the L2 connection) then sends the same file by DIDADIT: same name and same
  size (`SIZE`). PoPT takes over the rest. Date and CRC of the `#BIN#` header do not count.
- PoPT drops the last `didadit_resume_back` bytes and asks for them again: 512 (0–65536). Foreign text may stand
  at the end of the AutoBIN rest, e.g. `*** reconnected to MD3NOD`.
- START carries `OFFSET=<n>` and `PARTMD5=<md5 of the first n bytes>`. The sender checks PARTMD5. On mismatch it
  sends from 0 and the receiver overwrites. The MD5 of the whole file at the end still guards the result.
- If the sender offers compression in this case, PoPT answers without `COMPRESS=`. The rest is uncompressed.
- Without `?` from the AutoBIN sender the rest stays as `<name>.popt-part` in the receive folder, without a
  station, and is never taken over.
- Code: `ft_resume.py` (`foreign_fragment()`, `ResumableRxFile.adopt()`, `ADOPT_PROTOS = ('AutoBin', 'Bin')`),
  `ax25FileTransfer.py` (`DidaditMODE.rx_open`), `ft_didadit.py` (`DidaditEngine.drop_compression()`). Test:
  `tests/test_ft_winstop.py` (`TestAutobinToDidadit`).

## 2. YAPP (1.1 + TPK/FBB extensions)

| | |
|---|---|
| Code | `ax25/ax25_ft/ft_yapp.py` (`YappEngine`), `ax25FileTransfer.py` (`YappMODE`) |
| Source | YAPP specification 1.1 |
| Tests | `tests/test_ft_yapp.py`, `tests/test_ft_yapp_ri.py` |

Frames (own words), packet types as in the specification:

| Packet | Bytes | Meaning |
|---|---|---|
| SI | `05 01` | send init |
| RI | `05 02 <len> <filespec>` | receive init (server request, see `file_transfer_popt.md` 2.2) |
| HD | `01 <len> …` | header |
| DT | `02 <len> …` | data |
| EF | `03 01` | end of file |
| ET | `04 01` | end of transmission |
| RR, RF, AF, AT, CA, RT | `06 xx` | acknowledgements: RR receive ready, RF ready for file, AF ack EOF, AT ack EOT, CA cancel ack, RT receive TPK/YappC |
| NR, CN | with reason text | NR not ready / CN cancel |

- Extended header: `name NUL size NUL <date 4 hex><time 4 hex> NUL`.
- YappC: the receiver answers RT to an extended header when `yappc` is on (default); then an 8-bit checksum
  follows each DT packet.
- RE (resume): −256 bytes (as FBB, `RESUME_BACK`), only with the extended header. Key: station, name, size,
  date.
- Same file only (WinSTOP note, `feature/ft-winstop` 06062234): PoPT compares the 256 bytes
  that come again with the dropped end of the rest. On a difference PoPT sends CN with the reason
  `resume: other file` (`REASON_OTHER_FILE`) and deletes the rest (`.popt-part` and `.json`). The next try of
  the same file starts without RE, at 0. Before, another file with the same name, size and date was appended.
  Code: `ft_resume.py` (`ResumableRxFile.write`, `_verify`). Test: `tests/test_ft_winstop.py`
  (`TestYappResumeSameFile`).

Timers:

| Case | Value | Key |
|---|---|---|
| Tc | 120 s (0–3600, 0 = never) | `yapp_timeout_s` |
| SI repeats | 2 | – |
| wait for CA after own CN | at most 30 s | – |

PoPT notes: PoPT before S3 sent the placeholder `4E4E4E4E` as date; new code recognises it (`OLD_POPT_DATE`) and
treats it as "no date, no YappC". While the operator decides, PoPT does not answer HD (state `RA`).

## 3. DIDADIT v0.91

| | |
|---|---|
| Code | `ax25/ax25_ft/ft_didadit.py` (`DidaditEngine`), `ax25FileTransfer.py` (`DidaditMODE`) |
| Source | DIDADIT specification v0.91; gaps decided from the behaviour of OpenBCM |
| Tests | `tests/test_ft_didadit.py` |

Frames (own words):

- Start: sender `<CR>#DIDADIT#<CR>`; receiver `<CR>#OK#<CR>`, then START, or `<CR>#ABORT#<CR>`.
- Blocks are stuffed like KISS: FEND `0xC0`, FESC `0xDB`, TFEND `0xDC`, TFESC `0xDD`.
- Little endian; CRC (as AutoBIN) over TYPE + MD5 + DATA; MD5 in blocks binary (16 bytes, whole file).

| Type | Name | Type | Name |
|---|---|---|---|
| 1 | INFO | 7 | FIN-ACK |
| 2 | START | 9 | ECHO-REQUEST |
| 3 | ERR | 10 | ECHO-REPLY |
| 4 | DATA | 11 | ABORT |
| 5 | FIN | 12 | CHAT |
| 6 | REQ | | |

Limits and timers:

| Case | Value | Key |
|---|---|---|
| block size | PoPT 2048 (OpenBCM 4096; max. 8192); about 17 s per block at 1200 Bd | – |
| repeat of the expected block | 5 times, then abort | – |
| REQ/FIN rounds | at most 20 | – |
| ranges per REQ | at most 64 | – |
| gaps | at most 512, else ERR 104 | – |
| timeout | 120 s (0–3600, 0 = never) | `didadit_timeout_s` |
| compression | gzip via `COMPRESS=`, on | `didadit_compress` |

Block size and timeout per port kind (`feature/ft-winstop` 06062234; replaces the rows
"block size" and "timeout" above):

| Case | Radio | IP | Keys |
|---|---|---|---|
| own block size | 2048 (64–8192) | 4096 (64–8192) | `didadit_blocksize`, `didadit_blocksize_ip` |
| timeout | 120 s (0–3600, 0 = never) | 60 s (0–3600, 0 = never) | `didadit_timeout_s`, `didadit_timeout_ip_s` |

- Radio or IP comes from the port setting "Port counts as" (`parm_port_kind`, `cfg/port_kind.py`). With `auto`
  the port type decides. Radio: KISS serial/TCP, 6PACK, kernel AX.25, AGWPE, Meshtastic, MeshCore. IP: all
  others, e.g. AXIP, Telnet, TNC emulator, internal.
- Sender: `BLOCKSIZE=` in INFO is its own block size.
- Receiver: `BLOCKSIZE=` in START is the minimum of the sender's offer and its own block size.
  **Behaviour change:** before, PoPT as receiver took up to 8192.
- Code: `cfg/ft_cfg.py` (`didadit_link_cfg`), `ax25FileTransfer.py` (`DidaditMODE._set_link`), `ft_didadit.py`
  (`set_link`, `own_blocksize`).

Compression (`feature/ft-winstop` 06062234, `ax25/ax25_ft/ft_compress.py`):

- INFO of the sender: `COMPRESS=<type1>,<length1>[,<type2>,<length2>]…`. It names every enabled type that makes
  the file smaller.
- START of the receiver: `COMPRESS=<type>`. PoPT takes the smallest offered type that it knows, has enabled and
  that is smaller than the file.
- Unknown names (e.g. PPMd) are skipped. Case does not count.
- If the receiver asks for a type that was not offered, the sender answers ERR 208 ("Compression type not
  supported") and aborts.

| Type | Format | Status | Default |
|---|---|---|---|
| `gzip` | gzip, level 9, mtime 0 | confirmed (spec 33.6, OpenBCM) | on |
| `LZH` | FBB LZHUF: 4-byte length (little endian) + LZHUF with 2048-byte ring buffer; files up to 512 KiB only | **open**: spec 33.6 names "LZH as in FBB forwarding"; name and bytes of WinSTOP not checked by capture | off |
| `LZMA` | .xz container (stdlib) | **open**: placeholder, WinSTOP name and container unknown | off |
| PPMd | – | not supported (no stdlib) | – |

- Keys: `didadit_compress` (all on/off) and `didadit_compress_types` (list, config only, default `['gzip']`).
- Unpacking of every type is limited to `SIZE` (zip bomb guard). The file is stored only if the MD5 of the
  whole file matches.
- LZH uses `fnc/lzhuf.py`. Its decode limits (claimed length, time) come with `feature/lzhuf-fix` `b7795bb9`
  (in R39); the limits for PRP and FBB are in `prp.md` and `bbs_forward.md`.

PoPT deviations and decisions:

- **FIN = 5, REQ = 6 as OpenBCM/LinKT** (the specification contradicts itself here).
- ABORT is sent **with** MD5 (as OpenBCM); read with or without.
- After our own abort as receiver or after our engine gave up (timeout), the DATA blocks already on the way still
  arrive (L2 buffers of the nodes; live r42 over two TNN ~2.5 KB; on a bad digi link one frame in 20–55 s until
  our ABORT block reaches the peer). PoPT discards them for the rest of the link, not timed: up to the first text
  frame of the peer (no control character but CR/LF/TAB, no FEND), the start of a new transfer (`#BIN#`,
  `#DIDADIT#`, a frame that starts with YAPP SI), a transfer of ours, or the disconnect; then one QSO line with the
  bytes discarded. The transfer itself ends at once (the link keeps the state, `SessionDiscard`).
  `bin_abort_drain_s` 0 turns it off.
- Block size 2048 instead of 4096 (air time). After the WinSTOP branch only on radio ports; IP ports 4096.
- Compression: the sender offers, the receiver chooses; the original file is always stored. In R39 only gzip;
  LZH (FBB LZHUF) not yet → a peer that only knows LZH gets the file uncompressed. Types and choice after the
  WinSTOP branch: see above.
- Resume: `OFFSET` / `PARTMD5` (also reads `PART_MD5`) → `file_transfer_popt.md` 3.3. New (WinSTOP,
  `feature/ft-winstop` 06062234): DIDADIT continues an AutoBIN rest (section 1), without compression.
- Choice via flag `D` → `cli_station_ident_login.md`. Refusal: `#ABORT#` instead of `#OK#` (DIDADIT v0.91,
  chapter 33.4).

## 4. Compatibility table

"per spec" = per specification, **not measured** (no interop captures yet).

| System | AutoBIN | YAPP | DIDADIT | FS / RI |
|---|---|---|---|---|
| FBB | per spec | YappC and RE −256 B per FBB behaviour, per spec | – (FBB does not know it) | RI per spec |
| OpenBCM | per spec (`BGET`/`RPRG`/`BPUT`) | `RYAPP`/`WYAPP` per spec | spec gaps decided from OpenBCM code, per spec | `FS` names after OpenBCM filesurf (PoPT is server, not client) |
| LinKT | – | – | FIN/REQ as LinKT, per spec | – |
| BPQ | not tested | not tested | – | – |
| WinSTOP | – | resume of the same file only | AutoBIN rest by DIDADIT, block size/timeout per radio/IP; compression names not checked by capture, so only gzip is on | – |
| TNN | not affected (node only passes through) | not affected | not affected | – |
| PoPT ↔ PoPT | loopback tested | loopback tested | loopback tested (loss/duplication) | tested |

Deliberate deviations: DIDADIT block size 2048 instead of 4096 (air time; after the WinSTOP branch radio only);
strict reading of the #BIN# header; success line only outside BBS/node connections; the answer is delayed
while the operator decides (`file_transfer_popt.md` 3.2).

## 5. References

- Content: DEV-FileTransfer, internal contribution (section C).
- AutoBIN: #BIN# protocol, SP extension 1994 (named, not copied).
- YAPP: YAPP specification, version 1.1 (named, not copied).
- DIDADIT: DIDADIT specification v0.91, OpenBCM (behaviour only, nothing copied).
- `file_transfer_popt.md` (PoPT-own parts), `cli_station_ident_login.md` (flag `D`).
