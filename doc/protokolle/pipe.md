# PoPT pipe (AX.25 ↔ file, TCP or serial)

| | |
|---|---|
| Status | draft, content DEV-Core (CORE>DOKU-1), text DEV-Doku |
| Version | no version on the wire – document 2026-12-22, code base feature/core 3d20a0b5 (r38); the rework P3b is parked |
| Owner | DEV-Core |
| Code | `ax25/ax25_util/ax25UI_Pipe.py` (`AX25Pipe`, `warn_pipe_server_not_loopback`), `core/pipe_manager.py` (`PipeManager`: start per port, 0.5 s task, close), `ax25/ax25_ports/ax25Port.py` (`add_pipe`, `_close_same_pipes`, `_rx_pipe_handler`, `_tx_pipe_buf`), `ax25/ax25_l3/ax25Connection.py` (`set_pipe`, `_pipe_rx`), `cfg/default_config.py` (`getNew_pipe_cfg`, `PIPE_TCP_DEFAULT_ADDR`) |
| Layer | AX.25 L2 on air (UI frames, or I frames of a normal connection); locally a file pair, a TCP socket (IPv4) or a serial device |
| Tests | `tests/test_pipe_p1_close.py`, `tests/test_pipe_server_default.py`, `tests/test_pipe_serial_optional.py`, `tests/test_cfg_pipe_defaults.py`, `tests/test_security_tcp.py` (service `pipe`). Only PoPT's own tests; no test with foreign end points |

Example values: MD1ABC (own station), MD2XYZ (other station), MD3DIG (digipeater), `127.0.0.1`, port 10093.

## Kurzfassung (Deutsch)

Eine Pipe verbindet einen AX.25-Datenweg mit einem lokalen Endpunkt (Backend): Dateien, ein TCP-Server, ein
TCP-Client oder eine serielle Schnittstelle. Die Bytes laufen in beiden Richtungen unverändert durch. Es gibt
keine eigene Rahmung, kein Escape, keinen Handshake und keine Anmeldung. Auf Funk läuft gewöhnliches AX.25:
entweder UI-Rahmen an eine feste Zieladresse (UI-Pipe) oder die I-Rahmen einer Verbindung zu einem eigenen
Rufzeichen, das statt der CLI die Pipe bekommt (verbundene Pipe). Die Gegenstelle braucht nichts Besonderes.
Ein TCP-Server-Backend lauscht ab Werk nur auf 127.0.0.1; lauscht er weiter offen, warnen Log und
Security-Center, denn jeder, der ihn erreicht, sendet ohne Anmeldung unter dem eigenen Rufzeichen. Es gibt keine
Verschlüsselung. Getestet ist nur mit PoPTs eigenen Tests.

## 1. Purpose

- A pipe moves bytes between an AX.25 data path and a local back end, in both directions.
- The bytes are transparent. There is no PoPT framing, no escaping, no handshake, no session protocol and
  no login.
- **Peers:** any AX.25 station on air (it sees plain UI frames or a plain connection) ↔ PoPT ↔ a local
  program, file or device. This is not a PoPT↔PoPT protocol.
- Typical uses: feed a text file to air as UI frames, attach a script or a TCP service to an own callsign,
  bridge a serial device.
- The DX mode does not change pipes (see 3.3). It is described in the manual, not here.

## 2. Frame format

### 2.1 On air

There is no PoPT format on air. A pipe uses standard AX.25 frames:

| Kind | Frames | Fields set by the pipe |
|---|---|---|
| UI pipe (unconnected) | UI frames `own>dest` with the configured digipeater path | source `pipe_parm_own_call`; destination and path from `pipe_parm_address_str` (`"MD2XYZ MD3DIG"`); PID `pipe_parm_pid` (default `0xF0`, no layer 3); command and poll bit from `pipe_parm_cmd_pf` (default both off); info field: at most `pipe_parm_PacLen` bytes (default 128) |
| Connected pipe | I frames of a normal AX.25 connection to an own callsign | nothing special: PACLEN, MAXFRAME, PID come from the connection (see 3.3) |

- The info field is a raw slice of the back-end byte stream. A slice may end in the middle of a line or a
  multi-byte character.
- PoPT adds its own text only in two cases (UTF-8, CR at the end):
  - `pipe_parm_c_text` at start or when a client connects (see 3.4);
  - error notes such as ` # Pipe Error: Connection Error\r` (only on a connected pipe, see 5).

### 2.2 Back ends

`pipe_parm_backend` selects the back end. All back ends carry raw bytes. There is no character set
conversion.

| Back end | Local end | Data from the back end (→ air) | Data from air (→ back end) |
|---|---|---|---|
| `file` (default) | two files: `pipe_parm_pipe_tx`, `pipe_parm_pipe_rx` | every `pipe_parm_pipe_loop_timer` seconds (default 10) the TX file is read whole and then emptied | appended to the RX file |
| `tcp-server` | PoPT listens on `pipe_be_address`, default `127.0.0.1:8023`; IPv4 only; `listen(1)` | read from the client in blocks of up to 4096 bytes | sent to the client; without a client it is dropped |
| `tcp-client` | PoPT connects once to `pipe_be_address` (name or IPv4 address, port) | read in blocks of up to 4096 bytes | sent to the server |
| `serial` | device and baud rate in `pipe_be_address`, e.g. `('/dev/ttyUSB0', 9600)`; needs `pyserial` | read with a 0.4 s timeout | written to the device |

- At least one of the two files is needed for `file`. Without both the pipe does not start.
- `pipe_be_address` has no default in the stored configuration. The code uses `127.0.0.1:8023` for the TCP
  server when it is missing.

### 2.3 Configuration keys

From `getNew_pipe_cfg()` (stored under `pipe_cfgs`, key `<port>-<own call>`):

| Key | Default | Meaning |
|---|---|---|
| `pipe_parm_own_call` | – | own callsign (source of UI frames; the callsign of a connected pipe) |
| `pipe_parm_address_str` | – | UI pipe: destination and digipeaters, separated by blanks |
| `pipe_parm_port` | `-1` | port ID, `-1` = every port |
| `pipe_parm_Proto` | `True` | `True` = connected pipe, `False` = UI pipe |
| `pipe_parm_permanent` | `False` | a UI pipe starts with its port only when this is `True` |
| `pipe_parm_PacLen` / `pipe_parm_MaxFrame` | 128 / 3 | UI pipe: bytes per frame / frames per pass |
| `pipe_parm_MaxPacDelay` | 30 | seconds between two send passes |
| `pipe_parm_pid`, `pipe_parm_cmd_pf` | `0xF0`, `(False, False)` | PID and command/poll bit of UI frames |
| `pipe_parm_backend` | `file` | `file`, `tcp-server`, `tcp-client`, `serial` |
| `pipe_parm_pipe_loop_timer` | 10 | file back end: read interval in seconds |
| `pipe_parm_pipe_tx` / `pipe_parm_pipe_rx` | `''` | file back end: file to send / file to append to |
| `pipe_parm_c_text` | `''` | text sent on air at start or when a TCP client connects |
| `pipe_be_send_at_init` | `''` | text sent to the back end at start (not on air) |
| `pipe_be_flush_rx_at_init` | `False` | drop the greeting of the back end at start |

## 3. Procedures

### 3.1 Start

- **UI pipe:** when a port starts, `PipeManager.pipeTool_init_by_port` starts every configuration with
  `pipe_parm_Proto = False` and `pipe_parm_permanent = True` whose `pipe_parm_port` is this port or `-1`.
- **Connected pipe:** the configuration is made in the station settings (key `-1-<call>`,
  `pipe_parm_Proto = True`). When a connection to this own callsign is built (incoming or outgoing), the
  connection gets a pipe instead of the CLI. Only the key with port `-1` is looked up.
- The back end opens when the pipe is built. If it fails (no file named, bad address, connect refused, no
  `pyserial`), the pipe is not created. A connection then disconnects. PoPT itself keeps running.
- After start: `pipe_be_send_at_init` goes to the back end (TCP server: when a client connects; not for
  `file`); `pipe_parm_c_text` goes on air (TCP server: when a client connects; not for `serial`).

### 3.2 UI pipe: data flow

- **Back end → air.** The pipe task runs every 0.5 s. A send pass runs at most every
  `pipe_parm_MaxPacDelay` seconds. In one pass the pipe cuts the waiting bytes into slices of `PacLen`
  bytes and puts UI frames into the port send buffer until `MaxFrame` frames wait there. The rest waits
  for the next pass.
  - With the defaults this is at most 3 × 128 = 384 bytes per 30 s.
- **Air → back end.** A UI frame goes to the pipe when its address matches the pipe in the reverse
  direction: from `MD2XYZ` to `MD1ABC` over the same digipeaters, reversed (key: the frame UID). It must
  be fully digipeated. The payload is handed to the back end at once.
  - The general UI handler of the port (PRP datagram, IP/ARP, NET/ROM NODES) sees UI frames before the
    pipe does. After the pipe has taken the frame, the port treats it as handled.
- UI frames have no acknowledgement, no retry and no order guarantee.

### 3.3 Connected pipe: data flow

- Data of the connection (I frames) goes to the back end at once.
- Back-end data is handed to the connection in one piece, at most every `pipe_parm_MaxPacDelay` seconds
  (default 30). The connection cuts it into frames as usual.
- PACLEN and MAXFRAME: the connection keeps the values of its port. The DX mode does not cap a pipe
  connection. (The code looks at `pipe_parm_PacLen`/`MaxFrame` for the connection, but the pipe sets them to
  0 before; so the station settings values have no effect in code base 3d20a0b5.)
- **End:**
  - the back end ends or reaches the error limit → PoPT sends the pending text (including the error note)
    and disconnects;
  - the connection ends → the pipe closes its back end.

### 3.4 TCP server back end

1. Bind and listen on `pipe_be_address` (`listen(1)`). The service registers with `core/security` as
   `pipe`.
2. If the address is not loopback, PoPT writes a warning to the log and a notice to the Security Center
   (address masked; `0.0.0.0` named as "all addresses").
3. Accept: `core/security` checks ban list, allow list and connection flood. Refused clients are closed;
   the server keeps listening.
4. The first data block of a client is checked for foreign protocols (`check_data`, type `text`). On a hit
   the client is closed; the server keeps listening.
5. Every block is counted (`count`) and checked against bans and the send brake (`allow`, `allow_tx`).
6. Only one client at a time.
7. When the client closes the TCP connection, PoPT closes the **whole pipe**, including the listening
   socket (code reading, see 5).

### 3.5 Replace and close

- A new UI pipe with the same identity (own call + address string) closes the old one first.
- A port stop closes all pipes on the port. PoPT end closes all pipes.

## 4. States

| State | Meaning | Next |
|---|---|---|
| not built | configuration only | → running (back end opened) or stays (open failed, logged) |
| running | `_is_running`, error count ≤ 3 | → error limit; → closed (port stop, connection end, client gone) |
| error limit | more than 3 errors in a row, or one hard error (count set to 10) | → closed; a connected pipe sends the error note and disconnects |
| closed | back end closed, no more data | a UI pipe comes back only with a new port start |

TCP server sub-states: listening without client (air data dropped) ↔ client connected.

## 5. Errors, edge cases, limits

- **Error count:** file errors (missing file, no right) add one; a good file access sets it back to 0.
  Socket and serial errors are hard: the count goes to 10 at once.
- **Error notes:** ` # Pipe Error: Connection Error\r`, ` # Pipe Error: Server Error\r` (with ` !!` on a
  receive error), ` # Pipe Error: Connection Error to Server\r`. They reach air only on a connected pipe.
  A UI pipe is stopped before its next send pass.
- **tcp-client:** no reconnect. A broken connection ends the pipe (connected pipe: disconnect).
- **tcp-server:** when the client leaves, the pipe ends (see 3.4). A UI pipe stays closed until the port
  starts again. Security closes (ban, foreign protocol) keep the server listening.
- **Connected pipe with tcp-server:** each connection binds the configured address. A second connection
  to the same call at the same time cannot bind and is disconnected (code reading, not tested).
- **File back end:** the TX file is read and then emptied in two steps. Bytes written between the two steps
  are lost. Write the TX file in one go, or write a new file and rename it.
- **Serial:** `pipe_be_flush_rx_at_init` calls `flush()` of `pyserial`, which waits for pending output;
  it does not drop waiting input (code reading).
- **No `pyserial`:** the serial pipe does not start; PoPT runs on.
- **Throughput:** UI pipe at most `MaxFrame × PacLen` bytes per `MaxPacDelay` seconds.
- **Character set:** none. Bytes pass unchanged. Only PoPT's own texts are UTF-8.

### 5.1 Known defects and coming changes (not yet merged, `feature/core`)

This spec describes the merged code (3d20a0b5). DEV-Core rated the following points (CORE>DOKU-2, 2026-12-22);
the fixes are on `feature/core` and change this spec when merged:

- Connected pipe: PacLen and MaxFrame never take effect, and MaxPacDelay also slows it down. Defects; the
  connected pipe is to follow only the flow control of the connection (step S6).
- tcp-server: when the client leaves, the whole pipe closes, including the listening socket. Defect; the server
  is to keep listening (S4). tcp-client: no reconnect yet (S4, with backoff).
- Serial: `pipe_parm_c_text` is not sent, and `flush_rx_at_init` calls `flush()` instead of clearing the input
  (S5).
- File check: a missing send file will no longer count as an error, and the receive file is created in the
  existing folder (S0, `feature/core` c0d95770). The "missing file" case in the error count then goes away.
- Write path: `PipeManager.save/remove/start/stop/status` become the only way to change pipes; the start is
  `PipeManager.init_port` (the old name forwards); port -1 starts at once on all running ports (`feature/core`
  c19437ea).

Intended, not defects: the general UI handler (PRP, IP, NODES) sees UI frames before the pipe; error texts go on
the air only for a connected pipe (for a UI pipe, `status()` will show the error).

## 6. Security

- **No login, no encryption.** Whoever can write to the back end sends on air with the own callsign.
  Protection comes only from binding to loopback and from `core/security`.
- The TCP server listens on `127.0.0.1` by default. Any other address gives a log warning and a Security
  Center notice (SECURITY-57). Use loopback or an allow list.
- `core/security` service `pipe`: ban and allow lists, connection flood, foreign-protocol check of the first
  data, counters, send brake.
- Never encryption over radio: the pipe sends what the back end gives. Do not feed encrypted data to air.
- What never leaves: PoPT adds nothing of its own to air except `pipe_parm_c_text` and the error notes. The
  back-end address and client IPs stay in the log (masked in the Security Center notice).
- The sysop is responsible for content and call sign identification of what a pipe sends.

## 7. Versions

There is no version on the wire.

| Version | Date | Change |
|---|---|---|
| – | earlier | pipe with file back end, UI and connected (date not recorded) |
| – | 2026-12 (code base 3d20a0b5) | TCP server default `127.0.0.1:8023` and loopback warning (SECURITY-57); security service `pipe`; `pyserial` optional; P1 fixes (close every resource, replace same identity, start once per port) |
| P3b | parked | rework; not described here |

## 8. Compatibility with FBB, TNN and BPQ

| System | Status | Notes |
|---|---|---|
| Any AX.25 station | compatible | UI frames and connections are plain AX.25 |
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
pipe_parm_pipe_tx     = "/home/user/pipe_tx.txt"   ; 500 bytes waiting

t = 0 s    MD1ABC>MD2XYZ,MD3DIG UI pid=F0  128 bytes
           MD1ABC>MD2XYZ,MD3DIG UI pid=F0  128 bytes
           MD1ABC>MD2XYZ,MD3DIG UI pid=F0  128 bytes
t = 30 s   MD1ABC>MD2XYZ,MD3DIG UI pid=F0  116 bytes
rx:        MD2XYZ>MD1ABC,MD3DIG* UI "hello" CR  -> appended to pipe_parm_pipe_rx
```

Connected pipe, TCP server back end on loopback:

```
pipe_parm_own_call = "MD1ABC-5", pipe_parm_Proto = True, pipe_parm_backend = "tcp-server"
pipe_be_address    = ("127.0.0.1", 10093)

MD2XYZ  -> MD1ABC-5   SABM / UA            ; PoPT binds 127.0.0.1:10093
program -> 127.0.0.1:10093  connect        ; c_text goes on air
MD2XYZ  -> I "status?" CR                  ; -> sent to the program as is
program -> "ok" CR                         ; -> I frame to MD2XYZ (within MaxPacDelay)
program closes TCP                         ; pipe ends, PoPT disconnects MD2XYZ
```

## 10. References

- Code and tests: see the header table.
- `cfg/default_config.py` (`getNew_pipe_cfg`), `gui/settings/guiPipeToolSettings.py` (UI pipes),
  `gui/settings/guiStationSettings.py` (connected pipe).
- `core/security` (service `pipe`), SECURITY-57.
- AX.25 2.2 (UI frames, PID `0xF0`); `foreign_protocols_ax25.md`.
- Content: DEV-Core, internal contribution (CORE>DOKU-1).
