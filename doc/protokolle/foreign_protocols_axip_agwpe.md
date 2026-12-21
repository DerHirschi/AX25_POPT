# Foreign protocols: AXIP (AXUDP) and the AGWPE TCP interface

| | |
|---|---|
| Status | compatibility notes (foreign protocols) – draft, content DEV-AX25 (AX25>DOKU-4), text DEV-Doku |
| Version | AX.25 over IP/UDP (RFC 1226 family, AXUDP), AGWPE TCP/IP interface – document 2026-12-21 (round 26, VER 2.127.43) |
| Owner | DEV-AX25 |
| Code | `ax25/ax25_ports/ax25Port_AXIP.py` (`AXIP.init`, `AXIP._rx`, `AXIP._tx_device`, `AXIP.tx_multicast`), `ax25/__init__.py` (`crc_x25`), `ax25/ax25_ports/ax25Port.py` (`axip_add`), `ax25/ax25_l2/ax25AGWPE.py` (`AGWPEHandler`, `AGWPEDeframer`), `ax25/ax25_ports/ax25Port_AGWPE_TCP.py` (`AGWPE_TCP`) |
| Layer | below AX.25 L2: UDP datagrams (AXIP) or a TCP byte stream (AGWPE) between PoPT and a peer or modem |
| Tests | `tests/test_security_axip.py`, `tests/test_ax25_axip_close_log.py`, `tests/test_device_ports_g0.py` (with `tests/device_fakes.py`) |

## Kurzfassung (Deutsch)

AXIP verpackt AX.25-Rahmen in IP. PoPT kann davon nur die UDP-Form (AXUDP) über IPv4: ein Rahmen je Datagramm,
mit angehängter CRC. Rohes IP (Protokoll 93) und IPv6 gibt es nicht. AGWPE ist eine TCP-Schnittstelle, die auch
Soundmodem und Dire Wolf anbieten. PoPT nutzt dort nur Rohrahmen auf AGW-Port 0 und macht die AX.25-Schicht 2
selbst. Gegen fremde AXUDP-Software ist PoPT nur im Betrieb mit TNN-Knoten erprobt, gegen einen echten AGW-Server
gar nicht.

## 1. AXIP (port type `AXIP`)

### What PoPT supports

- AX.25 frames in **UDP over IPv4** (AXUDP). Each datagram carries one frame with a CRC-16/X.25 appended
  (2 bytes, low byte first). Frames with a wrong CRC are dropped and reported to the security system.
- Destination address per callsign: taken from the sender address of received frames (MH list) or from fixed
  entries (`SETAXIP`, MCast list). Host names are resolved.
- Optional "multicast": this is PoPT's own MCast server (distribution to a member list with a duplicate filter),
  **not** IP multicast. See `mcast_server.md`.
- Security: blocked IPs are dropped before decoding, and PoPT does not send to blocked IPs. Oversized datagrams
  and CRC errors are counted.

### PoPT deviations and limits

| # | Topic | PoPT behaviour |
|---|---|---|
| X1 | Transport | No AXIP over raw IP (protocol 93), only UDP. Peers must speak AXUDP. |
| X2 | IP version | IPv4 only. |
| X3 | Size | Datagrams of 800 bytes or more count as truncated and are dropped. AX.25 with a usual PacLen stays well below. |
| X4 | Bind address | Without an own address configured, PoPT binds to the IP its own host name resolves to, not to all addresses (0.0.0.0). With several network cards, enter the address explicitly. |
| X5 | Name resolution | The destination host name is resolved for every frame sent (no own cache; the operating system may cache). |
| X6 | TXD | `parm_TXD` only feeds the T1 calculation here. Keep it high for AXIP. |

### Configuration keys (port)

| Key | Default | Meaning |
|---|---|---|
| `parm_PortParm` | `('', 0)` | own IP and UDP port, e.g. `('192.0.2.10', 10093)` |
| `parm_axip_Multicast` | off | PoPT MCast server on this port |
| `parm_Multicast_anti_spam` | 2 s | duplicate filter (0 = off) |
| `parm_axip_fail` | 30 | range 0–1000 |
| `parm_full_duplex` | off | pseudo full duplex (also used for XID) |
| `parm_TXD` | 400 ms | only for T1 |

### Compatibility

- In operation with TNN nodes in the test network (AXUDP link). No separate measurement series.
- ax25ipd (Linux), BPQ32/LinBPQ: **not tested**.

## 2. AGWPE TCP interface (port type `AGWPE-TCP`)

### What PoPT supports

- PoPT is a client of an AGW server over TCP. A frame is a 36-byte header (port, frame kind, callsigns, data
  length) followed by the data.
- On start PoPT sends `R` (version query), `G` (port information) and `k` (switch on raw frame reception). The
  answers are decoded and logged.
- PoPT sends and receives **raw frames** (`K`). AX.25 layer 2 (connections, digipeating, timers) is done by PoPT
  itself; the server's connection commands (`C`, `D`, `X` …) are not used.
- The TCP stream is split into whole frames (`AGWPEDeframer`); one read is not a frame boundary.

### PoPT deviations and limits

| # | Topic | PoPT behaviour |
|---|---|---|
| G1 | AGW port | Only AGW port 0; another radio port of the server cannot be chosen. |
| G2 | Login | No callsign registration (`X`); not needed for raw frames. Application name and call field: `PoPT-V2`. |
| G3 | Password | A server with password login (`P`) is not supported. |
| G4 | Port kind | PoPT cannot see whether the server sends on radio or via IP; for the statistics the port counts as radio. |

### Configuration keys (port)

| Key | Default | Meaning |
|---|---|---|
| `parm_PortParm` | `('', 0)` | host and TCP port of the AGW server (usually 8000), e.g. `('192.0.2.20', 10094)` |

The general port keys (TXD, PacLen, MaxFrame …) apply as for KISS.

### Compatibility

- AGWPE, Soundmodem, Dire Wolf as AGW server: **not tested**. Only tests with fakes.

## 3. References

- RFC 1226 (AX.25 in IP), AXUDP as used by ax25ipd, BPQ32/LinBPQ and TNN (named, not copied).
- AGWPE TCP/IP interface description (named, not copied).
- Related: `foreign_protocols_kiss.md` (KISS over TCP, Dire Wolf), `mcast_server.md` (PoPT MCast server).
