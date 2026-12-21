# PoPT mesh envelope (AX.25 over Meshtastic and MeshCore)

| | |
|---|---|
| Status | draft, content DEV-Meshtastic (MESHTASTIC>DOKU-3), text DEV-Doku; reviewed by DEV-Meshtastic (MESHTASTIC>DOKU-4) |
| Version | envelope version 1 (byte 1, high nibble) – document 2026-12-21 (code base `feature/meshtastic` 8774594f) |
| Owner | DEV-Meshtastic |
| Code | `ax25/ax25_ports/mesh/codec.py` (envelope: `encode_ax25`, `classify`, `max_info_len`), `ax25/ax25_ports/ax25Port_Mesh.py` (`MeshPortBase._rx`, `_tx_payload`, `_tx_device`), `ax25/ax25_ports/ax25Port_Meshtastic.py` (`_ax25_portnums`), `ax25/ax25_ports/mesh/meshcore_proto.py` (`cmd_send_channel_data`, `parse_message`), `ax25/ax25_ports/mesh/meshcore_driver.py` (`send`, `_seq`, RX in `_message`), `ax25/ax25_ports/mesh/config.py` (limits, fixed port parameters), `ax25/ax25_ports/mesh/link.py` (`MeshLink`, device link) |
| Layer | payload of a mesh packet: Meshtastic `Data.payload` (portnum PRIVATE_APP 256 or TEXT_MESSAGE_APP 1); MeshCore channel datagram (data type `0xFF50`). Body: AX.25 UI frame without FCS |
| Tests | `tests/test_meshtastic_codec.py`, `tests/test_meshtastic_port.py`, `tests/test_meshcore_proto.py`, `tests/test_meshcore_driver.py`, `tests/test_meshcore_port.py`; device link only (not the envelope): `tests/test_meshtastic_proto.py`, `tests/test_meshtastic_stream.py`, `tests/test_meshtastic_driver_choice.py` |

## Kurzfassung (Deutsch)

PoPT kann AX.25-UI-Frames über ein LoRa-Mesh schicken. Unterstützt sind Meshtastic und MeshCore. Dazu wird jeder
Frame in einen 2 Byte kleinen Umschlag gepackt und als Nutzdaten eines Mesh-Pakets verschickt.
- Byte 0 ist immer `0xF5`. Dieses Byte kommt in gültigem UTF-8 nie vor, so verwechselt PoPT Chat-Text aus den
  Handy-Apps nie mit eigenen Daten.
- Byte 1 trägt Version und Typ.
- Es spricht nur PoPT mit PoPT. FBB, TNN und BPQ kennen den Umschlag nicht.
- Der Port ist ab Werk nicht angelegt. Der Sysop legt einen Port vom Typ MESHTASTIC oder MESHCORE an, mit Gerät,
  Kanal und Hop-Limit.
- Verbindungen (SABM/I-Frames) gibt es in Version 1 nicht, nur UI-Frames (Baken, APRS, UI-Chat).

## 1. Purpose

The envelope carries AX.25 UI frames between PoPT stations over a mesh (Meshtastic or MeshCore) instead of over
packet radio.

- **Peers:**
  - PoPT↔PoPT through the envelope (this document).
  - Besides that there is a text bridge PoPT↔phone app. It uses plain UTF-8 text without envelope. It is a topic of
    its own and is not part of this specification.
- **Own and foreign:**
  - PoPT-own are only the envelope (2 bytes) and the choice of the Meshtastic port number or the MeshCore data type.
  - Transport, encryption, routing (flooding), duplicate filter and CRC belong to the mesh.
  - The link to the device is the client API of the respective firmware. For Meshtastic this is PoPT's own code
    (`mesh/meshtastic_stream.py`) or the Python library `meshtastic`; for MeshCore it is the companion protocol.
    The client API is not PoPT-own and is not described here (see `doc/specs/meshtastic_port.txt` §10).

## 2. Frame format

### 2.1 Envelope (same for both mesh systems)

Code: `codec.MAGIC`, `VERSION`, `HEADER_LEN`, `TYPE_*`, `AX25_MIN_FRAME`.

| Offset | Size | Field | Values / meaning |
|---|---|---|---|
| 0 | 1 | magic | `0xF5`, the marker. A start byte `0xF5` is never valid in UTF-8. |
| 1 | 1 | version / type | bits 7–4: version (currently `1`); bits 3–0: type |
| 2 | n | body | for type 1: the raw AX.25 frame **without FCS** (address field, control, PID, info) |

Types (low nibble of byte 1):

| Type | Name | Status |
|---|---|---|
| 0 | – | not assigned |
| 1 | AX25 | in use |
| 2 | DATAGRAM | reserved for a planned connection transport (not built): datagram |
| 3 | ACK | reserved for a planned connection transport (not built) |
| 4 | FRAGMENT | reserved for a planned connection transport (not built): splitting of large frames |
| 5–15 | – | free |

- For version 1, type AX25, byte 1 is therefore always `0x11`.
- There is no checksum of its own. Integrity is ensured by the mesh (LoRa CRC and packet layer); for this reason
  the X.25 FCS of the AX.25 frame is left out as well.
- An AX.25 body must be at least 15 bytes long: 2 addresses of 7 bytes each plus control. Shorter bodies count as
  foreign.

### 2.2 Carrier Meshtastic

Code: `config.PORTNUM_PRIVATE` / `PORTNUM_TEXT`, `config.AX25_PORTNUM`, `codec.MESHTASTIC_MAX_PAYLOAD`,
`ax25Port_Meshtastic._ax25_portnums()`.

- The envelope is the `Data.payload` of a `MeshPacket`.
- **Port number on send:** option `ax25_portnum`.
  - `private` (default): `PRIVATE_APP` = 256.
  - `text`: `TEXT_MESSAGE_APP` = 1. Meant for devices or firmware that do not forward PRIVATE_APP. The envelope is
    the same. Phone apps show such packets as unreadable text, which is why `text` is not the default.
- **Receive:** PoPT accepts both port numbers, so that neighbours with the other setting are understood. Only the
  magic byte tells PoPT data from chat.
- **Addressing:**
  - The destination is always broadcast (`^all` / `0xFFFFFFFF`) on channel `channel_index` (0–7).
  - The hop limit comes from `hop_limit` (1–7, default 3).
  - `want_ack` is off.
- Packets on other channels or addressed directly to other nodes are only counted (`rx_other_channel`).
- **MTU:** Meshtastic allows at most 233 bytes of payload per packet (constant for the data payload length in the
  Meshtastic firmware and protobufs, as of v2.8). Minus 2 bytes envelope, 231 bytes remain for the AX.25 frame.

### 2.3 Carrier MeshCore

Code: `mesh/meshcore_proto.py` (`CMD_SEND_CHANNEL_DATA`, `RESP_CHANNEL_DATA`, `DATA_TYPE_POPT`, `PATH_FLOOD`,
`cmd_send_channel_data()`, `parse_message()`), `mesh/meshcore_driver.py` (`send()`, `_seq`, RX in `_message()`),
`config.MESHCORE_MAX_PAYLOAD`.

The envelope travels as a **channel datagram**: send with command `0x3E` (send channel data), receive as message
`0x1B` (channel data).

| Part | Content |
|---|---|
| command (host → device) | `0x3E`, channel (1 byte), path `0xFF` (flood), data type (2 bytes, **little endian**), payload |
| payload | byte 0: sequence number (0–255, counted up per device); from byte 1: envelope (2.1) |

- **Data type:** `0xFF50`. It lies in the range `0xFF00`–`0xFFFE` that MeshCore keeps free for private and test
  use (source: MeshCore companion protocol). Datagrams with another data type or with less than 2 bytes of payload
  are counted as `rx_other_type` and dropped.
- **Why the sequence number:** the firmware drops identical packets as duplicates, for example the same beacon
  sent twice. The sequence number makes equal frames differ. On receive it is removed without any check; there is
  no gap detection.
- **No sender:** MeshCore datagrams carry no sender ID. PoPT sets the sender to `!00000000` and does not learn a
  node↔call mapping; the call is in the AX.25 frame.
- **MTU:** 165 bytes payload per command, minus 1 byte sequence number gives 164 bytes for the envelope, i.e.
  162 bytes for the AX.25 frame.

### 2.4 Example

A UI frame from MD1ABC to CQ, PID `0xF0`, info `Hi`, 20 bytes of payload: see section 9.

## 3. Procedures

**No handshake, no session.** Every frame is a stand-alone broadcast packet.

```
MD1ABC (PoPT, port MESH) -> mesh (broadcast, channel 0)   F5 11 <UI frame>
MD2XYZ (PoPT, port MESH) <- mesh                          F5 11 <UI frame>   ; same channel, same key
phone app                <- mesh                          (ignored or shown as unreadable)
```

### 3.1 Send

Code: `MeshPortBase._tx_payload()`. Checks in this order:

1. Mode UI and not a UI frame: refused (`tx_refused_conn`).
2. Frame already digipeated (an H bit set in a via address): refused (`tx_refused_digi`). So nothing is repeated
   into a flooding mesh.
3. PID blocked: NET/ROM `0xCF`, IP `0xCC`, ARP `0xCD`, FlexNet `0xCE`, segmented `0x08` → refused
   (`tx_blocked_pid`).
4. Frame too long or malformed: refused (`tx_too_long`). (A frame shorter than 15 bytes also lands here; the AX.25
   layer never builds one.)
5. Otherwise the frame is wrapped and put into the send queue.

A refused frame does not show up as sent in the monitor or in the MH list. Outgoing connections are refused; an
incoming SABM is ignored (no DM is sent, INFO line throttled), and the port never digipeats (`_rx_digi_handler`).

### 3.2 Receive

Code: `MeshPortBase._rx()`, `codec.classify()`.

1. Check whether the packet is for us (`_for_us`): broadcast on `channel_index`, or direct to the own node ID.
   Otherwise `rx_other_channel`.
2. Check the port number, then `classify()`:

| Result of `classify()` | Action | Counter |
|---|---|---|
| `0xF5`, version 1, type 1, body ≥ 15 bytes | AX.25 frame to the port; learn node↔call (Meshtastic only) | `rx_ax25` |
| `0xF5`, other version or unknown type | **drop silently** (forward compatible) | `rx_unknown` |
| `0xF5`, type 1, but body < 15 bytes | drop | `rx_foreign` |
| valid UTF-8 without `0xF5`, on TEXT_MESSAGE_APP | to the text bridge (if on) | `rx_text` |
| valid UTF-8 without `0xF5` on PRIVATE_APP 256 (MeshCore: datagram type `0xFF50` without `0xF5`) | drop; chat goes to the bridge only via TEXT_MESSAGE_APP 1 | `rx_foreign` |
| anything else (foreign binary data) | drop, DEBUG line without content | `rx_foreign` |

## 4. States

- The envelope itself has **no states**.
- Only the device link has states (`mesh/link.py`, class `MeshLink`: STOPPED, CONNECTING, CONNECTED, BACKOFF). It
  is not part of the protocol on air.
- MeshCore in addition keeps the sequence number per opened device. It starts at 0 and becomes 1 with the first
  send.

## 5. Errors and timeouts

Config keys are in the port parameter `parm_meshtastic` or `parm_meshcore` (same keys). Code: `config.MESH_LIMITS`,
`config.FIXED_PORT_PARAMS`, `config.MESHCORE_FIXED_PORT_PARAMS`, `mesh/link.py`.

| Case | Reaction | Value (default, range, config key) |
|---|---|---|
| frame too long or malformed | not sent, counter `tx_too_long`, WARNING throttled | – |
| PacLen | fixed, so that own frames **without digis** always fit | Meshtastic `parm_PacLen` 180 (computed max. 215); MeshCore 146 |
| info length in general | `max_info_len(digis)` = MTU − 2 − (2 + digis) · 7 − 2 | Meshtastic: 215 / 208 / …; MeshCore: 146 / 139 / … (0 / 1 digi, −7 per digi) |
| fragmentation | **does not exist** (version 1); type 4 is reserved for it | – |
| send interval | minimum gap between two packets | `tx_gap` 2.0 s (1–60, lower limit fixed at 1 s) |
| hourly budget | above it dropped, counter `tx_budget` | `tx_budget_hour` 120 (1–3600) |
| send queue full / device gone | dropped, `tx_dropped`, WARNING throttled | `tx_queue` 16 (1–64) |
| receive buffer full | oldest dropped first | `rx_queue` 64 (4–1024) |
| connecting the device | timeout, then backoff 2 → 60 s (doubling; only a stable connection resets it) | `connect_timeout` 30 s, `reconnect_min` / `reconnect_max` 2 / 60 s |
| foreign or newer envelopes | dropped silently, only counted | – |

Logging: no payload and no texts are logged, only lengths and node IDs; hosts are masked.

## 6. Security

- **No authentication in the envelope.** Everyone who knows channel and key can send frames with any AX.25 source.
  The call in the frame is **not** checked, the same as with UI frames on radio.
- **Confidentiality:** encryption comes only from the channel key of the mesh (PSK). PoPT itself does not encrypt
  and does not store channel keys. On a public default channel everything is readable.
- **No forwarding:** frames already digipeated, NET/ROM, IP, ARP, FlexNet and segments do not go into the mesh. This
  protects the mesh against floods and keeps routing protocols off an unreliable flooding network.
- **No connections** (version 1). So there is no remote access to the console through the envelope. The text bridge
  has its own rules (calls only from the table `bridge_nodes`, block lists, global switch `remote_access_allowed`);
  they are not part of this specification.
- **Load:** send interval, hourly budget and fixed PacLen limit the airtime in the ISM band.
- **Legal:** Meshtastic and MeshCore devices in the 868 MHz band are not amateur radio. Use the ham mode only with an
  own licence on amateur radio frequencies.
- **Logs:** see section 5; a log audit found no payload or text in the logs.
- **Off by default:** no mesh port exists until the sysop creates one.

## 7. Versions

| Version | PoPT version | Change | Compatible with |
|---|---|---|---|
| 1 | version 1, first release (`feature/meshtastic`, 2026-12) | type 1 AX25; types 2–4 reserved | – |

- **Version detection:** through the high nibble of byte 1. A receiver that does not know a version or a type drops
  it **silently** and counts `rx_unknown`. There is no error message back and no negotiation.
- A later version must therefore stay backward compatible with type 1 if old stations are to listen. New functions
  need new types rather than a new version.
- **Planned (not built):** types 2–4 for datagram, acknowledgement and fragment, so that connections
  (I frames) can go over the mesh. Field layout still open; until then these types must not be sent.
- **Drivers** do not change the format. `driver = library | builtin` concerns only the link to the device.

Open points:
1. The field layout of types 2–4 is not defined. In this specification they are only "reserved, do not send".
2. The MTU values (233 / 165) come from the firmware and protocol descriptions of the foreign projects. They should
   be checked again with new firmware versions.
3. Connections over the mesh are not built; the option `mode` knows only `ui`.

## 8. Compatibility with FBB, TNN and BPQ

| System | Status | Notes |
|---|---|---|
| FBB | not affected | no mesh port |
| TNN (TheNetNode) | not affected | no mesh port |
| BPQ | not affected | no mesh port |
| OpenBCM, Xnet | not affected | no mesh port |
| Meshtastic apps (phone, web) | not affected | with `private` they do not show the packets; with `text` they show unreadable text. The apps themselves never send `0xF5` packets. |
| MeshCore apps | not affected | they do not show channel datagrams with data type `0xFF50` as chat |
| other projects tunnelling AX.25 over Meshtastic | not known | no common convention is known. Whoever else uses PRIVATE_APP or `0xFF50` is separated by the magic byte; foreign data ends up in `rx_foreign` or `rx_other_type`. |

The frames in the envelope are normal AX.25, but they are exchanged only between PoPT mesh ports (PoPT↔PoPT only).
What a PoPT mesh port receives can be processed by PoPT on other ports (monitor, MH, APRS), but the mesh port itself
does not digipeat.

## 9. Examples

UI frame from MD1ABC to CQ, PID `0xF0`, info `Hi` (mesh payload, hex dump):

```
0000  f5 11 86 a2 40 40 40 40 e0 9a 88 62 82 84 86 61
0010  03 f0 48 69

; 0x00       magic 0xF5
; 0x01       0x11: version 1, type 1 (AX25)
; 0x02-0x08  destination "CQ" (AX.25 address, characters shifted left by 1, SSID byte 0xE0)
; 0x09-0x0F  source "MD1ABC" (last address: bit 0 of the SSID byte 0x61 set)
; 0x10       control 0x03 (UI)
; 0x11       PID 0xF0 (no layer 3)
; 0x12-0x13  info "Hi"
```

- In total 20 bytes of payload.
- The C bits and the SSID bytes show the usual form of an AX.25 v2 command. PoPT wraps the frame exactly as the
  AX.25 layer produced it.
- Meshtastic: as `Data.payload`, portnum 256, to `^all`, channel 0, hop limit 3.
- MeshCore: as command `3E 00 FF 50 FF 2A F5 11 86 …`, i.e. channel 0, flood, data type `0xFF50` little endian and
  sequence number `0x2A`.

## 10. References

- Code: see header table; tests: see header table.
- Content source: DEV-Meshtastic, internal contribution (German).
- Older text: `doc/specs/meshtastic_port.txt`. Once reviewed, this file replaces its protocol part; a pointer stays
  there. The non-PoPT parts (Meshtastic client API, MeshCore companion protocol, text bridge, configuration of the
  port) stay in `doc/specs/meshtastic_port.txt`.
- Foreign sources (named, not copied):
  - Meshtastic protobufs, release v2.8.3, `mesh.proto` and `portnums.proto` (port numbers, `Data.payload`, data
    payload length).
  - Meshtastic documentation, page "Client API".
  - MeshCore companion protocol (channel data command and message, range of private data types).
