# Link probe: link type L-, quiet measurement, status line and link request

| | |
|---|---|
| Status | PRIO 112 (user decision N205, Security review of sketch version 3); core built on `feature/core-prio112-linkprobe`, GUI open |
| Version | protocol version `1` (field after the keyword) – document 2026-12-27 |
| Owner | DEV-Core |
| Code | `core/link_probe.py` (receiver: known measurers, requests, ACK), `core/routing/local_measure.py` (measurer L-), `core/routing/constants.py` (`LOCAL_P`, code `L-`), `ax25/ax25_l3/ax25Connection.py` (hold of the C-text, first input line), `cli/cli_main/cliMain.py` (ident flag `L`), `core/link_probe_ui_port.py` (facade) |
| Layer | AX.25 L2 connect (SABM/UA/DISC) plus text lines in I frames (PID 0xF0) |
| Tests | `tests/test_linkprobe_proto_p112.py` (lines), `tests/test_linkprobe_measurer_p112.py` (L-), `tests/test_linkprobe_receiver_p112.py` (receiver, requests, file; layer 2 in the two-station simulation), `tests/test_linkprobe_facade_p112.py`, `tests/test_linkprobe_rxgate_p112.py` (3.5); independent tests by DEV-Testwache |

## Kurzfassung (Deutsch)

Ein Node misst einen lokalen Partner mit L+ alle MESSTIME per SABM, UA und DISC (TNN-Verfahren, TestSSID).
Die Gegenstation schickt bei jedem dieser Connects ihren C-Text, obwohl niemand ihn liest.

- **Empfänger (PoPT):** Ein Absender, der mit genau diesem Call+SSID als „bekannter Messender“ eingetragen ist,
  bekommt beim UA keinen C-Text. Sendet er gleich DISC (L+ oder TNN), bleibt die Station still.
  Schickt er eine Datenprobe, antwortet sie mit einer ACK-Zeile. Bekannte Messende bekommen darin eine
  kurze Statuszeile. Jeder andere Connect läuft wie heute.
- **Messender:** Neuer Linktyp **L-** („leise mit Datenprobe“). Nach dem UA horcht er kurz. Bleibt die
  Gegenseite still, schickt er die Probe und misst die Datenrunde. Kommt dagegen ein C-Text, wertet er wie L+.
  Trägt der Text die PoPT-Kennung mit dem Flag `L`, schickt er höchstens einmal am Tag eine Aufforderung,
  ihn als bekannten Messenden einzutragen.
- **Gegenseite:** Die Aufforderung landet in einer Liste offener Anfragen. Annehmen, Ablehnen oder Sperren
  kann nur der Sysop oder ein Fern-admin, nie die Station selbst.
- **Bleibt unverändert:** TNN als Messender und als Empfänger.

## 1. Purpose

- No C-text, prompt or QSO window entry for the measurement connects of a known neighbour.
- A measurement that shows that data (not only the link setup) gets through, with its own round trip time.
- A short, harmless status line from the measured station to the measuring one: software, uptime, ports, what it
  hears from the measuring station.
- A way to get onto a new partner's list without a phone call: a request the partner's sysop accepts with
  one click.
- Nothing changes for TNN, for other software and for stations that do not use it.

PoPT-own: everything in this document. The measurement itself (SABM with the TestSSID, RTT from SABM to UA, DM
counts as reachable, no answer = quality 0) is the TNN L+ procedure, described in `core/routing/local_measure.py`.

## 2. Frame format

All lines are ASCII, end with CR (`\r`), travel in I frames with PID 0xF0 and are matched against the whole line
(full match, no prefix match, no extra fields). `CALL` is a callsign that `fnc.ax25_fnc.validate_ax25Call`
accepts, `CALLSSID` is `CALL` or `CALL-n` (n = 1..15), written in upper case.

### 2.1 Probe (measurer → receiver)

```
probe  = "//POPT-LP 1 " nonce CR
nonce  = 8HEXDIG                         ; lower case, new random value per probe (secrets.token_hex(4))
```

### 2.2 Acknowledgement (receiver → measurer)

```
ack    = "//POPT-LP-ACK 1 " nonce [ " " status ] CR
status = field *( " " field )            ; at most 160 bytes for the whole line including CR
field  = "sw=" swver / "up=" 1*5DIGIT / "ports=" 1*2DIGIT "/" 1*2DIGIT
       / "lq=" 1*5DIGIT / "rx=" 1*9DIGIT / "rej=" 1*9DIGIT
swver  = "PoPT/" 1*12(DIGIT / ".")
```

| Field | Meaning (receiver's view) |
|---|---|
| `sw` | software and PoPT version (`VER`) |
| `up` | uptime in whole hours (0..99999) |
| `ports` | running ports / configured ports |
| `lq` | NET/ROM quality value (transport time, lower is better) the receiver's routing has for the measurer's call; left out without routing or without a route |
| `rx` | frames the receiver heard from the measurer's call on this port (MH packet counter, since MH start) |
| `rej` | REJ frames among them (MH REJ counter) |

Not sent, ever: callsigns of third parties, number or names of users, IP addresses, host names, TCP/UDP ports,
configuration values, anything about passwords or rights. The measurer can compute rates from the difference of
`rx` / `rej` between two probes.

A reader ignores unknown fields (later versions may add some), drops a field whose value is out of range and
drops the whole line if it is longer than 160 bytes or does not match `ack`.

### 2.3 Link request (measurer → receiver)

```
req    = "//POPT-LP-REQ 1 call=" CALL " test=" CALLSSID " typ=L- mess=" mess CR
mess   = 2*4DIGIT                        ; MESSTIME of the measurer in s, 60..3600
```

`call` is the measurer's node call without SSID, `test` the exact source address of this connect (node call with
TestSSID). The receiver checks both against the connection (5.3).

### 2.4 Ident flag `L`

The PoPT station identification (`cli_station_ident_login.md` 2.1) gets one more flag letter: `L` = "this
station understands `//POPT-LP-REQ`". It is sent only by the SW-IDs `PoPT` and `PoPTNode`, after `C` and before
`?` (`{PoPT-2.127.92-4DCL?}`). Flags are read as a set, so older readers ignore it.
The flag only decides whether the measurer *sends* a request line (no line ever goes to TNN or foreign software).
It never creates trust on either side.

## 3. Procedures

### 3.1 Receiver: incoming connect

"Incoming connection" in this document means one thing only: an incoming AX.25 L2 connection on an own port with
AX.25 L2 (port types KISSSER, KISSTCP, 6PACK, AX25KERNEL, AGWPE-TCP, AXIP). Never a NET/ROM L4 circuit, a local
link, a routing link, Telnet, the web or remote terminal, converse, a pipe, an app binding, the in-memory INTERN
port pair or the TNC emulator: there the "source" is not the L2 source address, and probe and request lines go to
the CLI unchanged (SECURITY>CORE-118 SOLL 1).

1. The port's call block list and the security call patterns are checked first, as for every connect
   (`AX25Port._block_match`): a blocked call never reaches this procedure. `link_probe` checks the exact block list
   once more, and also its own block list of link requests (3.4), before it looks at the known measurers: a
   blocked call is treated as unknown, even when it is a known measurer (no hold, no ACK, no status).
2. UA is sent as always. `AX25Conn.start_cli` asks for the hold time (`_ctext_hold_s`):
   the maximum of the routing engine's value (U-6) and `link_probe.hold(conn)`.
3. `link_probe.hold(conn)` > 0 only if the source address (call **and** SSID, exactly) and the port of the
   connection are in the list of known measurers and the connect is incoming. The value is the port's C-text hold
   time (`ctext_hold_default`: IP 3 s, radio up to 1200 Bd 15 s, faster radio 6 s).
4. While held:
   - **DISC** (L+, TNN): no C-text, no prompt, no QSO window text; one debug log line.
   - **First input line is a valid probe** (2.1): the receiver sends `ack` (with status if 3.3 allows it, else
     without). The connection stays quiet: no C-text, no CLI, no prompt, further input is dropped. If the measurer
     does not disconnect within 60 s, the receiver disconnects.
   - **Any other input** (a person using that SSID): C-text now, then the input goes to the CLI (as U-6 today).
   - **Nothing** until the hold time is over: C-text, then the CLI as today.

### 3.2 Measurer: link type L-

L- is a local link like L+ (no routing protocol, measured, secured route, own call with TestSSID).

1. Every MESSTIME (as L+): SABM from `<node call>-<TestSSID>` to the link's call. UA or DM = reachable.
   `RTT_L2` = time from SABM to UA (10 ms ticks, as L+).
2. After the UA the measurer listens for `T_listen` = 1 s on IP ports, 3 s on radio ports, and collects at most
   1024 bytes of text.
3. **Text arrives** (C-text of a station that does not hold it):
   - result as L+ with `RTT_L2`, probe state `text`;
   - if one line of the text is a PoPT ident (`{PoPT-…-…}` or `{PoPTNode-…-…}`) whose flags contain `L`,
     and no request went to this link in the last 24 h: send `req` (2.3), probe state `requested`;
   - DISC.
4. **Silence**: send `probe` with a new nonce, start `T_ack` = min(60 s, 2 × RTT_L2 + 10 s).
   - `ack` with the same nonce arrives: `RTT_DATA` = probe sent → ack received. Probe state `ok`, the status
     fields are kept at the peer (memory only). DISC.
   - Text that is not a valid `ack` (the peer's C-text came late, a foreign station): probe state `foreign`;
     from now on this link only listens and never sends a probe again until PoPT restarts or the link's type changes
     (runtime state, not saved).
     Result as unconfirmed (below). DISC.
   - `T_ack` runs out, or `ack` with a wrong nonce: probe state `noack`, result as unconfirmed. DISC.
5. **Result**:
   - **Confirmed** (`ok`) or **text**: as L+. The link's quality is the smoothed `RTT_L2`, the route
     is set, and the link is up.
   - **Unconfirmed** (`noack`, `foreign`): reachable, but the link quality is halved. In PoPT the quality
     is a transport time, so the route value is doubled, kept below HORIZON. Error text "data not acknowledged".
   - **No UA**: as L+, quality 0 and the link is down.

`RTT_L2` stays the measured value for the quality so that L- and L+ compare. `RTT_DATA` is shown, not used for
the quality.

### 3.3 Status in the ACK

The ACK always carries the nonce. The status fields are added only if

- the source address (exact call+SSID) and port are a known measurer (Security S1), and
- the status switch is on (default on, user N205 c), and
- this measurer got no status in the last 60 s.

### 3.4 Request on the receiver

See 5.3 for the conditions. A valid request is stored as an open request (call+SSID from the connection, port,
reverse digi path of the connection, time, `mess`). The sysop sees it in the NET/ROM GUI ("Requests (n)") and in
the system log.

- **Accept**: the source address and port become a known measurer. That only makes the measurement connects of
  this exact address quiet and lets them get the status. It opens no NET/ROM neighbourhood and gives no rights.
  The GUI can offer, as a separate step, to add a counter link of type L- (default off, MESSTIME shown). That
  step is the existing routing link command (`routing.link_put`, local only).
- **Reject**: the request is removed; a new request from that call can come after 24 h.
- **Block** (only an open request, like accept and reject): the request is removed and the base call cannot send
  requests for 90 days; its further requests are
  dropped without a log line per frame (only a throttled one).
- Nothing is ever accepted or blocked automatically.

### 3.5 Measuring only after reception (L+ and L-)

A PoPT option of an L+ or L- link (user addition to PRIO 112; coordination decision): the next test connect
comes only after a frame of the peer was heard. Nothing new goes on the air; the TNN syntax (`LINKS`, TNB) is
unchanged, the option lives only in PoPT's link config.

- Fields of the link: `rx_gate` `''` (off, factory) / `'ui'` (only UI frames: beacons, NODES, ID) / `'any'`
  (every frame, also one of another connection); `rx_timeout_min` 10..1440, default 60. Other link types
  never keep `rx_gate` (normalised to `''`). The link dialog: one check box (sets `'ui'`), a choice ui / any,
  the time-out. Set through `routing.link_put` (admin, local only), strict: `rx_gate` exactly one of the three
  values, `rx_timeout_min` an int in range.
- What counts: a received frame (never an own one, never a port group copy) whose source has the **base call** of
  the link with any SSID (link `MD2XYZ-15`, beacon from `MD2XYZ`), on the link's port (or the port group's
  primary port), and on the link's path: with digis exactly over those digis in reverse order, all repeated; without
  digis heard directly (no digi with the H bit). A frame over a foreign digi says nothing about our path.
- Pace: MESSTIME stays the least distance. When the link is due, it measures only if a frame counted after the
  start of the previous measurement, else it waits; the next such frame starts the measurement at the next tick
  (one second). At most one measurement per MESSTIME. After a start of PoPT the first measurement also waits for
  a frame. L- after the test connect is unchanged (3.2).
- No frame: the last measured quality stays. After `rx_timeout_min` minutes without a frame that counts (counted
  from the last such frame, or from the start of the wait) quality 0, route 0, link state down, `last_error`
  `nothing heard` (as `no answer`). The next frame brings the next measurement and a value again; a successful
  measurement clears the error.
- Peer snapshot: `rx_gate`, `rx_timeout_min`, `heard_t` (time of the last frame that counts), `rx_waiting` (due,
  but nothing heard).
- Receive path: `AX25Port._mh_input` (received, not a copy) calls `RoutingEngine.heard_peer(port_ids, frame_conf)`
  only when `rx_gate_index` is not empty: one dict lookup per frame, a time stamp, no queue, no log per frame.
  The index (base call, port) -> links is rebuilt by the measurer every second. An error in the hook is one
  throttled log line and never stops the frame.
- Security: a forged beacon with the peer's call can only start the measurement that would come without the option
  anyway (at most one per MESSTIME, no amplification). Suppressing it needs jamming, which already stops the
  measurement itself. The hook holds no frame contents and nothing about third parties; the index is bounded by
  the number of links.

## 4. States

Receiver, per incoming connection: `none` → (known measurer) `held` → `probe_answered` | `cli` (C-text sent) |
ended (DISC). Every connection: `req_window` open from the UA until the first input line or the end of the hold
time (5.3).

Measurer, per L- link (runtime, not saved): `probe_state` = `''` (not yet) | `ok` | `text` | `requested` |
`noack` | `foreign`; `last_rtt` (RTT_L2), `last_rtt_data`, `probe_info` (status fields + time),
`req_sent` (time of the last request).

Receiver store (`data/link_probe.json`, git-ignored, written atomically as UTF-8, read with a size limit):
`known` (call+SSID, port, since, by), `requests` (call+SSID, port, digis, time, mess), `blocked` (call → until),
`status_on`.

## 5. Errors, edge cases, limits

### 5.1 Rates (receiver)

- Per source address: at most 1 status ACK per 60 s; up to 10 probes a minute get an ACK without status.
  More than 10 probes a minute from one address get no ACK: the connection behaves like a normal connect
  (C-text after the hold time).
- Per port, over all sources: at most 30 ACKs a minute; above that the same as before.
- Hitting a limit never blocks anybody automatically. It only throttles, with one throttled log line.

### 5.2 Measurer

- At most one request per link every 24 h, kept in memory: after a restart at most one more.
- Text is collected only up to 1024 bytes; the ident is looked for only in whole lines.
- A link of type L- to TNN or foreign software works like L+ and costs only `T_listen` more link time.

### 5.3 Request line (Security MUSS F1)

A line is taken as a request only if all of these hold:

1. It is the **first input line** of the incoming connection.
2. It comes **within the hold time of the port**, counted from the UA (3.1 step 3: IP 3 s, slow radio 15 s,
   fast radio 6 s).
3. It is checked **before the CLI parser** and fully matches `req` (2.3).
4. `call=` is the base call of the source address and `test=` is exactly the source address.
5. The source is not blocked, no request from it is open, and no request from it was rejected in the last 24 h.

If any point fails, the line goes **unchanged to the CLI** (unknown command there) and never takes a second way
into the parser. Only a line that fully matches `req` but fails a check of point 4 or 5 is dropped, with a
throttled log line and no entry. A connection whose first line was a request gets nothing back and its CLI
goes on as before (the C-text was already sent).

### 5.4 Store limits

- At most 20 open requests. A full list **drops new requests**; old ones stay until the sysop decides or they
  expire after 7 days.
- At most 5 new requests an hour over all sources; more are dropped (throttled log line).
- At most one open request per source call; a repeated request only renews its time.
- At most 100 known measurers, at most 200 blocked calls.
- A file larger than 256 KiB or one that does not parse is not loaded (error log line, empty lists; the file is
  kept as `.bad`).

## 6. Security

- Nothing is encrypted; everything can be read on the radio. There is no authentication: a station that fakes
  a known measurer's call+SSID can make the receiver quiet towards it and read the status line. That is why the
  status line holds only harmless values about the receiver and about the measurer itself, and nothing about
  third parties.
- The ident flag `L` never creates trust; it only decides whether a request is sent.
- Accept, reject, block, add and delete known measurers: role `admin`, also over the net, without `remote_system`
  and without step-up (SECURITY>CORE-118); every change audited (service `routing`, detail call, port, `by` = the
  client's origin and account):
  - `linkprobe_request_in` (throttled), `linkprobe_request_accept`, `linkprobe_request_reject`,
    `linkprobe_request_block`;
  - `linkprobe_known_add`, `linkprobe_known_del`, `linkprobe_unblock`, `linkprobe_status_set`.
- A counter link is a routing link: it goes through `routing.link_put` (admin, local only).
- The request line can never reach the CLI parser as anything but the unchanged line of 5.3.

## 7. Versions and backward compatibility

- Protocol version `1` in every line; a receiver ignores lines of another version (they go to the CLI).
- **Old PoPT as receiver:** it has no `L` flag, so it gets no request. It always sends its C-text, so it
  gets no probe either. L- then works like L+.
- **New PoPT, partner not known:** C-text as today, and the first line may be a request.
- The config type `L-` is new: an older PoPT reading such a config takes it as an unknown type. Links take
  `N` and local entries take `L`, which is the normalising rule of `core/routing/config.py`.
- PoPT has no export to the TNN start file format. If one comes, it writes L- as `L+`, because TNN has no L-.
  The TNB import (`core/routing/tnb_import.py`) accepts `L-`, because it uses the same type list.

## 8. Compatibility with FBB, TNN and BPQ

- TNN as measurer (L+): unchanged. TNN sends DISC right after the UA; a PoPT receiver that knows TNN's test
  address stays quiet.
- TNN as receiver: TNN sends its C-text, has no `{PoPT…}` ident, gets neither probe nor request.
- FBB, BPQ, other mailboxes and nodes: same as TNN as receiver.
- The type letters: `L-` is distinct from `N-` (first letter) and from the options (`P` for proxy, which PoPT
  refuses, and the INFO= tail): `LINKS + L- 3 ALIAS:CALL`.

## 9. Examples

Known measurer on the receiver `MD2XYZ`: `MD1ABC-15`, port 1.

```
MD1ABC-15 > MD2XYZ  SABM
MD2XYZ > MD1ABC-15  UA                                  (C-text held)
MD1ABC-15 > MD2XYZ  I  //POPT-LP 1 3fa9c1d2
MD2XYZ > MD1ABC-15  I  //POPT-LP-ACK 1 3fa9c1d2 sw=PoPT/2.127.92 up=17 ports=2/3 rx=412 rej=3
MD1ABC-15 > MD2XYZ  DISC
MD2XYZ > MD1ABC-15  UA
```

Receiver does not know the measurer:

```
MD1ABC-15 > MD2XYZ  SABM
MD2XYZ > MD1ABC-15  UA
MD2XYZ > MD1ABC-15  I  {PoPT-2.127.92-4L?}\r<C-text>
MD1ABC-15 > MD2XYZ  I  //POPT-LP-REQ 1 call=MD1ABC test=MD1ABC-15 typ=L- mess=180
MD1ABC-15 > MD2XYZ  DISC
```

TNN as receiver: `UA`, its C-text without `{PoPT…}`, then `DISC`. No probe and no request are sent.

## 10. References

- TNN manual (L)INKS type L+, (P)ARMS 10 TestSSID; `core/routing/local_measure.py`.
- `cli_station_ident_login.md` (ident flags), `netrom_popt_deviations.md`, U-6 C-text hold (`core/routing/engine.py`
  `ctext_hold`).
- User decision N205 a–d, Security review of the PRIO 112 sketch version 3 (S1–S5, F1, SOLL).

### 10.1 Entry points (for tests)

Lines (`core/link_probe_proto.py`, pure functions):

| Function | Returns |
|---|---|
| `new_nonce()` | 8 lower case hex digits |
| `probe_line(nonce)` / `parse_probe(data)` | bytes / the nonce, `''` if `data` is no probe |
| `ack_line(nonce, status=None)` / `parse_ack(data, nonce)` | bytes (only fields `parse_ack` takes, `ports` also as a tuple, that fit 160 bytes) / dict of the known, valid fields (`ports` as a tuple), `None` if no ACK with this nonce |
| `req_line(call, test, mess)` / `parse_req(data)` | bytes / `(call, test, mess)`, `None` if no request |
| `ident_knows_req(text)` | True if one whole line is `{PoPT-…-flags}` or `{PoPTNode-…-flags}` with `L` |
| `call_ok(call)` | CALL or CALL-n (1..15), base call by `validate_ax25Call` |

`data` may be str or bytes, with or without CR / LF / CRLF at the end.

Receiver (`core/link_probe.py`, class `LinkProbe(path='', clock=time.time)`; `path=''` keeps everything in memory;
`get_link_probe()` / `set_link_probe(obj)` is the process' one store, `data/link_probe.json`):

- `hold(conn) -> float`: hold time of the port for a known measurer, else 0.
- `first_line(conn, data) -> str`: `'probe'` (ACK sent with `conn.send_data(line, gui_echo=False)`), `'req'` (a request
  line, stored or dropped: not to the CLI), `''` (not ours: to the CLI unchanged).
- `known()`, `requests()`, `blocked()`, `status_on()`; `known_add(call, port_id, by)`, `known_del(call, port_id, by)`,
  `request_accept(call, port_id, by) -> dict | None`, `request_reject(call, port_id, by) -> bool`,
  `request_block(call, port_id, by, need_request=False) -> bool`, `unblock(call, by)`, `status_set(on, by)`.
- `status_fields(conn) -> dict`: the status of 2.2 from `conn._popt_handler` (`get_stat_timer`, `get_all_ports`,
  `get_routing_engine`, `get_mh`).
- Limits as module constants: `KNOWN_MAX`, `REQ_MAX`, `REQ_PER_HOUR`, `REQ_TTL_S`, `REJECT_WAIT_S`, `BLOCK_S`,
  `BLOCKED_MAX`, `STATUS_EVERY_S`, `PROBES_PER_MIN`, `ACKS_PER_MIN_PORT`, `QUIET_MAX_S`, `FILE_MAX`; audit through
  the module function `_audit(action, call, **detail)`.
- A stand-in connection needs: `to_call_str` (source address), `port_id`, `uid` (`'NR-…'` / `'LL…'` = L4 / local
  link), `is_incoming_conn`, `l3_link`, `pipe`, `app_bind` (None), `_port_cfg` = `{'parm_PortTyp': 'KISSSER'}`,
  `via_calls` (list of str), `send_data(data, gui_echo=…)`, `_popt_handler`.
- `LinkProbe.port_hold_s(port_id)` (static) gives the window; patch it for a fixed value.

AX.25 connection (`ax25/ax25_l3/ax25Connection.py`): `start_cli()` holds for
`max(_ctext_hold_s(), _lp_hold_s())`; `_lp_hold_s()` opens the first-line window (`_lp_first_until`);
`_process_recv_data` calls `_lp_first_i(pid, data)` for the first I frame; after a probe `_lp_quiet_until` is set
(no CLI, input dropped, own DISC after `QUIET_MAX_S`). A layer 2 harness: `tests/test_ax25_l2_two_station_sim.py`
with the receive path of `tests/test_node_conn_matrix_ctext_hold.NodeSideConn` (see
`tests/test_linkprobe_receiver_p112.TestOnLayer2`).

Measurer (`core/routing/local_measure.py`, `RoutingEngine(popt_handler=None).lplus`): `tick()` every second,
`event(peer, conn, status, data=b'')` with status `'connecting'`, `'up'`, `'busy'`, `'failed'`, `'down'`,
`'rx'` (text of the peer, PID 0xF0); clock `lplus.now`, ticks `engine.tic10`, port type `engine.port_typ`.
Requests to the core thread: `engine.links._requests` (`'measure'`, `'send_text'` with `(conn, bytes)`,
`'disconnect_conn'`). Peer fields: `probe_state`, `last_rtt`, `last_rtt_data`, `probe_info`, `probe_req_sent`,
`quality`, `last_error` (`'data not acknowledged'`). Constants `LISTEN_IP_S`, `LISTEN_RADIO_S`, `ACK_MAX_S`,
`REQ_EVERY_S`. 3.5: `RoutingEngine.heard_peer(port_ids, frame_conf)` (frame_conf keys `from_call`, `ctl_type`,
`via_calls_str_c_bit`), `rx_gate_index` (built by `lplus.tick`), `LocalMeasure.counts(peer, frame_conf)`, Peer
fields `rx_gate`, `rx_timeout_min`, `heard_t`, `rx_meas_t`, `rx_lost`. `foreign` is runtime state: a new `Peer` (restart, other type) starts with `''`.

Facade (`core/link_probe_ui_port.py`): queries `linkprobe.requests`, `.known`, `.blocked`, `.settings`; commands
`linkprobe.request_accept/request_reject/request_block(call, port_id)`, `.unblock(call)`,
`.known_add/known_del(call, port_id)`, `.status_set(on)`. Roles (all admin, net allowed), arguments, results, errors and audit of the commands:
`fern_gui_net_commands.md` §3.

Ident flag: built in `cli/cli_main/cliMain.py` `_get_own_identy_str` (SW-IDs `LINK_REQ_SW_IDS`), read by the
measurer with `ident_knows_req`.
