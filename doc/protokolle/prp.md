# PoPT Remote Protocol (PRP)

| | |
|---|---|
| Status | draft, content DEV-PRP (PRP>DOKU-1), text DEV-Doku; reviewed by DEV-PRP (PRP>DOKU-2); content additions DEV-PRP (PRP>DOKU-5) |
| Version | no protocol version on the wire; peers are told apart by the PoPT version in the station identification – document 2026-12-22 (code `feature/prp` @ 26c58e29, PoPT 2.127.55; previous state 4a8c2d00, PoPT 2.127.41; code base R65 checked against PoPT 2.127.82, `cfg/constant.py` `VER`) |
| Owner | DEV-PRP |
| Code | `prp/prp_protocol_handler.py` (frame, escaping, dispatch), `prp/prp_dec_fnc.py` (OPT byte), `fnc/crc_fnc.py` (CRC), `prp/prp_rx_processor.py` (receive, resync, ABORT), `prp/prp_tx_buffer.py` (send priority, preemption), `prp/prp_handshake_handler.py`, `prp/prp_auth_handler.py`, `prp/prp_password.py`, `prp/prp_state_manager.py`, `prp/prp_control_handler.py`, `prp/prp_remote.py` (`PRPremote`, one per connection), `prp/prp_cli_stream_handler.py` (OPT 62 CLI-ESC stream), `prp/prp_remote_monitor.py`, `prp/prp_mon_decoder.py`, `prp/prp_log_stream.py`, `prp/prp_admin/*` (PRP-Admin; among others `port_guard.py` access port rollback, `cfg_apply.py`, `prpAdmin_fields.py` remote forms, `prpAdmin_logfetch.py` log download client, `prp_admin_modules/prpAdminMod_log.py`, `prp_admin_modules/prpAdminMod_config.py`), `UserDB/rights_manager.py` (`PRPRightsManager`); PRP over UI `prp/prp_ui/*` (appendices B, C); local S2 facades `prp/prp_ui_port*.py`, `prp/prp_station_view.py`, `prp/prp_mon_ring.py`; carriers `ax25/ax25_l3/ax25Connection.py` (`_prp_rx`), `ax25/ax25_netrom/l4_session.py` (`_init_prp`, `_prp_cron`); L3 transport `prp/prp_l3/*` (appendix, off) |
| Layer | inside the data stream of an existing connection: AX.25 I frames (PID 0xF0) or a NET/ROM L4 circuit; binary frames between normal text; no own PID, no own port. Needs an 8-bit transparent stream: over a Telnet session only with TRANSMIT-BINARY (RFC 856) in both directions (telnet_login.md 2.2); without it PoPT starts no PRP on that session and answers no PRP frame (decision DEV-Plan-Protokoll / DEV-Koordination 2026-12-22, KOORDINATION>PLAN-PROTOKOLL-15/16) |
| Tests | `tests/test_prp_phase1.py`, `tests/test_prp_phase2.py`, `tests/test_prp_options.py`, `tests/test_prp_remote_smoke.py`, `tests/test_prp_rx_resync.py`, `tests/test_prp_rx_budget.py`, `tests/test_prp_login_limits.py`, `tests/test_prp_login_reflection.py`, `tests/test_prp_login_reflection_own.py`, `tests/test_prp_password.py`, `tests/test_prp_close_on_cleanup.py`, `tests/test_prp_remote_monitor_subscription.py`, `tests/test_prp_port_guard.py`, `tests/test_prp_mon_decoder.py`, `tests/test_prp_log_stream.py`, `tests/test_prp_userdb_sync.py` (OPT 29, test interface `tests/prp_uds1_link.py`), `tests/test_prp_netrom_l4.py`, `tests/test_prp_admin_*.py` (new among others `_log_download`, `_cfg_apply`, `_allowlist`, `_fields`, `_mask`), `tests/test_prp_run_command.py`, `tests/test_prp_power_actions.py`, `tests/test_prp_binary_gate.py` (Telnet BINARY gate in the TX buffer), `tests/test_prp_ui_*.py` (appendices B, C); shell (sub-op 18, appendix D): `tests/test_prp_shell_*.py`, `tests/test_tw_prp_console_*.py`, `tests/test_proto_prp_shell_tw.py` (D.14), the end from the settings `tests/test_prp_shell_end_b17.py`; protocol tests by DEV-Testwache (`feature/proto-tests` 10b23765): `tests/test_proto_prp_frame.py` (section 2: layout, CRC, escaping, F2, ABORT, LEN limit; 2.1 receive and resync; 2.2/2.3 every OPT with junk payload), `tests/test_proto_uds1_prp_s3.py` (3.7a), `tests/test_proto_funk_prp_obj*.py` (appendix C, C.12). Not yet covered: 2.3 state update, 3–6 except 3.7a, appendices A/B |

## Kurzfassung (Deutsch)

PRP ist das Fernsteuer-Protokoll zwischen zwei PoPT-Stationen. Es läuft als binäre Rahmen (Kennung `8D 81`)
mitten im Datenstrom einer bestehenden AX.25- oder NET/ROM-Verbindung, zwischen dem normalen Text. Darüber laufen
Handshake, Anmeldung (Challenge-Response, das Passwort geht nie über die Luft), Fern-Monitor, Log-Stream,
komprimierte CLI-Ausgabe (CLI-ESC) und die Fernwartung PRP-Admin. Nichts ist verschlüsselt (Amateurfunk), nur
LZHUF-komprimiert; Admin-Anfragen werden nach dem Login signiert. PoPT sendet von sich aus nichts: der automatische
Handshake ist ab Werk aus (`handshake_always`) und kommt nur von Sysop-Stationen, nie von Node oder BBS
(PRIO 171). Fernzugriff braucht `remote_access_allowed`, die Rechte der
Gegenstation in der UserDB und für PRP-Admin die Stufe „admin“ und ein Passwort (min. 8 Zeichen). Nur
PoPT↔PoPT; FBB, TNN und BPQ sind nicht betroffen. Der gesicherte Transport PRP-L3 (Anhang) ist ein Entwurf und im
Betrieb aus.

Neu (N169, 3.2a): PRP- und SYS-Passwort sind getrennt. Das PRP-Geheimnis liegt nur noch als SHA256-Wert in der
UserDB (`prp_pw_sha256`), das SYS-Passwort bleibt im Klartext in `auth_password`. Die einmalige Migration ändert
für bestehende Stationen nichts am Login; eine ältere Version liest weiter `auth_password`.

Neu (PRIO 76, Anhang B): **PRP über UI** – kurze, signierte Anfrage/Antwort zwischen zwei Stationen ohne
Verbindung, je ein UI-Frame (OPT 40). Kopf und Daten sind für alle lesbar, ein HMAC-Tag belegt nur die Herkunft.
Der Schlüssel je Stationspaar wird an beiden Stationen von Hand eingetragen und nie gesendet. Gesendet wird nur
in Bursts, wenn der Kanal ruhig ist. Ab Werk aus (`prp_cfg.ui_enabled`).

Neu in PRP-Admin (2.127.44 bis 2.127.55, noch nicht veröffentlicht): **Logs holen** (GET_LOGS `files`/`fetch`, nur mit Login,
Admin v2 und Recht `prp_log_dl`, Geheimnisse als `***`), **Zugangsport-Schutz mit Rückfall** (SET_CONFIG
`confirm`/`pending`: ändert der Fern-Admin den Port seiner eigenen Verbindung, kommen die alten Werte ohne
Bestätigung nach 300 s zurück), Freigabeliste für SET_CONFIG, Fern-Monitor nur mit Abo und Ende der
Login-Dienste beim Logout. Neu (PRIO 91): **User-DB-Sync** über OPT 29 – eine UDS1-Nachricht je Rahmen, ohne
ACK, nur zwischen PoPT mit PRP-Login, nur auf Anstoß des Sysops, Recht `userdb_sync` (3.7a). Die Admin-Konsole (Sub-op 18 SHELL, PRIO 104) ist in Anhang D spezifiziert und gebaut (R71/R72, PRIO 104): Zeilen-Shell, ab Werk aus, nur am Kernrechner einschaltbar, Shell-Schlüssel und PRP-Passwort, Audit jeder Zeile, unverschlüsselt.

## 1. Purpose

- Remote control of one PoPT station by another: remote monitor, log stream, compressed CLI output, remote
  administration (configuration, user DB, statistics, logs, files, restart, external programs).
- Peers: PoPT↔PoPT only. No foreign system speaks or understands PRP, and PRP is not modelled on a foreign
  protocol. The only link to a common convention is the station identification `{Software-Version-Flags}`
  (see `cli_station_ident_login.md`, owner DEV-CLI).
- PRP runs inside an existing connection, in the middle of the normal text: AX.25 I frames (PID 0xF0) or a
  NET/ROM L4 circuit. Ordering and retransmission are done by AX.25 L2 or NET/ROM L4; PRP has no retransmission
  of its own on these ways (the L3 transport is off, see the appendix).
- "L4" is the PoPT-internal name for this frame layer on top of the connection stream; it is not OSI layer 4.
- Every connection has a `PRPremote` instance (`prp/prp_remote.py`), also without a PoPT peer. The receive path
  searches **every** received block for `8D 81`; non-PRP bytes go unchanged to the CLI/QSO display
  (`prp/prp_rx_processor.py` `process`).
- Roles: **client** = the station that controls (sysop, PRP-Admin window); **server** = the station that is
  controlled. One connection can be both at the same time.

Code of the carriers: `ax25/ax25_l3/ax25Connection.py` `_prp_rx`;
`ax25/ax25_netrom/l4_session.py` `_init_prp`, `_prp_cron` and its receive path.

## 2. Frame format

Code: `prp/prp_protocol_handler.py` (`encode_frame`, `decode_and_dispatch`), `prp/prp_dec_fnc.py`
(`pack_6bit_int_and_bool`), `fnc/crc_fnc.py` (`crc16_ccitt`).

| Offset | Size | Field | Values / meaning |
|---|---|---|---|
| 0 | 2 | flag | `0x8D 0x81` |
| 2 | 1 | OPT | bit 0–5 OPT-ID, bit 6 F1, bit 7 F2 |
| 3 | 2 | LEN | payload length **after** compression and escaping, little endian, max. 65535 |
| 5 | LEN | payload | escaped, optionally LZHUF-compressed |
| 5+LEN | 2 | CRC | CRC-16, low byte first |

- **F2** = payload is LZHUF-compressed (set only if the result is shorter; `encode_frame`). LZHUF is the only
  compression.
- **F1** for OPT ≥ 20: 1 = command/request (CMD), 0 = answer (RESP/ACK).
- **F1 for OPT 0–19 (monitor) means something else:** 1 = the overheard frame was sent by the station itself,
  0 = received (`prp_remote_monitor.py` `send_single_frame`: `tx_flag=tx` of the frame).
- **LEN** above 65535: the encoder refuses the frame (log error, `encode_frame` OverflowError).
- **Escaping** (`encode_frame`): first 0x8F → `8F 9B`, then 0x8D → `8F 92`; receive the other way round
  (`decode_and_dispatch`). Flag, OPT, LEN and CRC are **not** escaped.
- **CRC**: CRC-16/CCITT-FALSE (polynomial 0x1021, init 0xFFFF, no reflection, XorOut 0x0000) over OPT + LEN +
  escaped payload (without the flag), sent **low byte first** (`fnc/crc_fnc.py` `crc16_ccitt`, code comment:
  SMACK CRC as in TheFirmware 2.42). Check value for "123456789": 0x29B1.
- **Order when sending**: payload → LZHUF (if shorter) → escaping → header → CRC → flag in front.
- ACK/NACK characters are **one byte**: `O` (0x4F) = ACK, `F` (0x46) = NACK (`PRP_ACK`, `PRP_NACK`).
- **PRP-ABORT** is the fixed byte string `8D 81 15 00 00 0F 64` (OPT 21, F1 = 0, LEN 0).

### 2.1 Detection on receive

Code: `prp/prp_rx_processor.py`.

1. `8D 81` found and at least 5 bytes there → read OPT and LEN.
2. The payload area must obey the escape rule (no raw 0x8D, 0x8F only before 0x92/0x9B, `_escaping_ok`);
   otherwise the 0x8D is plain text and the search continues at the next byte.
3. Frame incomplete → keep the rest, continue with the next block (`_rest_buffer`).
4. CRC wrong → `EncodingWarning`, the 0x8D is plain text, search continues at the next byte (nothing dropped).
5. If a block ends with a raw 0x8D, this byte is held back (it could be the start of a flag). Text unpacked from
   a frame (CLI-ESC) that ends in 0x8D (UTF-8, e.g. `D1 8D`) goes out at once and is never parsed again (R72).

- Non-PRP bytes between frames keep their order and go to the CLI.
- If the PRP-ABORT pattern appears inside a frame that has been started, the started frame is dropped
  (`process`; the search only looks up to frame end + 6).

### 2.2 OPT-IDs

Complete list, `prp/prp_const.py` (OPT 40: `prp/prp_ui/frame.py` `PRP_OPT_UI_DGRAM`).

| OPT | Name | CMD (F1 = 1) | RESP (F1 = 0) | Acknowledged? |
|---|---|---|---|---|
| 0–19 | monitor port n | – (F1 = direction) | – | no |
| 20 | handshake | identification [+ `00` + states] | identification [+ `00` + states] / `F` | the answer is the acknowledgement |
| 21 | abort | abort wish (CLI-ESC) | ABORT frame | no |
| 22 | disconnect | empty | – (no answer) | no |
| 23 | login REQ | empty | 16 byte nonce / `F` | – |
| 24 | login RESP | 32 byte SHA-256 | `O` / `F` | – |
| 25 | logout | empty | empty | answer = acknowledgement |
| 26 | state update | key list | accepted keys / `O` / `F` | yes |
| 27 | PRP-Admin | admin payload | admin payload | via admin SEQ |
| 28 | log stream | records (server → client, F1 = 1) | – | no |
| 29 | user DB sync (UDS1) | exactly one UDS1 message (`REQ`, `DATA` part, `NAK`), both directions | – | no (the UDS1 messages are the dialogue) |
| 30–34, 39 | L3 (appendix) | | | |
| 40 | UI datagram (appendix B) | request (F1 = 0) | answer (F1 = 1) | stop-and-wait by the sender, no ACK frame |
| 41, 42 | UI objects (appendix C, built, `prp/prp_ui/obj_frame.py`) | `PIECE` / control `ANN` `QRY` `GAPS` `DONE` `CANCEL` | – | gap list (`GAPS`), no ACK per frame |
| 62 | CLI-ESC | compressed CLI text | – | no |
| 63 | batch | several complete PRP frames, compressed together | – | no |

- `PRP_DONT_ACK` = 20, 21, 22, 23, 24, 27: for these no central "pending state" acknowledgement runs
  (`decode_and_dispatch`).
- Unknown OPT-ID: warning in the log ("Possibly older PoPT version?"), frame ignored.
- The monitor decoder (overhearing foreign PRP connections) knows only 0–19 and the entries of `PRP_CTL_TAB`;
  in UI frames it decodes OPT 40 (appendix B.7).
- OPT 40 appears only in UI frames, never in the data stream of a connection; there F1 means answer, not command.
- OPT 29 is not in `PRP_DONT_ACK`, but it is only sent with F1 = 1, so no central acknowledgement runs; a frame
  with F1 = 0 is dropped.

### 2.3 Payloads

**Monitor (0–19)**: 3 byte BCD time (HH MM SS) + raw AX.25 frame as received/sent; optionally LZHUF, then
escaped. OPT-ID = port number.

**Handshake (20)**, `prp/prp_handshake_handler.py`:

- Short form: only the station identification in ASCII, e.g. `{PoPT-2.127.41-4}`.
- Long form: identification, `00`, then a state list as in OPT 26 (all public own states). Detection: the
  payload contains a 0x00 → long form.
- Answer in the same form as the request; refusal = `F`.
- Identification format `{<software>-<version>-<flags>}`; flags: first digit charset (4 = UTF-8), `D` = DIDADIT
  receive, `?` = "I do not know you" (`cli/cli_main/cliMain.py` `_get_own_identy_str`, `cli/cliStationIdent.py`).
  Defined in `cli_station_ident_login.md` (DEV-CLI).

**Login (23/24)**, `prp/prp_auth_handler.py`: nonce 16 bytes (`os.urandom`); answer
`SHA256( SHA256(password UTF-8) ‖ nonce )` = 32 bytes; result `O` / `F`.

**State update (26)**, `prp/prp_state_manager.py`: repeated `key-ID (1 byte) | length (1 byte) | value
(0–255 bytes)`. The key-ID is the position of the key in the code's state list (`stat_identy` = 0); new keys
are only appended.

| ID | Key | Type | Coding |
|---|---|---|---|
| 0 | `stat_identy` | private | never sent as a state, not even in the handshake (there the identification goes only as text in front of the `00`) |
| 1 | `cli_rem_mon` | bool | `00` / `01` |
| 2 | `gui_rem_mon` | bool | `00` / `01` |
| 3 | `rem_mon_port` | uint8 | 0–19 only; any other value is refused (the answer does not contain this key) |
| 4 | `rem_mon_incl` | call list | NUL-separated UTF-8 calls + `00 00`; empty list = `00 00`; a list without the closing `00 00` is read as an empty list (= no filter) |
| 5 | `rem_mon_excl` | call list | as 4 |
| 6 | `batch_mode` | enum | 0 = auto, 1 = on, 2 = off |
| 7 | `batch_wait` | uint16 LE | seconds |
| 8 | `cli_esc` | bool | `00` / `01` |
| 9 | `login_ok` | private | never sent, ignored on receive |
| 10 | `log_stream` | bool | log stream on/off (login + right `prp_admin`) |
| 11 | `log_level` | uint8 | minimum level 10/20/30/40/50 (DEBUG … CRITICAL) |
| 12 | `log_src` | uint8 | source bit mask, see log stream |
| 13 | `log_wait` | uint16 LE | collecting time in seconds, 0–600 |

Answer: the keys actually accepted, in the same format (the client records only these as the peer's state;
keys not confirmed count as refused); `O` if the request was valid but nothing was left to encode (today's server
practically never sends `O`, it confirms every accepted key singly; the client understands `O`); `F` if no key
was accepted or nothing could be decoded. Unknown key-IDs are skipped. Switching off (bool → False) is always
allowed.

**User DB sync (29)**, `prp/prp_userdb_sync.py` (PRIO 91 S3e): the payload is exactly one UDS1 message as in
`userdb_sync.md` (2 and 3.1/3.2), **F2 = 0** (no LZHUF; UDS1 compresses the body itself, 2.4). Limit
(decision KOORDINATION 25.12.): the frame on the wire, head and escaping included, is at most 2048 bytes
(`PRP_USERDB_SYNC_WIRE_MAX`); the sender refuses a larger one (warning). `prp_wire_len(payload)` in
`prp/prp_userdb_sync.py` gives that size (head 7 bytes + payload + one byte per 0x8D/0x8F); DEV-UserDB cuts its
parts with it. The receiver drops payloads over 4096 bytes (`PRP_USERDB_SYNC_MAX`). Budgets on the wire, frames
included (tests/test_prp_userdb_sync.py): "nothing new" ≤ 100 bytes (measured 69), one field ≤ 130 (92),
100 entries with 2 fields ≤ 1250 (1098). There is no ACK, no answer per part and no
round trip per record: one REQ, then the parts.

**Log stream (28)**, `prp/prp_log_stream.py`: sequence of records `time (3 byte BCD) | head (1 byte: bit 7–5
level, bit 4–0 source) | text (UTF-8, max. 200 characters) | 00`. Level 1–5 = DEBUG, INFO, WARNING, ERROR,
CRITICAL. Level 0 = meta record: source is the meta type, text the count (ASCII): 1 REPEAT (the previous line
repeated n times), 2 DROPPED (n lines dropped, ring buffer full). Every run of whitespace in the log text (also tab,
line break, several spaces) and 0x00 become one space. IP addresses are masked and the text of an exception is
appended; then the text is cut to 200 characters. Sources (bit in `log_src`): bit 0 PoPT (logger "PoPT"), bit 1 BBS ("BBS"), bit 2 PRP-Admin
("PRP-Admin"), bit 3 NetRom ("NetRomTraffic"), bit 4 logbook ("Logbook"). Frames are sent with F1 = 1,
LZHUF-compressed, no ACK.

**CLI-ESC (62)**: compressed CLI text of the connection. Only sent if the finished frame (with escaping, header
and CRC) is at least 16 bytes shorter than the plain text (`PRP_ESC_MIN_GAIN`); otherwise the text goes out as
normal CLI output.

**Batch (63)**: payload = sequence of complete frames **with** flag and CRC (monitor frames, each
uncompressed), the whole compressed once. Collecting into batches starts only when more than
`PRP_BATCH_MIN_PACK` = 4 monitor frames have been collected; a single batch may still contain only 1 frame.
The target size of a batch frame is one L2 send window (PacLen × MaxFrame); this is not a hard limit, a batch
frame can exceed it (a single large frame, or after 3 compression attempts).

**PRP-Admin (27)**, `prp/prp_admin/*`: `ADMIN-FLAG (1 byte) | SEQ (1 byte) | data`.

| Bit of ADMIN-FLAG | Name | Meaning |
|---|---|---|
| 7 | S | request: signed, the last 4 bytes of the data are the HMAC tag; answer: always 0 (formerly "E = encrypted", abolished) |
| 6 | N | NACK (answer only, data empty) |
| 5 | V2 | request: client understands v2 answers; answer: data in v2 format |
| 4–0 | sub-op | see table |

SEQ: uint8 per connection. The server does not reorder and does not wait for gaps: a new SEQ (up to 127 ahead)
is executed at once and counting continues from it; a SEQ 128 or more behind counts as old or duplicate and is
ignored. Refused requests also use up their SEQ. Requests are compact JSON (e.g.
`{"op":"ping"}`); answers to older clients are JSON without spaces.

| Sub-op | Name | ops (first = default) |
|---|---|---|
| 0 | GET_CONFIG | get, list, info |
| 1 | SET_CONFIG | set, reset, confirm, pending (confirm/pending: access port rollback, section 3.6) |
| 2 | GET_USERDB | get, list |
| 3 | SET_USERDB | set |
| 4 | GET_STATS | get, list (list: calls only) |
| 5 | CLEAR_STATS | clear |
| 6 | GET_LOGS | get, files, fetch (files/fetch: log download, section 3.7) |
| 7 | CLEAR_LOGS | clear |
| 8 | DISCONNECT_ALL | disconnect_all |
| 9 | RESTART_POPT | restart, extproc_start, extproc_stop, extproc_restart |
| 10 | REBOOT | reboot |
| 11 | SHUTDOWN | shutdown |
| 12 | FILE_DOWNLOAD | info, chunk, list |
| 13 | FILE_CHUNK_REQ | chunk |
| 14 | SYS_INFO | sysinfo, extproc_list |
| 15 | PING | ping |
| 16 | RUN_COMMAND | run |
| 17 | CANCEL | cancel (v2: `{"s": <SEQ>}`, drops the parts of that answer not yet queued, same connection only; needs no login; no answer). The client sends it for every open request with a Seq, also one it does not know to have left yet: in the same queue it follows the request. A CANCEL for an unknown or finished Seq is ignored (fix 1abf3b10) |
| 18 | SHELL | poll, open, line, intr, close – appendix D (built R71/R72; off by default, local switch only) |

The sub-op in the ADMIN-FLAG decides; the `op` field may only select a variant allowed for that sub-op
(`prpAdmin_handler.py` `SUB_OP_OPS`).

v2 answer data: `CTL (1 byte) | [IDX u16 LE | TOTAL u16 LE] (only with MULTI) | DATA`. CTL bit 0–2 status
(0 ok, 1 error, 2 unchanged), bit 3 MULTI (answer in parts), bit 4 Z (the assembled body is LZHUF-compressed),
bit 5–7 reserved (0). Body: ok = HLEN (uvarint) + head (JSON object without "status") + RAW (optional);
error = reason, UTF-8, cut to 400 bytes; unchanged = empty. A binary answer to a v1 client is replaced by the
text "binary response needs v2". If the request carries `"h"` = CRC32 of the ok body of the client's
cached answer and the new body is equal, the answer is CTL = unchanged only (3 byte admin payload). As soon as a
body does not fit into one part (part size max(128, W − 9 − (W // 64 + 8)) with W = PacLen × MaxFrame; the reserve keeps room for the escaping of 2.1 – compressed data has about one 0x8D/0x8F in 128 bytes, the reserve is twice that plus 8 – so that a part with its PRP header fits one L2 send window; fix 3b83976b, before it most parts needed one extra I frame. The receiver accepts any part size), it is compressed once and cut into
parts (`prpAdmin_v2.py`), so a single-part answer can also carry Z = 1: part ≥ 128 bytes, head 5 bytes,
≤ 65535 parts, part ≤ PacLen × MaxFrame; parts go through the stream queue, the next part is queued only when no
admin frame is left in the TX buffer. Small answers (one part) go as priority frames.

Signature (`prpAdmin_sig.py`), from `PRP_VER_ADM_SIG`:

```
K   = HMAC-SHA256( SHA256(password), "PRP-ADM-SIG" ‖ nonce )          ; both sides, after a successful login
TAG = HMAC-SHA256( K, COUNTER(4 byte LE) ‖ ADMIN-FLAG(with S) ‖ SEQ ‖ data )[0:4]
```

COUNTER counts every signed request from 0 and restarts at 0 at every login (new key, `set_tx_key` /
`set_rx_key` after the login); it is not in the frame. The server accepts the expected counter up to +8 ahead
and continues from there; an old request cannot be replayed. After 3 consecutive signature errors the server
ends the login; every valid signature resets this error count.

## 3. Procedures

Example: MD1ABC (client) is connected to MD2XYZ (server).

### 3.1 Handshake

```
MD1ABC -> MD2XYZ   OPT 20 CMD  "{PoPT-2.127.41-4}" 00 <states>    ; long form
MD1ABC <- MD2XYZ   OPT 20 RESP "{PoPT-2.127.41-4D}" 00 <states>   ; or "F" = refused
```

- **When is it sent?**
  - Automatically only if the CLI detects a station identification `{…}` in the received lines **and**
    `handshake_always` is on: per station (UserDB `prp_handshake_always`) before global
    (`prp_cfg.handshake_always`, **off by default**). `cliMain._software_identifier` → `_init_popt_remote` →
    `PRPHandshakeHandler.init_from_cli`.
  - Only from a sysop station (PRIO 171): the CLI of the connection must be the user/sysop CLI (`CLI_TYP_SYSOP`).
    A node (NODE), a BBS (BOX), converse (CONV, converse link), MCAST or a station without CLI never sends one by
    itself, also not with "yes" in the partner's UserDB entry; an unreadable CLI type sends nothing. An automation
    that needs PRP on such a station names its purpose (`init_from_cli(..., purpose=...)`); only purposes in
    `AUTO_HANDSHAKE_PURPOSES` pass (none yet).
  - Never on a forward task, a connection with a running BBS forward or a linked-through connection
    (`cliMain._may_send_on_its_own`), and never for a BBS SID at the box.
  - Otherwise only by hand (PRP-Admin window / GUI: `PRPremote.manual_handshake`).
- **Server**: checks only `is_remote_access_allowed` (global switch `remote_access_allowed`, block list, blocked
  base call). Then answer with own identification and states, otherwise `F`. The identification only has to be
  syntactically valid; the software is **not** checked for "PoPT".
- `cli_esc` is set on in the handshake if `cli_esc_always` is on (UserDB before `prp_cfg`, on by default).
- **Client**: answer with identification → handshake done (`is_completed`), then `auto_login()` (only if the
  UserDB entry `prp_auto_login` is on for this station and a password is stored).
- An answer is never answered (R83, CORE-345): a short-form answer completes the handshake without a frame back;
  a broken answer (identification not ASCII or invalid) ends the attempt as `F` does, without an `F` back. Up to
  R83 the client sent its own short answer to a short answer and `F` to a broken one.
- Timeout: section 5.

### 3.2 Login

```
MD1ABC -> MD2XYZ   OPT 23 CMD  (empty)
MD1ABC <- MD2XYZ   OPT 23 RESP nonce(16)                 ; refused: OPT 24 RESP "F", no challenge
MD1ABC -> MD2XYZ   OPT 24 CMD  SHA256(SHA256(pw) ‖ nonce)
MD1ABC <- MD2XYZ   OPT 24 RESP "O" | "F"
```

- The server sends **no** challenge but `F` at once if: no handshake, a login waiting time is running, the call
  is blocked, too many open challenges (limits in section 5). These refusals do not count as failed attempts.
  The `F` goes out as **OPT 24 RESP** (`_send_login_ack`), not as OPT 23: every PoPT reads it there, an `F` on
  OPT 23 would be taken for a nonce of the wrong length and the client would wait for its timeout (R83, CORE-345:
  spec brought in line with the code, no format change).
- A challenge is valid for exactly one answer; a new challenge replaces the open one of the connection.
- A client never answers a challenge that its own PoPT instance issued as a server (mirror protection,
  `_NonceRegistry.is_ours`, 600 s); it reports this as `login_fail` to the security system. Client and server
  keep separate nonces per role (`_cli_nonce`, `_srv_nonce`).
- **Exception: own station to own station in one instance** (R37, SECURITY>PRP-21). The client answers its own
  instance's challenge only if all of this holds: a login of the client is pending; the challenge is still open on
  another connection of the same instance; that connection's calls are the client's calls crosswise (its own call
  = the client's peer, its peer = the client's own call, exactly with SSID, from the L2 addresses only, never from
  a "connected to" text of a node); its digi path is exactly the reverse of the client's path; that server still
  holds the challenge. Any error in this check counts as a reflection.
- If the challenge is the instance's own but came over another way (e.g. through a foreign node), the client
  refuses with a clear message ("connect directly"), without `login_fail` and without waiting time, and sends the
  security notice `prp_reflect_own` (info). This pairing is no channel binding: a full man in the middle could
  pass a login through, as with any login A→B.
- Password: since N169 (section 3.2a) the PRP secret `prp_pw_sha256` of the base call in the UserDB, falling
  back to the SSID entry (`UserDB/rights_manager.py`). It holds H = SHA256(password); server check, client
  answer and signature key need only H. Before N169: `auth_password` in clear text, also the SYS password.
- After success both sides derive the signature key (section 2.3).
- Logout: `OPT 25 CMD` empty → the server switches `login_ok` off, drops the key and answers `OPT 25 RESP`
  empty. The server also ends the login after 3 consecutive wrong admin signatures (`revoke_admin_login`).

### 3.2a Stored secrets: PRP and SYS apart (N169)

Before N169 one field, `auth_password` (clear text), was the PRP login password and the SYS password of the CLI
(Baycom or MD5 challenge). N169 separates them (decision of the user, KOORDINATION 26.12., RECHTE-108):

| Field (UserDB entry) | Holds | Used by |
|---|---|---|
| `prp_pw_sha256` | hex of H = SHA256(password UTF-8), 64 characters | PRP login as server and as client (auto login), signature key |
| `auth_password` | the SYS password in clear text (Baycom asks single characters, MD5 needs it) | SYS login of the CLI only |

- **No salt, no iterations**: the PRP login only knows H (section 2.3). H is equal to a password for PRP: whoever
  reads the UserDB can log in by PRP, but learns neither the password itself nor the SYS access. Protect the
  data directory as before. A salted login needs a login v2 (section 6).
- **Setting**: a PRP password is stored as H only, never in clear text; the settings show only "set" / "not set".
  The SYS password is set on its own (rights page, console `--for sys`). Changing one never changes the other.
  The same base/SSID rule (R17) holds for both fields. Where: rights tab of the UserDB (frame "Passwords": SYS field,
  PRP with set / not set, new, remove), console `--set-password CALL --for prp|sys` (and `--clear`), access
  wizard (PRP), facade `userdb.prp_password_set` / `userdb.sys_password_set`; `userdb.access` sends `prp_set`,
  never H.
- **SYS off without a SYS password**: an empty `auth_password` means no SYS login, also when a PRP secret is
  set (fail closed). The station's sysop sets the SYS password again.
- **Migration** (once, when the UserDB is loaded): an entry from before N169 - its stored JSON has no
  `prp_pw_sha256` key at all (every save since N169 writes it, also as null) - with `auth_password` gets
  `prp_pw_sha256` = H(`auth_password`); a null saved since N169 means "no PRP password" and is never filled
  from the SYS password, so a removed PRP password stays removed and a SYS password set alone stays SYS only; `auth_password` stays and keeps its value (it is the SYS password from
  now on). After the update both logins work with the same password as before; nobody has to act. An entry that
  already has `prp_pw_sha256` is not touched again. A log line names the migrated calls (an audit line per call
  where the audit engine already runs); never a password or hash.
  No backup copy with clear text is made.
- **Way back** (an older PoPT reads the UserDB): the older version ignores `prp_pw_sha256` and checks PRP and SYS
  against `auth_password`. SYS goes on unchanged; PRP goes on with the same password as long as the two were never
  changed apart, otherwise the old PRP takes the SYS password. A known state: no gap, no open login. The older
  version drops `prp_pw_sha256` when it saves the UserDB (it keeps only the fields it knows), so updating again
  migrates such an entry once more from `auth_password`. The file `UserDB.json.prp_keep` next to the UserDB (R68;
  owner only like the UserDB; an older PoPT does not touch it; never a clear-text password) changes that for two
  cases:
  - `revoked`: base calls whose PRP password was removed since N169 (SECURITY>KOORDINATION-405). The migration
    leaves them without a PRP password and a WARNING names them. Setting a PRP password again takes the call off.
  - `own`: base calls with an own PRP password (not the SYS one), with its H and H(SYS) of that time (DEV-PRP F1).
    If the SYS password is still the same, the migration restores the own PRP secret (WARNING, saved at once). If
    the older version changed the password, the new one wins: PRP takes the SYS password again, with a WARNING
    to set an own one with `--for prp`. H is as secret as the PRP password: the same protection as the UserDB.
    That case also gets a security notice `userdb/prp_from_sys` (warn) per call; an unreadable file gets one
    (info) per migrated call, because then an own PRP password may have been lost. Never a password or hash.
  At load the file follows the entries (an own PRP password set by an R68 build before this file is picked up).
- **Removing one of the two** (R68, S6): after the migration PRP and SYS are the same password in two fields;
  removing one leaves the other. The console (`--clear`) says "the other password is still set" and, when both
  were the same password, names the command that removes the other one too; the rights tab says so and, for the
  same password, asks whether to remove both (`userdb.access` sends `prp_same_sys`, a bool, never H).
- **H of the empty password** counts as no PRP secret (only a hand edit or a foreign import gets there; setting
  needs 8 characters).
- **Ended sessions**: changing or removing the PRP secret ends an open PRP login as before (fingerprint over H);
  changing the SYS password ends an open SYS session (R43 C4).
- **Spec tests (DEV-Testwache)**: M1 migration of a clear-text entry (H right, `auth_password` kept, both logins
  still work, the log names the call, never the secret); M2 run twice changes nothing; M3 PRP set alone (SYS empty):
  PRP works, SYS refused; M4 set SYS alone: PRP unchanged; M5 way back: an old-format reader (only
  `auth_password`) still logs in to SYS; M6 no clear-text PRP password anywhere after setting it (UserDB file,
  log, export); M7 SSID fallback for both fields.

### 3.3 Normal operation

```
MD1ABC -> MD2XYZ   OPT 26 CMD  02 01 01  03 01 01                  ; gui_rem_mon = on, rem_mon_port = 1
MD1ABC <- MD2XYZ   OPT 26 RESP 02 01 01  03 01 01                  ; both accepted
MD1ABC <- MD2XYZ   OPT 1 (F1=0) <3 byte BCD time><AX.25 frame>     ; monitor, single or as batch (63)
MD1ABC -> MD2XYZ   OPT 27 CMD  <ADMIN-FLAG><SEQ><JSON>             ; PRP-Admin, answer OPT 27 RESP
MD1ABC <- MD2XYZ   OPT 62 CMD  <compressed CLI text>               ; only if cli_esc on and gain ≥ 16 bytes
```

- Services are switched on and off only by state update (26). Switching on checks the right of the peer
  (`is_key_allowed`): `gui_rem_mon`, `cli_rem_mon`, `cli_esc` per function; `log_stream` needs login + right
  `prp_admin`. Switching off is always allowed.
- **Remote monitor only with a subscription** (R34): the server sends monitor data (single frames and batches)
  only while the peer has `gui_rem_mon` = on as an accepted state. Without it (logout, rights, end of link)
  collected frames are dropped. `cli_rem_mon` is not built and never carries monitor data.
- **Logout ends the login services** (R34): after the peer's logout the server checks every service again and
  switches off each one the peer may no longer have without login: always `log_stream`; `gui_rem_mon` and
  `cli_esc` if the peer's rights need the login. An error in this check switches the service off. An open shell
  (appendix D) is closed as well.
- Remote monitor filter on the server (`prp_remote_monitor.py` `update`): only port `rem_mon_port`; the own
  PRP connection (both directions) never; `rem_mon_excl`, `rem_mon_incl` by from/to call.
- `batch_mode` auto: send singly while the send path is free, otherwise collect; on: always collect; off: never
  collect.
- Log stream: switched on by state update (`log_stream` = True plus `log_level`, `log_src`, `log_wait`). Ring of
  200 lines, overflow counts DROPPED; equal successive lines become REPEAT. Sent only when the priority queue, the normal
  CLI output and the stream queue are empty and no started frame is still waiting, at the earliest after `log_wait` seconds; ERROR and CRITICAL at once. A
  frame is at most PacLen × MaxFrame. Own PRP messages below WARNING are not streamed. Logout, disconnect or
  `log_stream` = False end the stream; a started frame is cut off by ABORT (OPT 21).
- The server needs the handshake **only for the login**. State updates (26) and admin requests (27) are
  checked by rights (and login), not by the handshake state. The client (GUI) sends them only after the
  handshake.

### 3.4 Send priority (TX buffer)

Code: `prp/prp_tx_buffer.py`.

1. Rest of a started PRP frame (a frame is never interrupted by other bytes).
2. Priority queue: control, handshake, login, state, CLI-ESC, admin (small answers).
3. Normal CLI output of the connection (only between PRP frames).
4. Stream queue: remote monitor, log stream, large admin answers in parts.

- A stream frame starts in an I frame that already carries other bytes only if it fits completely.
- **Preemption**: if priority or CLI data are waiting and the running stream frame has more than one packet left,
  it is aborted (ABORT frame in front of the priority queue). OPT-IDs in `requeue_opt_ids` (log stream, admin
  parts) are queued again afterwards; monitor data are dropped.

### 3.5 End

- The normal end is the end of the AX.25 / NET/ROM connection; PRP has no teardown of its own. `conn_cleanup`
  calls `PRPremote.close()` (ends the log stream subscription).
- **Disconnect wish** (`conn_disco` on AX.25, R41): `PRPremote.end_streams()` ends the subscriptions served on
  the link (remote monitor, log stream) at once and drops the stream queue (section 3.4 item 4, also large admin
  answers in parts); a started stream frame is ended by ABORT. Priority queue and normal CLI output (user text)
  are still sent; DISC anyway after `DISCO_FLUSH_S` = 300 s without progress (`ax25Connection.py`; progress =
  fewer bytes left than ever since the wish, so a long text on a slow link is not cut, a source that keeps
  refilling is). Before, a running
  remote monitor could keep the stream queue filled and hold the DISC back for as long as it ran. A failure
  while ending the streams is logged and never stops the disconnect. NET/ROM L4 (`l4_session.py`): open, see
  the fix of DEV-NetRom.
- `OPT 22 CMD` (disconnect): the server switches monitor and log stream off, aborts running admin answers,
  empties the PRP send buffer and disconnects the connection (`prp_control_handler.py`).
- Logout (25) ends only the login, not the connection (and the services that need it, section 3.3).

### 3.6 Admin: access port protection with rollback (SET_CONFIG `confirm` / `pending`)

Code: `prp/prp_admin/port_guard.py`, `prp/prp_admin/prp_admin_modules/prpAdminMod_config.py`,
`prp/prp_admin/cfg_apply.py`. Login required.

A remote admin who changes the port his own PRP connection runs over can cut himself off. The access port is
that port, the ports of its group and the master/slaves of a multi-channel TNC.

```
MD1ABC -> MD2XYZ   SET_CONFIG {"op":"set","key":"port_cfgs","value":{…},"guard":{"timeout":300}}
MD1ABC <- MD2XYZ   {"status":"ok","apply":…,"guard":{"id":"<id>","deadline":<epoch>,"timeout":300}}
                   ; MD1ABC connects again over the changed way
MD1ABC -> MD2XYZ   SET_CONFIG {"op":"confirm","id":"<id>"}
MD1ABC <- MD2XYZ   {"status":"ok","confirmed":"<id>"}
```

- Level per port key:
  - free: name, monitor colours;
  - warning: T2, T3, N2, PacLen, MaxFrame, TXD, duplex (a rollback is offered, not required);
  - dangerous: every other key, also keys added later; only with rollback.
- A dangerous change of the access port without `guard` is refused:
  `{"status":"error","reason":"access port: confirmation required","keys":[…],"level":2}`.
- With `guard` the old values are stored in memory and in `data/prp_rollback.json` **before** the change is
  written. Without `confirm` before the deadline the old values come back by themselves, also after a restart
  or crash. Timeout: 120–1800 s, must be given in `guard` (the client offers 300 s as default); outside the
  range the request is refused.
- `confirm` is accepted only from the same base call and before the deadline. The code does not check that it
  came over the new way; this is the intended use only.
- `op:"pending"` returns the open changes of this station (`id`, `deadline`, `remaining`, `ports`), the access
  ports and the timeout range.
- At most 8 open changes in total, one per station; a port that waits for a confirmation cannot be changed
  again ("access port: a change is waiting for its confirmation").
- Fail-closed: an unknown access port means every port is one; a rollback that cannot be stored refuses the
  change; a rollback that fails is tried again (SECURITY>PRP-18). Values of secret keys are never stored.
- Device and address fields of a port stay locked remotely, also with rollback (section 6). `duplex` is in the
  warning list but locked remotely; the lock wins.

### 3.7 Admin: log download (GET_LOGS `files` / `fetch`)

Code: `prp/prp_admin/prp_admin_modules/prpAdminMod_log.py` (server), `prp/prp_admin/prpAdmin_logfetch.py`
(client). Needs login on this connection, admin v2 (bit 5) and the right `prp_log_dl` (section 6).

```
MD1ABC -> MD2XYZ   GET_LOGS {"op":"files","since":"2026-12-01"}
MD1ABC <- MD2XYZ   {"status":"ok","files":[["popt.log",12345,<mtime>],…],"total":n,"truncated":false,
                    "bytes":<sum>,"range_max":16384}
MD1ABC -> MD2XYZ   GET_LOGS {"op":"fetch","f":"popt.log","off":0,"len":16384}
MD1ABC <- MD2XYZ   head {"f","off","n","next","size","mtime","crc32","eof","masked","cut"} + RAW text
```

- `since`: date `YYYY-MM-DD` (local midnight), optional. The list is sorted oldest first, at most the newest 500
  entries; `truncated` says if there were more.
- File names only after `^[A-Za-z0-9][A-Za-z0-9_.-]{0,95}\.log(\.[0-9]{1,3})?$`, directly in the log folder:
  no path, no symlink, only regular files.
- `fetch` returns a range of whole lines as binary v2 answer (LZHUF): at most 16 KiB per request. `off` must be
  0 or follow a newline in the file, otherwise refused ("off: line start", SECURITY>PRP-16). A line longer than
  the range is sent with its start only, `cut` = true, `next` points behind the line.
- `off` beyond the end of the file: empty answer with the new size (the log was rotated).
- The client checks every range by offset and CRC32 (`crc32` = CRC32 of the sent text, 8 hex digits).
- Secret values in the lines (password, token, key, …) are replaced by `***` before sending; `masked` counts them.
- The client keeps only one request on the air, so QSO and CLI fit in between. It writes into a new folder
  `<call>_logs_<YYMMDD-HHMMSS>` and never overwrites files.

### 3.7a User DB sync (OPT 29)

Procedure and message format: `userdb_sync.md` 3.1 (fetch) and 3.2 (offer). PRP only carries the messages; the
sync machine is `UserDB/sync/session.py` (`SyncHub`, one per PoPT, `UserDB/sync/hub.get_hub`).

- **Link.** The PRP tasker gives the hub a sender for the peer (`hub.set_link(peer call, send, own call)`) only
  while (1) the peer is PoPT with at least `PRP_VER_USERDB_SYNC` (handshake identification) and (2) there is a
  PRP login between the two: the peer logged in here (own `login_ok`) or we logged in at the peer (remote
  `login_ok`). When this ends (logout, lock, new password, disconnect, `close()`), `hub.link_down(peer)`:
  nothing half received is applied, the cursor stays. Older PoPT and other programs get no OPT 29.
- **Nothing in the background.** Linking sends nothing. Frames go out only when the local sysop starts a fetch or
  an offer (`udbsync.fetch` / `udbsync.offer`, local only, role admin) or to answer the peer.
- **Who counts as sysop (`sysop_ok`).** A `REQ` (the peer wants our data) counts only if the peer logged in here
  **and** has the PRP right `userdb_sync` (level admin, refused while remote control is locked). Our own login at the
  peer (remote `login_ok`) never counts alone (SECURITY>PRP-56): with it only the `DATA`/`NAK` answering our
  own running fetch count, and an unasked offer (`DATA`) only from a partner with a key (the signature
  decides); without a key an offer needs the peer's login here and the right. A message that does not start with `UDS1 DATA` or `UDS1 NAK` counts as a request. Every error in
  these checks counts as no (B-0318). The hub then checks the partner list, the key (HMAC, mandatory when set),
  part order and range itself, and answers `NAK why=not-partner` if `sysop_ok` is false.
- **Login answer.** A login ACK counts only after our own response with the password went out; a NACK while
  any login of ours waits (challenge or response). An unasked one is dropped, so remote `login_ok` cannot be set
  without a login (SECURITY>PRP-56/57).
- **Without a login** an OPT 29 frame is dropped with a throttled warning and goes nowhere, not even to the hub.
- **Send.** Stream queue (`prio=False`), so QSO text goes first; one message per frame, never batched together
  with other OPT 29 messages.
- **Timeouts.** While linked, the PRP tasker calls `hub.tick()` every 5 s (120 s timeout of the hub, 4).
- **Test interface** (also for DEV-Testwache): `tests/prp_uds1_link.py` – two PRP ends with the real OPT 29 code
  and the real frame code, a wire list for counting frames and bytes, login, version and right set by hand.

### 3.8 Admin: remote settings forms (client side)

Code: `prp/prp_admin/prpAdmin_fields.py`, `gui/prp/admin/section_mask.py`. No change on the wire: the forms for
ports, digipeaters and beacons send normal SET_CONFIG requests.

- Labels, units, ranges and lock reasons come from the client's own config schema (`cfg/cfg_schema.py`), not
  over the air. GET_CONFIG `info` only returns type, entry count and size per section.
- The client does not send fields it will not show remotely, locked fields or secrets. This is a prediction; the
  server stays the authority and refuses the same fields (section 6).
- For the beacon list the client treats an entry as the same entry only if `own_call`, `port_id`, `dest_call`
  and `typ` are equal (GUI>PRP-8).

## 4. States

There is no single state machine; the state is held in several objects per connection.

| State | Where | Entered by | Leaves on |
|---|---|---|---|
| no handshake | `PRPHandshakeHandler` (remote `stat_identy` = None) | start of the connection | handshake answer |
| handshake running | `_pending` = True, `_pending_since` | `initiate()` | answer, `F`, timeout |
| handshake done | `is_completed`: `_done` and peer identification known; stays while a new attempt of ours runs (R72 B3: before, our attempt ended it and the peer's login got 'no handshake' in between) | valid answer **or** valid request of the peer (an identity alone, e.g. from the CLI, is not done) | timeout or `F` of a new attempt, end of connection |
| challenge open (server) | `PRPAuthHandler._srv_nonce` + `_NonceRegistry` | OPT 23 CMD | answer, new challenge, logout, end of connection (R72 L4: before, it counted 600 s against the 4 open challenges per call), 600 s |
| logged in (server view) | own `login_ok` | correct answer | logout, 3 consecutive wrong signatures, wrong answer, end of connection |
| login of ours waiting (client) | `PRPAuthHandler._login_since`, pending OPT 24 | `request_login()` | `O`, `F` (also the server's `F` at once on the request, e.g. 'no handshake', R72 B3), logout, `LOGIN_WAIT_S` |
| logged in (client view) | remote `login_ok` | `O` on OPT 24 | `F`, logout answer |
| signature required | `AdminSigner._rx_sig_required` | login of a station able to sign, or first valid signature | logout / new login |
| services on/off | `PRPStateManager._own_states` (server: what it delivers) / `_remote_states` (client: what the peer confirmed) | OPT 26 | OPT 26, disconnect, logout (`log_stream`) |
| started RX frame | `PRP_RX_Processor._rest_buffer` | incomplete frame | rest received, ABORT |
| started TX frame | `PrpTxBuffer._tx_buf_prp_Rest` | frame longer than one packet | sent, preemption, disconnect |

## 5. Errors and timeouts

| Case | Detection | Reaction | Value (source) |
|---|---|---|---|
| handshake not answered | `PRPHandshakeHandler.tasker` | attempt dropped, warning in log, GUI hint | 90 s, range 60–3600, `prp_cfg.handshake_timeout` (`rights_manager.get_prp_handshake_timeout`) |
| handshake identification not ASCII / invalid | `_handle_*_format` | answer `F` | – |
| CRC wrong | `decode_and_dispatch` | byte as plain text, resync (section 2.1); log debug/error | – |
| escape rule violated | `_escaping_ok` | byte as plain text | – |
| frame too large when sending | `encode_frame` | not sent, log | LEN ≤ 65535 |
| unknown OPT-ID | `decode_and_dispatch` | ignored, log warning | – |
| unknown state key-ID | `decode_payload` | skipped | – |
| login: nonce length ≠ 16 | `_receive_challenge` | ignored | – |
| login: wrong answer | `_verify_response` | `F`, security `login_fail` | – |
| login waiting time | `_wait_refusal` | `F` without challenge, also before checking an answer | security `login_wait('prp', call)`; without security locally: 5 failed attempts free, then 30 s, ×2 for each further one, max. 900 s, forgotten after 3600 s without failed attempt, per base call, table 10000 entries |
| too many challenges | `_NonceRegistry.issue` | `F` without challenge | open per connection 1; per base call 4 open, 10 per 60 s; 1024 open in total; validity 600 s |
| admin signature wrong | `AdminSigner.verify` | NACK; after 3 consecutive errors logout (a valid signature resets the count) | counter look-ahead +8 |
| admin job without answer (client) | `prpAdmin_client.py` | job error | 180 s + 4 × expected send time, from the last movement, max. 3600 s |
| open admin request (client side only; the server holds no open requests) | `prpAdmin_handler.py` `_cleanup_pending` | dropped | 3600 s (`ADMIN_PENDING_TIMEOUT`) |
| restart/reboot/shutdown without confirmed answer | `prpAdmin_handler.py` | action anyway | 300 s (`ADMIN_DEFERRED_ACTION_TIMEOUT`) |
| admin answer too large | `prpAdmin_handler.py` | error | 256 KiB (`MAX_RESPONSE_BODY`) |
| stream queue full | `PrpTxBuffer._limit_stream_queue` | oldest droppable frames removed (counted) | 4096 bytes (`STREAM_MAX_BYTES`) |
| monitor collecting time | `PRPRemoteMonitor.send_batch` | send batch | `batch_wait` 60 s (state 7), at once from 31 collected frames |
| CLI-ESC not worth it | `encode_frame` | text goes out as normal CLI | frame must be ≥ 16 bytes shorter (`PRP_ESC_MIN_GAIN`) |
| log stream | `prp_log_stream.py` | see section 3.3 | ring 200 lines, 200 characters/line, `log_wait` 30 s (0–600), from ERROR at once |
| GET_LOGS `get` | `prpAdminMod_log.py` | cut | 16000 bytes, 500 lines, first fetch at most 256 KiB from the end of the file |
| GET_LOGS `files` | `prpAdminMod_log.py` | newest entries kept, `truncated` = true | 500 entries |
| GET_LOGS `fetch` | `prpAdminMod_log.py` | range ends at the last whole line; longer line cut (`cut`) | 16384 bytes per range (`DL_RANGE_MAX`); offset must be a line start |
| access port change not confirmed | `port_guard.py` `tick` | old values restored; a failed rollback is tried again | timeout 120–1800 s (client default 300 s); at most 8 open changes, one per station |
| access port rollback not storable | `port_guard.py` `open` | change refused, nothing written | – |
| file download | `prpAdminMod_files.py` | – | range ≤ 16384 bytes (v2), list ≤ 200 entries, v1 chunk 2000 |
| v2 answer in parts | `prpAdmin_v2.py` | – | part ≥ 128 bytes, head 5 bytes, ≤ 65535 parts, part ≤ PacLen × MaxFrame |
| overhearing (monitor decoder) | `prp_mon_decoder.py` | – | 64 links, 600 s, frame ≤ 64 KiB, unpacked ≤ 64 KiB |
| error in a handler | `PRP_RX_Processor.process`, `PRPremote.tasker` | frame dropped, log with stack trace; never into the port thread | – |

**Never in the log:** password, password hash, nonce, login answer, signature key. The monitor decoder shows no
nonces or hashes for login frames.

Monitor decoder (`prp/prp_mon_decoder.py`): a PRP frame is usually spread over several I frames. PoPT reassembles
the stream per link (port + from + to, per direction, only I frames with PID 0xF0); repetitions are recognised by
N(S) + content, missed frames are marked "incomplete", only the CRC makes a frame valid. A false header in plain
text fails at the escape rule or the CRC at the latest; the bytes then appear as normal text.

**Limits for F2 (LZHUF) payloads on receive** (`fnc/lzhuf.py`, `prp/prp_rx_budget.py`):

- One frame unpacks to at most 64 KiB (`MAX_OUT_PRP`) in at most 10 s (`MAX_S_PRP`). The 4-byte length head of
  LZHUF is checked before decoding; a longer claim, input that ends too early or a decode over the time limit
  drops the frame.
- The compressed frames inside one batch (OPT 63) together unpack to at most 256 KiB in at most 10 s; the rest of
  the batch is dropped.
- A batch (OPT 63) inside a batch is dropped (PoPT never nests batches). Bytes between inner frames without
  PRP flag are skipped up to the next flag; such bytes and broken inner frames are logged at most once per minute
  and connection.
- Before the login (the peer has not proved the admin password to us) one connection may unpack at most 256 KiB
  in at most 10 s of decoding per 60 s. Over the budget the frame is dropped. Our own login at the peer does not
  count. After the login only the frame and batch limits apply. All connections together may unpack at most 1 MiB
  in at most 20 s per 60 s before the login, so many connections cannot add up their budgets.
- Remote monitor frames (OPT 0–19) are taken only while our own subscription runs (the peer has ACKed our
  `gui_rem_mon` request); other monitor frames are dropped. The PRP monitor decoder unpacks at most 256 KiB in
  at most 10 s per 60 s and decoder; above that it shows the frame as not unpacked.
- Our subscriptions at the peer (remote `gui_rem_mon`, `cli_rem_mon`, `log_stream`) come on only by the peer's
  ACK or answer to our own OPT 26 request for that value. The states of a handshake (long form) and an OPT 26
  answer without our request, or beyond it, may switch them off, never on (R72, `OWN_REQUEST_ONLY`).
- A handshake answer (OPT 20, F1 = 0) without our own handshake request is ignored; it never starts the
  automatic login.
- Our attempt ends without success (timeout, NACK): "no automatic login after this handshake" (side bar,
  `prp.chan_handshake`) ends with it, so the next good handshake logs in as configured (R72). A handshake the
  CLI starts (`handshake_always`) that could not be sent (no own identity) leaves no remote identity: it is not
  "done" without a PRP exchange (R72).
- The drop is logged at most once per minute and connection. Before the login a frame the sender provably forged
  (announced length above 64 KiB, no length head, input ending before the announced length; no PoPT sends one) is
  reported to the security system as `protocol_probe` (probe `prp_lzhuf`); with an IP (direct AXIP) the rule
  protocol_probe bans it. Not reported: a used-up budget, a decode over the time limit (`LzhufTimeout`, depends on
  our CPU) and anything after the login.

## 6. Security

- **No encryption** (amateur radio). Everything is clear text, only LZHUF-compressed. The former bit
  "E = encrypted" in the ADMIN-FLAG is abolished; bit 7 is now S (signed).
- **Who may do what** (`UserDB/rights_manager.py`):
  - Handshake: `remote_access_allowed` globally on and call not blocked.
  - Services: function rights `gui_rem_mon`, `cli_rem_mon`, `cli_esc` (rights level of the station).
  - PRP-Admin: function `prp_admin`, level "admin" only. In addition, login required per sub-op/op (principle:
    without login only `NO_LOGIN_OPS`); some things local only (below).
- **Login**: challenge–response, the password never goes over the air. Protection against replay (nonce per
  attempt, one answer only), mirroring, failed attempts (waiting time) and flooding (limits in section 5).
  Minimum password length 8 characters (`prp/prp_password.py`).
- Radio is readable by everyone. A login that was overheard (challenge and answer) allows offline guessing of
  weak passwords, because the answer is an unsalted SHA-256. Use long passwords. A login v2 is planned.
- **Signed admin requests** (from `PRP_VER_ADM_SIG` = 2.127.15): HMAC-SHA256 tag, 4 bytes, with counter; protects
  against taken-over connections and forged senders after the login. Required as soon as the logged-in station
  can sign according to its identification (fixed per login; an older version reported later does not lift
  it until logout). Older clients stay unsigned. The content stays clear text; the signature only proves origin.
- **Forged call without password** can: get a handshake, and without login the reading admin ops
  (`NO_LOGIN_OPS`: GET_CONFIG with masked secrets, GET_STATS, SYS_INFO, PING) if the forged station has rights
  level "admin". Decided deliberately.
- **Admin access rules** (server, `prp/prp_admin/*`):
  - Order of the checks: an `op` that does not fit the sub-op is refused with "op … not allowed", an unknown
    sub-op with NACK, both before the login is checked (no security event `cmd_denied` in these cases).
  - CANCEL (17) needs no login; it is executed before the admin right and the login are checked and only drops
    unsent parts of a response on the same connection, so it cannot cancel anything of another connection.
  - Without login only (sub-op, op): 0 get/list/info, 4 get/list, 14 sysinfo, 15 ping, and 17 CANCEL (above).
    GET_USERDB and GET_LOGS (data of third parties) only after login. Everything else, also future sub-ops, needs
    a login on this connection, reason "login required"; the refusal goes to the security system as
    `prp/cmd_denied`.
  - 9 RESTART_POPT, 10 REBOOT, 11 SHUTDOWN, 16 RUN_COMMAND only after login; 16 additionally only as a signed
    request ("signed request required …").
  - RUN_COMMAND (local `prp_cfg`): `admin_run_cmd` on AND the first word of the command exactly in
    `admin_run_cmd_whitelist` (`*` = all; empty list = none, reason "RUN_COMMAND disabled …"). No shell;
    `.bat`/`.cmd` refused; one command per connection ("busy …"); output read up to 64 KB; on timeout the whole
    process group is ended.
  - External programs: `extproc_list` (14), `extproc_start|stop|restart` (9) by instance name only, after
    login and with PRP-Admin right; never paths, arguments, configuration or autostart remotely.
  - 1 SET_CONFIG and 3 SET_USERDB only after login. Never writable remotely: `prp_cfg.admin_run_cmd*`,
    `prp_cfg.ui_*` (PRP over UI), `prp_cfg.admin_shell*` (shell), `right_level_tab`, `glb_rights`, the sections
    in `cfg/schema` `LOCAL_ONLY_SECTIONS`, the fields in `cfg/schema` `LOCAL_FIELDS` plus PRP additions (device,
    address and path fields of ports, among them the TNC switches of KISS serial `parm_tnc_*`, R37; the connect
    path of a BBS forward partner); in the UserDB only released fields (no passwords/secret fields, not
    call/SSID, not rights, not TYP). An inadmissible field refuses the whole request; the answer is
    `{"status":"error","reason":"… not writable remotely …"}`.
  - **Station texts (B3, R43, not built yet):** the one exception in `stat_cfgs`. SET_CONFIG `op` `set` may write
    `stat_cfgs.<CALL>.stat_parm_{ctext,btext,itext,litext,atext}`, one field per key, `<CALL>` exactly a set-up own
    station (else refused, no file). Value `str`, at most 4096 characters and 8 KiB UTF-8, after normalising line
    ends as the local form does no control characters except CR, LF, TAB; empty = text off. Stored in the same
    file and encoding as a local edit (`CFG_usertxt_path`), atomically; the previous text stays as `.prev` (one
    step). `op` `reset` on these keys is refused. Limits: 5 writes per connection and minute and 20 per sender call
    and hour, every attempt counts; above: `{"status":"error","reason":"rate"}`, no security block. Audit per field
    without content (`stat_text_set` / `stat_text_refused`); error texts name no file path. The text works from the
    next connect and runs through the same variable replacement as a local text (sensor values can go out; no new
    kind of replacement). All other `stat_cfgs` fields (calls, CLI type, passwords, `stat_parm_utext`, variants)
    and a whole block stay local. A server before R43 refuses the key as "not writable remotely"; the client offers
    the fields for editing only to a server from the R43 version (threshold `PRP_VER_STAT_TEXT`, set at release)
    and marks a too long text before sending. Draft and security review: DEV-PRP B3, SECURITY>PRP-42.
  - **Allow list**: in the areas of `cfg/schema` `REMOTE_ALLOWLIST_AREAS` (today only `mh_cfg`, pilot) only
    schema entries released for remote may change (`cfg_schema.check_remote_set`); a list is set as a whole
    only. If the check is missing or fails, the request is refused.
  - A port change of the own access port needs the rollback procedure (section 3.6).
  - 3 SET_USERDB marks a remote change as a sysop change (`note_local_edit(call, 'M')`, DEV-UserDB A3) before
    saving; no change on the wire.
  - GET_LOGS `files`/`fetch` (log download): login on this connection, admin v2 and the own right `prp_log_dl`
    on top of `prp_admin`. The level "admin" has it through "all"; custom rights per station must name it. An
    error in the rights check refuses. Readable are only log files directly in the log folder (no subfolders,
    no links, no `*.zip`); secret values are masked as `***`.
  - These are the main rules only. The complete lists are in the code (`cfg/schema` `LOCAL_ONLY_SECTIONS` and
    `_LOCAL_ONLY_FIELDS` / `_PRP_EXTRA_LOCAL_FIELDS` in `prp/prp_admin/prp_admin_modules/prpAdminMod_config.py`) and change over time. New local-only entries
    in development round 26: `gpio_cfg` as a whole section, the pipe address and the start text of a pipe, the
    settings of TNC2-EMU, Meshtastic/MeshCore and INTERN ports, the connection path of a BBS forward partner and
    the device path of a 1-Wire sensor. The explicit release list (schema field `remote`) is in use for the
    allow list areas only (above).
  - 12 FILE_DOWNLOAD and 13 FILE_CHUNK_REQ only after login; user DB, configuration, key, lock, backup and
    temporary files and `security` are never readable.
  - GET_CONFIG masks secrets as `********`; a SET with `********` at such a place keeps the stored value.
- **Security events** to the security system (`core/security` `report_conn`): `prp/login_ok`, `prp/login_fail`
  (also "reflected challenge", "no password"), `prp/cmd_denied` (admin refusal without login); notice
  `prp_reflect_own` (info) when an own login came back over a foreign way (section 3.2).
- **Subscriptions**: monitor data go only to a peer that subscribed them (state 2), and the services that need
  the login end with the logout (section 3.3, R34).
- **Stored password**: since N169 both stations store the PRP secret only as H = SHA256(password) and the SYS
  password apart in clear text (section 3.2a). H is equal to a password for PRP: protect the data directory.
- **Defaults**: automatic handshake off (`handshake_always` = False); without a handshake no PRP frames are sent.

## 7. Versions

**There is no protocol version on the wire.** "v1.6" was the version of the old document. The peer is identified
by the **PoPT version in the station identification** from the handshake (`{PoPT-2.127.41-…}`, format in
`cli_station_ident_login.md`), compared with thresholds from `prp/prp_const.py`:

| Threshold | Value | Meaning |
|---|---|---|
| `PRP_VER_LOG_STREAM` | 2.127.15 | the client offers the log stream (OPT 28, state keys 10–13) only from this version |
| `PRP_VER_ADMIN` | 2.127.12 | the admin client sends requests only to stations from this version; an older one gets none: the job ends at once with "remote too old (needs 2.127.12)" and the admin window shows that instead of empty tabs. Without a version in the handshake (short form) nothing changes. Reason: 2.127.11 and the first 2.127.12 state answer admin requests not at all (mixed test 2026-12-22: 'unknown sub-op 0', no answer, no NACK, every job ended by the 180 s timeout). An early 2.127.12 still costs one timeout; 2.127.13 would lock out a late 2.127.12 whose admin works (decision DEV-Plan-Protokoll, proposal PRP>PLAN-PROTOKOLL-24) |
| `PRP_VER_USERDB_SYNC` | 2.127.82 (set by the coordination with the R64 merge) | OPT 29 (user DB sync) only with stations from this version |
| `PRP_VER_STAT_TEXT` | 2.127.60 (R43) | the admin client offers the five station texts for editing (SET_CONFIG, section 6) only to a server from this version; below it the window shows a lock line with the version (`gui/prp/admin/tab_editor.py`, `prpAdmin_client.py`) |
| `PRP_VER_ADM_SIG` | 2.127.15 | the server requires signatures from stations from this version (all identifications starting with "PoPT": PoPT, PoPTNode, PoPTBOX, PoPTMCast) |
| `PRP_VER_RESTR`, `PRP_VER_RESTR_HANDSHAKE`, `PRP_SW_RESTR` | 2.123.20, 2.123.24, "PoPT" | **not used in the code** (only defined); there is no version lock for the handshake |

Further negotiation without a version:

- Admin answer format v2: bit 5 in the ADMIN-FLAG of the request; older servers ignore it and answer JSON.
- New admin ops in old sub-ops: an old server answers `op '…' not allowed for …`.
- New sub-op: an old server answers NACK (not distinguishable from "refused"). Stations before `PRP_VER_ADMIN`
  (2.127.11, early 2.127.12) do not answer admin requests at all (no NACK); the client does not send them.
- New state keys: an old station skips the key-ID and does not confirm it.
- New OPT-ID: an old station ignores it (log warning).
- The handshake short form (identification only) is still understood.

| Doc. version | PoPT | Change | Compatible with |
|---|---|---|---|
| up to 1.5 | up to 2.127.14 | basic format, handshake, login, state update, admin (JSON), CLI-ESC, batch, monitor (exact history not reconstructed) | – |
| 1.6 | 2.127.15 | log stream (OPT 28, keys 10–13), admin v2 (bit 5, parts, hash, CANCEL), signed admin requests (bit 7), state table corrected | older stations, by the negotiation above |
| (no format change) | 2.127.32 ff. | login-required principle for admin ops, login refusals without challenge, limits for challenges | all |
| (no format change) | 2.127.38 ff. | new admin ops `extproc_*` in sub-op 9 and 14 | older servers answer "not allowed" |
| (no format change) | 2.127.44–2.127.55 (allowlist 44, log download 48, schema labels 49, access port fallback 50, monitor subscription 51, port form and own-station reflection 54, beacon list check 55; SET_USERDB source M and shell: no VER yet) | GET_LOGS `files`/`fetch` (log download, needs v2); SET_CONFIG `confirm`/`pending` and `guard` (access port rollback); allow list and more local-only fields for SET_CONFIG; remote monitor only with subscription, logout ends login services; own-station login pairing; OPT 40 UI datagrams (appendix B); sub-op 18 SHELL reserved (in work, off); OPT 29 reserved | older servers answer "not allowed" for new ops; an older client without `guard` gets "access port: confirmation required" for dangerous access port changes |

| (new OPT) | from `PRP_VER_USERDB_SYNC` | OPT 29 user DB sync (UDS1, 3.7a), PRP right `userdb_sync` | older stations get no OPT 29 (version gate); an unknown OPT 29 is ignored there anyway |

## 8. Compatibility with FBB, TNN and BPQ

| System | Status | Notes |
|---|---|---|
| FBB | not affected | sees PRP bytes only if a PoPT sysop starts a handshake by hand on a connection to it; not tested |
| TNN (TheNetNode) | not affected | as FBB |
| BPQ | not affected | as FBB |

- PRP is **PoPT↔PoPT only**; no foreign system speaks or understands it.
- **PoPT sends nothing unasked**: without a handshake no PRP frames go out, and the automatic handshake is off
  by default. With `handshake_always` on, however, PoPT would send a binary handshake to every station that sends
  a `{…}` identification, also to a foreign node program (the software is not checked, section 7). The foreign
  station then shows ~20–60 bytes of garbage and does not answer; the attempt expires after 90 s.
- **Receive**: PoPT searches every connection stream for `8D 81`. This sequence can occur in texts of foreign
  stations (e.g. CP437 "ìü"). A false hit would have to pass the escape rule and the CRC; otherwise the bytes go
  on unchanged as text (section 2.1).

## 9. Examples

Hex dumps generated with the real encoder (`PRPProtocolHandler.encode_frame`) in a test copy (source: DEV-PRP,
internal contribution).
MD1ABC (client, PoPT 2.127.41) ↔ MD2XYZ (server). Password: placeholder `<password>`; nonce
artificially `10 11 … 1F` (real: random).

```
; MD1ABC -> MD2XYZ  handshake CMD, long form, OPT 0x54 = F1 + 20, LEN 0x25 = 37
0000  8d 81 54 25 00 7b 50 6f 50 54 2d 32 2e 31 32 37   ..T%.{PoPT-2.127
0010  2e 34 31 2d 34 7d 00 01 01 00 02 01 00 03 01 00   .41-4}..........
0020  06 01 00 07 02 3c 00 08 01 00 f3 27               .....<.....'
;     identification "{PoPT-2.127.41-4}", 00, states: 01 cli_rem_mon=0, 02 gui_rem_mon=0, 03 rem_mon_port=0,
;     06 batch_mode=auto, 07 batch_wait=60 (3c 00), 08 cli_esc=0; CRC f3 27
;     (shortened: real handshakes carry all public states, also 04/05 and 10–13)

; MD1ABC <- MD2XYZ  handshake RESP, short form (OPT 0x14 = 20, F1 = 0)
0000  8d 81 14 12 00 7b 50 6f 50 54 2d 32 2e 31 32 37   .....{PoPT-2.127
0010  2e 34 31 2d 34 44 7d 9f 69                        .41-4D}.i

; MD1ABC -> MD2XYZ  login REQ (OPT 0x57 = F1 + 23, LEN 0)
0000  8d 81 57 00 00 c2 17                              ..W....

; MD1ABC <- MD2XYZ  login challenge (OPT 0x17, LEN 16, nonce)
0000  8d 81 17 10 00 10 11 12 13 14 15 16 17 18 19 1a   ................
0010  1b 1c 1d 1e 1f b0 5f                              ......_

; MD1ABC -> MD2XYZ  login RESP = SHA256(SHA256(<password>) ‖ nonce)
0000  8d 81 58 20 00 <32 bytes answer>  <CRC 2 bytes>
;     OPT 0x58 = F1 + 24, LEN 0x20 = 32; answer and CRC depend on the password (not shown)

; MD1ABC <- MD2XYZ  login ACK "O"
0000  8d 81 18 01 00 4f bf 94                           .....O..

; MD1ABC -> MD2XYZ  state update: gui_rem_mon (02) = 1, rem_mon_port (03) = 1
0000  8d 81 5a 06 00 02 01 01 03 01 01 e3 56            ..Z.........V
; MD1ABC <- MD2XYZ  answer: both accepted (same keys, F1 = 0)
0000  8d 81 1a 06 00 02 01 01 03 01 01 3a 09            ...........:.

; MD1ABC -> MD2XYZ  PRP-Admin PING: ADMIN-FLAG 0x2f = V2 (0x20) + sub-op 15, SEQ 7, JSON {"op":"ping"}
0000  8d 81 5b 0f 00 2f 07 7b 22 6f 70 22 3a 22 70 69   ..[../.{"op":"pi
0010  6e 67 22 7d d3 eb                                 ng"}..
;     (after the login of a station able to sign: bit 7 set, 4 byte HMAC tag at the end)

; PRP-ABORT (OPT 21, F1 = 0, LEN 0) – fixed byte value
0000  8d 81 15 00 00 0f 64                              ......d

; escaping: CLI-ESC uncompressed with payload 41 8D 42 8F 43 -> LEN 7
0000  8d 81 7e 07 00 41 8f 92 42 8f 9b 43 69 88         ..~..A..B..Ci.
```

Monitor, batch and log stream (generated with `PRPProtocolHandler.encode_frame` and
`prp_log_stream.encode_record`, time 14:30:05). One UI frame MD1XXX → MD2XXX with the text "Test".

- **Monitor (OPT 0–19 = port number):** payload = time, 3 byte BCD (`14 30 05`) + raw AX.25 frame without FCS.
  F1 (bit 6) = 1: the station sent the frame itself. A single frame is sent with a compression attempt; here the
  plain text is shorter, so F2 = 0.
- **Batch (OPT 63):** payload = several complete, uncompressed PRP frames in a row (each with `8D 81`, LEN and
  CRC), the whole LZHUF-compressed (F2 = 1) and with F1 = 1. Collecting into batches starts only with more than
  `PRP_BATCH_MIN_PACK` = 4 waiting frames (the example shows the format with only 3); the target size of a batch
  frame is one L2 send window (section 2.3).
- **Log stream (OPT 28):** sequence of records `time (3, BCD) | level<<5 + source (1 byte) | text UTF-8 | 00`.
  Level 1–5 = DEBUG … CRITICAL; level 0 = meta record, then "source" is the kind (1 = repetition of the previous
  record, text = count; 2 = dropped, text = count). Sources: 0 PoPT, 1 BBS, 2 PRP-Admin, 3 NetRom, 4 logbook.
  IP addresses are masked before sending. In the example: `60` = level 3 (WARNING), source 0; then meta
  "4 repetitions" (`01`, text `34`).

```
; AX.25 UI raw (MD1XXX>MD2XXX, "Test"), 20 bytes
0000  9a 88 64 b0 b0 b0 60 9a 88 62 b0 b0 b0 61 03 f0   ..d...`..b...a..
0010  54 65 73 74                                       Test

; monitor OPT 1 (port 1, received, F1 = 0), single, 30 bytes
0000  8d 81 01 17 00 14 30 05 9a 88 64 b0 b0 b0 60 9a   ......0...d...`.
0010  88 62 b0 b0 b0 61 03 f0 54 65 73 74 be 09         .b...a..Test..

; monitor OPT 1 (port 1, sent, F1 = 1), single, 30 bytes
0000  8d 81 41 17 00 14 30 05 9a 88 64 b0 b0 b0 60 9a   ..A...0...d...`.
0010  88 62 b0 b0 b0 61 03 f0 54 65 73 74 f7 84         .b...a..Test..

;   batch content 1, 30 bytes
0000  8d 81 01 17 00 14 30 05 9a 88 64 b0 b0 b0 60 9a   ......0...d...`.
0010  88 62 b0 b0 b0 61 03 f0 54 65 73 74 be 09         .b...a..Test..
;   batch content 2, 30 bytes
0000  8d 81 41 17 00 14 30 07 9a 88 64 b0 b0 b0 60 9a   ..A...0...d...`.
0010  88 62 b0 b0 b0 61 03 f0 54 65 73 74 3a 3f         .b...a..Test:?
;   batch content 3, 30 bytes
0000  8d 81 00 17 00 14 30 08 9a 88 64 b0 b0 b0 60 9a   ......0...d...`.
0010  88 62 b0 b0 b0 61 03 f0 54 65 73 74 e4 d8         .b...a..Test..

; batch OPT 63 (3 monitor frames, LZHUF), 65 bytes
0000  8d 81 ff 3a 00 5a 00 00 00 19 0d c6 e8 f1 9a 0d   ...:.Z..........
0010  e6 44 98 53 e0 79 75 73 d9 7b 79 ee 8c 03 7b 71   .D.S.yus.{y...{q
0020  ef 9e 0f 8f 9b fc 01 2b 2b 8b 89 cd 8f 92 0e e4   .......++.......
0030  e7 43 bc 6e 5c f9 f8 35 41 dc a5 40 ed c1 90 e7   .C.n\..5A..@....
0040  ac                                                .

; log stream payload (2 records), 26 bytes
0000  14 30 05 60 50 6f 72 74 20 31 3a 20 6c 69 6e 6b   .0.`Port 1: link
0010  20 75 70 00 14 30 05 01 34 00                      up..0..4.

; log stream OPT 28, 33 bytes
0000  8d 81 5c 1a 00 14 30 05 60 50 6f 72 74 20 31 3a   ..\...0.`Port 1:
0010  20 6c 69 6e 6b 20 75 70 00 14 30 05 01 34 00 3c    link up..0..4.<
0020  37                                                7
```

## 10. References

- Code and tests: see the header table; per part:

| Part | Code | Tests |
|---|---|---|
| frame, escaping, CRC, dispatch, handshake, states | `prp/prp_protocol_handler.py`, `prp/prp_dec_fnc.py`, `fnc/crc_fnc.py`, `prp/prp_handshake_handler.py`, `prp/prp_state_manager.py` | `tests/test_prp_phase1.py`, `tests/test_prp_phase2.py`, `tests/test_prp_options.py`, `tests/test_prp_remote_smoke.py` |
| receive, resync, ABORT | `prp/prp_rx_processor.py` | `tests/test_prp_rx_resync.py` |
| send, priority, preemption | `prp/prp_tx_buffer.py` | `tests/test_prp_phase2.py` |
| login, waiting time, nonces, mirroring | `prp/prp_auth_handler.py`, `prp/prp_password.py` | `tests/test_prp_login_limits.py`, `tests/test_prp_login_reflection.py`, `tests/test_prp_login_reflection_own.py`, `tests/test_prp_password.py` |
| control 21/22, end of connection | `prp/prp_control_handler.py`, `PRPremote.close` | `tests/test_prp_close_on_cleanup.py` |
| monitor, overhearing | `prp/prp_remote_monitor.py`, `prp/prp_mon_decoder.py` | `tests/test_prp_mon_decoder.py`, `tests/test_prp_remote_monitor_subscription.py` |
| admin: access port rollback, allow list, forms | `prp/prp_admin/port_guard.py`, `prp/prp_admin/cfg_apply.py`, `prpAdminMod_config.py`, `prp/prp_admin/prpAdmin_fields.py` | `tests/test_prp_port_guard.py`, `tests/test_prp_admin_cfg_apply.py`, `tests/test_prp_admin_allowlist.py`, `tests/test_prp_admin_login_gate.py`, `tests/test_prp_admin_fields.py`, `tests/test_prp_admin_mask.py` |
| admin: log download | `prpAdminMod_log.py`, `prp/prp_admin/prpAdmin_logfetch.py` | `tests/test_prp_admin_log_download.py` |
| log stream | `prp/prp_log_stream.py` | `tests/test_prp_log_stream.py` |
| NET/ROM L4 as carrier | `ax25/ax25_netrom/l4_session.py` | `tests/test_prp_netrom_l4.py` |
| admin (signature, v2, SEQ, login requirement, write guard, files, …) | `prp/prp_admin/*` | `tests/test_prp_admin_*.py` (among others `_sig`, `_v2`, `_seq`, `_login_gate`, `_write_guard`, `_files_guard`, `_client`), `tests/test_prp_run_command.py`, `tests/test_prp_power_actions.py` |
| rights | `UserDB/rights_manager.py` (`PRPRightsManager`) | via the admin/phase tests |
| PRP over UI (appendix B) | `prp/prp_ui/*`, `ax25Port.quiet_for`, `ax25Port._rx_UI_handler`, `gui/settings/prp_ui_section.py` | `tests/test_prp_ui_*.py`, `tests/test_ax25_port_quiet.py`, `tests/test_prp_mon_decoder.py` |

- Station identification line: `cli_station_ident_login.md` (DEV-CLI).
- Older text: `doc/specs/prp_specification.txt` (German, v1.6). **This file replaces it after completion**; a
  pointer to this file remains there. Corrections against v1.6: appendix "Changes compared with v1.6" (L4) and
  appendix A.7 (L3).
- Foreign sources: none (PRP is PoPT-own). The CRC routine follows the SMACK CRC of TheFirmware 2.42 (code comment
  in `fnc/crc_fnc.py`).

## Appendix: Changes compared with v1.6

Deviations of the old `doc/specs/prp_specification.txt` v1.6 from the code (L4 part); this file follows the code.

| # | v1.6 said | Code does | Note |
|---|---|---|---|
| 1 | chap. 5, OPT 24: login ACK `b"OK"` / `b"FAIL"` | `O` / `F` (1 byte) | section 2.2 |
| 2 | chap. 2: F1 = "command" for all OPT-IDs | for OPT 0–19 F1 = frame sent by the station itself | section 2 |
| 3 | chap. 1: "CRC16-CCITT"; low/high only in the drawing, variant not named exactly | CRC-16/CCITT-FALSE, low byte first, check value 0x29B1 | section 2 |
| 4 | chap. 3: escaping 8D first, then 8F | 8F first, then 8D | otherwise 8F 92 would be replaced twice |
| 5 | chap. 5, OPT 20: identification string only | long/short form; `F` = refusal | section 2.3 |
| 6 | chap. 5, OPT 26: answer keys or NACK | also `O` = valid, nothing left to encode | section 2.3 |
| 7 | chap. 9 "Aktueller Implementierungsstand (04.01.2026)" | date outdated; L3 is off in operation | appendix PRP-L3 |
| 8 | `PRP_VER_RESTR*` / `PRP_SW_RESTR` (version restriction) | defined, but not used | no version lock for the handshake (section 7) |
| 9 | chap. 6 "only LZHUF is used" | correct; batch contents singly uncompressed, the batch as a whole compressed | the monitor decoder unpacks at most 64 KiB |

## Appendix: PRP-L3 transport (experimental, not interoperable)

| | |
|---|---|
| Status | current draft, not interoperable, off in operation |
| Code | `prp/prp_l3/prp_transport_layer.py`, `prp/prp_l3/prp_transport_states.py`, `prp/prp_l3/prp_tx_scheduler.py`, `PRPProtocolHandler.encode_l3_frame` |
| Tests | none for the L3 logic; `tests/test_prp_remote_smoke.py` only checks that no scheduler is created for `ax25_l3` |

Not part of anything a station sends today. This appendix records the draft and the state of the code so that
nobody takes it for finished. Source: code read by DEV-PRP, not executed; statements about misbehaviour when
switched on are a reading of the code, not measured. **Chapters 7–10 of the old specification
(`doc/specs/prp_specification.txt`) are superseded by this appendix and no longer valid.** Whether L3 is pursued
at all is decided by DEV-Koordination.

### A.1 Purpose and status

- Intended as a reliable transport for ways **without** their own reliability (UI frames, APRS, mail transport),
  with fragments, selective acknowledgement and two channels (prio / noprio). OPT-IDs 30–39 are reserved for it.
- **Off in operation:** all real connections create PRP with `conn_typ = 'ax25_l3'`
  (`ax25/ax25_l3/ax25Connection.py`, `ax25/ax25_netrom/l4_session.py`); for this type
  `use_transport = False` (`prp/prp_l3/prp_transport_layer.py` `_config_per_type`, head comment: AX.25 L2
  already provides reliability). Consequences:
  - the L3 scheduler is not created, the L3 tasker does not run (`prp/prp_remote.py`);
  - `prp_tx_reliable` (e.g. PRP-Admin) sends as a normal L4 frame (`prp_remote.py`);
  - received OPT 30–39 are dropped without answer (debug log, `prp_protocol_handler.py`).
- **No config key**: the parameters are fixed in the code per connection type. Switching on would only be possible
  with another `conn_typ` (only the old test program `prp/prp_TestAPP/` does that, and it no longer fits the code).

### A.2 Frame format (as in the code)

Same outer frame as L4, with a SEQ byte after LEN (`PRPProtocolHandler.encode_l3_frame`):

```
8D 81 | OPT | LEN lo | LEN hi | SEQ | DATA (escaped) | CRC lo | CRC hi      ; LEN = 1 + len(DATA escaped)
```

| OPT | Name | Bit 6 | Bit 7 | SEQ | DATA |
|---|---|---|---|---|---|
| 39 | DATA | 1 = prio channel | 1 = more fragments follow | send sequence of the channel | fragment of an inner L4 frame (below) |
| 31 | ACK / NACK / ACK request | 1 = prio channel | 1 = answer or request (read as "request" on receive) | next expected SEQ | BITMASK_LEN (1 byte) + bit mask; `00` = pure ACK |
| 30 | SYN | answer (SYN-ACK) | command (SYN) | own prio SEQ | own noprio SEQ, expected prio SEQ, expected noprio SEQ (1 byte each) |
| 32 | FIN | | | own prio SEQ | own noprio SEQ |
| 33 | RST | | | as SYN | as SYN |
| 34 | ERROR | | | as SYN | as SYN (no error code) |
| 35–38 | free | | | | |

- **Inner frame in DATA**: OPT byte of the original frame (bit 6 = tx, bit 7 = LZHUF) + its escaped, possibly
  compressed payload, **without** flag, LEN and CRC (`encode_frame(..., layer3=True)`). It is escaped a second
  time in the outer frame.
- **SEQ**: 8 bit, wrap modulo 256, one counter per channel. Window `min(window_size, 128)`; "lies behind me" =
  distance ≥ 128 (half ring).
- **Bit mask**: bit i (byte i//8, LSB first) = SEQ (next expected + i) is present at the receiver. Length
  `(distance + 7) // 8 + 1`: at most 17 bytes within the window (128), 33 bytes arithmetically (distance up to
  255); plus one length byte in each case.
- **Fragment size**: `pac_size − 8` bytes; last fragment bit 7 = 0.

### A.3 Procedure (draft, as laid out in the code)

```
A -> B   SYN (bit 7)              ; A: INIT -> SYN_SENT
A <- B   SYN-ACK (bit 6)          ; B: INIT -> ESTABLISHED; A: -> ESTABLISHED
A -> B   DATA seq n, n+1 … (bit 7 = more)
A <- B   ACK next=n+k, mask 00    ; or NACK with mask: missing SEQs
A -> B   DATA (repetition of the missing SEQs)
```

- Acknowledgement per `ack_mode`: `always` (every fragment), `on_end` (last fragment), `on_request`; sent after
  `ack_delay`.
- Repetition after `retry_timer` without acknowledgement, up to `retry_limit`; then RST and abort.
- SYN repetition without upper limit; SEQ values in the SYN are not evaluated on receive.
- FIN and ERROR are never sent; a received FIN → FIN_WAIT.

### A.4 States

`PRPState` (`prp/prp_l3/prp_transport_states.py`): CLOSED, INIT, SYN_SENT, SYN_RCVD, ESTABLISHED, ACK_WAIT,
RECOVERY, FIN_WAIT, CLOSING. Table `STATE_TABLE`; unknown event = state stays. Held in
`PRPTransportLayer._l3_state` per channel (start: prio INIT, noprio ESTABLISHED); the connection state is that of
the prio channel. The send scheduler (`prp/prp_l3/prp_tx_scheduler.py`, `TxBatchState`: IDLE, PREPARE_BATCH,
SEND_FRAME, WAIT_FOR_ACK, RETRY_SELECT, ABORTED) is an unfinished draft.

### A.5 Parameters (fixed in the code, `_config_per_type`)

| Type | on | retry_limit | retry_timer | pac_size | window | ack_mode | ack_delay | timeout / keepalive |
|---|---|---|---|---|---|---|---|---|
| ax25_l2 | yes | 1000 | 0.8 s | 180 | 128 | always | 0.08 s | 1800 / 600 s |
| **ax25_l3 (all real connections)** | **no** | 1000 | 0.8 s | 180 | 128 | always | 0.08 s | 1800 / 600 s |
| pr_mail | yes | 0 | 0 | 8000 | 8 | on_end | 0.06 s | 604800 / 86400 s |
| aprs | yes | 3 | 600 s | 100 | 32 | on_end | 0.5 s | 3600 / 800 s |

`timeout` and `keepalive_interval` are evaluated nowhere. No backoff, no rate limit.

### A.6 Known gaps (reading of the code; relevant only if L3 is ever switched on)

- New data are taken from the buffer only in state ACK_WAIT; a sender in ESTABLISHED never sends.
- Every ACK carries bit 7 = 1 and is treated as an ACK request by the receiver (possible ping-pong).
- The receiver does not decompress the inner frame, although it is sent compressed.
- `pac_size = None` from the admin call leads to a runtime error; the adapter is `None`.
- The scheduler calls methods that do not exist.
- CLOSED is a dead end (the transition to INIT is never triggered).
- On a normal acknowledgement "Dropping stale pending" is logged and the callback is reported with an error.

### A.7 Differences to the old specification (chapters 7–10)

1. DATA: old spec bit 7 = prio, bit 6 = more; code the other way round (bit 6 = prio, bit 7 = more). The comment
   in `prp_protocol_handler.py` is also wrong.
2. ACK: old spec bit 7 = prio, bit 6 = 0, bit mask = LEN−1 (0–254 bytes); code bit 6 = prio, bit 7 =
   answer/request; bit mask at most 17 bytes within the window (128), 33 bytes arithmetically; plus one length
   byte in each case.
3. DATA content: old spec "complete L4 frame without flags/CRC"; code also without LEN, escaped twice.
4. SYN: old spec bit 6 = resync request, all control packets bit 7 = 1; code bit 6 = SYN-ACK, SYN-ACK has
   bit 7 = 0, flags are ignored on receive.
5. ERROR: old spec error code + text; code 4 SEQ bytes, never sent.
6. Lazy handshake "on first DATA → ESTABLISHED": commented out in the code.
7. "Enabled for PRP-Admin (27), CLI-ESC (62)": only in a list; off in operation.
8. Chap. 10 (TX control) describes states that do not exist in the code; the modes batch/aggressive/passive are
   missing.
9. "Window default 128" only for `ax25_*`; aprs 32, pr_mail 8.
10. Chap. 9 "Stand 04.01.2026" outdated.


## Appendix B: PRP over UI (datagrams, OPT 40)

| | |
|---|---|
| Status | built (PRIO 76 steps U0–U4), off by default; reviewed by DEV-Security (SECURITY>PRP-23, -24) and DEV-AX25 (U0); matches the code on `feature/prp` up to 26c58e29 (DEV-PRP, 2026-12-21; no change on the UI wire after 8d93899b) |
| Code | `prp/prp_ui/frame.py` (format), `prp/prp_ui/ui_sig.py` (keys, tag, counters), `prp/prp_ui/hub.py` (request/answer, repeats), `prp/prp_ui/burst.py` (send planner), `prp/prp_ui/service.py` (one hub per core), `ax25/ax25_ports/ax25Port.py` (`quiet_for`, `_rx_UI_handler`), `gui/settings/prp_ui_section.py` (keys, switch), `prp/prp_mon_decoder.py` (monitor) |
| Tests | `tests/test_prp_ui_burst.py`, `tests/test_prp_ui_sig.py`, `tests/test_prp_ui_hub.py`, `tests/test_prp_ui_service.py`, `tests/test_prp_ui_settings.py`, `tests/test_ax25_port_quiet.py`, `tests/test_prp_mon_decoder.py` |
| Not built | streams over several frames with gap beacon and broadcast to `PRPDAT`: now drafted as appendix C (PRIO 76, 22.12.); PoPT ↔ PoPT files go this way (D1, decided 22.12.) |

### B.1 Purpose

Short commands and answers between two PoPT stations without a connection, for example switching a relay
(the first service, remote GPIO, comes from DEV-Plan-Automation). One datagram is one UI frame. Nothing is
encrypted: everyone can read header and data, the tag only proves who sent it.

### B.2 Frame

UI frame, PID `0xF0`, destination = the other station, digipeaters as given by the sender. The info field is an
ordinary PRP frame (section 2), never compressed:

    8D 81 | OPT | LEN (2, little endian) | BODY (escaped) | CRC16 (over OPT, LEN, BODY)

- OPT byte: OPT-ID 40, F1 = 1 for an answer, F2 (compressed) = 0 – a set F2 is refused.
- BODY after unescaping:

      VER (1) = 1 | SERVICE (1) | REQ_ID (1) | COUNTER (4, big endian)
      | REQ_COUNTER (4, big endian, answers only) | DATA (0–200) | TAG (6)

- SERVICE 1–255: the service at the other station; REQ_ID: running number of the sender per peer. It starts at
  a random value per peer after every start of PoPT (SECURITY>KOORDINATION-540 K5, R72): a request after a restart
  then rarely meets an old answer in the peer's cache (B.4 point 7) with the same REQ_ID and DATA.
- COUNTER: per key and direction, strictly rising; the receiver keeps the last one (B.4).
- REQ_COUNTER: in the answer, the COUNTER of the request it answers.
- One request may be open per peer (stop-and-wait).

### B.3 Tag

    TAG = HMAC-SHA256(K, "PRP-UI|v1|" + FROM + ">" + TO + "|" + SERVICE + REQ_ID + COUNTER
                         + (00 | 01 + REQ_COUNTER) + DATA)[0:6]

- K: 16 byte key of the station pair (exact calls with SSID), entered at both stations in the settings
  (PRP tab, "PRP over UI"). It is never sent, not even by PRP-Admin: all `prp_cfg.ui_*` settings and the key
  file `data/prp_ui_keys.json` are local only.
- FROM, TO: calls in upper case with SSID, from the AX.25 header; the direction is in the tag.
- An answer contains the counter of the request (`01` + REQ_COUNTER), a request `00`.

### B.4 Receive

1. Only with `prp_cfg.ui_enabled` exactly `true`; otherwise the frame goes on as any UI frame (APRS etc.).
2. Over digipeaters only the copy after the last digi (H bit of the last via set).
3. Queue of 64 frames in the port thread; the checks run in the hub thread.
4. Dropped without an answer: sender is an own station call (echo), no key for the pair, unknown service,
   invalid frame.
5. The tag must match, the counter must be above the last one for this direction. The new counter is written
   (atomically, fsync of file and folder) **before** the service runs; a write error means no.
6. A wrong tag: security notice `prp_ui_bad_tag` (warn, `call:<base call>`), over AXIP also
   `report('axip', ip, 'prp_ui_bad_tag')` (group login, no ban). After 5 wrong tags in 10 min only the log and
   the notice pause for 30 min; valid tags are still accepted.
7. A request seen again gets the stored answer again, without running the service, at most 3 times and at least
   6 s apart; further repeats are dropped. "Seen again" (appendix C, C.3.1): valid tag, counter above the last
   one (point 5 as always), and the same SERVICE, REQ_ID and DATA as a request in the cache (16 per peer). Same
   REQ_ID with other DATA is a new request. The stored answer is signed again on release with a new counter and
   REQ_COUNTER = the counter of the repeat. Second match, kept for senders without appendix C: the same COUNTER
   and TAG as a request in the cache is an old-style repeat; the stored answer is sent again, signed anew, without
   the counter check of point 5 (the service does not run; same limits). (Before appendix C only this match.)
   Limits (SECURITY>PRP-41):
   - "at most 3 times, at least 6 s apart" counts per cache entry for both matches together;
   - a cache entry lives `UI_DUP_TTL_S` = 180 s from the first answer (covers the sender's 3 repeats of B.5 up
     to 2 digis), and again 180 s from each repeat of the first kind (valid new counter; SECURITY>PRP-79 KANN 1,
     R72: a late repeat still finds it, not only the sender's limit protects); after that a repeat is no longer
     known: the first kind runs as a new request (valid tag, new counter), the second kind fails the counter
     check of point 5 and is dropped;
   - every answer sent again takes a new answer counter of the server (C.3.1); a stored answer frame is never sent
     unchanged;
   - a service registered with `keep=` (GPIO: SET and PULSE) has its entries also on disk, so a repeat after a
     restart of the answering station still finds them; an unreadable file means BUSY for `UI_DUP_TTL_S` after the
     start (PRP_GPIO.md 3.4, R72 L1).

### B.5 Send

- Request: the burst planner queues it; the counter is taken and written to disk when the planner releases the
  frame for sending (C.3.1; before appendix C: when it was queued).
- Repeat when no answer: after max(6 s, `quiet_s`) + 4 s per digi + 2 × air time, doubled each time, plus up to
  25 % random, at most 3 repeats (R72, KOORDINATION: the answer side waits for a quiet channel as well, B.6, and
  our request is a foreign frame there; its `quiet_s` is taken as ours, the modes are the same); then the caller
  is told "no answer". A repeat keeps REQ_ID and DATA and gets a new counter
  and tag on release (C.3.1); an answer counts if its REQ_COUNTER is the counter of any send of this request.
- No repeat leaves later than `UI_REPEAT_UNTIL_S` = `UI_DUP_TTL_S` - 40 s = 140 s after the first send (R72):
  the other end must still know the request in its cache (B.4 point 7), else a SET or PULSE would run twice.
  A repeat due later is not sent; the caller is told "no answer".
- A request or repeat that cannot leave the burst planner (B.6: a channel that is never quiet, a port gone) is
  given up after `UI_QUEUE_WAIT_S` = 120 s in the planner: "no answer", the peer is free for the next request
  (R72). When a request ends (answer or "no answer"), a repeat still waiting in the planner is taken back.
- Answer: signed with a new counter of its own and the request counter, back over the reversed digi path,
  with priority.
- If signing the answer fails (disk full), the service has run but no answer goes out; the sender's repeat is
  then refused by the counter. **Services must therefore use absolute commands** ("relay 1 on", not "toggle
  relay 1"), so that a repeat by hand does no harm.

### B.6 Channel and limits

- Sent only when the channel is quiet: `ax25Port.quiet_for()` = seconds since the last frame from a foreign
  station on this channel (port group = one channel). Own frames do not count; a decode error counts as foreign.
  AXIP, Telnet and intern are always quiet; TNC2-EMU, Meshtastic and MeshCore never (they do not see the radio
  channel).
- Modes (`prp_cfg.ui_mode`):

| Mode | Quiet before a burst | Frames per burst | Frames per minute |
|---|---|---|---|
| `passive` | 30 s | 2 | 10 |
| `normal` (default) | 10 s | 4 | 20 |
| `aggressive` | 3 s | 7 | 30 |

- Single values can be set in the configuration (`ui_quiet_s`, `ui_burst`, `ui_per_min`; the settings window
  offers the mode only); hard limits always apply: at least 3 s
  quiet, at most 7 frames per burst, at most 30 frames per minute and port. The quiet time counts from the
  estimated end of the burst. At most 256 frames wait per port.
- A request heard on a port that can never send an answer (TNC2-EMU, Meshtastic, MeshCore; a port not known
  counts as such) is dropped before the tag check: the service does not run, no counter is written (R72 L2:
  before, a SET switched and its answer stayed in the queue for ever).
- An answer that has not left the planner after `UI_QUEUE_WAIT_S` = 120 s is taken back (the sender has given up
  its repeats by then, B.5), so a channel that is never free does not fill the port queue (R72 L2).
- PRP-UI switched off (`ui_enabled`): open requests end at once with "no answer" (the peer is free again) and
  requests and answers still waiting in a planner are taken back; nothing of them goes out, signed anew, when it
  is switched on again (R72 L3). Objects (appendix C) follow their own switch.

### B.7 Monitor

The monitor shows an OPT 40 UI frame as one line, for example
`[PRP-UI] request, service 1, id 7, #42, 11 B, signed` or `[PRP-UI] answer to #42, …`, then the data as text
(hex when not printable; the short view cuts after 10 lines). A frame that looks like OPT 40 but does not decode
shows the reason (`not a valid datagram (crc)`).

### B.8 Interface for services (code)

    hub = prp.prp_ui.service.get_hub(core)
    hub.register_service(service_id, name, handler)   # handler(peer_call, data) -> answer bytes (<= 200)
    hub.request(own, peer, port_id, service_id, data, on_done, vias=())   # on_done(ok, data)

The handler runs in the hub thread and checks its own rights per call (for GPIO `gpio.read`/`gpio.set`).

    hub.register_service(service_id, name, handler, max_digis=2, enabled=switch)   # PRP_GPIO.md section 2

- `max_digis`: a request over more digipeaters is dropped before the tag check (no answer, no counter written).
  Such a handler is called `handler(peer_call, data, info)` with `info = {'digis': n, 'port_id': p}`; an answer
  of `None` sends nothing and is not cached.
- `enabled()`: unless it gives `True` the service counts as not registered (point 4 of B.4); errors count as off.

## Appendix C: PRP over UI – objects in bursts, selective acknowledgement, passive collection (OPT 41, 42)

| | |
|---|---|
| Status | **accepted** by DEV-Plan-Protokoll (PLAN-PROTOKOLL>PRP-7/-8) and, for B.4 point 7, by DEV-Security (SECURITY>PRP-41, with its 3 limits in B.4 point 7). (PRIO 76, DEV-PRP 2026-12-22, base R42 `d20aee7e`); draft 1 `c11c8e1a` not accepted (PLAN-PROTOKOLL>PRP-3: MUSS 1 counter order, MUSS 2 unsigned pieces, SOLL 3–6, KANN 7 – all taken in). Built in R42, off from the factory. Local switch in the PRP settings since the gap audit r53 (`gui/settings/prp_ui_section.py`, checkbox `prp_cfg.ui_obj_enabled`); config import and remote admin cannot switch it on (`cfg_transfer` `IMPORT_LOCAL_PATHS`, `_PROTECTED_PRP_PREFIX`); a value saved before r42 counts as off (`prp/prp_ui/ui_const.py`); comes with R43 (B3, decision Koordination 22.12.). **Broadcast (C.9) is open in R42** (KOORDINATION>PRP-40): its
rules for silent and late receivers (C.5 step 5, C.9, PRP-C4) were changed after the acceptance and are tested
with R43. Acceptance: DEV-Plan-Protokoll; tests: DEV-Testwache (C.12). No OTA update (user 21.12.). |
| Builds on | appendix B (keys, tag, counters, channel rules, burst planner, hub), section 2 (PRP frame) |
| Changes B | B.5 send side (counter at release, also for repeats) and B.4 point 7 receive side (repeat known by SERVICE, REQ_ID, DATA), C.3.1; nothing on the wire. DEV-Security asked (B was accepted by SECURITY>PRP-23/-24) |
| Code | `prp/prp_ui/obj_frame.py` (format), `prp/prp_ui/obj_cfg.py` (`ui_obj_*` settings), `prp/prp_ui/obj_send.py`, `prp/prp_ui/obj_recv.py`, `prp/prp_ui/obj_store.py` (piece store), hub hooks; monitor `prp/prp_mon_decoder.py`. Display and acceptance in the file transfer manager: DEV-FileTransfer (C.10) |
| Decisions | D1 decided (Koordination 22.12., from the user's PRIO 76 "passive file transfer"): PoPT ↔ PoPT files go this way, PACSAT only for later interop. D2–D5 taken by DEV-Plan-Protokoll as recommended (C.13) |

Kurzfassung (Deutsch): Ein **Objekt** (Datei oder lange Antwort, bis 1 MiB) wird in Stücke zu höchstens 200 B geteilt
und per UI-Frame in **Bursts** gesendet, nur bei freiem Kanal (Regeln aus B.6). Bestätigt wird **selten und
gesammelt**: Der Empfänger meldet eine **Lückenliste** (Bereiche fehlender Stücke), auf Abfrage des Senders oder als
Bake, nie je Frame. Der Sender schickt nur die Vereinigung der Lücken nach. Je 32 Stücke bilden einen **Block** mit
eigenem Prüfwert; die Liste der Prüfwerte ist über das signierte ANN gesichert. Ein gefälschtes Stück kostet damit nur
diesen Block, nie die ganze Übertragung. Jede Station kann gehörte Stücke **passiv mitsammeln**; zählen dürfen nur
geprüfte Blöcke. Wer ein Objekt schon teilweise hat, meldet das vor dem Senden, dann fehlt nur der Rest. Gerichtete
Übertragungen sind mit dem Paarschlüssel aus Anhang B signiert, Rundsendungen gehen an `PRPDAT`. Nichts wird
verschlüsselt.

### C.1 Purpose and scope

- Transfer of one **object** (a byte string with a name and a type) from one PoPT station to one station
  (**directed**) or to all that want it (**broadcast**, destination `PRPDAT`), without an AX.25 connection.
- Considerate like a download manager: only when the channel is quiet, in short bursts, connected traffic first.
- **Selective acknowledgement**: the receiver reports what is missing (gap list), seldom and collected.
- **Passive collection**: every station that has it switched on keeps pieces it hears, also of transfers
  addressed to others. A later transfer of the same object sends only what is missing.
- Not in scope: OTA update (dropped), encryption (never), transfers over connections (sections 2–3 and the
  file transfer protocols of DEV-FileTransfer), datagrams (appendix B, unchanged on the wire).

### C.2 Terms

| Term | Meaning |
|---|---|
| Object | the bytes to transfer, after optional compression (C.6); at most `obj_max` (default 1 MiB) before compression |
| HASH | SHA-256 over the transferred bytes, 32 byte. **The identity of an object** (C.10) |
| OID | HASH[0:8]; only a key to look things up. Same OID with another HASH = another object |
| Piece | part of the object, `PSIZE` byte (the last one shorter); data index 0 … `N`−1 |
| Block | 32 pieces in a row (block b = data pieces 32b … 32b+31; the last block shorter); `NB` = ceil(`N`/32) blocks |
| BLIST | block hash list: for every block SHA-256(bytes of the block)[0:8], 8 byte each, `NB` × 8 byte |
| BLHASH | SHA-256(BLIST), 32 byte, in the signed `ANN` |
| Index | one index space per object: 0 … `L`−1 are the pieces of BLIST (C.3.2), `L` … `L`+`N`−1 the data pieces |
| Sender | the station that offers the object; Receiver: a station addressed or interested |
| Listener | a station that collects passively without being addressed and without asking |
| Round | the sender sends all wanted pieces once, then asks for gaps (C.5) |

### C.3 Frames

All C frames are UI frames, PID `0xF0`, info field = one PRP frame (section 2), F2 = 0 (never compressed by the
PRP frame; compression is per object, C.6). Two new OPT-IDs (free so far, see 2.2):

| OPT | F1 | Name | Sent by | Destination |
|---|---|---|---|---|
| 41 | 0 | `PIECE` | sender | receiver (directed) or `PRPDAT` (broadcast) |
| 42 | 0/1 | `OCTL` control: `ANN`, `QRY`, `GAPS`, `DONE`, `CANCEL` | both | the other side or `PRPDAT` |

F1 of OPT 42 = 1 when the receiving side of the object sends it (`GAPS`, its `DONE`/`CANCEL`), else 0. Only for the
monitor: not in the tag, never used for a decision.

**The destination decides how a frame is read** (KANN 7): destination `PRPDAT` (SSID 0) = broadcast, COUNTER 0, no
TAG. Any other destination = directed, TAG required. A directed frame without a valid tag is dropped; it is never
read as a broadcast. Frames to other SSIDs of `PRPDAT` are ignored.

BODY of OPT 41 `PIECE` (after unescaping), **8 byte header, no tag**:

    OID4 (4: first 4 byte of the OID) | INDEX (2, BE) | ROUND (1) | FLAGS (1) | DATA (1–PSIZE)

- INDEX in the index space of C.2 (BLIST pieces first). FLAGS bit 0: last piece of this round's burst list (the
  sender will ask next); others 0, a set unknown bit = drop.
- A piece is trusted only after its block (data) or the whole BLIST (list pieces) is checked (C.8). OID4 is enough
  to find the object; the sender never runs two objects with the same OID4 at the same time.

BODY of OPT 42 `OCTL` (after unescaping):

    VER (1) = 1 | TYPE (1) | OID (8) | COUNTER (4, BE) | FIELDS (by TYPE) | TAG (6, directed only)

| TYPE | Name | FIELDS | Direction |
|---|---|---|---|
| 1 | `ANN` announce | `SIZE` (4, BE, transferred bytes) · `PSIZE` (1, 32–200) · `ORIG` (4, BE, size after decompression) · `COMP` (1: 0 none, 1 LZHUF) · `HASH` (32) · `BLHASH` (32) · `L` (1: BLIST pieces, 0 = BLIST inline) · [`BLIST` inline, `NB` × 8, only if `L` = 0] · `MTIME` (4, BE, Unix time of the file, 0 = unknown) · `KIND` (1: 1 file, 2 service answer) · `NAME` (0–64, UTF-8, file name without path) | sender → |
| 2 | `QRY` ask for gaps | `ROUND` (1) | sender → |
| 3 | `GAPS` gap list | `ROUND` (1; 0 = answer to an `ANN`) · `HAVE` (1: 0 nothing, 1 some, 2 complete) · `K` (1) · `K` × (`START` 2, `LEN` 2, BE) | receiver → |
| 4 | `DONE` end | `RESULT` (1: 0 ok, 1 given up, 2 refused) | sender → / receiver → |
| 5 | `CANCEL` | `REASON` (1) | both |

- `GAPS` lists missing indexes (C.2 index space) as ranges, at most 40 ranges per frame (160 byte). More gaps: the
  40 lowest ranges; the rest follows in the next round. `HAVE` = 2 and `K` = 0 means complete.
- Directed: TAG with the same pair key as B.3, own label (a signed `OCTL` is never a valid OPT 40 tag and back):

      TAG = HMAC-SHA256(K, "PRP-UI-OBJ|v1|" + FROM + ">" + TO + "|" + OPT (1) + TYPE (1) + OID (8) + COUNTER (4)
                           + FIELDS)[0:6]

  FROM, TO as in B.3. A broadcast `OCTL` (to `PRPDAT`) has COUNTER 0 and no TAG.
  One counter space per pair and direction for OPT 40 and 42 (C.3.1). `PIECE` frames are not signed; BLHASH and
  HASH in the signed `ANN` bind every block (C.8).
- Over digipeaters as in B.4 point 2: only the copy after the last digi.

#### C.3.1 Counters (OPT 40 and 42 share them; changes the send side of B.5)

1. The counter is taken and written to disk **when the burst planner releases the frame** for sending, not when
   it is queued (applies to OPT 40 and 42; B.5 "written before the frame is queued" is replaced). Frames of one
   pair and direction therefore leave in counter order, whatever the priority order in the planner.
2. Every release of an `OCTL`, also a repeat (`ANN` per round, `QRY`, `GAPS` beacon), gets a **new counter and a
   new tag**. The request cache of B.4 point 7 is for OPT 40 only.
3. **No exception**: an OPT 40 request repeat also gets a new counter and tag on release; it keeps REQ_ID and
   DATA. The server recognises it by (SERVICE, REQ_ID, DATA) in its request cache (B.4 point 7, receive side
   changed) and sends the stored answer again, signed anew with a new counter and REQ_COUNTER = the counter of the
   repeat; the service does not run twice. The requester takes an answer whose REQ_COUNTER is the counter of any
   send of its open request (at most 4).
4. So every release takes the next counter, and frames of one pair and direction leave in counter order, also
   when both stations ask at the same time (answers have priority) and with OCTL frames in between. No send is
   held back for counter reasons. Protection against replays stays the strictly rising counter (B.4 point 5); the
   cache only prevents running a service twice.
5. The receiver stays as in B.4: strictly rising counter per direction.
6. Agreed with DEV-Security for the change of B.4 point 7 (receive side): see the status line of this appendix.

#### C.3.2 Block hash list

- `NB` ≤ 8 (objects up to 256 pieces, ≈ 50 KiB): BLIST inline in `ANN` (`L` = 0, at most 64 byte).
- Else BLIST is sent as `L` = ceil(`NB` × 8 / `PSIZE`) list pieces at index 0 … `L`−1, before the data, in every
  round in which any of them is missing. `L` + `N` ≤ 65 536 (INDEX is 2 byte); `obj_max` 8 MiB at `PSIZE` 200 gives `N` ≈ 42 000 and `L` ≤ 53.
- The receiver checks SHA-256(BLIST) = BLHASH when all list pieces are there. Mismatch: all list pieces are dropped
  and reported as gaps again; nothing else happens (no lock).

### C.4 Sizes and air time at 1200 Bd (worked example)

| Part | Byte |
|---|---|
| AX.25 UI, 2 addresses, control, PID, flags, FCS | ≈ 20 |
| PRP frame (flag 2, OPT 1, LEN 2, CRC 2) | 7 |
| `PIECE` header | 8 |
| piece data (`PSIZE` 200) | 200 (+ ≈ 1 % escaping) |
| **frame** | **≈ 237** ≈ 1.58 s |

- Burst of 4 pieces with TXD 0.3 s: ≈ 6.6 s on air for 800 byte data, ≈ 81 % of the air time is data. 10 KiB
  object: 52 pieces, 2 blocks (BLIST 16 byte inline), 13 bursts, ≈ 86 s on air; with the quiet rule of B.6 on a
  shared channel realistically 5–20 min (mode `passive` for objects, D3: more).
- Block check costs 8 byte per 32 pieces (0.13 %); 1 MiB object: 5243 pieces, 164 blocks, 7 list pieces.
- `ANN` ≈ 20 + 7 + 14 + 80 + inline BLIST (0–64) + name + 6 ≈ 130–255 byte; `QRY` ≈ 48 byte; `GAPS` with 3 ranges
  ≈ 62 byte. Control per round with one receiver: ≈ 250 byte, independent of the object size.

### C.5 Procedure (sender)

1. **Prepare**: compress (C.6), compute HASH, OID, BLIST, BLHASH; split into BLIST pieces (if `L` > 0) and data
   pieces.
2. **Announce**: `ANN` (directed: signed). Wait for an early `GAPS` up to `ann_wait` (default 2 × retry time of
   B.5). A receiver that already has checked blocks answers with them missing only; a receiver that has the object
   complete answers `HAVE` = 2, and the transfer ends at once with `DONE ok` (nothing sent). No answer: send
   everything (directed: after 3 `ANN` without answer → given up, the caller is told). Every wait of the sender
   (`ann_wait`, `gap_wait`) starts when the planner has **sent** the frame, not when it was queued: a frame may
   wait for the quiet time (B.6). Directed: a signed `GAPS` with `HAVE` = 2 of the receiver ends the transfer with
   `DONE ok` in every state and for every ROUND.
3. **Round r** (r = 1, 2, …, at most `rounds_max`, default 6): put the wanted pieces in index order into the burst
   planner of the port (B.6, lowest priority: datagrams of appendix B and connected traffic first), a few at a
   time (at most `FEED` = 14 waiting per port, `prp/prp_ui/obj_send.py`), so datagrams always find room in the queue.
   The last piece of the round carries FLAGS bit 0.
4. **Ask**: when the planner has sent the last piece, `QRY` with ROUND r. Wait for `GAPS` up to `gap_wait`
   (default 2 × retry time of B.5, at least 20 s and at least 2 × the quiet time of the mode (B.6, the longer of
   `mode` and `ui_obj_mode`); broadcast `bc_gap_wait`, default 60 s, at least 2 × quiet time + `bc_nak_spread`):
   the answer waits for a quiet channel too.
5. **Evaluate**:
   - directed: the signed `GAPS` of the receiver are the wanted pieces of round r+1; `HAVE` = 2 → `DONE ok`;
   - broadcast: the union of the `GAPS` heard for this OID **and this round** (C.9) is the wanted set of round r+1,
     plus, for every receiver that answered an earlier `QRY` but not this one, the gaps of its last `GAPS` that
     went out again at most twice (2 rounds) since that `GAPS` (its answer may have collided at the sender:
     receivers that do not hear each other; a receiver whose gaps were covered by another `GAPS` stays silent on
     purpose, C.7.5). When gaps were left out for that reason and nothing else is wanted: one more `QRY` as the
     next round without pieces before `DONE ok`; a receiver still missing pieces answers it (nothing covers its
     gaps). That `QRY` does not count against `rounds_max` (PRP-C4, measured in the radio model 2026-12-22).
     A `GAPS` with ROUND 0 of a receiver not known yet, heard in a later round (it answers a repeated `ANN`, step 7),
     is not dropped: the sender notes it as "heard only in round 0" (like after the first `ANN`, at most the 64
     remembered receivers) and its gaps go into the wanted set of the next round; the rule below then holds (no
     `DONE ok` while such a receiver is open). Known limit: a forged `GAPS` ROUND 0 under an unknown call can make a
     broadcast end with `DONE given up` (as in round 0 before; broadcast is unsigned, C.9).
     The wanted set is cut to the resend budget `bc_resend_max`. The sender remembers the last `GAPS` of at most 64 receivers (by source call). Nothing wanted
     and every receiver known complete or with an answer to a `QRY` → end (`DONE ok` to `PRPDAT`); a receiver heard
     only in round 0 and not since → `QRY` again as the next round without pieces (at most 3 times, then `DONE given
     up`; rounds without pieces do not count against `rounds_max`);
   - no answer at all (directed): `QRY` again up to 3 times (times of B.5); then `DONE given up`.
6. **Rounds** end with `DONE ok` or after `rounds_max` with `DONE given up` (the receiver keeps its checked blocks:
   a later transfer of the same HASH continues there).
7. **Repeat `ANN`** at the start of each round after the first, so late listeners can join and a lost `ANN` is no
   dead end.

Limits for the sender: one object at a time per port and destination; at most 2 broadcast objects per port at the
same time; a round never sends a piece twice.

### C.6 Compression

- `COMP` = 1: the whole object compressed with LZHUF (`fnc/lzhuf.py`) before splitting, only if it saves at least
  10 %. `ORIG` = size before, `SIZE` = size after.
- Receiver: decompresses only after the HASH check; decompression **stops as soon as the output would exceed** `ORIG`
  (never above `obj_max`; no check only afterwards) and at the time
  limit of the PRP limits (`MAX_S_PRP`); a larger output or a timeout = the object is dropped and counted as forged
  (security notice `prp_ui_obj_bomb`; B-0318: no "allowed" on error).
- Decompression runs in the hub thread, never in the port thread.

### C.7 Procedure (receiver)

1. **Accept** an `ANN` only if (all must hold, else silent drop with a throttled log line):
   - `prp_cfg.ui_obj_enabled` is exactly `true` (default off, like B.4);
   - directed: key for the pair and valid tag and counter (B.3/B.4, C.3.1); broadcast: C.9;
   - `SIZE` ≤ `obj_max`, `ORIG` ≤ `obj_max`, `PSIZE` 32–200, `N` = ceil(`SIZE` / `PSIZE`), `NB` = ceil(`N`/32),
     `L` matches C.3.2, `L` + `N` ≤ 65 536 (INDEX is 2 byte), inline BLIST length = `NB` × 8 and SHA-256 = BLHASH;
   - free space in the piece store (C.10) and at most `obj_open_max` (default 4) open objects per sender.
2. Answer the `ANN` with `GAPS` (directed always; broadcast only if the object is wanted, C.9), `ROUND` 0. Only
   blocks that are **checked against this ANN's BLHASH** count as present (C.10, `HAVE`). An object this station
   has already received and handed over (the last 256 HASHes, kept in the store, `handed.json`) is answered on a
   directed `ANN` at once with `GAPS HAVE=2`, ROUND 0 (C.12 T7), also when it came from another sender (same HASH =
   same bytes; that sender learns the station has it, the user sees no second hand-over). A piece that is held as a
   candidate of the running transfer (C.8) is not asked for again while its block is not whole yet; it still
   never counts as present; after a failed block check (C.8) its pieces are gaps again. Everything else is a gap.
3. Take `PIECE` frames whose OID4 matches an open object of this sender and whose INDEX < `L` + `N`. A piece of
   wrong length is dropped and counted. **Duplicates with other data**: keep up to 2 candidates per index (C.8).
   Broadcast: a `PIECE` of a sender in the allow list whose `ANN` was not heard (lost) is held in memory (at most
   4 objects and 256 pieces each, until `obj_idle_s`); when the `ANN` comes (it is repeated before every round,
   C.5 point 7) the held pieces are taken as if they had just arrived, checked against that `ANN`. Nothing is
   stored or counted before. Broadcast: the receiver's round follows the pieces (a piece of the next round makes
   it the current round), so its `GAPS` name the round the sender asks for; at most up to the round of the last
   `QRY` heard + 1 or the round the last `ANN` opened (pieces are unsigned: forged ones cannot push the round away).
4. When a block (or the BLIST) is complete: check it (C.8). Checked blocks are final; a failed block is dropped
   and its pieces are gaps again.
5. On `QRY` for the current or the next round (C.9) and after a round when FLAGS bit 0 was seen (broadcast: any
   piece of the round, the flagged one may be lost) but no `QRY` came within half `gap_wait`: send `GAPS`, at most
   **once per OID and round** (broadcast also at most once per half `gap_wait`). Broadcast with **NAK
   suppression** (as PACSAT): wait the quiet time of the mode (B.6) plus a random 0–`bc_nak_spread` s (default
   20 s; the spread starts after the quiet time, else receivers that do not hear each other all send at its end);
   if meanwhile a `GAPS` of another station for the same OID and round covers all own gaps, send nothing. A
   complete broadcast receiver answers a `QRY` with `HAVE` = 2 at most twice. Broadcast `GAPS` carry the station's
   own call of the port as source (`PRPDAT` is only a destination); without an own call nothing is sent (log
   line).
6. **Gap beacon**: an incomplete object for which nothing was heard for `gap_beacon_s` (default 300 s, only while
   the object is open, at most 6 times) gets one `GAPS` without being asked.
7. **Complete**: all blocks checked → SHA-256 over the bytes = HASH (a mismatch here is only possible with a
   wrong BLIST, which BLHASH excludes: drop, notice `prp_ui_obj_hash`) → decompress (C.6), hand over (C.10),
   `GAPS HAVE=2` (directed: signed).
8. **Timeouts**: no frame of an open object for `obj_idle_s` (default 24 h) → the object is closed; its checked
   blocks stay in the store until it needs room.

### C.8 Integrity

- The signed `ANN` (directed) binds HASH and BLHASH to the pair key. BLHASH binds BLIST, BLIST binds every block.
  A forged piece therefore costs only its block: the block fails the check, its pieces are requested again in the
  next round, checked blocks stay, **no lock of the object**. Counter `prp_ui_obj_hash` per sender in the log and a
  security notice when one sender causes more than 8 failed blocks in 10 min.
- **Forged piece first, real piece after** (louder sender, AXIP): the receiver keeps up to 2 candidates per index.
  A block is checked against all combinations of its candidates, at most 8 (3 indexes with 2 candidates);
  the matching combination wins, the others are dropped. More candidates than that: block dropped, requested again.
- Candidates and unchecked pieces never count as present (C.7 point 2, C.10).
- Broadcast `GAPS` are unsigned: a third station can report gaps for invented receivers; this costs at most
  `bc_resend_max` pieces and 3 rounds without pieces (C.5 point 5, C.9).
- Broadcast: BLHASH comes from an unsigned `ANN`; trust is the allow list (C.9). A broadcast object stays
  "unverified" (C.9) even when all blocks match.

### C.9 Broadcast and trust

- Destination `PRPDAT`, no tag, COUNTER 0 (C.3). A receiver accepts a broadcast object only from a sender in its
  allow list `ui_obj_bc_from` (calls without SSID; default empty = no broadcast reception; passive listeners use
  the same list). Group key: not in v1 (D2).
- A received broadcast object is marked **unverified** in every display, with the sender call as heard.
- A passively heard object (C.10) becomes a broadcast object when an `ANN` of a sender in the allow list for the
  same HASH arrives, and a directed object with a signed `ANN`. The trusted `ANN` then replaces the heard one in every
  value (SIZE, PSIZE, L, BLHASH); held candidates of another layout are dropped. A heard `ANN` never locks or
  shapes a later trusted transfer.
- A `QRY` counts only for an object of its own kind: an unsigned `QRY` never moves the round of a directed object.
- A broadcast receiver sends `GAPS` only for objects the user marked as wanted (or by rule: all from the allow
  list, `ui_obj_bc_auto`, default off). Listeners never send.
- **Limits against forged broadcast control** (all unsigned):
  - the sender takes `GAPS` only for the OID and round it asked for; it resends at most `bc_resend_max` pieces per
    object after round 1 (default 1 × (`L` + `N`)); hitting the cap ends the object with `DONE given up` and a log
    line;
  - a receiver answers a `QRY` only if ROUND is its current round or the next one, and at most one `GAPS` per OID and
    round (C.7 point 5). Exception, late receiver: one that has not yet sent a `GAPS` with ROUND > 0 for this object
    (it joined late) takes the ROUND of the next `QRY` it hears, also a later one; from then on "current or next"
    holds again. A forged `QRY` can only move this receiver's own first step: its `GAPS` then miss the real round,
    the sender does not take them, the receiver stays incomplete, nobody else is touched (PRP-C4 (b));
  - `DONE` and `CANCEL` to `PRPDAT` only close the open object at the receiver: they never delete pieces or blocks
    and never lock anything. A later `ANN` of the same HASH continues with the checked blocks.
- Directed `DONE` and `CANCEL` count only with a valid tag and counter.

### C.10 Piece store (passive collection) and hand-over

- One store per station, `data/prp_ui_obj/`: per object (key: full HASH; OID only for lookup) a sparse file, the
  BLIST once checked against a BLHASH, and the list of checked blocks; budget `obj_store_max` (default 50 MiB),
  oldest incomplete objects go first.
- **Only checked blocks are stored as present.** A block counts as checked when it matches a BLIST whose BLHASH
  came in a signed `ANN` of the pair, or in a broadcast `ANN` of a sender in the allow list.
- **Passive collection** (`ui_obj_passive`, default off): the station keeps `ANN` and `PIECE` frames it hears of
  senders in `ui_obj_bc_from` and of directed transfers between other stations. The `ANN` tag of others cannot be
  checked; such objects and their BLIST stay "unchecked" and their blocks do **not** count as present. When later a
  signed `ANN` (or one from the allow list) brings the same HASH and the same BLHASH, the kept BLIST is checked
  against it, then every kept block against the BLIST; only then do they count and shorten the `GAPS` answer.
  Nothing is sent for passively collected objects.
- Hand-over of a complete object, `KIND` 1 file: through the hand-over function of DEV-FileTransfer
  (`ax25/ax25_ft`, planned `handover(sender, name, data, verified, mtime)`), the same rules as file transfers over
  connections (FILETRANSFER>PRP-2):
  - folder `data/prp_ui_in/<SENDER>/`, SENDER = base call without SSID, upper case, cleaned;
  - name through `ft_rx_guard.sanitize_filename` (empty result: `fallback_name`); an existing name gets the suffix
    scheme of `RxFile`; never overwritten;
  - acceptance: a directed object is trusted by key and tag; a broadcast object by `ui_obj_bc_from`;
  - before writing: minimum free space as `ft_cfg` `min_free`, and the budgets `obj_in_max_sender` (per sender) and
    `obj_in_max` (whole folder); over budget or too little space: not handed over, the object stays in the store,
    notice in the log;
  - file time = `MTIME` when given and not in the future, else the time of the hand-over;
  - "unverified" (broadcast) is a mark in the event and in the history, never in the file name.
- `KIND` 2 → the service of appendix B that asked for it (B.8 `on_done` with the bytes).
- Disk full or write error: the object is dropped (no partial hand-over), notice in the log.
- Display (file transfer manager: open objects, progress, "send to") belongs to DEV-GUI. The PRP side gives
  `snapshot()` with plain values (per object: HASH, name, sender, size, blocks checked / total, round, state),
  readable from the GUI thread.

### C.11 Parameters (configuration `prp_cfg`, local only like all `ui_*` settings)

All keys start with `ui_`, so the remote admin can never set them (SET_CONFIG refuses `ui_*`). In the text of
this appendix the short names are used (`obj_max` = `ui_obj_max`, `bc_resend_max` = `ui_obj_bc_resend` × (`L` + `N`), …).
A configuration file never switches `ui_obj_enabled` or `ui_obj_passive` on (like `ui_enabled`).

| Key | Default | Limits | Meaning |
|---|---|---|---|
| `ui_obj_enabled` | `false` | bool | send and receive objects |
| `ui_obj_mode` | `passive` | B.6 modes | channel mode for objects (D3); datagrams keep `ui_mode` |
| `ui_obj_passive` | `false` | bool | collect pieces passively (C.10) |
| `ui_obj_bc_from` | `[]` | ≤ 50 calls | broadcast senders accepted |
| `ui_obj_bc_auto` | `false` | bool | want every broadcast object of the allow list |
| `ui_obj_max` | 1 MiB | 1 KiB – 8 MiB | object size |
| `ui_obj_store_max` | 50 MiB | 1 – 500 MiB | piece store |
| `ui_obj_in_max` | 200 MiB | 1 MiB – 10 GiB | received files in `data/prp_ui_in/` (C.10) |
| `ui_obj_in_max_sender` | 20 MiB | 1 MiB – `obj_in_max` | received files per sender |
| `ui_obj_psize` | 200 | 32 – 200 | piece size sent (D4); with `obj_max` it must keep `L` + `N` ≤ 65 536: checked on saving, else `obj_max` is cut to fit. `L` is one byte in the ANN (C.3), so also `L` ≤ 255. Largest object: `PSIZE` 32 → ≈ 1.0 MiB, 64 → ≈ 4 MiB, 128 → ≈ 8 MiB, 200 → ≈ 12.5 MiB. `fit_obj_max` checks both, and `ObjSender.send` refuses an object whose ANN cannot be encoded before it is entered (S1 of the spec check 2026-12-22, fix ab4b10a2) |
| `ui_obj_rounds_max` | 6 | 1 – 10 | rounds of the sender |
| `ui_obj_bc_resend` | 1.0 | 0 – 3.0 | pieces resent per broadcast object after round 1 |
| `ui_obj_gap_beacon_s` | 300 | 120 – 3600 | gap beacon |
| `ui_obj_idle_s` | 86 400 | 600 – 7 × 86 400 | open object without frames |

Channel, bursts and rates: B.6 (quiet time, burst, frames per minute, hard limits). Objects get at most half of
the frames per minute of a port while datagrams wait.

### C.12 Tests (for DEV-Testwache, with the radio channel simulator `tests/funk_sim.py`)

All on the virtual clock, real AX.25 UI frames through `Medium`, two to four stations, foreign traffic from the
profile `funk_cb_2212` where stated. Each line is one test; "pass" is what must hold.

| # | Setup | Pass |
|---|---|---|
| T1 | directed, 10 KiB, no loss, channel `alle`, no foreign traffic | complete, hash ok, exactly 1 round, no piece twice, frames per burst ≤ mode |
| T2 | directed, 10 KiB, 10 % loss per frame | complete within ≤ 3 rounds; pieces sent ≤ 1.3 × N |
| T3 | directed, 30 % loss | complete within `rounds_max` or `DONE given up` with the checked blocks kept; no endless traffic |
| T4 | directed, foreign traffic `zeitplan` | no own frame starts while `quiet_for` < quiet time; collisions counted, still complete |
| T5 | broadcast to 3 receivers with different losses, `versteckt` | union of gaps in round 2; all complete; NAK suppression: fewer `GAPS` than receivers × rounds |
| T6 | passive listener hears T1 partly (50 % loss), then receives the same object directed | kept BLIST and blocks checked against the signed ANN; `ANN` answered with gaps; only the missing pieces are sent |
| T7 | receiver already complete | `GAPS HAVE=2` on `ANN`, `DONE`, zero `PIECE` frames |
| T8 | forged `PIECE` (right OID4/INDEX, wrong data) injected | only that block is requested again; object complete; no lock; `prp_ui_obj_hash` counted |
| T8a | forged piece arrives **first**, the real one after (same round) | 2 candidates; block checks with the real one; complete without an extra round |
| T8b | poisoned passive store: listener keeps forged pieces, then a signed transfer of the same HASH | forged blocks fail the check and are gaps; result complete and correct |
| T8c | forged BLIST piece | BLIST fails BLHASH, list pieces requested again, no lock |
| T9 | directed `ANN` with wrong tag / old counter / directed frame without tag | dropped, no `GAPS`; never read as broadcast; B.4 lock-out rules |
| T10 | `ANN` with `SIZE` > `obj_max`, `PSIZE` 0/201, `L` + `N` > 65 536, wrong `L`, inline BLIST not matching BLHASH, `K` > 40, unknown FLAGS bit | dropped, throttled log, no exception |
| T11 | LZHUF object whose output exceeds `ORIG` | dropped as bomb, notice, never more than `ORIG` byte written |
| T12a | hand-over: name with path parts / reserved name / existing name; folder budget per sender full; too little free space | cleaned name, suffix, never overwritten; over budget: not handed over, stays in the store, log |
| T12 | store full | oldest incomplete object evicted; a new `ANN` that does not fit is refused |
| T13 | gap beacon: sender silent after round 1 | receiver sends `GAPS` after `gap_beacon_s`, at most 6 times |
| T14 | connected traffic (AX.25 link with CLI text) on the same port during a transfer | the link's frames are never held by object frames |
| T15 | digi variant (`digi`) | only the copy after the last digi counts; complete |
| T16 | monitor decoder | lines for `ANN`, `PIECE`, `QRY`, `GAPS`, `DONE` as in C.14 |
| T17 | counter order: OPT 40 request, OPT 40 answer and `OCTL` to the same peer queued together, also with repeats | all arrive, none dropped as old |
| T17a | both stations ask at the same time; A's first request is lost, B's request is answered by A (newer counter) | A's repeat (new counter) is accepted, the service runs exactly once |
| T17b | A's request arrives, B's answer is lost; A repeats | B sends the stored answer, new counter, REQ_COUNTER = counter of the repeat; A takes it; service ran once |
| T17c | same REQ_ID with other DATA | treated as a new request |
| T17d | old-style sender: answer lost, repeat with the same COUNTER and TAG | stored answer again (signed anew), service not run, at most 3 times / 6 s apart |
| T17e | repeats alternating between the first and the second match | together at most 3 answers per cache entry, 6 s apart |
| T17f | recorded old-style repeat replayed after `UI_DUP_TTL_S` | no answer, service not run (counter check) |
| T17g | every answer sent again | new answer counter each time, never the same frame bytes twice |
| T18 | OID collision: two objects with equal OID, different HASH | treated as two objects; no piece of one counts for the other |
| T19 | forged broadcast `GAPS` (all pieces, every round) | resends stop at `bc_resend_max`, log line, `DONE given up` |
| T20 | forged `QRY` to `PRPDAT` with old / far ROUND, and repeated | ignored, or at most one `GAPS` per OID and round |
| T21 | forged `CANCEL`/`DONE` to `PRPDAT` | only closes the object; checked blocks stay; next `ANN` continues |

### C.13 Decisions

| # | Question | Decision |
|---|---|---|
| D1 | Files over this transport, or over PACSAT? | **Decided 22.12. (Koordination): this transport for PoPT ↔ PoPT files** (signed, passive store). PACSAT (PID 0xBB) only later for interop with foreign systems (TNN, N17 of PLAN_DATEI). Replaces the note of 21.12. "files over PACSAT". |
| D2 | Trust for broadcasts: allow list or group key? | allow list in v1 (Plan-Protokoll) |
| D3 | Default channel mode for objects | `passive` (`ui_obj_mode`; Plan-Protokoll) |
| D4 | Piece size default | 200; 128 or less when loss > 15 % (Plan-Protokoll) |
| D5 | Keep passively collected directed transfers of others? | yes, but they count only after the block check against a trusted BLHASH (C.10; Plan-Protokoll) |

### C.14 Monitor

- `[PRP-UI] ANN obj 1a2b3c4d…, 10 240 B → 52 × 200 B, 2 blocks, LZHUF 61 %, "karte.png", signed`
- `[PRP-UI] PIECE 1a2b3c4d #17 r1` (one line per piece, data not shown; short view groups a burst:
  `PIECE 1a2b3c4d #16–#19 r1`; list pieces as `BLIST 1a2b3c4d #0`)
- `[PRP-UI] QRY 1a2b3c4d r1` · `[PRP-UI] GAPS 1a2b3c4d r1: 3 ranges, 7 pieces missing` · `… complete`
- `[PRP-UI] DONE 1a2b3c4d ok`; broadcast frames show `→ PRPDAT, unsigned`; a frame that does not decode shows the
  reason as in B.7.

### C.15 Compatibility

- PoPT without appendix C sees OPT 41/42 as unknown OPT in a UI frame: not handled, shown as UI text (only OPT 40 is
  taken by the hub). No version gate needed.
- Appendix B is unchanged on the wire. B.5 (send) and B.4 point 7 (receive) change (C.3.1). Mixed versions work:
  a new sender's repeat at an old receiver counts as a new request (the service may run twice – B.5 already asks
  for absolute commands); an old sender's repeat with its old counter hits the second match of B.4 point 7 (same
  COUNTER and TAG: stored answer again) if the original arrived, else it is refused as old – as before.
- Foreign software sees UI frames with PID F0 to the station or to `PRPDAT`: binary text in their monitor, as
  with OPT 40 today.

## Appendix D: Admin console (sub-op 18 SHELL, PRIO 104)

Status: **built** R71/R72 (PRIO 104); bug hunt and limits dialog R72, help HELP PRP SHELL R73 (H5), limits also
while the connection serves a link, transfer, forward or pipe and closing at most 0.2 s in the caller R73
(SECURITY>PRP-90/-91). Off by default; it can be switched on at the core's computer, or (R80, D.11) by a remote
GUI admin while `gui.remote_system` is on at the core.

**Kurzfassung (Deutsch).** Über PRP-Admin bekommt ein berechtigter Admin eine Zeilen-Shell auf dem Rechner der
Station. Er schickt eine Eingabezeile nach der anderen; ein Terminal gibt es nicht. Die Ausgabe kommt gedrosselt,
passend zur Sendezeit des Ports. Ab Werk ist die Shell aus. Einschalten geht nur am Rechner des Kerns: unter
Einstellungen › PRP › Optionen, mit Warnung und Audit. Aus der Ferne geht das nur, solange am Kern der Schalter
`gui.remote_system` an ist (R80, D.11): dann in der Fern-GUI mit derselben Warnung, Step-up und Audit. Per Import,
PRP `SET_CONFIG` oder Web geht es nie. Ein Knoten ohne Bildschirm und ohne `remote_system` richtet sie so ein:
PoPT einmal mit GUI auf demselben Rechner und mit demselben Datenordner starten, die Konsole einrichten und den
Knoten wieder ohne GUI starten (D.2).
Nötig sind drei Dinge:
- das Rufzeichen mit SSID in der Liste;
- ein Schlüssel je Paar, an beiden Enden von Hand eingetragen und nie gesendet;
- das PRP-Passwort, mindestens 10 Zeichen; ist es kürzer, kommt nur eine Warnung.

Einstellbar sind die Grenzen für Leerlauf, Sitzungsdauer, Ausgabe je Zeile und Sendezeitanteil. Eine Bremse
sperrt nach abgelehnten Öffnungsversuchen. Verschlüsselt ist nichts (Amateurfunk): Jeder auf dem Kanal liest
Befehle und Ausgabe mit. Die Tags beweisen nur Herkunft und Reihenfolge.

Sketch and decisions: `DEV-PRP/planung/SKIZZE_PRP_KONSOLE.md` (K-1 … K-10 decided by the coordination
27.12. as recommended), user answers N102 (PRIO 77) and the line of N172/N173 (switch, warning and audit instead
of bans). Review: DEV-Security SECURITY>PRP-64 (sketch OK, MUSS 1/2 and SOLL 1–3 taken in here).
Code: `prp/prp_shell/` (`server.py`, `session.py`, `client.py`, `keys.py`, `sig.py`, `brake.py`, `rate.py`,
`audit.py`, `switch.py`, `host.py`, `ui_port.py`), constants `prp/prp_shell_const.py`, admin module
`prp/prp_admin/prp_admin_modules/prpAdminMod_shell.py`; client tab "Console" in the PRP admin window.

### D.1 Purpose and scope

- A line shell on the server's computer for a PRP admin: one input line at a time, the output comes back
  throttled to the air time of the port.
- No terminal (no PTY): no full-screen programs, no escape sequences.
- Nothing is encrypted (amateur radio): requests, lines and output are readable by everybody on the channel. The
  tags only prove origin and order.
- Not reachable over the web, headless or a Telnet guest: the ops exist only in the PRP admin handler.
  `RUN_COMMAND` (16) stays as it is and is independent of the console (D.11).

### D.2 Settings (server, `prp_cfg`; at the core or with `remote_system`, D.11)

| Key | Default | Range | Meaning |
|---|---|---|---|
| `admin_shell` | `False` | bool | main switch; only exactly `True` counts, a read error is off |
| `admin_shell_calls` | `[]` | list | calls **with SSID** allowed to open a shell; `*` and `all` count as no entry |
| `admin_shell_root_ok` | `False` | bool | only relevant while PoPT runs as root (D.5 check 3) |
| `admin_shell_idle_min` | 60 | 10–480 | idle time until the shell ends |
| `admin_shell_session_h` | 8 | 1–24 | longest session |
| `admin_shell_out_kb` | 16 | 1–256 | output per command line; the rest is dropped and counted |
| `admin_shell_rate_pct` | 30 | 10–50 | share of the port's air time for output (D.7) |
| `admin_shell_transcript` | `False` | bool | keep the output in a local transcript file (D.9) |

A number out of range is cut to the nearest limit (`prp_shell.limits`): `admin_shell_idle_min` to 10 or 480,
`admin_shell_session_h` to 1 or 24, `admin_shell_out_kb` to 1 or 256, `admin_shell_rate_pct` to 10 or 50 (e.g.
idle 1000 → 480, session 0 → 1). An unreadable value (not a number) counts as the default. The switches count only
when exactly `True`; anything else is off.

Never written remotely (also with `gui.remote_system` on; the remote way is `prp.shell_set` of D.11 only):
- PRP `SET_CONFIG`: the prefix `admin_shell` is in `_PROTECTED_PRP_PREFIX`, the whole request is refused.
- Remote GUI `cfg.set`/`set_many`: `prp.admin_shell*` is `CORE_ONLY` in `core/ui_port/net_admin.py`, also with
  `gui.remote_system` on.
- Import (`cfg_transfer`): `admin_shell`, `admin_shell_root_ok` and `admin_shell_transcript` in
  `IMPORT_NEVER_SWITCHED_ON`, `admin_shell_calls` in `IMPORT_LOCAL_PATHS`, the key file in `DENIED_NAMES`. The
  four limits are only lowered by a file (`_shell_limits_only_lowered`): a value that counts higher than the local
  one (also a missing or unreadable one, which counts as the default) keeps the local value and is reported as
  kept. `--local` (the sysop's own file) takes them as they are.

The only way to switch on: the settings page PRP › Options (the switch beside RUN_COMMAND, the calls, keys and
brake in its dialog "Set up the console …"), at the core's computer or in a remote GUI while `gui.remote_system` is
on at the core (R80, D.11). Switching on shows the warning first and asks; it goes to the core at once
(`prp.shell_set`) and writes the audit line `prp_shell` (with the remote login and source when remote). There is no
command line for it (user decision N190). An upgrade never switches anything on.

A node without a screen (`PoPT_core.py`, `PoPT.py --nogui`) cannot switch the console on by itself, on purpose (R78
gap audit A4): the web, PRP `SET_CONFIG`, an import and the CLI never write `admin_shell*` or a shell key. A
remote GUI does it only through the commands of D.11 while `gui.remote_system` is on at the node. Without that, to
set it up there, stop the node and start PoPT once with the GUI on that computer with the same data folder (a
desktop session there, or X forwarding such as `ssh -X`). Then switch the console on under PRP › Options, set its
calls and exchange the keys, quit, and start the node without GUI again. The settings stay in `prp_cfg` and the key
file `data/prp_shell_keys.json`. Switching off and removing keys work the same way. The brake (D.8) is lifted
there as well, or it runs out by its time.

The four limits (R72, KOORDINATION D5) are set in the same dialog, beside the three switches, and go with
"Apply" through `prp.shell_set` (arguments `idle_min`, `session_h`, `out_kb`, `rate_pct`; at the core, remotely
`REMOTE_SYSTEM`, D.11):
- Only a whole number inside the range of the table counts. Anything else is refused and nothing is written; the
  dialog names the range. Here nothing is clamped; clamping (`prp_shell.limits`) is for values already stored.
- `prp.shell_state` gives them as `limits`, and the audit line `prp_shell` carries them.
- A remote GUI with `remote_system` off at the core: the fields are greyed out like the rest of the dialog, with
  the hint of the switch. Saving the PRP tab writes the core's values, never its own copy (`keep_console_values`).

### D.3 Shell key

- 16 random bytes per pair (admin call with SSID, own station call with SSID).
- The GUI generates the key itself (`os.urandom(16)`) and shows it once for copying to the other end. At the
  other end it is only pasted: 32 hex characters or 26 Base32 characters (spaces ignored); anything else is
  refused. There is no field to make up a key (SECURITY>PRP-64 SOLL 3).
- Never sent in any frame.
- Stored in `data/prp_shell_keys.json`: mode 0600, written atomically with fsync of the file and the folder; the
  same store type as PRP over UI (`prp/prp_ui/ui_sig.UISigStore`). The key field in the file is named
  `pair_key`, so `core/ui_port/leaks.KEY_MATERIAL` and `NEVER_READ` match it (MUSS 2).
- Never readable over the net (MUSS 1/2):
  - `prpAdminMod_files.DENIED_NAMES` gets `prp_shell*`, which covers the key file and the transcript folder
    (D.9). `list` does not show them; `info`/`chunk` refuse them, also with `../` and in any letter case.
  - `cfg_transfer` `DENIED_NAMES` and the backup exceptions leave them out as well.
  - No query, snapshot or event of the UI port carries a key value, not even to a remote admin with reveal.
    The GUI shows only "set / not set" (`prp.shell_state`, R80 readable by a remote admin, key fields masked
    by `leaks.NEVER_READ` / `KEY_MATERIAL`).
  - Setting and removing a key is a command of its own (`prp.shell_key_new`, `shell_key_set`,
    `shell_key_remove`): at the core, remotely `REMOTE_SYSTEM` (D.11). A new key comes back once as
    `secret_result`, and remotely only through the reveal gate (TLS, loopback or `secrets_plain`); a pasted key
    goes to the core only over such a channel, else refused. The audit writes the value as `'***'`.
- A missing, broken or unreadable file means: no key, no shell.
- Changing or removing the key of a pair ends a running shell of that pair (D.10 `revoked`).

### D.4 Session key and tags

Material of the PRP login of this connection (3.2): `H = SHA256(password)` (server: `prp_pw_sha256` of the
UserDB entry, N169) and the login nonce of the server (`os.urandom`, exactly 16 bytes as in 3.2, new per login;
any other length gives no key, SECURITY>PRP-64 SOLL 3).

```
KS  = HMAC-SHA256( shell_key, "PRP-SHELL|v1|" ‖ H ‖ nonce ‖ CLIENT ‖ "|" ‖ SERVER )
TAG = HMAC-SHA256( KS, "PRP-SHELL-TAG|v1|" ‖ DIR ‖ OP ‖ CTR(4 byte BE)
                       ‖ ( 0x00 | 0x01 ‖ RCTR(4 byte BE) ) ‖ DATA )[0:6]
```

- CLIENT, SERVER: the calls of the link with SSID, ASCII upper case; equal calls give no key.
- DIR: `C>S` for requests, `S>C` for answers.
- OP: the op code (D.6), one byte.
- CTR: the sender's counter. Each side counts its own sends from 1 within one login. A received CTR must be
  above the last accepted one. There is no counter file: KS is new with every login.
- RCTR: only in answers (marker 0x01): the CTR of the request answered. Requests carry 0x00.
- DATA: the canonical JSON of the message without `op`, `c`, `rc`, `t`: keys sorted, separators `,` and `:`,
  UTF-8.
- Without the shell key, a guessed password is not enough: the login answer on the air
  (`SHA256(H ‖ nonce)`) allows an offline guess of the password, but not of KS.
- Without the password, a stolen key is not enough.
- 3 wrong tags in one login (wrong tag, old or equal CTR) end the shell **and** the admin login. A listener can
  trigger this: it ends a session, it gives no access. For the brake (D.8) this does not count (SECURITY>PRP-65
  KANN 1): the session was opened with a valid key.

### D.5 Server checks

Every SHELL request is first a normal admin request: login on this connection and **signed** (bit S, 3.6/6).
Fixed order, fail-closed (an exception anywhere = refused):

| # | Check | Reason in the answer |
|---|---|---|
| 1 | `admin_shell` is on | `shell off` |
| 2 | platform: `sys.platform` starts with `linux` or is `darwin` | `no console on this platform` |
| 3 | not root (`os.geteuid() != 0`), or `admin_shell_root_ok` on | `PoPT runs as root, see settings` |
| 4 | PRP login, signed admin request | `login required` / `signed admin request required` |
| 5 | role `admin` (`core/rights`, `cap_for` of the login identity) | `refused` |
| 6 | shell key of the pair present and tag valid (D.4) | `refused` |
| 7 | brake (D.8) not active for the base call, not globally | `refused` |
| 8 | `open` only: call with SSID in `admin_shell_calls` | `call not released for the shell` |
| 9 | `open` only: no other shell in this PoPT | `another shell is open` |

- Checks 1–3 are shown with their reason only when check 4 passed; otherwise the answer is `refused`.
  Checks 5–7 always answer `refused` (no hint for a forger), unsigned, without a tag.
- Every refusal goes to the audit with the real reason (D.9).
- A refusal of check 1 also ends a running shell. Any other refusal checks the conditions of the open shell
  again (local state only, nothing of the frame) and ends it if one fails. No unsigned or forged frame ends it by
  itself (except the 3 wrong tags of D.4).
- Before every `line` and `poll`, and in the server task at least every 5 s, the server checks again (SECURITY>
  PRP-64 SOLL 1): switch on (1), platform and root (2, 3), login of the session still the same (4), role admin
  (5), shell key of the pair unchanged (6), call still in `admin_shell_calls` (8), PRP password hash of the
  account unchanged. If one fails, the shell ends at once (D.10 `off`, `logout` or `revoked`).
- Password length (N102 a: at least 10 characters): the server knows only H. The UserDB keeps the flag
  `prp_pw_len_ok` (set when the PRP password is set locally, never the length). Without the flag or with
  `False`, `open` still succeeds; the answer carries `warn: "pw_short"` or `warn: "pw_unknown"`, the log a
  WARNING (decision K-4: warn, never ban).
- macOS: the same code, the switch shows "untested on macOS" (K-1). Windows: the switch is grey with a hint;
  a request gets `no console on this platform`.

### D.6 Messages

Admin sub-op 18, ADMIN-FLAG with S (signed) and V2. Request data is compact JSON; the answer is a v2 answer
whose head is the JSON object below. A SHELL answer always fits one part: the server cuts the output, never the
answer.

| Op | Code | Request fields | Answer fields (ok) |
|---|---|---|---|
| `open` | 1 | – | `idle_min`, `session_h`, `out_kb`, `rate` (bytes per answer, D.7), optional `warn` |
| `line` | 2 | `d`: the line (string) | as `poll` |
| `intr` | 3 | – | `n`: processes signalled |
| `close` | 4 | – | `end`: `close` |
| `poll` | 5 | – | `d`: output (string), `more`: bool, optional `drop` (bytes dropped), optional `end` (reason) |

Every request has `c` (CTR, int) and `t` (TAG, 12 hex characters). Every signed answer has `c`, `rc` and `t`;
an error answer is `{"status":"error","reason":…}` plus `c`, `rc`, `t` when it passed check 6, else unsigned.

Procedure:
- The client opens with `open`, then sends `line` or `poll`. Only one `line`/`poll` is in work at a time; another
  one meanwhile gets `busy`.
- The server answers `line`/`poll` when output reaches the amount for one answer or after 2 s, whichever first.
  `more: true` says that output is waiting; the client sends `poll` again at once. Without `more`, the client
  polls after 5 s, after 30 s when nothing came for 2 minutes.
- Output is UTF-8. An incomplete character at the end of an answer waits for the next answer; invalid bytes
  are replaced by U+FFFD.
- `end` in an answer: the shell is gone (reasons D.10); the client shows it and sends nothing more.
- A shell that ended between two requests (D.10: idle, time, exit, off, revoked) is still told: the next
  `line`, `poll` or `intr` of the same login gets `{"status":"ok","d":"","more":false,"end":<reason>}`, a
  `close` gets `end: close`, both signed. Only without an ended shell of this login the answer is `no shell`; a
  client that gets a signed `no shell` while open ends as well (servers before R72).
- `open` while a shell of the same call and login runs (its open answer got lost): the old shell ends
  (`close`) and a new one starts. Another call, or another login, still gets `shell already open`.

Line rules (server, D.5 passed):
- At most 256 characters; no control characters except TAB; otherwise `line too long` / `control characters`.
- `su`, `passwd`, and `sudo` without `-n` as a command are refused with a hint that a password would go over
  the air. This is a help against mistakes, not a protection.

### D.7 Output throttle

- Per answer at most `B = baud / 8 × 4 s × rate_pct`, at least 32 bytes, counted on the encoded answer with its
  frame overhead.
- After each answer the server waits so that output takes `rate_pct` of the air time on average, air time with
  TXD and tail (`airtime_s`).
- Before sending, the channel must be quiet (`quiet_for`) and the burst limits of PRIO 76 apply.
- The rate comes from the port of the connection (`parm_baud`); over NET/ROM from the entry port. Unknown rate:
  300 Bd, with a log line. AXIP, Telnet and internal links: 4 KB per 2 s.
- Output above `admin_shell_out_kb` per command line is dropped; the next answer says `drop: N`. Dropped
  output is never sent later. Each dropped byte is reported once: `drop` counts the bytes dropped since the
  previous answer, so later answers of the same line carry 0 (R72).

| Port | B at 30 % |
|---|---|
| 200 Bd | 32 B (floor) |
| 1200 Bd | 180 B |
| 9600 Bd | 1.4 KB |

### D.8 Brake

- Only refused `open` requests count (SECURITY>PRP-64 SOLL 2). Wrong tags inside a running session end it
  (D.4) but do not count at all (SECURITY>PRP-65 KANN 1). So a listener who forges tags in the real admin's
  session ends that session, but cannot lock the admin out by it.
- Per base call: 3 counted refusals within 10 min block the shell for that call for 30 min. Each further
  counted refusal while blocked doubles the time, up to 24 h. A valid `open` refused only because of the block
  (check 7) does not count: waiting never lengthens it.
- Counted are refusals of checks 5, 6 and 8 for `op` `open`, in memory (a restart starts empty).
- Globally: more than 10 refusals per hour from any calls pause `open` for 15 min.
- Notice `prp_shell_brake` (warn) at the core's computer. With an IP (AXIP, Telnet) the refusal is also reported
  to the security system (`report_conn`, kind `prp_shell`, K-6). On radio only the notice is raised: the call
  counts as `call_unproven`, never a ban of a call.
- The block is lifted locally only (button in the PRP settings) or by its time running out. The call in AX.25 is
  not authenticated: a forger can block a call, but cannot gain access.

### D.9 Audit and notices

To the audit (`scrub_secrets`, actor `prp:<CALL> (admin)`):
- `shell_open`: call with SSID, port, path (radio, NET/ROM, AXIP, Telnet), IP for AXIP/Telnet, PoPT version of
  the peer;
- `shell_line`: every line as sent to the shell;
- `shell_out`: bytes per command line, dropped bytes;
- `shell_end`: the reason (D.10);
- `shell_refused`: the real reason of every refusal of a logged-in peer with a signed admin request (before
  that only a throttled log line: a forger without login fills no audit);
- `prp_shell=on|off`: every change of the switch, with the way it was made.

Fail-closed: a line that cannot be written to the audit is not passed to the shell. The answer is
`audit unavailable`, with a notice. The output content is not in the audit. With `admin_shell_transcript` on, it
goes to `data/prp_shell/<date>.log` (the folder made with 0700, the files 0600, SECURITY>PRP-65 KANN 2; never
exported, never downloadable: `DENIED_NAMES` `prp_shell*`).
`scrub_secrets` masks a password in a line only as far as it knows the pattern; test S31 covers
`mysql -pSECRET` and `curl -u user:pw`. Where it cannot, the warning of D.2 says: typed passwords may stand in
the audit (KANN 3).

Notices (warn) at the core's computer:
- `prp_shell_open` (ref `call:<base>`) while a shell runs, set to done when it ends;
- `prp_shell_bad_tag`;
- `prp_shell_brake`;
- `prp_shell_root` at every `open` while PoPT runs as root.

### D.10 Process and end

- `/bin/sh` without a terminal (pipes only), `close_fds`, own process group (`start_new_session`).
- The shell itself sets `umask 077` and `ulimit -c 0` before it becomes the interactive shell (no `preexec_fn`).
- The user is the PoPT user; PoPT never uses sudo, su or setuid. The working folder is the user's home.
- The environment is only `PATH`, `HOME`, `LANG`, `USER`, `TERM=dumb`.
- At most **one** shell per PoPT.
- `intr`: SIGINT to the processes of the group except the shell. Output of the interrupted command not sent
  yet is dropped and reported as `drop` (R72); without `/proc` (macOS) the group is read with `ps`, an error
  there signals nothing. `close` and every end: SIGKILL to the whole group.
- Input does not wait: a command that does not read its input fills the pipe, then a `line` gets
  `input not read` at once (R72); the receive side never blocks on it. A line goes to the shell whole or not at
  all: one that is longer in UTF-8 than the pipe's PIPE_BUF (macOS: 512 bytes) is refused as `line too long`; a
  write in part (never seen below PIPE_BUF) ends the shell with `error` (SECURITY>PRP-79 SOLL 1, R72).
- The ends of the table below are checked every round of the PRP tasker and, while the connection serves a
  link, a transfer, a forward or a pipe (the tasker stands then, B1), from `PRPremote.recheck_rights` (R73:
  before, a shell outlived its session time, switching off and a revoked right in those states).

| End reason | When |
|---|---|
| `close` | client `close` |
| `idle` | no `line` or `intr`, and no answer with output, for `admin_shell_idle_min` (a `poll` without output does not count; R72, KOORDINATION) |
| `time` | `admin_shell_session_h` reached |
| `exit` | the shell ended by itself |
| `off` | `admin_shell` switched off locally (at once, not with the next line) |
| `logout` | admin login ended or replaced; link down |
| `signature` | 3 wrong tags (D.4) |
| `revoked` | call out of `admin_shell_calls`, role no longer admin, shell key of the pair changed or removed, PRP password of the account changed (D.5) |
| `local` | the "end" button in the PRP settings: `prp.shell_end` (admin, at the core or with `gui.remote_system`, no step-up: it only takes access away; SECURITY>PRP-105). `prp.shell_state` shows the running shell as `session` {owner, age_s, idle_s}, never a line or output. Nothing running: `{ended: false}`, no audit line |
| `quit` | PoPT ends |
| `error` | an error in the limit check (fail-closed) |

Residual risks (documented):
- Processes detached with `setsid` or `nohup` survive the end.
- A listener can end a session by forged tags (D.4); it gives no access and blocks no one (D.8).
- With `gui.remote_system` on, a remote GUI admin may switch on the console and set its keys (D.11) and write
  files of the core's computer (N173). The warning of `remote_system` says so.

### D.11 Relation to `RUN_COMMAND` and `gui.remote_system`

- `RUN_COMMAND` (16) is unchanged: one command, whitelist, timeout, no shell key (K-8).
  - Risky whitelist entries (`*`, sh/bash/dash/zsh, Python/Perl/Ruby/Lua, awk, env, find, xargs, busybox) get a
    warning when the list is saved and a WARN in `setup_check`.
  - Every call is audited like a `shell_line`.
- `gui.remote_system` and `prp.admin_shell` are separate switches. Since R80 (user rule N172/N173 F2: switch,
  warning and audit instead of a lock; SECURITY>PRP-97, KOORDINATION>PRP-104) a remote GUI admin uses the
  console through the core while `gui.remote_system` is on at the core; there is no switch of its own.
- Names and rules in `core/ui_port/net_admin.py` (tables of DEV-Core):

  | Name | Remote admin | Step-up |
  |---|---|---|
  | `prp.shell_state` (read) | free, key fields masked | - |
  | `prp.shell_client` (rows of the own console client) | `REMOTE_SYSTEM` | - |
  | `prp.shell_client_send` op `open` (console of another station, sub-op 18) | `REMOTE_SYSTEM` | `always`, once per step-up window |
  | `prp.shell_client_send` other ops (lines, Ctrl-C, close) | `REMOTE_SYSTEM` | `switch` |
  | `prp.shell_set` (switch, calls, limits), `shell_brake_lift` | `REMOTE_SYSTEM` | `switch`; switching on `always` |
  | `prp.shell_key_new`, `shell_key_set`, `shell_key_remove` | `REMOTE_SYSTEM`, key only through the reveal gate (D.3) | `always` |
  | `prp.shell_check` | `REMOTE_SYSTEM` | - |

  - a raw `prp.admin_request` with sub-op 18 stays refused (`ARG_RULES`); the console goes only through
    `prp.shell_client_send`;
  - `remote_system` off: refused with the hint of the switch (the window text is DEV-GUI-2's);
  - cfg.set/set_many of `prp.admin_shell*` stay `CORE_ONLY`, also with `remote_system` on.
- Notices and audit of remote use:
  - the first use per remote session: a notice at the core (`remote_system_used`, warn) and the warning in the
    remote GUI;
  - console: open and close, and per sent line its op and length, **never the line's text** (lines may hold
    passwords: `su`, the login of the peer station). The answer lines go to the remote admin like locally, but
    not into the audit or the log;
  - `prp.shell_set`, keys and brake: like locally (`prp_shell`, key `'***'`), plus the remote login and source.

### D.12 Client

- The tab "Console" in the PRP admin window, mode "Linux shell" (beside "Admin requests"; no tab of its own),
  has:
  - a head line "Everything is readable by all · session audited";
  - an input line with history and the output;
  - buttons Ctrl-C and Close;
  - the throttle shown as "~B per 4 s".
- Answers without a valid tag (D.4) are never shown; instead a line says "answer dropped (signature)".
- The shell key of the peer is entered there ("set / not set").
- The tab is greyed out with "the peer has no console" below `PRP_VER_SHELL`; nothing is sent there.
- Signing and the check of answers run in the core (`prp/prp_shell/client.py`); the window reads rows
  (`prp.shell_client`) and sends ops (`prp.shell_client_send`); remotely both `REMOTE_SYSTEM` (D.11). In the output of
  the local client only secrets (`password=…`) are masked, no addresses; the transcript (local, off by default)
  is not masked; the audit and exported logs stay masked as before. Control characters are shown visibly (`client.clean_output`). A raw `prp.admin_request` with `SHELL`
  is refused.
- An unsigned refusal (checks 1–7 of D.5) is dropped too; the window shows only a fixed local hint (console off,
  no key, call not released or brake), never the answer's text.

### D.13 Version and compatibility

- `PRP_VER_SHELL` (placeholder `99.0.0` until the merge; the coordination sets it with the VER).
- An older server answers sub-op 18 with NACK; the client does not send it below the threshold.
- Login, admin, UDS1 and every other sub-op are unchanged on the wire.

### D.14 Tests (for DEV-Testwache)

Real `/bin/sh` only in the scratch copy. Each line is one test; "pass" is what must hold.

| # | Setup | Pass |
|---|---|---|
| S1 | each check of D.5 failing alone | refused with the reason of D.5 (or `refused`), audit line with the real reason, no process started |
| S2 | each check of D.5 with a raising stub | refused (fail-closed), throttled log |
| S3 | checks 1–3 fail, request without login | answer only `refused` |
| S4 | only the password, only the shell key | no valid tag, `refused` |
| S5 | tag replay (same CTR), lower CTR, tag of a request used as answer, op exchanged | refused / dropped; each counts as a wrong tag |
| S6 | 3 wrong tags in one login | shell and admin login end, notice `prp_shell_bad_tag` |
| S7 | client gets an unsigned or wrongly signed answer | not shown, "answer dropped (signature)" |
| S8 | `cd /tmp`, `X=1`, then `pwd`, `echo $X` | state kept between lines |
| S9 | `sleep 100`, then `intr` | sleep ends, shell stays |
| S10 | `sleep 100 &`, then `close` | the whole group is gone |
| S11 | idle, session time, switch off, logout, link down, button | end with the reason of D.10, SIGKILL, notice done |
| S12 | output 64 KB at `out_kb` 16 | 16 KB sent, `drop` = the rest, never sent later |
| S13 | throttle at 200, 1200, 9600 Bd and AXIP | bytes per answer as D.7; average air time ≤ `rate_pct` |
| S14 | UTF-8 character split at a part border | arrives whole in the next answer |
| S15 | `line` too long, control characters, `su`, `passwd`, `sudo ls` / `sudo -n ls` | refused with the reason / passed |
| S16 | second `open` from another call | `another shell is open` |
| S17 | brake: 3 refusals in 10 min, then a valid `open` | `refused` for 30 min; notice; local lift works |
| S18 | audit raises on `shell_line` | line not executed, `audit unavailable` |
| S19 | `SET_CONFIG prp_cfg.admin_shell=true`; remote GUI `cfg.set` with and without `remote_system`; import with `admin_shell` on | refused / stays off |
| S19b | remote GUI admin `prp.shell_set` on, with `remote_system` off / on | refused with the hint / on after step-up `always`, audit with login and source |
| S20 | `geteuid` patched to 0 | refused without `admin_shell_root_ok`; with it allowed, notice `prp_shell_root` |
| S21 | platform patched to `win32` / `darwin` | refused / allowed |
| S22 | peer below `PRP_VER_SHELL` | client sends nothing; server of an older version answers NACK |
| S23 | the ops over web, headless, Telnet guest | do not exist there (guard test) |
| S24 | `prp_pw_len_ok` missing / `False` | `open` succeeds with `warn`, WARNING in the log |
| S25 | FILE_DOWNLOAD `list`/`info`/`chunk` on `prp_shell_keys.json` and `prp_shell/`, also `../data/PRP_SHELL_KEYS.JSON` | not listed, refused |
| S26 | every UI port query/snapshot/event, remote admin with reveal (also `prp.shell_state`) | no key value and no hash anywhere; audit `'***'` |
| S26b | remote `prp.shell_key_new` / `shell_key_set` with `remote_system` on, without and with TLS / loopback | refused / key once as `secret_result`, audit `'***'` |
| S27 | during a session, one at a time: call removed from the list, role lowered, key changed, key removed, PRP password changed | shell ends before the next line, reason `revoked` |
| S28 | forged tags in a running session, repeated over several sessions | each session ends; the brake does not count them; a valid `open` afterwards is never blocked by them |
| S29 | key paste: 31/33 hex, invalid Base32, empty | refused, nothing stored |
| S30 | login nonce of 8 bytes (stub) | no session key, `refused` |
| S31 | lines `mysql -pSECRET -e x`, `curl -u user:pw http://…` | audit line without `SECRET` / `pw` |
| S32 | transcript on: folder `data/prp_shell` new | folder 0700, file 0600 |
| S33 | remote admin `prp.shell_client_send` open and lines, `remote_system` off / on | refused / step-up `always` once, then `switch`; audit op and length, no line text; answer lines not in audit or log |
