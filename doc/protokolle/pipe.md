# PoPT pipe (AX.25 ↔ file, TCP or serial)

| | |
|---|---|
| Status | draft, content DEV-Core (CORE>DOKU-1, CORE>DOKU-4, CORE>DOKU-5), text DEV-Doku. Describes the new pipe tool (P3b, stages S0–S6): **merged in R39 (integration/2026-12-21-r39, f9087a03), `feature/core` 1aa2995f**. In the integration R39 (b76196e6 + 0f1ad176 with the S6 hooks of DEV-AX25) UI and connected pipes both use the new tool; `set_pipe` delegates to `PipeManager.attach_to_conn`. In R40 the old `AX25Pipe` (`ax25/ax25_util/ax25UI_Pipe.py`) and its ways in at port and connection were removed (SECURITY Härte R40 MUSS-3). The merged old behaviour (3d20a0b5) is summed up in section 7 |
| Version | no version on the wire – document 2026-12-22, code `feature/core` cfb2c6b9 (= R39 0f1ad176 + 1aa2995f) |
| Owner | DEV-Core |
| Code | `core/pipe/` (`loop.py` `PipeLoop`, `buffers.py` `ByteQueue`, `runtime.py` `make_backend`/`UiPipe`/`ConnPipe`, `backends/{base,file_dev,tcp_server,tcp_client,serial_dev}.py`), `ax25/ax25_util/pipe_endpoint.py` (`ConnPipeEndpoint`, `UiPipeEndpoint`), `core/pipe_manager.py` (`PipeManager`, the only write path: `save`, `remove`, `start`, `stop`, `attach_to_conn`, `detach_from_conn`, `status`), `ax25/ax25_ports/ax25Port.py` (`add_ui_endpoint`, `_rx_ui_endpoints`, `_tx_ui_endpoints`), `ax25/ax25_l3/ax25Connection.py` (`set_pipe`, `set_app_bind`, `del_pipe_fm_conn`), `cfg/default_config.py` (`getNew_pipe_cfg`, `PIPE_TCP_DEFAULT_ADDR`), `core/pipe/lines.py` (`LineEnds`, line mode `text`), `core/pipe/paths.py` (path rule of S9), `core/pipe_model.py` (`validate`, `warnings`, `cfg_key`, `kind_of`), `core/pipe_ui_port.py` (S2 facade `pipe.cfgs` / `pipe.of` / `pipe.status` / `pipe.remove` / `pipe.detach` / `pipe.save` / `pipe.attach`). The old `ax25/ax25_util/ax25UI_Pipe.py` (`AX25Pipe`) is gone since R40 |
| Layer | AX.25 L2 on air (UI frames, or I frames of a normal connection); locally a file pair, a TCP socket (IPv4) or a serial device |
| Tests | in 1aa2995f: `tests/test_ax25_pipe_endpoint.py`, `tests/test_pipe_s1_manager.py`, `tests/test_pipe_s2_file_backend.py`, `tests/test_pipe_s4_loop_tcp.py`, `tests/test_pipe_s5_serial.py`, `tests/test_pipe_s6_end_to_end.py`, `tests/test_pipe_review_s0_s5.py`, `tests/test_pipe_server_default.py`, `tests/test_cfg_pipe_defaults.py`, `tests/test_security_tcp.py` (service `pipe`); later: `tests/test_pipe_s8_runtime.py`, `tests/test_pipe_s9_security.py`, `tests/test_pipe_paths_s9.py`, `tests/test_ax25_pipe_allowlist_s9.py`, `tests/test_pipe_r40_haerte.py`, `tests/test_pipe_old_class_gone_r40.py` (old `AX25Pipe` gone), `tests/test_pipe_ui_port.py` (S2 facade), `tests/test_ax25_fwd_typed_pipe_r65.py` (pipe data never trigger the onward connect detection). Protocol tests by DEV-Testwache (`feature/proto-tests` 4beb6ca2): `tests/test_proto_pipe.py` (19 tests, all green since `feature/ax25` 71cb5d37, no expected failure any more; close after detach, see section 5; UI send and receive, connected pipe with back-pressure, limits of 3.4, tcp-client of 3.5). File back end, tcp-server, C text and status fields are covered by the DEV-Core tests above. Only PoPT's own tests; no test with foreign end points |

Example values: MD1ABC (own station), MD2XYZ (other station), MD3DIG (digipeater), `127.0.0.1`, port 10093.

## Kurzfassung (Deutsch)

Eine Pipe verbindet einen AX.25-Datenweg mit einem lokalen Endpunkt (Backend): Dateien, ein TCP-Server, ein
TCP-Client oder eine serielle Schnittstelle. Die Bytes laufen in beiden Richtungen unverändert durch. Es gibt
keine eigene Rahmung, kein Escape, keinen Handshake und keine Anmeldung. Auf Funk läuft gewöhnliches AX.25:
UI-Rahmen an eine feste Zieladresse (UI-Pipe) oder die I-Rahmen einer Verbindung zu einem eigenen Rufzeichen
(verbundene Pipe). Das neue Pipe-Werkzeug (in R39 gemergt) hat je Pipe zwei begrenzte Puffer (Standard
64 KiB). Ist der Puffer zum Backend voll, bremst die verbundene Pipe die Gegenstelle mit RNR, statt Daten zu
verwerfen. TCP-Server lauschen nach dem Gehen eines Clients weiter, TCP-Client und serielle Geräte bauen mit
Backoff neu auf. Fehlertexte gehen nicht mehr auf Funk; der Zustand steht in `status()` und im Log. Ein
TCP-Server lauscht ab Werk nur auf 127.0.0.1. Es gibt keine Verschlüsselung.

## 1. Purpose

- A pipe moves bytes between an AX.25 data path and a local back end, in both directions.
- The bytes are transparent. There is no PoPT framing, no escaping, no handshake, no session protocol and
  no login.
- **Peers:** any AX.25 station on air (it sees plain UI frames or a plain connection) ↔ PoPT ↔ a local
  program, file or device. This is not a PoPT↔PoPT protocol.
- Typical uses: feed a text file to air as UI frames, attach a script or a TCP service to an own callsign,
  bridge a serial device.
- The DX mode does not cap pipes. It is described in the manual, not here.

## 2. Frame format

### 2.1 On air

There is no PoPT format on air. A pipe uses standard AX.25 frames:

| Kind | Frames | Fields set by the pipe |
|---|---|---|
| UI pipe (unconnected) | UI frames `own>dest` with the configured digipeater path | source `pipe_parm_own_call`; destination and path from `pipe_parm_address_str` (`"MD2XYZ MD3DIG"`); PID `pipe_parm_pid` (default `0xF0`); command and poll bit from `pipe_parm_cmd_pf` (default both off); info field: at most `pipe_parm_PacLen` bytes (default 128, range 1–256) |
| Connected pipe | I frames of a normal AX.25 connection to an own callsign | PACLEN and MAXFRAME of the connection are set from `pipe_parm_PacLen` (at most 256) and `pipe_parm_MaxFrame` (1–7) when they are not 0; PID from the connection |

- The info field is a raw slice of the back-end byte stream. A slice may end in the middle of a line or a
  multi-byte character.
- PoPT adds its own text only once: `pipe_parm_c_text` (UTF-8) at start or when a client connects (see 3.1).
  The new tool sends no error texts on air.

### 2.2 Back ends

`pipe_parm_backend` selects the back end. All back ends carry raw bytes. There is no character set
conversion.

| Back end | Local end | Data from the back end (→ air) | Data from air (→ back end) |
|---|---|---|---|
| `file` (default) | two files: `pipe_parm_pipe_tx`, `pipe_parm_pipe_rx` | every `pipe_parm_pipe_loop_timer` seconds (default 10, at least 1) the TX file is taken over by an atomic rename to `<tx>.popt-tx`, sent, then deleted | appended to the RX file |
| `tcp-server` | PoPT listens on `pipe_be_address`, default `127.0.0.1:8023`; IPv4 only; one client at a time | read from the client in blocks of up to 4096 bytes | sent to the client; without a client it is dropped |
| `tcp-client` | PoPT connects to `pipe_be_address` (name or IPv4 address, port) | read in blocks of up to 4096 bytes | sent to the server |
| `serial` | device and baud rate in `pipe_be_address`, e.g. `('/dev/ttyUSB0', 9600)`; needs `pyserial` | a reader thread reads blocks of up to 4096 bytes | written to the device |

- `file` needs at least one of the two files; `PipeManager.validate` refuses a configuration without both.
- `pipe_be_address` has no default in the stored configuration. The TCP server uses `127.0.0.1:8023` when it
  is missing.

### 2.3 Configuration keys

From `getNew_pipe_cfg()` (stored under `pipe_cfgs`, key `<port>-<own call>`):

| Key | Default | Meaning |
|---|---|---|
| `pipe_parm_own_call` | – | own callsign (source of UI frames; the callsign of a connected pipe) |
| `pipe_parm_address_str` | – | UI pipe: destination and digipeaters, separated by blanks |
| `pipe_parm_port` | `-1` | port ID, `-1` = every running port |
| `pipe_parm_Proto` | `True` | `True` = connected pipe, `False` = UI pipe |
| `pipe_parm_permanent` | `False` | a UI pipe is stored and started with its port only when this is `True` |
| `pipe_parm_PacLen` / `pipe_parm_MaxFrame` | 128 / 3 | bytes per frame / frames per pass (UI pipe); PACLEN / MAXFRAME of the connection when not 0 (connected pipe) |
| `pipe_parm_MaxPacDelay` | 30 | UI pipe only: seconds between two send passes |
| `pipe_parm_pid`, `pipe_parm_cmd_pf` | `0xF0`, `(False, False)` | PID and command/poll bit of UI frames |
| `pipe_parm_backend` | `file` | `file`, `tcp-server`, `tcp-client`, `serial` |
| `pipe_parm_pipe_loop_timer` | 10 | file back end: poll interval in seconds |
| `pipe_parm_pipe_tx` / `pipe_parm_pipe_rx` | `''` | file back end: file to send / file to append to |
| `pipe_parm_c_text` | `''` | text sent on air at start (file) or when a client or device connects |
| `pipe_be_send_at_init` | `''` | text sent to the back end when it connects (not on air) |
| `pipe_be_flush_rx_at_init` | `False` | tcp-client, serial: drop the greeting / waiting input of the back end |
| `pipe_be_reinit_conn` | `False` | connected pipe: reconnect the back end after a loss instead of ending the link (a real field since S8) |
| `pipe_parm_line_mode` | `raw` | `raw` or `text`. With `text`, CR and CR LF from air go to the back end as LF, LF and CR LF from the back end go on air as CR; also for the C text of the file pipe (S8) |
| `pipe_be_queue_kib` | 64 | buffer per direction and pipe in KiB, 4–1024 (S8) |
| `pipe_parm_rx_max_kib` | 10240 | file back end: largest RX file in KiB, 1–1048576 (S9; schema field in `cfg/schema/pipe.py`) |

S8 keys: `feature/core` 3daf75a9; S9: 507560ae. Limits (`cfg/pipe_cfg.LIMITS`): PacLen 0–256 and
MaxFrame 0–7 (0 = value of the port), `pipe_parm_pid` 0–255, MaxPacDelay 1–3600 s, `pipe_parm_pipe_loop_timer`
1–3600 s, `pipe_parm_address_str` at most 120 characters (`ADDRESS_STR_MAX`), `pipe_parm_c_text` and
`pipe_be_send_at_init` at most 1024 each (`C_TEXT_MAX`, `SEND_AT_INIT_MAX`). They are checked when a pipe is
stored (`cfg/pipe_cfg.limit_problems`: `cfg.set`/`patch`/`set_many`, `--set-cfg`, PRP SET_CONFIG, import,
`set_pipe_CFG`, `validate` with `pipe_err_value`); a value outside refuses the whole change. The station settings
clamp the numbers and cut the texts before they store (`within_pipe_limits`, what the run time did before). E13.102,
R83: before, only the run time clamped. Local only (never set remotely,
`LOCAL_FIELDS`): paths, back end, `pipe_be_address`, `pipe_be_send_at_init`; `pipe_parm_own_call` and
`pipe_parm_rx_max_kib` are ordered.

## 3. Procedures

### 3.1 Start

- All pipe changes go through `PipeManager` (`save`, `remove`, `start`, `stop`, `attach_to_conn`,
  `detach_from_conn`). `save` checks the configuration first (`validate`) and changes configuration and run
  time together. A failed start keeps the old configuration running.
- One thread (`PipeLoop`) runs all back ends. Back ends never block the port thread.
- **UI pipe:** `PipeManager.init_port` starts every stored UI pipe (`pipe_parm_Proto = False`,
  `pipe_parm_permanent = True`) of this port or of port `-1`. A pipe with port `-1` starts at once on every
  running port.
- **Connected pipe:** the configuration is made in the station settings (`pipe_parm_Proto = True`). When a
  connection to this own callsign is built, `set_pipe` calls `PipeManager.attach_to_conn`. The connection
  gets a `ConnPipeEndpoint` instead of the CLI. If no back end can be built or the binding is refused, the
  connection is disconnected. The pipe of exactly this port (`<port>-<call>`, e.g. set by `cfg.set` or an import)
  comes first, then the one of every port (`-1-<call>`, what the station settings write). A station of type
  `PIPE` without a connected pipe on this port is disconnected too, with a warning in the log (E13.90, R83: before,
  only `-1-<call>` was asked and such a link stayed open and swallowed the data).
- The back end opens without blocking: state `starting`, then `up`, `waiting` or `error` (see 4).
- When the back end is up: `pipe_be_send_at_init` goes to the back end before any air data (tcp-server: when a
  client connects); `pipe_parm_c_text` goes to air (file: at start; tcp-server: when a client connects;
  tcp-client and serial: on every connect or open).

### 3.2 UI pipe: data flow

- **Back end → air.** The port loop asks the endpoint. A send pass runs at most every
  `pipe_parm_MaxPacDelay` seconds. In one pass the pipe takes up to `MaxFrame` slices of `PacLen` bytes and
  hands each one to the UI queue of the port (`send_UI_frame`). The port sends them with its own MaxFrame per
  round and with the AXIP addresses of the port.
  - If the port refuses a frame, the slice goes back to the front of the queue and is tried in the next pass.
  - With the defaults this is at most 3 × 128 = 384 bytes per 30 s.
- **Port `-1`:** one back end serves every running port. Received frames of every port go to it. A slice to
  send goes out on the port that takes it first.
- **Air → back end.** A UI frame goes to the pipe when its address matches the pipe in the reverse
  direction (from `MD2XYZ` to `MD1ABC` over the same digipeaters, reversed) and it is fully digipeated. A frame
  goes to the back end buffer whole or waits. Up to 64 frames wait; then the oldest is dropped (counter
  `dropped_frames`).
  - The general UI handler of the port (PRP datagram, IP/ARP, NET/ROM NODES) sees UI frames before the
    pipe does.
- UI frames have no acknowledgement, no retry and no order guarantee on air.

### 3.3 Connected pipe: data flow

- **Opening.** The back end (TCP connection, device, `send_at_init`) opens only after the link is accepted
  (after the port allow list and UA). A first frame without connect (XID, RR, I) opens nothing (security review S9, `feature/core` 507560ae).
- **Air → back end.** I-frame data goes to the buffer towards the back end. What does not fit waits in the
  endpoint (`rx_pending`, at most 64 KiB) and the pipe sets RNR (see 3.4).
- **Back end → air.** Only the flow control of the connection counts. On every connection tick the pipe fills
  the send buffer of the connection up to 2 × PACLEN × MAXFRAME bytes. `pipe_parm_MaxPacDelay` does not apply.
- **End:**
  - the connection ends → the pipe closes its back end;
  - the back end fails for good (state `error`) → PoPT sends the data already queued on the link, then DISC.
    No error text goes on air;
  - without `pipe_be_reinit_conn` the back end of a connected pipe does not reconnect: a lost TCP or serial
    connection ends the link, as before.

### 3.4 Buffers and back-pressure

- Each pipe has two buffers (`ByteQueue`): `to_backend` (air → back end) and `to_ax25` (back end → air).
  Size `pipe_be_queue_kib` each, default 64 KiB, 4 KiB–1 MiB (S8; before S8 fixed 64 KiB).
- The loop reads a back end only while `to_ax25` has room. A slow air side so slows the back end (TCP window,
  file read position, serial reader waits).
- **Connected pipe:** when `to_backend` is full, or data waits in `rx_pending`, the pipe sets RNR. It clears
  RNR when `rx_pending` is empty and `to_backend` is under half full. Acknowledged bytes are kept, not dropped.
  Only if the peer ignores RNR and `rx_pending` passes 64 KiB, the rest is dropped and counted.
- **UI pipe:** received frames wait as in 3.2 (64 frames, oldest dropped).

### 3.5 Back ends in detail

- **file:** at every poll the TX file is renamed to `<tx>.popt-tx` (atomic) and sent from there as far as the
  buffer has room. The work file is deleted when it is sent. A new TX file is taken only after that. A missing
  TX file means nothing to send; it is not an error. A work file left after a crash or stop is sent again
  from its start at the next start (no loss, but parts may go out twice). Paths (rule S9, `core/pipe/paths.py`): every pipe has
  its folder `data/pipe/<port>-<own call>/`. A relative TX/RX name lies in that folder; the folder is made (0700),
  new RX files get 0600. Anything else under `data/` (configuration, user DB, security …), `..`, NUL or a symlink
  out of the folder is refused (state `error`). An absolute path outside `data/`, or a relative one whose file
  exists outside `data/`, is still used as an old setting, with a WARNING once per pipe and start. Old means:
  the configuration file had that path for that pipe (key and field) when PoPT started (CORE-264). Every way
  that stores a pipe refuses a new path outside the folder, the path resolved with its symlinks first:
  `cfg.set` / `cfg.patch` / `cfg.set_many` (also from the remote GUI), `PipeManager.save`, `pipe.attach`,
  `Main_CFG.set_pipe_CFG` and the station dialog (text `ptab_pipe_err_path`); this holds for every back end
  (a path beside a tcp or serial back end too). `--import-cfg` brings no TX/RX path (they stay local); with
  `--local` a path against the rule stays local too, even after "yes", and the console names the pipe
  (CORE-266). `Main_CFG.set_CFG_by_key('pipe_cfgs', …)` (`--set-cfg`, PRP `SET_CONFIG`, the import) and the
  PRP check before storing refuse such an area as well. The
  same old path may be written again unchanged; any other outside path is new. Files are
  opened with `O_NOFOLLOW` where the system has it. Write errors set state `error`; the back end retries at the next
  poll or write. The RX file grows to at most `pipe_parm_rx_max_kib` (default 10 MiB). When it is full: state
  `error` 'RX file full'; a connected pipe disconnects, a UI pipe drops and counts. When the other program
  empties the file, the pipe goes on (security review S9, `feature/core` 507560ae).
- **tcp-server:** see 6 for security. A client that leaves (or is closed by security) ends only the client;
  the server keeps listening. Data the client sent before it left still goes to air. If `bind` fails, the
  server retries with backoff (state `waiting`).
- **tcp-client:** name resolution runs in a helper thread (at most 10 s); the connect is non-blocking with a
  timeout of 20 s. After a failed or lost connection it reconnects with backoff 2, 4, 8, 16, 30, 60, 60 … s
  (state `waiting`). A success resets the backoff. `pipe_be_flush_rx_at_init` drops what the server sends in
  the first 0.4 s.
- **serial:** without `pyserial` the state is `error` and PoPT runs on. `pipe_be_flush_rx_at_init` drops
  waiting input (`reset_input_buffer`). A device that fails or goes away is opened again with backoff. On
  POSIX the back end writes to the non-blocking file descriptor and counts exact bytes. Without a file
  descriptor (Windows) a write timeout counts as sent: loss rather than sending twice (counter
  `tx_timeouts`, log).
- Back ends of connected pipes use the same code with reconnect off (unless `pipe_be_reinit_conn`).

### 3.6 Remove, replace and close

- `PipeManager.remove(key)` deletes the configuration and stops the running pipe of the key.
- Removing the pipe of a running connection (`detach_from_conn`): the link stays, RNR is cleared and the CLI
  comes back.
- A new UI pipe with the same identity replaces the old one. Two UI pipes with the same address on one port
  are refused.
- A port stop removes the UI endpoints of the port; a UI pipe without ports closes its back end. Connected
  pipes on the port end with DISC. PoPT end closes all endpoints, back ends and the loop.

## 4. States

`PipeManager.status(key=None)` gives one row per pipe (plain types, target address masked).

| State | Meaning | Next |
|---|---|---|
| `off` | configured, not running, or closed | → `starting` (start, port start, connection) |
| `starting` | back end opening (resolve, connect, open) | → `up`, `waiting`, `error` |
| `up` | back end ready (tcp-server: listening, with or without client) | → `waiting` (lost, retrying), `error`, `off` |
| `waiting` | back end retries with backoff | → `starting`/`up`; → `off` on stop |
| `error` | back end failed, no retry (bad config, no `pyserial`, connected pipe without reconnect) | a connected pipe ends its link; a file back end retries at the next poll |

Fields of a row: `key`, `port`, `own_call`, `dest`, `kind`, `backend`, `target`, `state`, `rx_bytes`
(air → back end), `tx_bytes` (back end → air), `waiting` (bytes queued for air), `dropped`, `client`,
`last_error`, `since`, `conn_uid`. UI pipes add `ports`, `rx_frames`, `tx_frames`, `dropped_frames`. Connected
pipes add `rnr` and `rx_pending`. In `last_error` every path is cut to its last part, for every client (an OSError
text names the full path; SECURITY>CORE-177): `[Errno 2] No such file or directory: 'rx.fifo'`.

**Facade `pipe.status(key='')`** (audit B27, R82; `key` at most 40 characters): these rows for the GUI and the
remote GUI - role admin; like `ext.instance` open to a network admin (N172), shut for viewer and operator over the
net. Only the fields above go out (allow list `STATUS_FIELDS`, plain types, texts at most 200 characters, at most
200 rows). For a network client `target` and `last_error` go through the mask of the Direwolf log lines
(`ext_ui_port.mask_line`: secrets always `***`, addresses `***` unless `gui.error_addresses_plain` or the standing
gate of an admin on a safe transport); a client the registry does not know counts as remote. The local GUI gets the
rows as `status()` gives them. Read only: nothing is started or changed.

## 5. Errors, edge cases, limits

- **No error texts on air.** Errors go to `status()` (`last_error`) and to the log.
- **tcp-server:** without a client, air data is dropped. Each connection to a connected pipe with
  tcp-server binds the configured address; a second connection at the same time waits for `bind` (backoff).
- **File back end:** a crash during sending can repeat a part of the work file.
- **Serial on Windows:** a write timeout may lose data (see 3.5).
- **Throughput:** UI pipe at most `MaxFrame × PacLen` bytes per `MaxPacDelay` seconds. Connected pipe: limited
  only by the link.
- **Character set:** none. Bytes pass unchanged. Only `pipe_parm_c_text` and `pipe_be_send_at_init` are UTF-8.

**After `detach`** (pipe removed) the link stays, and no end path sends DISC any more: `detach()` marks the end
point, a later `close()` ends it only via `on_end`, once and without DISC. Without `detach`, `close()` ends the link
as before. Fixed in the pipe manager (`feature/core` 2a651473) and in `pipe_endpoint.close` (`feature/ax25`
71cb5d37); protocol test `test_close_after_detach_keeps_the_link`.

## 6. Security

- **No login, no encryption.** Whoever can write to the back end sends on air with the own callsign.
  Protection comes only from binding to loopback and from `core/security`.
- The TCP server listens on `127.0.0.1` by default. On any other address it starts only with an active security
  whitelist for the service `pipe` (SECURITY>CORE-5); without one it does not listen (state `error`, log
  warning, Security Center notice SECURITY-57). If the whitelist is switched off later, new clients are refused.
- `core/security` service `pipe`: ban and allow lists, connection flood, foreign-protocol check of the first
  data, counters, send brake. A refused or banned client is closed; the server keeps listening. If security
  fails, the client is refused.
- Never encryption over radio: the pipe sends what the back end gives. Do not feed encrypted data to air.
- What never leaves: PoPT adds nothing of its own to air except `pipe_parm_c_text`. The back-end address and
  client IPs stay in the log (masked in `status()` and the Security Center notice).
- **tcp-client:** the service behind a tcp-client sees every caller on air as a local user (127.0.0.1). Never
  point it at PoPT's own services that trust loopback (Telnet, web, APRS server, TNC emulator). For a
  connected pipe the port allow list should be on. A UI pipe is not covered by the allow list; its sender can
  be forged. A tcp-client on loopback gives a warning in the log and in the GUI (security review S9, `feature/core` 507560ae).
- The sysop is responsible for content and call sign identification of what a pipe sends.

## 7. Versions

There is no version on the wire.

| Version | Date | Change |
|---|---|---|
| – | earlier | pipe with file back end, UI and connected (date not recorded) |
| – | 2026-12 (code base 3d20a0b5, merged) | TCP server default `127.0.0.1:8023` and loopback warning (SECURITY-57); security service `pipe`; `pyserial` optional; P1 fixes |
| P3b (S0–S6) | 2026-12-22 | new pipe tool (`feature/core` 1aa2995f, merged in R39): `PipeManager` as the only write path, one `PipeLoop`, buffers with back-pressure (RNR), connected pipe follows link flow control, file back end with atomic rename, tcp-server keeps listening, reconnect with backoff, serial fixes, no error texts on air, `status()` |

**Old behaviour (3d20a0b5, merged):** one `AX25Pipe` per pipe, driven by a 0.5 s task. The file back end read
and then emptied the TX file (bytes written in between were lost). The connected pipe ignored
`pipe_parm_PacLen`/`MaxFrame` and was slowed by `MaxPacDelay`. A TCP server closed the whole pipe when its
client left; tcp-client did not reconnect. Serial did not send `c_text`, and `flush_rx_at_init` did not drop
input. Errors were sent on air as ` # Pipe Error: ...` on connected pipes. Full air data was dropped, not held
back.

**R39:** b76196e6 and 0f1ad176 (S6 hooks of DEV-AX25): UI and connected pipes use the new tool; `set_pipe`
delegates to `PipeManager.attach_to_conn`. `AX25Pipe` was then only the fallback if there was no pipe manager.

**R40:** the old `AX25Pipe` (`ax25/ax25_util/ax25UI_Pipe.py`, no S9 limits) is removed, also the ways in at port
(`add_pipe`) and connection; the pipe tool window uses the `PipeManager` (`tests/test_pipe_old_class_gone_r40.py`).

## 8. Compatibility with FBB, TNN and BPQ

| System | Status | Notes |
|---|---|---|
| Any AX.25 station | compatible | UI frames and connections are plain AX.25; RNR is standard flow control |
| FBB | not applicable, not tested | no pipe protocol; an FBB station can read the UI frames or connect to the pipe call like to any station |
| TNN | not applicable, not tested | as FBB |
| BPQ | not applicable, not tested | as FBB |

There is no protocol with the other station, so there are no foreign versions to name. Tests use only
PoPT's own test cases, without foreign end points.

## 9. Examples

UI pipe, file back end, port 1, defaults (PacLen 128, MaxFrame 3, MaxPacDelay 30):

```
pipe_parm_own_call    = "MD1ABC"
pipe_parm_address_str = "MD2XYZ MD3DIG"
pipe_parm_Proto       = False,  pipe_parm_permanent = True,  pipe_parm_port = 1
pipe_parm_pipe_tx     = "/home/user/pipe_tx.txt"   ; 500 bytes, renamed to pipe_tx.txt.popt-tx

t = 0 s    MD1ABC>MD2XYZ,MD3DIG UI pid=F0  128 bytes
           MD1ABC>MD2XYZ,MD3DIG UI pid=F0  128 bytes
           MD1ABC>MD2XYZ,MD3DIG UI pid=F0  128 bytes
t = 30 s   MD1ABC>MD2XYZ,MD3DIG UI pid=F0  116 bytes   ; work file deleted
rx:        MD2XYZ>MD1ABC,MD3DIG* UI "hello" CR  -> appended to pipe_parm_pipe_rx
```

Connected pipe, TCP server back end on loopback, PacLen 128, MaxFrame 3:

```
pipe_parm_own_call = "MD1ABC-5", pipe_parm_Proto = True, pipe_parm_backend = "tcp-server"
pipe_be_address    = ("127.0.0.1", 10093)

MD2XYZ  -> MD1ABC-5   SABM / UA            ; PoPT binds 127.0.0.1:10093
program -> 127.0.0.1:10093  connect        ; c_text goes on air
MD2XYZ  -> I "status?" CR                  ; -> sent to the program as is
program -> "ok" CR                         ; -> I frame to MD2XYZ (at most 768 bytes wait in the link)
program is slow, to_backend full           ; PoPT sends RNR; RR again under 32 KiB
program closes TCP                         ; link stays, server listens again on 127.0.0.1:10093
```

## 10. References

- Code and tests: see the header table.
- `cfg/default_config.py` (`getNew_pipe_cfg`), `gui/settings/guiPipeToolSettings.py` (UI pipes),
  `gui/settings/guiStationSettings.py` (connected pipe).
- `core/security` (service `pipe`), SECURITY-57.
- AX.25 2.2 (UI frames, RNR, PID `0xF0`); `foreign_protocols_ax25.md`.
- Content: DEV-Core, internal contributions (CORE>DOKU-1, CORE>DOKU-4, CORE>DOKU-5).
