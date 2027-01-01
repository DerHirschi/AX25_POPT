# Foreign protocols: APRS (decoding, sending, digi, IGate, APRS-IS, built-in server)

| | |
|---|---|
| Status | draft, content DEV-APRS (APRS>DOKU-5), text DEV-Doku |
| Version | APRS as implemented by PoPT, decoding based on the external library `aprslib` (`requirements.txt`: `aprslib~=0.7.2`); TOCALL `APZPOP` – document 2026-12-22 with code base `feature/aprs-gui` at 5cc4eb3e (VER 2.127.55), merged in R39 (integration/2026-12-21-r39, f9087a03) |
| Owner | DEV-APRS |
| Code | `ax25aprs/aprs_dec.py`, `ax25aprs/aprs_is_override.py` (decoding), `ax25aprs/aprs_station.py` (`APRSmain`: APRS-IS client, receive path, sending), `ax25aprs/aprs_sms.py`, `ax25aprs/aprs_msg_store.py` (messages, acks), `ax25aprs/aprs_digi.py` (`APRSDigiPeater`), `ax25aprs/aprs_igate.py` (`APRSiGate`), `ax25aprs/aprs_passcode.py`, `ax25aprs/aprs_telemetry.py`, `ax25aprs/aprs_wx.py`, `ax25aprs/aprs_node_tab.py`, `ax25aprs/aprs_constant.py`, `ax25aprs/aprs_limits_constant.py` (limits and defaults shared by dialogs and core), `ax25aprs/aprs_userdb_feed.py`, `ax25aprs/aprs_inventory.py` (receive-side feeds, 3.6), `ax25aprs/aprs_msg_route.py`, `ax25aprs/aprs_wire.py`, `schedule/tasks/APRSbeaconTask.py`, `cfg/default_config.py`; built-in server: `ax25aprs/aprs_server.py`, `ax25aprs/aprs_srv_filter.py`, `ax25aprs/aprs_srv_sec.py`, `ax25aprs/aprs_srv_config.py` (`check_config`, `cfg_from_form`; error `bad_allow`), `cfg/aprs_srv_cfg.py` |
| Layer | AX.25 UI frames on radio/AXIP ports; TCP text lines to an APRS-IS server (client); TCP text lines to local APRS programs (built-in server) |
| Tests | `tests/test_aprs_send_lock.py`, `tests/test_aprs_fallback_parser.py`, `tests/test_aprs_igate_dupes.py`, `tests/test_aprs_digi_path.py`, `tests/test_aprs_digi_dupes.py`, `tests/test_proto_aprs_digi_dupes.py`, `tests/test_aprs_digi_dest.py`, `tests/test_aprs_igate_mon.py`, `tests/test_aprs_userdb_feed.py`, `tests/test_aprs_inventory.py`, `tests/test_aprs_msg_store.py`, `tests/test_aprs_msg_dupes.py`, `tests/test_aprs_telemetry.py`, `tests/test_aprs_wx_fix.py`, `tests/test_aprs_wx_retention.py`, `tests/test_aprs_passcode.py`, `tests/test_aprs_reinit.py`, `tests/test_aprs_factory_defaults.py`, `tests/test_aprs_state.py`, `tests/test_aprs_is_login_thread.py`, `tests/test_aprs_is_close.py`; server: `tests/test_aprs_server.py`. Fakes and loopback only, see section 8 |

## Kurzfassung (Deutsch)

PoPT spricht APRS auf drei Wegen: über Funk (UI-Frames), als Client zu einem APRS-IS-Server und – neu –
als eigener kleiner APRS-Server für lokale APRS-Programme. Zum Dekodieren nutzt PoPT die
Bibliothek aprslib und einen eigenen Ersatz-Parser für IGate-Status und Telemetrie. PoPT sendet Positionsbaken,
Nachrichten mit Wiederholung und Acks sowie den Tracer; alle eigenen Frames tragen die Zieladresse `APZPOP`.
Digipeater und IGate (Funk → APRS-IS) sind eingebaut, ab Werk aber auf keinem Port aktiv, weil die Portlisten
leer sind. Der Weg APRS-IS → Funk ist im Code fest gesperrt. Der eingebaute Server ist nur lesend: Nichts, was
ein Client schickt, geht auf Funk oder ins APRS-IS. Getestet ist alles nur mit Fakes und auf 127.0.0.1 – nicht
über Funk, nicht gegen das echte APRS-IS und nicht mit Xastir, YAAC oder APRSIS32. Bekannte Abweichungen ohne Auftrag sind mit
„(known deviation, not changed)“ markiert; die Ersetzung des Ziels beim Digi (D1) wartet auf die Entscheidung des Nutzers.

## 1. Purpose

- Show APRS traffic heard on radio and from APRS-IS: monitor, station (node) table, objects, weather,
  telemetry, IGate status, messages and bulletins.
- Send own position beacons, APRS messages with retries, acks, and the PoPT tracer.
- Work as an APRS digipeater (WIDEn-N, TRACEn-N, fill-in) on chosen ports.
- Work as an RF → APRS-IS IGate on chosen ports. IS → RF is locked.
- Built-in APRS server (`feature/aprs-gui`, PRIO 74 stage 1): local APRS programs connect to
  PoPT like to an APRS-IS server and receive what PoPT hears. Read only, no way out.

This document describes only PoPT's implementation, its deviations and its tested peers. The APRS formats
themselves are defined in "APRS Protocol Reference 1.0.1" and in the APRS-IS documentation; they are not
repeated here.

## 2. Frame format

### 2.1 Receive paths and parsers

| Path | Entry | Parser |
|---|---|---|
| Radio / AXIP | every UI frame of a port (`ax25Port._rx_UI_handler` → `aprs_station.aprs_ax25frame_rx`) | header and path become a TNC2 line (used digis marked `*`), info field read as UTF-8 (`aprs_dec.parse_aprs_fm_ax25frame`); then `aprslib.parse()`, PoPT fallback only on `UnknownFormat` (`aprs_dec.parse_aprs_with_fallback`) |
| APRS-IS | lines from the APRS-IS connection | only the PoPT parser `aprs_is_override.parse` (`APRS_IS.__init__`); lines starting with `#` never reach PoPT (filtered inside aprslib) |

- No PID check is visible in `_rx_UI_handler`. UI frames with other PIDs (also NET/ROM NODES or IP) are also
  handed to the APRS part (known deviation, not changed).
- An info field that is not valid UTF-8 is dropped and counted as parser error.

**PoPT fallback parser** (`aprs_is_override.parse`): not a copy of aprslib, but a wrapper around the imported
aprslib (since 3735bac80). It calls `aprslib.parse()` and adds only formats aprslib rejects (helpers `_split`,
`_without_type`, `_capabilities`): `T#` gives format `telemetry` (raw text in `telemetry_raw`); `<…IGATE,…` gives
format `igate`; another `<` (station capabilities) gives `beacon` to a destination aprslib takes for a beacon
(BEACON, CQ, ID, WX …), else aprslib's error; another `T…` is read like a body without data type identifier. A
body without data type identifier (first character not in `APRS_TYPE_IDS`) and without a position becomes
`unknown` (body without its first character in `body`). Every other body keeps aprslib's result or exception.

On radio, the fallback result counts only for the formats in `APRS_FALLBACK_FORMATS` = (`igate`, `telemetry`).
Such packets get `popt_fallback = True`. They are shown and stored, but never digipeated and never gated
(`aprs_station.aprs_ax25frame_rx`).

### 2.2 What PoPT decodes

| Format | Radio | APRS-IS | Use in PoPT |
|---|---|---|---|
| Position, uncompressed / compressed | yes (aprslib) | yes | node table, locator, distance (`_aprs_process_rx`, `aprs_node_tab._update_node`) |
| Mic-E | yes (aprslib) | yes | as above |
| Status `>` | yes | yes | display, node table |
| IGate status `<IGATE,…` | fallback only | yes (format `igate`) | IGate table with history, 100 lines per IGate (`_process_igate_status`) |
| Other station capabilities `<` | no (dropped) | only as `beacon` if the destination looks like a beacon | – |
| Message `:` incl. ack/rej | yes | yes | message store, acks (`aprs_sms._aprs_msg_sys_rx`, `_handle_response`) |
| Reply-ack `{MM}AA` | yes | yes | counts as ack for own message AA |
| Bulletins `BLN0-9`, announcements `BLNA-Z`, group bulletins | yes | yes | bulletin list, one row per sender and id (`aprs_msg_store.upsert_bulletin`) |
| Object `;` | yes (aprslib) | yes | object table, memory only |
| Item `)` | no (dropped) | no (`UnknownFormat`) | – |
| Weather with / without position | yes | yes | SQL table `APRSwx` (`aprs_wx.aprs_wx_msg_rx`) |
| Raw weather `#`, `*`, raw GPS `$`, Maidenhead beacon `[` | no | no | – (`unsupported_formats`) |
| Telemetry `T#` | fallback only | yes | telemetry store (`aprs_telemetry.parse_report`) |
| Telemetry definitions PARM/UNIT/EQNS/BITS | yes | yes | definition per station (`update_definition`) |
| Base91 telemetry in the comment `|…|` | yes | yes | own parser (`parse_base91`) |
| Third party `}` | yes | yes | messages inside are unpacked; IGate see 3.3 |
| User-defined `{`, invalid `,` | yes | yes | display only |
| Queries `?` | no (dropped) | no | not answered |
| Unknown type | dropped | `unknown` | display only |

Display only, no further processing: status, user-defined, invalid, `unknown`, beacon texts. Messages to
foreign calls are stored and shown, but not acked. The software name is taken from the destination address
via the prefix table `APRS_SW_ID_TAP` (`aprs_dec.get_aprs_software`), display only.

Weather corrections before storing (`aprs_wx._correct_wrong_wx_data`, only inside the weather fields): `h100`
becomes `h00`; a four-digit pressure below 1000 hPa (`b9xxx`) becomes five digits.

Directed queries in message form (text starts with `?`) are stored as normal messages; no reply is sent. Whether
the GUI does anything with them: (known deviation, not changed).

### 2.3 What PoPT sends

All frames sent through `aprs_station.send_APRS_as_UI` carry the destination `APRS_SW_ID` = `APZPOP`: beacons,
messages, acks, tracer. Digipeated foreign packets keep their own destination (since R58, N162; D1). The constant carries a TODO in the code. Own lines
to APRS-IS also carry `APZPOP`, because they are built from the same TNC2 line.

| Packet | Format built by PoPT | Code |
|---|---|---|
| Position beacon | uncompressed position without time stamp: `!` or `=`, latitude, symbol table, longitude, symbol code, comment | `APRSbeaconTask._build_aprs_beacon` |
| Message | `:ADDRESSEE:text{NNN` (addressee padded to 9 characters); `}` only in reply-ack form `{NNN}MM` | `aprs_sms.send_pn_msg`, `_tx_raw` |
| Message without ack | `:ADDRESSEE:text`, sent once without number | `send_pn_msg` (`with_ack=False`) |
| Ack | `:SENDER:ackNNN`, or the reply-ack field returned literally (`ackMM}AA`) | `aprs_sms._send_ack` |
| Tracer | see `doc/protokolle/aprs_tracer.md` | `aprs_tracer.py` |
| Digipeated frame | original info field and destination, new path (N162, R58; before: destination `APZPOP`) | section 3.2 |
| RF → IS line | `SRC>DEST,path,qAR,IGATECALL:info` | section 3.3 |
| APRS-IS filter | `#filter <ais_filter>` after login | section 3.4 |
| APRS-IS close | a single space as line | `aprs_station._close_connection` |

Beacon details:
- `=` only if the sending station has CLI type Sysop, otherwise `!`.
- Position from `ais_lat`/`ais_lon` (`loc_fnc.decimal_degrees_to_aprs`). No symbol, no beacon.
- Comment: `$…` variables replaced, line breaks to CR, then cut to `APRS_POS_BEACON_COMMENT_MAX` = 40 characters.
  The original text with placeholders is kept for the next transmission.
- Path: `be_via` (space separated) plus `WIDEn-n` with n = `be_wide` if `be_wide` > 0.

Message details:
- Umlauts are rewritten to ASCII. The text is wrapped at 67 characters per line; each line is a separate message
  with its own number.
- Number: decimal counter `_ack_counter`, +1 per message, modulo 99999 (0 … 99998), kept in the runtime store
  as `aprs_msg_ack_c`.
- PoPT never sends `rej` (`send_rej` is commented out). PoPT sends no objects, no items, no query answers.

## 3. Procedures

### 3.1 Sending

**Beacons** (`APRSbeaconTask._send_APRS_beacon`, `popt_sched_tasker._start_aprs_BeaconTask`):
- Sent only if `be_enabled` is on, `be_from` is not `NOCALL` and `be_ports` is set. New beacons are off
  (`getNew_APRS_beacon_cfg`, `be_enabled=False`).
- One frame per port in `be_ports`. Ports in DX mode are skipped.
- Each beacon has its own schedule `be_scheduler_cfg` (`repeat_min`, offset `move`, optional minutes, hours,
  weekdays, months, days). The beacon module enforces no minimum interval; whether the GUI sets a lower bound:
  (known deviation, not changed).
- The automation (action APRS beacon) can also trigger a beacon (`automation/manager.py`).
- Each sent beacon counts `bcn:tx` per port in the statistics.

**Messages and retries** (`aprs_sms._spooler_task`, `aprs_msg_store.retry_interval`, `retry_params`):
1. Only one message per peer and port is on the way; others wait.
2. Wait after try n: `aprs_msg_retry_first × 2^(n-1)`, capped by `aprs_msg_retry_cap`. Factory: 30, 60, 120,
   240, 480, 480 s.
3. At most `aprs_msg_retry_max` = 6 tries. After the last try and its wait, the state is `timeout`, the
   message leaves the spooler and the next one to that station goes out.
4. Any received message from that station resets try counter and wait of all open messages to it; they go out
   again at once (`_reset_address_in_spooler`). The total number of tries can thus exceed 6. Whether this is
   intended: (known deviation, not changed).
5. States: `queued`, `sent` (with try count), `ack`, `rej`, `timeout`, `resent`.
6. Resend only by the user and only after `rej` or `timeout`: new message, new number; the old one becomes
   `resent` (`resend_msg`, `can_resend`). Nothing is resent automatically.

Path of messages and acks:
- Reply from the chat: path of the received packet, cleaned: no `*`, no TCPIP/TCPXX, no q construct with the
  following server/IGate call (`aprs_msg_store.clean_tx_path`).
- Default `aprs_msg_path` = `WIDE1-1,WIDE2-1`, per port `aprs_msg_port_paths`; empty = direct; at most
  `MSG_PATH_MAX_HOPS` = 8 elements.
- Port `I-NET`: the line goes to APRS-IS as `SRC>APZPOP,TCPIP*:…`, without RF path (`send_it`,
  `_send_APRS_as_AIS`).

**Received acks:** `ack`/`rej` with matching number and matching sender/addressee removes the message from the
spooler and sets the state; `rej` is not an ack. A reply-ack `text{MM}AA` in a message to us acks our message
AA. A number without closing brace (`text{12`) is also recognised (`split_msg_no`).

**Own acks** (`_aprs_msg_sys_rx`, `_send_ack`):
- One ack for each received numbered message to an own call, for **every copy**, also duplicates
  (`tests/test_aprs_msg_dupes.py`). Sent once, no retry.
- Path: the port's own default path, not the reversed receive path. A message from APRS-IS is acked into
  APRS-IS.
- Reply-acks (`aprs_msg_reply_ack`, factory on): only towards stations whose own messages use `{MM}` or
  `{MM}AA`. The ack returns the field literally; our next message to them carries their last number
  (`{NNN}MM`). At most `_REPLY_ACK_PEERS_MAX` = 500 peers are remembered.
- Receive duplicates of messages: window `_DUP_WINDOW_NUMBERED` = 7200 s with number, `_DUP_WINDOW_OTHER` =
  1800 s without.

### 3.2 Digipeater

Code `aprs_digi.APRSDigiPeater`; settings `aprs_digi` (`getNew_APRS_DIGI_cfg`), applied without restart
(`reinit`).

| Key | Default | Meaning |
|---|---|---|
| `digi_active` | True | digi on |
| `digi_fillin` | True | serve WIDE1-1 as fill-in |
| `digi_trace_active` | True | serve TRACEn-N |
| `digi_trace_all` | True | also serve WIDE2+ in fill-in mode (the name is misleading) |
| `digi_dup_time` | 30 s | duplicate block, 0–600 s, **0 = off** (user N137) |
| `digi_ports` | `[]` | ports with digi; **empty = no port** |

Rules in code order (`handle_rx`, `_process_path`):
1. Off without APRS call `ais_call`. The digi call is `ais_call`.
2. Only on ports in `digi_ports`. From the factory PoPT therefore digipeats nowhere.
3. Not if sender or message addressee is an own station call.
4. Not without path.
5. Duplicate: same port, source, destination and info (path ignored, `APRSDigiPeater.dupe_key`; the digi
   sends on the port it heard on, so each channel gets its own copy, like Direwolf/aprx) within
   `digi_dup_time`, like the IGate. The same packet heard direct and again after another digi goes out once
   (`test_dupe_same_path_blocked_other_path_blocked`, `tests/test_aprs_digi_dupes.py`). Check and set under one
   lock: several port RX threads call the digi at the same time. The same packet (source + destination +
   info, without path) is not digipeated on the same port again within `digi_dup_time` seconds (default 30 s, APRS
   standard / Direwolf); 0 switches the check off. Each dropped duplicate is counted in the APRS statistics
   ring per port (`digi_dupe:<port>`) and in total (`dec:digi_dupe`) (`tests/test_aprs_digi_dupes.py`).
6. Loop protection: own call anywhere in the path (used or unused) → no digipeat (`_has_mycall`;
   `test_mycall_in_path_not_digipeated`).
7. Path, element by element; used elements are copied:
   - WIDE1-1: only with fill-in and a directly heard packet (no `*`). Replaced by `MYCALL*`. Otherwise it stays
     and the loop goes on to the next element.
   - WIDEn-N: in fill-in mode with `digi_trace_all = False`, WIDE2+ is refused. Otherwise N ≤ 0 → no
     digipeat; else insert `MYCALL*` and keep `WIDEn-(N-1)`; at N = 1 the element is removed. No limit for n
     or N (`test_wide7_7_no_hop_limit`).
   - TRACEn-N: like WIDEn-N if `digi_trace_active`; without SSID no digipeat.
   - Other unused elements (e.g. a foreign explicit digi) are copied and the loop goes on
     (`test_skips_unused_explicit_digi`).
8. Sent on the receive port with the original destination and info field (since R58, N162, user decision;
   before: destination `APZPOP`, D1). Without a valid destination the frame is not repeated
   (`tests/test_aprs_digi_dest.py`).
9. Decisions are logged for display (`digi_ok`, `digi_port`, `digi_dupe`, `digi_loop` …; `aprs_decisions.py`).
   This does not change behaviour.

`aprs_digi.py` has no viscous delay and no fill-in delay. The port's digi wait (`parm_TXD` x
`parm_digi_TXD_factor`) does not apply to APRS digi frames, unlike the digi for connections: they go through
`ax25Port.send_UI_frame` into the UI buffer and are sent in the next TX cycle, at most `parm_MaxFrame` per cycle.

### 3.3 IGate

Code `aprs_igate.APRSiGate`; settings `aprs_igate` (`getNew_APRS_IGate_cfg`).

| Key | Default | Meaning |
|---|---|---|
| `igate_active` | True | IGate on (off without `ais_call`) |
| `igate_rf_to_is` | True | RF → IS |
| `igate_is_to_rf` | False | IS → RF (also locked, see below) |
| `igate_max_distance` | 80 km | IS → RF |
| `igate_local_time` | 60 min (code fallback if the key is missing: 45) | how long a station counts as local |
| `igate_ports` | `[]` | ports with IGate; **empty = no port** |
| `igate_dup_time` | 30 s | duplicate block |

**RF → IS** (`should_gate_to_is`, `send_full_aprs_to_is`), checks in order:
1. IGate and RF → IS on.
2. Port in `igate_ports`. An empty list means no port (intended; by default nothing is sent).
3. Not if `via` or the path holds TCPIP/TCPXX or a q construct (`qA` + letter, case sensitive,
   `is_q_construct`).
4. Not if TCPIP, TCPXX, NOGATE or RFONLY is in the path (with or without `*`).
5. Third party: inner path with one of these or a q construct → no. Otherwise the inner packet is unpacked and
   passed on with the **outer** path (`_unwrap_thirdparty`).
6. Rate limit `APRS_IGATE_RATE_LIMIT` = 30 per 60 s, see section 5.
7. Duplicate: same source, destination and info (path ignored) within `igate_dup_time` (`dupe_key`).
8. Not for format `query` or text starting with `?` (queries are already dropped when parsing).
9. Not for senders starting with WIDE, RELAY, TRACE, NOCALL or N0CALL.
10. Own packets are not excluded (check commented out).
11. Fallback-parser packets are never gated.
12. Directly heard packets are gated (`test_rf_to_is_direct_heard_gated`).

Output line: `SRC>DEST,path…,qAR,IGATECALL:info`. Path without TCPIP/TCPXX/NOGATE/RFONLY and without q
constructs; used digis keep `*`. The original destination stays. Unpacked third-party packets use `qAO`
instead of `qAR`.

**IS → RF** (`should_gate_to_rf`): locked by `APRS_IGATE_IS_TO_RF_ALLOWED = False`. Even with
`igate_is_to_rf = True` nothing is sent; a warning is logged (`_log_is_to_rf_lock`). The comment names a rework
in round A3. The code behind the lock is not active and has known gaps (section 8, D11); with the lock removed it
would still send nothing (`test_is_to_rf_sends_nothing_unlocked`).

### 3.4 APRS-IS client

Code `aprs_station.APRSmain`; connection class `aprs_is_override.APRS_IS` (derived from aprslib `IS`).

- Settings `aprs_ais` (`getNew_APRS_ais_cfg`): `ais_call`, `ais_pass`, `ais_host` (host/port pair; factory: no
  server, port 14580 - the sysop picks the server, C1), `ais_filter` (factory `m/50`, 50 km around the own
  position, C1; before R83 `r/0/0/99999`), `ais_active` (factory off), `ais_loc`, `ais_lat`, `ais_lon`. A stored
  configuration keeps its server and filter.
- Weather reports that came over APRS-IS are stored only up to `WX_IS_MAX_KM` (200 km) from the own position
  (`aprs_wx.wx_too_far`, C1); from radio all of them; without an own position (distance unknown) all of them.
- Login runs in the thread `ais_rx_task`, never at construction and never in the GUI thread. Without call,
  passcode or server: "Config Error", no attempt (`_login`).
- The login line is built by aprslib, not by PoPT: `user CALL pass <passcode> vers aprslib <version>`. PoPT
  therefore logs in with the library's name, not as PoPT (known deviation, not changed).
- The filter is not in the login line. After a successful login PoPT sends `#filter <ais_filter>` (aprslib
  `set_filter`).
- Login check (inside aprslib): the reply must contain the own call; with a passcode other than `-1` the status
  must be `verified`, else LoginError. With `-1` a read-only login is possible.
- Timeouts: TCP connect 5 s (`APRS_IS.CONNECT_TIMEOUT`; aprslib itself uses 15 s); banner, login reply and send
  5 s each (inside aprslib).
- Watchdog: 60 s without a received packet (`_parm_watchdog`) → close, new login 10 s later
  (`_watchdog_task`). During a running login only the timer is reset. Server comment lines (`#`, keepalive) do
  not reset it, because they never reach PoPT.
- Reconnect only via the watchdog; aprslib runs with `immortal=False`.
- Close: send an empty line (a single space), wake the socket with `shutdown`, close; no new login afterwards
  (`ais_close`, `_close_connection`).
- Connection events `ais_up`, `ais_lost`, `ais_login_fail`, `ais_connect_fail`, `ais_watchdog` are kept with
  time, at most `AIS_EVENTS_MAX` = 200, without server address. Logs
  mask the host (`mask_host`).
- Received packets get `port_id = 'I-NET'` and go to monitor, node table, messages, weather, telemetry and
  tracer (`callback`, `_aprs_process_rx`).
- `ais_tx` sends a line over the open connection; on error the connection counts as lost.

### 3.5 Built-in APRS server

Code `aprs_server.APRSServer`, `aprs_srv_filter.py`, `aprs_srv_sec.py`; integration
`aprs_station.srv_apply`, `_srv_feed`, `_srv_client_packet`. Stage 1 (PRIO 74) has no way out.

Configuration `aprs_srv` (`cfg/aprs_srv_cfg.getNew_APRS_srv_cfg`, imported by `default_config.py`; local only,
normalised by `normalize_aprs_srv_cfg`):

| Key | Default | Meaning |
|---|---|---|
| `on` | False | server off |
| `bind` | 127.0.0.1 | loopback only |
| `port` | 14580 | 1024–65535 |
| `allow` | `[]` | CIDR list, at most 32 entries |
| `public` | False | local confirmation for public reachability |
| `max_clients` | 4 | 1–16 |
| `feed_is` | False | also pass on the own APRS-IS reception |
| `secret` | '' | PBKDF2 hash of the server password, never clear text |

Start conditions (`check_config`): outside loopback only with a server password of at least `SECRET_MIN_LEN` =
12 characters. A public `allow` network, or an empty `allow` with a non-loopback bind, needs `public = True`.
A change of bind or allow list resets `public` (`cfg_from_form`). An unreadable `allow` entry stops the start
(`bad_allow`): a list of only unreadable entries would otherwise act as "no list", i.e. a wider reach
(SECURITY>APRS-9 SOLL-4). Private means RFC 1918, fc00::/7, link-local,
loopback; CGNAT and unreadable addresses count as public (`aprs_srv_sec.address_class`).

Connection and login (`_accept`, `_login`):
1. Before the first byte: address check (loopback always; with loopback bind only loopback; else allow list,
   or private, or `public`), then the security system (`sec.admit`). Refused → closed without a byte.
2. Limits: `max_clients`, `MAX_PER_IP` = 2, at most half of the places without login. Clients on this
   machine (127.0.0.1, ::1) have their own `LOOPBACK_MAX` = 4 places outside these limits, so outside clients
   cannot lock them out (SOLL-3).
3. Greeting `# PoPT aprs-srv`, with version only for non-public clients.
4. The first received bytes are checked for foreign protocols (`aprs_srv_sec.check_first`).
5. Lines before `user …` are ignored. Login `user CALL [pass X] [vers …] [filter …]`; call 1–9 alphanumeric,
   SSID at most 2 characters (`_valid_call`).
6. Outside loopback the server password is required. An APRS-IS passcode alone counts as failed login: reply
   `# logresp CALL unverified, server NAME`, then close
   (`test_passcode_alone_is_login_fail_outside_loopback`). Loopback may log in without password, **also when
   the server listens on a network address** (bind not loopback): every program on this machine can read.
   The password is checked (PBKDF2) only if it has `SECRET_MIN_LEN`–`SECRET_MAX_LEN` (12–128) characters, and
   at most `PBKDF2_BUDGET` = 6 times in `PBKDF2_WINDOW` = 10 s for all clients together; over the budget an
   outside client is closed without check and without counting a failed login (`counts['busy']`), loopback
   logs in without the password check (SECURITY>APRS-9 MUSS-1).
   Login brake (`aprs_srv_sec`): the own FailLock always counts and brakes, also with the security system on
   and for addresses on its protection list; IPv6 per /64. The security system counts only if
   `sec.is_active()` (master switch on); its wait is asked per address only (`login_wait_ip`), never per call.
7. `verified` = server password correct **or** passcode matches the call. Reply
   `# logresp CALL verified|unverified, server NAME`.
8. Server name = `ais_call`, else the first station call, else `POPT`; at most 9 characters (`_srv_name`).

Filters (`aprs_srv_filter.py`): `r/lat/lon/km`, `m/km` (around `ais_loc`), `p/`, `b/`, `o/`, `t/poimqstunw`,
`s/`, `d/`, `u/`, `g/`; a leading `-` excludes. Without a positive part: everything minus exclusions. Unknown
parts are ignored and reported (`# filter part ignored: …`). Wildcards only as prefix, no regex. Filter in the
login line or later by `#filter`; confirmation `# filter … active`. Not supported: e.g. `a/`, `e/`, `q/`, `f/`
(known deviation, not changed). Type `i` never matches (items are not decoded); announcements
and group bulletins have no type letter (`_FORMAT_TYPE`).

What clients receive (`_srv_feed`, `feed`, `_broadcast`):
- Packets heard on radio: header + `,qAR,SERVERNAME` (if no q construct yet).
- Own sent packets (not digipeated ones): header + `,qAC,SERVERNAME`.
- APRS-IS reception only with `feed_is`, unchanged.
- Packets of verified loopback/LAN clients go to the **other** clients, with `,qAC,SERVERNAME`
  (`_client_packet`).
- Keepalive every 20 s: `# PoPT aprs-srv <date> GMT`.

What the server never does: nothing from a client goes to RF or APRS-IS; no ack, no reply, no query answer, no
digi or IGate decision. Client packets are only shown in PoPT (port `SRV`). A message to an own call is stored
only with server password, never acked (`aprs_sms.srv_msg_rx`). The server does not touch beacons, digi or
IGate.

### 3.6 Receive-side feeds (user DB, network inventory)

Both feeds are called by `APRSmain` for every received packet (RF and APRS-IS), in the APRS RX path, never in
the Tk thread. Neither sends a packet.

- **User DB positions** (`aprs_userdb_feed.UserDbPositionFeed.offer`, N161, 110f206ad): writes locator,
  latitude, longitude and distance of a packet with a valid position into the user DB. Only for valid AX.25
  calls and only into an existing entry (`get_entry(call, add_new=False)`). Objects and items are left out. At
  most once per `THROTTLE_S` = 600 s per call; at most `CALLS_MAX` = 50000 calls remembered for the throttle.
  An empty type is set to `APRS-WX` or `APRS-TELEMETRIE` for weather or telemetry packets.
- **Network inventory** (`aprs_inventory.AprsInventoryFeed`, R41 S4, cdc06b170): collects sightings for the
  sources `ARF` (radio) and `AIS` (APRS-IS); the inventory pulls them with `take()`. Nothing is collected without
  a source switched on (`set_sources`). APRS-IS only with a limiting login filter (`is_filter_limited`), at most
  `AIS_DAY_MAX` = 10000 new calls per UTC day (config `ais_day_max`, never above it) and `AIS_TICK_MAX` = 2500
  sightings per take (`core/net_inventory/catalog_const.py`). The station alarm hook is called for radio only.

Helpers without traffic of their own: `aprs_msg_route.py` builds the route of a message (sender, digis, IGate,
APRS-IS, us; `message_route`, `route_graph`) for display; `aprs_wire.py` renames address keys of packets for the
S2 facade (`to_wire`, `from_wire`).

## 4. States

| Part | States | Key / code |
|---|---|---|
| Own message | `queued` → `sent` (n) → `ack` / `rej` / `timeout`; `resent` after user resend | `aprs_msg_store`, `aprs_sms._note_try` |
| APRS-IS client | off → login (thread) → up → lost / watchdog close → login after 10 s; closed (no new login) | `ais_active`, `ais_rx_task`, `_watchdog_task` |
| IGate IS → RF | locked (constant) | `APRS_IGATE_IS_TO_RF_ALLOWED` |
| Digi / IGate per port | active only for ports in the list | `digi_ports`, `igate_ports` |
| Server client | connected (no byte yet) → greeted → logged in (verified / unverified, public = read only) → closed | `aprs_server._accept`, `_login` |
| Server login brake | normal → locked 600 s after 5 failures in 600 s | `FAIL_COUNT`, `FAIL_WINDOW`, `FAIL_LOCK` |

Runtime store: tracer, messages and telemetry definitions every `APRS_RUNTIME_SYNC_INTERVAL` = 300 s; retention
run for node and IGate tables every `APRS_RUNTIME_PURGE_INTERVAL` = 3600 s.

Messages (C2, R83): own ones (from or to an own call, `get_stat_CFG_keys`) are kept `aprs_msg_keep_days_own`
(factory 365 days, at most `OWN_MSG_MAX` 5000), those of others `aprs_msg_keep_days` (factory 7 days, before R83
90) and at most `aprs_msg_max`; the count limit never drops an own message (`aprs_msg_store.prune_messages`).
Both in Settings > APRS > Retention; a stored value stays.

## 5. Errors, edge cases, limits

| Constant / key | Value | Meaning |
|---|---|---|
| `APRS_SW_ID` | APZPOP | destination of all own frames |
| `APRS_POS_BEACON_COMMENT_MAX` | 40 | characters of the beacon comment |
| `APRS_IGATE_RATE_LIMIT` | 30 | RF → IS per 60 s; effectively 31 (check `> 30` before append); excess dropped, not buffered; counted before the duplicate check (`_allow_tx`, `test_rf_to_is_rate_limit`) |
| `APRS_IGATE_IS_TO_RF_ALLOWED` | False | IS → RF locked |
| `APRS_FALLBACK_FORMATS` | igate, telemetry | fallback formats accepted on radio |
| `APRS_STATE_BEACON_RECOUNT` | 10 s | recount of active beacons for status |
| `APRS_RUNTIME_SYNC_INTERVAL` / `APRS_RUNTIME_PURGE_INTERVAL` | 300 s / 3600 s | runtime store / retention run |
| `aprs_node_keep_days` | 30 | days until unheard stations are dropped, 0 = never |
| `APRS_MAX_BUFFER` / `APRS_MAX_OBJ_TAB` | 5000 / 5000 | receive buffer / object table (`cfg/constant.py`) |
| IGate history | 100 | status lines per IGate |
| `_parm_watchdog` | 60 s | APRS-IS watchdog; restart 10 s after close |
| `APRS_IS.CONNECT_TIMEOUT` | 5 s | APRS-IS TCP connect |
| `AIS_EVENTS_MAX` | 200 | connection events |
| `digi_dup_time` / `igate_dup_time` | 30 s | duplicate blocks |
| digi / IGate monitor buffer | 10 000 | entries |
| `DECISION_MAX_PACKETS` / `DECISION_PER_PACKET` | 3000 / 4 | decision log |
| `RETRY_FIRST_DEFAULT` / `RETRY_CAP_DEFAULT` / `RETRY_MAX_DEFAULT` | 30 s / 480 s / 6 | message retries |
| `MSG_PATH_DEFAULT` / `MSG_PATH_MAX_HOPS` | WIDE1-1,WIDE2-1 / 8 | default path of messages and acks |
| message line length | 67 | characters per message |
| message counter | modulo 99999 | numbers 0 … 99998 |
| `_DUP_WINDOW_NUMBERED` / `_DUP_WINDOW_OTHER` | 7200 s / 1800 s | receive duplicates with / without number |
| `_REPLY_ACK_PEERS_MAX` | 500 | remembered reply-ack peers |
| `MSG_KEEP_DAYS_DEFAULT` / `MSG_MAX_DEFAULT` / `BLN_KEEP_DAYS_DEFAULT` | 90 d / 5000 / 7 d | message and bulletin store, 0 = no limit; cleanup every 600 s |
| `MAX_REPORTS_DEFAULT` / `MAX_STATIONS_DEFAULT` | 500 / 300 | telemetry, memory only (ranges 10–5000 / 10–2000); definitions 2 × stations |
| `WX_KEEP_DAYS_DEFAULT` | 365 d | weather data, 0 = never |
| Server `MAX_CLIENTS` / `max_clients` | 16 / 4 | – |
| `MAX_PER_IP` | 2 | connections per address |
| `LOOPBACK_MAX` | 4 | own places of clients on this machine |
| `PBKDF2_BUDGET` / `PBKDF2_WINDOW` | 6 / 10 s | password checks of all clients together |
| `LOGIN_TIMEOUT_LOCAL` / `LOGIN_TIMEOUT_PUBLIC` | 15 s / 10 s | time to login |
| `IDLE_TIMEOUT` / `STALL_TIMEOUT` | 1800 s / 60 s | no traffic / client does not read |
| `KEEPALIVE` | 20 s | comment line to clients |
| `RX_LINES_PER_SEC` | 10 | lines per client and second, rest dropped |
| `LINE_MAX` / `INBUF_MAX` | 510 / 4096 bytes | line / input buffer; overflow closes |
| `OUT_LINES_MAX` / `OUT_BYTES_MAX` | 256 / 64 KiB | output buffer per client, oldest lines dropped |
| `FEED_QUEUE_MAX` | 5000 | queue to the server thread |
| `SECRET_MIN_LEN` / `DEFAULT_PORT` | 12 / 14580 | server password / server port |
| filter `MAX_LEN` / `MAX_PARTS` / `MAX_ARGS` | 512 / 32 / 9 | filter limits; distance up to 20 100 km |
| `FAIL_COUNT` / `FAIL_WINDOW` / `FAIL_LOCK` | 5 / 600 s / 600 s | login brake |
| `LOCAL_BRAKE_SEC` | 600 s | own brake when the security system fails |

Edge cases:
- Invalid UTF-8 on radio: frame dropped, parser error counted.
- APRS-IS line error on send: connection counts as lost; watchdog reconnects.
- Sparse filter with little traffic: the watchdog may close a healthy connection every 60 s (open, DEV-APRS
  checks).
- Security system of the server fails with an error: refuse (fail closed; `aprs_srv_sec._sec`, `_call`).

## 6. Security

- **APRS-IS passcode.** A 15-bit value derived from the base call (`aprslib.passcode`). PoPT never shows or logs
  the expected value. `passcode_matches(call, code)` answers only true/false; invalid input, negative values and
  `-1` give false (`aprs_passcode.py`). Used (a) in the setup wizard as a hint when the passcode does not fit
  the call (`core/wizard/aprs_wizard.passcode_fits`; form check digits or `-1`: `check_passcode`) and (b) in
  the built-in server for `verified`. For its own APRS-IS login PoPT sends `ais_pass` unchanged; the server
  decides.
- **Read-only APRS-IS login (`-1`).** The IGate does not check this and still sends RF → IS lines, which the
  server drops (known deviation, not changed).
- **Logs** mask the APRS-IS host; connection events store no server address.
- **Built-in server:**
  - off by default, bind 127.0.0.1;
  - outside loopback only with a server password (stored as PBKDF2 hash) and, for public networks, an explicit
    local confirmation `public`, reset on any bind/allow change;
  - address check and security system before the first byte; probe check of the first bytes;
  - login brake 5 failures / 600 s → 600 s lock; fail closed if the security system fails;
  - public clients may only read and set the filter; packets of public or unverified clients are dropped;
  - packets whose base call does not match the login, that already carry a q construct or contain the server
    name are dropped;
  - a notice is shown while the server is reachable from public networks (`public_notice`);
  - nothing from clients reaches RF or APRS-IS; no acks.
- **Filters** are parsed with fixed limits (length, parts, values, distance) and prefix wildcards only; no
  regular expressions.
- Radio side: no authentication (amateur radio, clear text).

## 7. Versions

| Item | Value | Notes |
|---|---|---|
| TOCALL | `APZPOP` | experimental range; constant has a TODO; an official identifier is a pending user decision |
| Decoder library | `aprslib~=0.7.2` | PoPT fallback parser derived from it |
| Reply-acks | supported | the APRS 1.1 addition; factory on (`aprs_msg_reply_ack`) |
| Built-in server | stage 1 (PRIO 74) | read only, `feature/aprs-gui` |
| PoPT version | VER 2.127.55 | code base of this document |

No version is sent on the wire, except the aprslib name in the APRS-IS login line and the PoPT version in the
server greeting (non-public clients only).

## 8. Compatibility, tested peers and deviations

### 8.1 Tested peers

Based only on the tests in the repo; the tests were not run for this document.

| Peer | Kind | Result |
|---|---|---|
| fakes (`tests/aprs_fakes.py`: `FakePort`, `FakeHandler`, `FakeIS`, `FakeDB`, `CfgStore`) | unit tests | digi and IGate output byte-exact, fallback parser, duplicates, paths, messages, bulletins, telemetry, weather, passcode, reinit, factory defaults, status |
| fake APRS-IS server on 127.0.0.1, ports 10093+ | `test_aprs_is_login_thread.py` (`FakeISServer`), `test_aprs_is_close.py` (`SilentServer`) | login in thread, errors, watchdog restart, close during login, short connect time, close wakes the receive thread |
| built-in server against local sockets, 127.0.0.1, ports 10093+; socket pairs with faked address; security stub | `test_aprs_server.py` (`TestServerSockets`, `TestLoginRules`, `SecStub`) | filters, address classes, config, login rules, read-only public clients, qAC exchange in the LAN, probe and per-address limit, fail closed, public notice |
| radio with a real TNC or real digis | – | **not tested** |
| real APRS-IS server | – | **not tested** |
| Xastir, YAAC, APRSIS32 at the built-in server | – | **not tested** (named only as target group in the module header and changelog) |

### 8.2 Deviations from APRS Protocol Reference 1.0.1 / APRS-IS docs

Part of these is fixed on purpose by `tests/test_aprs_send_lock.py` (R1–R5) and planned to change in later rounds
(A2 digi, A3 IGate, A8 messages).

| No. | Area | Deviation | Status |
|---|---|---|---|
| D1 | digi | destination replaced by `APZPOP` (R1). For Mic-E the destination holds the latitude, so such packets got broken | fixed in R58 (N162, user decision 25.12.): destination and info of foreign frames unchanged, `APZPOP` only on own packets; a frame without a valid destination is not repeated |
| D2 | digi | duplicate key was the whole raw packet with its path (R2) | fixed (e12976082, fd81fc6c8): key is port, source, destination and info, path ignored (`APRSDigiPeater.dupe_key`, 3.2 rule 5) |
| D3 | digi | unused explicit digi is skipped, a later WIDE is served (R3) | code |
| D4 | digi | no hop limit for WIDEn-N; fill-in mode also serves WIDE2+ by default (R4) | code |
| D5 | digi | own call as unused path entry counts as loop, no digipeat | code |
| D6 | digi | at N = 1 the WIDE element is removed instead of kept as used | which form peers expect: (known deviation, not changed) |
| D7 | digi | with `digi_fillin = False` an unused WIDE1-1 stays and a later WIDE2-N is served; own call lands behind the unused WIDE1-1 | (known deviation, not changed) |
| D8 | digi, IGate | empty port list = no port | intended (decided 2026-12-22); by default nothing is sent |
| D9 | IGate | rate limit passes 31 instead of 30 per minute, counts duplicates, drops excess | code |
| D10 | IGate | unpacked third party goes to IS with `qAO` and the outer path | against the q construct rules: (known deviation, not changed) |
| D11 | IGate | IS → RF (locked): no third-party wrapping, format name `position` never delivered by aprslib, missing `raw_message_text` – nothing would be sent (R5) | code, locked; note (R57, Testwache A1): IS → RF also goes through `send_APRS_as_UI` with `digi=True`; since N162 (4) such a frame keeps its original destination instead of `APZPOP` – decide with D11 when the lock is lifted. |
| D12 | APRS-IS | login with `vers aprslib …` instead of PoPT | (known deviation, not changed) |
| D13 | APRS-IS | RF → IS also with passcode `-1` | (known deviation, not changed) |
| D14 | messages | reply-ack form uses up to five-digit decimal numbers (`{NNNNN}MM`); the APRS 1.1 addition has two-character numbers there | (known deviation, not changed) |
| D15 | messages | an incoming message resets the try counter; number of tries not strictly limited | (known deviation, not changed) |
| D16 | messages | no `rej`; no answers to queries (`?APRS?`, `?IGATE?`, directed queries) | code |
| D17 | decoding | items, raw weather, raw GPS, Maidenhead beacons and queries dropped on radio; station capabilities only as `<IGATE,` | code |
| D18 | decoding | every UI frame parsed as APRS, no PID check | (known deviation, not changed) |
| D19 | beacon | comment cut to 40 characters; `!`/`=` chosen by CLI type, not by real message capability | (known deviation, not changed) |
| D20 | APRS-IS | watchdog reset only by packets, not by server keepalives | (known deviation, not changed) |
| D21 | server | own sent packets with `qAC`, heard ones with `qAR` + server name | fit to q rules of a local server: (known deviation, not changed) |
| D22 | server | only a subset of APRS-IS filters (3.5) | (known deviation, not changed) |
| D23 | server | own form of greeting and keepalive (`# PoPT aprs-srv …`) | whether clients expect a certain form: (known deviation, not changed) |

## 9. Examples

All calls, positions and addresses are invented. `<passcode>` stands for a passcode.

Beacon of MD1ABC (CLI type Sysop → `=`), `be_via` empty, `be_wide = 1`:

```
MD1ABC>APZPOP,WIDE1-1:=5130.00N/00730.00E-PoPT station
```

Message with number, and the ack of the peer:

```
MD1ABC>APZPOP,WIDE1-1,WIDE2-1::MD2DEF   :Hello{42
MD2DEF>APZPOP,WIDE1-1,WIDE2-1::MD1ABC   :ack42
```

Reply-ack: the peer uses `{MM}AA`; PoPT acks literally and carries the peer's number in its next message:

```
MD2DEF>APXXXX,WIDE1-1::MD1ABC   :Hi{AB}42
MD1ABC>APZPOP,WIDE1-1,WIDE2-1::MD2DEF   :ackAB}42
MD1ABC>APZPOP,WIDE1-1,WIDE2-1::MD2DEF   :Next{43}AB
```

Digipeat by MD9DIG (WIDE2-2, destination kept since R58, N162):

```
in : MD1AAA>APDR16,WIDE2-2:!5130.00N/00730.00E-
out: MD1AAA>APDR16,MD9DIG*,WIDE2-1:!5130.00N/00730.00E-
```

RF → IS line of IGate MD9DIG (from the test):

```
MD1AAA>APDR16,MD3CCC*,WIDE2-1,qAR,MD9DIG:…
```

APRS-IS client login (factory filter; server 192.0.2.10:14580 as example):

```
-> user MD1ABC pass <passcode> vers aprslib <version>
<- # logresp MD1ABC verified, server …
-> #filter r/0/0/99999
```

Built-in server, local client on 127.0.0.1, port 14580:

```
<- # PoPT aprs-srv <version>
-> user MD2DEF pass <passcode> vers someclient 1.0 filter r/51.5/7.5/50
<- # logresp MD2DEF verified, server MD1ABC
<- # filter r/51.5/7.5/50 active
<- MD3GHI>APZPOP,WIDE1-1,qAR,MD1ABC:!5130.00N/00730.00E-
<- # PoPT aprs-srv <date> GMT
```

LAN client at 198.51.100.20 with an APRS-IS passcode but no server password: reply
`# logresp MD2DEF unverified, server MD1ABC`, then the connection is closed and counted as failed login.

## 10. References

- APRS Protocol Reference 1.0.1 (by name only; nothing copied); APRS 1.1 reply-ack addition; APRS-IS
  documentation on login, filters and q constructs (by name only).
- `doc/protokolle/aprs_tracer.md` – PoPT tracer.
- Code: see header table; receive path `ax25Port._rx_UI_handler` → `aprs_station.aprs_ax25frame_rx` →
  `_aprs_process_rx`; sending `aprs_station.send_APRS_as_UI`, `_send_APRS_as_AIS`, `ais_tx`.
- Tests: see header table and section 8.1.
- Source of content: DEV-APRS, input of 2026-12-22 (APRS>DOKU-5).
