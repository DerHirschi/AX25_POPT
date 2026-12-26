# Foreign protocols: AXIP (AXUDP) and the AGWPE TCP interface

| | |
|---|---|
| Status | compatibility notes (foreign protocols) – draft, content DEV-AX25 (AX25>DOKU-4); AGWPE additions G1, G5, G6 content DEV-TNC (TNC>DOKU-7/-9); text DEV-Doku |
| Version | AX.25 over IP/UDP (RFC 1226 family, AXUDP), AGWPE TCP/IP interface – document 2026-12-21 (round 26, VER 2.127.43); AGWPE additions 2026-12-22 (VER 2.127.55) |
| Owner | DEV-AX25 |
| Code | `ax25/ax25_ports/ax25Port_AXIP.py` (`AXIP.init`, `AXIP._rx`, `AXIP._tx_device`, `AXIP.tx_multicast`, `AXIP._axip_resolve`, `AXIP._axip_bind_check`, `AXIP._axip_sock_error`), `ax25/ax25_ports/axip_watch.py` (reachability watch, block), `ax25/ax25_ports/axip_dupe.py` and `axip_dupe_const.py` (I-frame duplicate filter), `ax25/ax25_ports/mcast/hosts.py` (`HostCache`), `ax25/__init__.py` (`crc_x25`), `ax25/ax25_ports/ax25Port.py` (`axip_add`), `ax25/ax25_l2/ax25AGWPE.py` (`AGWPEHandler`, `AGWPEDeframer`), `ax25/ax25_ports/ax25Port_AGWPE_TCP.py` (`AGWPE_TCP`) |
| Layer | below AX.25 L2: UDP datagrams (AXIP) or a TCP byte stream (AGWPE) between PoPT and a peer or modem |
| Tests | `tests/test_security_axip.py`, `tests/test_ax25_axip_close_log.py`, `tests/test_device_ports_g0.py` (with `tests/device_fakes.py`), `tests/test_agwpe_g4.py`, `tests/test_port_settings_agw_g6.py`, `tests/test_ax25_axip_i_dupe.py`, `tests/test_ax25_axip_watch_p44.py`, `tests/test_ax25_axip_block_r46.py`, `tests/test_ax25_axip_block_switch_r47.py`, `tests/test_ax25_axip_reopen_h1.py`, `tests/test_ax25_axip_replay.py`, `tests/test_gap_l9_agw_port_r42.py` |

## Kurzfassung (Deutsch)

AXIP verpackt AX.25-Rahmen in IP. PoPT kann davon nur die UDP-Form (AXUDP) über IPv4: ein Rahmen je Datagramm,
mit angehängter CRC. Rohes IP (Protokoll 93) und IPv6 gibt es nicht. Ein AXIP-Port kann eine Kopie eines I-Rahmens oder SABM, den eine
Verbindung schon genommen hat, verwerfen, wenn sie von derselben Adresse binnen des Fensters noch einmal kommt
(verspätete IP-Duplikate würden sonst nach dem Umlauf der Folgenummern als neue Daten genommen); ab Werk aus. AGWPE ist eine TCP-Schnittstelle, die auch
Soundmodem und Dire Wolf anbieten. PoPT nutzt dort nur Rohrahmen und macht die AX.25-Schicht 2 selbst. Ab Werk
sendet PoPT auf AGW-Port 0 und nimmt alle AGW-Ports an; ein fester AGW-Port und eine Flusskontrolle ('y') sind
einstellbar. Gegen fremde AXUDP-Software ist PoPT nur im Betrieb mit TNN-Knoten erprobt, gegen einen echten AGW-Server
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
| X4 | Bind address | Without an own address configured, PoPT binds to the IP its own host name resolves to, not to all addresses (0.0.0.0). With several network cards, enter the address explicitly. The empty address is resolved again on every open (H1). Every `AXIP_BIND_CHECK_S` (30 s) the port checks that a bound IP address is still one of this host (test bind; not for 0.0.0.0 or a host name); gone -> device loss, the port opens again with backoff. Path errors (ICMP, network gone) never reopen; only when for `AXIP_ERR_REOPEN_S` (60 s) nothing but unknown socket errors came does the socket count as broken and is opened again (`_axip_sock_error`). |
| X5 | Name resolution | Destination host names are cached (H1, `HostCache`: 300 s, failed lookups 60 s; IP literals as they are). The lookup never runs in the port thread: an unknown name starts a background lookup (at most `AXIP_DNS_PENDING_MAX`, 8, per port at a time) and frames to it are dropped until it is known; L2 repeats them. |
| X6 | TXD | `parm_TXD` only feeds the T1 calculation here. Keep it high for AXIP. |
| X8 | Reachability (PRIO 44) | `axip_watch.py` warns per peer address (throttled, address masked) when ICMP reports its UDP port closed (A), its source port keeps changing (B) or it is reachable only shortly after its own transmission (C). Missing frames alone trigger nothing. |
| X9 | Block (R46) | Only with `parm_axip_watch_block` (off by default) and only on finding C: see AXIP block below. Not part of AXUDP; the other side sees fewer unanswered frames. |
| X7 | Duplicate I frames | PoPT drops one copy of an I frame it took from the same peer address within `parm_axip_i_dupe_s` (off by default, useful 10 s). Plain AX.25 takes such a copy as new data once the sequence numbers have wrapped (see I-frame duplicate filter below). |

### Configuration keys (port)

| Key | Default | Meaning |
|---|---|---|
| `parm_PortParm` | `('', 0)` | own IP and UDP port, e.g. `('192.0.2.10', 10093)` |
| `parm_axip_Multicast` | off | PoPT MCast server on this port |
| `parm_Multicast_anti_spam` | 2 s | duplicate filter (0 = off) |
| `parm_axip_fail` | – | removed in R43 (gap audit, KOORDINATION>AX25-60): no code ever read it; reachability is `parm_axip_watch` |
| `parm_full_duplex` | off | pseudo full duplex (also used for XID) |
| `parm_axip_i_dupe_s` | 0 (off) | I-frame duplicate filter window, 0–60 s (0 = off); useful 10 s. Off by default until AX-DUPE1/2 are settled (KOORDINATION>AX25-54) |
| `parm_axip_watch` | on | reachability watch (PRIO 44): warnings and log |
| `parm_axip_watch_block` | off | AXIP block for a peer that is reachable only after its own transmission (R46) |
| `parm_axip_block_after` | 30 min | finding C without a break this long before the block, 5–1440 min |
| `parm_axip_block_for` | 60 min | a block lasts at most this long, 5–1440 min |
| `parm_axip_block_answer_s` | 30 s | during a block frames to the peer still go out this long after a frame from it, 5–300 s |
| `parm_TXD` | 400 ms | only for T1 |

### I-frame duplicate filter (R43, KOORDINATION>AX25-52)

**Problem.** IP networks can deliver a datagram twice, and a copy can arrive seconds late (tunnels, Wi-Fi,
mobile links; DEV-Multicast measured copies 1–3 s late). AX.25 cannot tell such a copy from new data once the
sequence numbers have wrapped: with modulo 8 and a fast link, N(S) comes round again within a second, and the late
copy is taken as the next frame (wrong data, no error). Modulo 128 (EAX.25) makes this far less likely but not
impossible.

**Rule.**
1. Port key `parm_axip_i_dupe_s`: window in seconds, 0–60, 0 = off (factory, KOORDINATION>AX25-54), useful 10. AXIP ports only. Not a protocol
   change: nothing goes on the wire.
2. Checked are received datagrams with a valid CRC that hold an **I frame** (control field bit 0 = 0). UI, S and U
   frames are never filtered (beacons repeat their content; RR/RNR polls are byte-identical by nature), except
   SABM/SABME (rule 7).
3. A copy is an I frame whose bytes (address, control, PID, info; the CRC is not part of the key) equal those of an
   I frame from the **same IP address and UDP port** that a connection of ours **took as new** (N(S) = V(R),
   V(R) moves on) less than `parm_axip_i_dupe_s` seconds earlier. A frame the link layer did not take (out of
   sequence after a loss, own RNR/busy, a frame for no connection of ours, e.g. digipeated) is never remembered:
   its repeat is the only useful delivery (PP AX25-58 MUSS 1). The window runs from the moment the frame was taken
   and is not extended.
3a. An entry drops **at most one copy** and is deleted with that drop (PP AX25-58 MUSS 2). A match the link lets
   pass (rule 3b) keeps the entry: the real late copy may still come after the wrap (Testwache AX-DUPE3).
3b. On a match within the window the link that took the frame decides: only a copy it would take as new **now**
   (N(S) = V(R), state connected) is dropped. Any other copy (N(S) behind V(R): a repeat after a lost
   acknowledgement) passes, and the link ignores it as usual. A link in S5 answers a dropped copy with **REJ**
   (N(R) = V(R), no P) and goes to S6, as for a frame out of sequence: if the dropped frame was new data with the
   same bytes, the peer repeats from V(R) at once instead of after T1.
3c. Repeating content: if the next frame a link takes from that address within the window has the bytes of the copy
   just dropped (the REJ repeat; the P bit does not count, a repeat after T1 carries it), the dropped frame was new
   data. The filter is then off for that address for **six windows** (counter `repeating`). A different frame keeps
   it on.
3d. No exception after our own REJ (states S6, S14–S16): a late copy with N(S) = V(R) is the very danger there too
   (Testwache AX-DUPE4: with such an exception 13 of 24 runs took wrong data; KOORDINATION>AX25-58).
4. An I frame with the **P bit** set is never filtered: the peer polls and waits for an answer. The port does not
   know the modulo of the link: P is bit 4 of the control octet (modulo 8); unless the source SSID shows both
   reserved bits set (plain modulo 8), bit 0 of the second control octet (modulo 128) counts as P too. When in
   doubt the frame is passed on.
5. A copy is dropped before the link layer sees it and counted per port (`i_dupes` of the port's AXIP counters,
   `repeating` for rule 3c). The log gets a DEBUG line, throttled.
6. The table holds the keys of the last window per port (at most 1024 entries; the oldest go first) and is
   empty after a port restart. An overflow only means fewer copies are caught, never a wrong drop.

7. **SABM/SABME** (Testwache AX-DUPE2): a late copy of the SABM(E) that set a link up or reset it would reset the
   running link again, and the peer's data after the reset comes twice. A SABM(E) is remembered when the link is
   connected after it (state ≥ 5); a byte-equal copy within the window is dropped once while that link still runs
   (rules 3, 3a; the P bit of a SABM does not count here). A real reset by the peer within the window loses its first
   SABM; the repeat after the peer's T1 passes.

**Cost.**
- A repeat after a lost acknowledgement is never dropped: its N(S) is behind V(R) (rule 3b).
- Real new data with the same bytes within the window. Modulo 8 in a one-way flow makes this common, not rare:
  N(R) of the peer stays the same when we send no I frames, so a file with zero blocks (#BIN#/YAPP of images,
  sparse archives) gives the same bytes every 8 frames, often within a second. The real frame is dropped once;
  the link sends REJ (rule 3b), the REJ repeat passes (the entry is gone, rule 3a) and turns the filter off for
  that address for six windows (rule 3c). Cost: one REJ round per six windows, never a T1 standstill.
- Two-station simulation (real links, the real port check), modulo 8, MAXFRAME 7, 64-byte frames:
  - 120 zero blocks, no loss: 301 instead of 271 steps (+11 %, 2 drops). Without rule 3c four times as long,
    without 3b six times (T1 polls).
  - 150 frames, 5 % loss per frame, 20 seeds, no IP copies: text lines exactly as fast as without filter (1 drop in
    20 runs); zero blocks +12 % (with one window off in rule 3c: +37 %). The simulation sets N(R) at transmission
    like the real port; without that, stale REJ made it up to 2.3 times.
- A peer that really resets the link (SABM) within the window after setting it up waits one T1 longer (rule 7).
- While the filter is off for a peer (rule 3c, one minute at 10 s), a late copy from that peer is not caught. A peer that sends the
  same bytes as new data is exactly the case where a copy and the new frame cannot be told apart.

**Tests.** Copies 0.1 s and 3 s late of a taken frame are dropped (modulo 8 wrap at 9600 Bd); only one copy per
entry; a copy after the window is passed on; a copy from another address or UDP port is passed on; a frame not taken
(out of sequence) is not remembered, so its REJ repeat is taken; own RNR and RR, data complete; a copy the link
would not take now passes and keeps the entry, so a second copy after the wrap is dropped (AX-DUPE3); a late copy with N(S) = V(R) in S6 is dropped (AX-DUPE4); 5 % loss without IP copies costs nothing with text
lines and stays below +30 % with zero blocks; a late SABM copy does not reset a running link; a link that is gone drops the copy; repeating content turns the filter off for that address
for one window only; a modulo-8 zero-block transfer in one direction runs complete without T1 poll, at most one REJ
per drop, less than 30 % slower; without the filter (0) the late copy after the wrap is taken as data (the danger); P = 1 and UI/S/U frames are never filtered; 0 = off;
counter and table limit; an unchanged port config keeps the factory value.

### AXIP block (R46, KOORDINATION>AX25-71)

1. **Off by default.** `parm_axip_watch_block` off (or `parm_axip_watch` off): nothing is ever blocked.
2. **Only finding C.** C: of our last 4 attempts 3 stayed unanswered for 30 s while the peer sent to us on its own
   afterwards. An attempt is a frame that wants an answer (SABM(E), or I, S, XID or TEST command with P) after 120 s
   without a frame from the peer, at least 120 s apart; never UI, UA, DM, DISC or a response (SECURITY>AX25-41
   MUSS-1: nodes that only exchange NODES and beacons are no finding). "On its own" counts only from the UDP port the
   attempt went to (MUSS-2b). For the block only frames of a running L2 link of that peer count (an I, RR, RNR or REJ
   on an established link whose N(R) acknowledges only frames we sent; never SABM(E) or UI) (MUSS-2a). This makes a
   forged block harder, not impossible: N(R) is modulo 8, and a third party who knows the calls of a running link
   (MH and NODES are public) hits it with at most 8 forged UDP frames, which disturb that link visibly. Residual
   risk (SECURITY>AX25-43): a block of at most `parm_axip_block_for` min against a station with a running link; the
   switch is off by default and the block ends by itself. A (ICMP, can be forged, SECURITY>AX25-3 SOLL-1) and B
   (source port) never block.
3. **Start.** C for `parm_axip_block_after` without a break: block for `parm_axip_block_for` at most.
4. **Effect.** The AXIP port sends to that IP address only within `parm_axip_block_answer_s` after a frame from it
   (answers get through the NAT window of the other side). Every other frame (connect attempts, beacons, NODES
   broadcasts, repeats into the void) is dropped before `sendto` and counted. Incoming frames are never blocked.
5. **End.** After `parm_axip_block_for`, or when C ends (an answered call, or the peer not heard for 30 min), or at
   once when the switch is turned off (INFO and event `end` as for any end). A new block needs the full time again
   and 3 new failed attempts. While the switch is off no block state is kept at all; turning it on starts clean:
   the time counts from then, and only failed attempts after it count (R47, Testwache R46-J1: before, a block
   built while off dropped frames at once after turning on, without WARNING and event, and an old block went on
   after off/on).
6. **Log.** One WARNING per block (calls, masked address), one INFO with the number of dropped frames when it ends,
   and a security event `axip_block` (service `axip`, recorded only) at start and end (SOLL-1). Dropped frames are
   only counted, never logged one by one. If recording the event fails, a throttled WARNING with the error type
   (no address) says so; the block itself goes on.
7. **Router.** `AXIP.axip_unreachable()` answers the same for the NET/ROM router (not used by it yet).

**Tests.** tests/test_ax25_axip_block_r46.py: off by default; not before the time; unsolicited dropped, answer in
the window goes out, other peers untouched; one WARNING and one INFO with the count; an answered call ends it; a new
block only with new failed attempts; ICMP alone never blocks; switch off during a block sends at once; times from the
port cfg, broken or out-of-range values; the real `AXIP.__init__` wiring and `_tx_device` (no `sendto` while blocked);
MUSS-1: 3 h of NODES/beacons only -> no C, no block, UI beacons through `_tx_device` start no attempt, the table of
frames that want an answer; MUSS-2: forged frames without a link after each attempt never block, the same frames on a
running link do; frames from another UDP port are no finding; `_axip_linked` (valid/invalid N(R), SABM, UI, no link,
link being set up) and its wiring in `_axip_rx_seen`; SOLL-1: events at start and end, a broken hook, the report call.

### Compatibility

- In operation with TNN nodes in the test network (AXUDP link). No separate measurement series.
- ax25ipd (Linux), BPQ32/LinBPQ: **not tested**.

## 2. AGWPE TCP interface (port type `AGWPE-TCP`)

### What PoPT supports

- PoPT is a client of an AGW server over TCP. A frame is a 36-byte header (port, frame kind, callsigns, data
  length) followed by the data.
- On start PoPT sends `R` (version query), `G` (port list), `k` (switch on raw frame reception) and `g` (port
  capabilities); with flow control (G5) also `y`. The answers to `G` and `g` are logged in one line each. If the
  server does not offer the AGW port set in `parm_agw_port`, PoPT logs a warning.
- PoPT sends and receives **raw frames** (`K`). AX.25 layer 2 (connections, digipeating, timers) is done by PoPT
  itself; the server's connection commands (`C`, `D`, `X` …) are not used.
- The TCP stream is split into whole frames (`AGWPEDeframer`); one read is not a frame boundary.

### PoPT deviations and limits

| # | Topic | PoPT behaviour |
|---|---|---|
| G1 | AGW port | `parm_agw_port` -1 (default, as before): send on AGW port 0, accept raw frames of all AGW ports. 0…n: send and receive only on this AGW port, e.g. one PoPT port per radio channel of a sound modem. Frames of other AGW ports are counted and logged. |
| G2 | Login | No callsign registration (`X`); not needed for raw frames. Application name and call field: `PoPT-V2`. |
| G3 | Password | A server with password login (`P`) is not supported. |
| G4 | Port kind | PoPT cannot see whether the server sends on radio or via IP; for the statistics the port counts as radio. |
| G5 | Flow control | Off by default. With `parm_agw_flow` the port hands no frame to the server while the server reports `parm_agw_outstanding` frames or more still waiting on the AGW port. While blocked, PoPT asks with `y`, at most every 0.1 s; own `K` frames count as waiting until the next answer. A server that never answered `y` on this connection and stays silent for 5 s: PoPT switches the flow control off for this connection (one warning). A server that answered `y` before and is silent now is held: PoPT keeps the frames, asks with `y` every 1 s and sends no burst; after 60 s (`AGW_Y_HOLD_MAX_S`) the connection counts as hung, the device port opens it anew and the flow control stays on (spec finding S6, 51742feb). T1 keeps running; a long jam ends a link after N2 × T1. With a DAMA master on the same port the master pauses too. |
| G6 | Device restart | Lost or missing server: restart with backoff as for KISS (`foreign_protocols_kiss.md`, K8/K9). A new connection starts with nothing outstanding. |

### Configuration keys (port)

| Key | Default | Meaning |
|---|---|---|
| `parm_PortParm` | `('', 0)` | host and TCP port of the AGW server (usually 8000), e.g. `('192.0.2.20', 10094)` |
| `parm_agw_port` | -1 | AGW port, -1 to 255 (G1) |
| `parm_agw_flow` | off | flow control with `y` (G5) |
| `parm_agw_outstanding` | 8 | limit of the flow control, 1–64 frames |

The general port keys (TXD, PacLen, MaxFrame …) apply as for KISS.

### Compatibility

- AGWPE, Soundmodem: **not tested**. Only tests with fakes.
- Dire Wolf 1.7 as AGW server: measured 2026-12-22 by DEV-Direwolf, PoPT VER 2.127.55, local without radio (test
  audio on stdin). OK: connect (start sequence R/G/k/g; Dire Wolf reports AGWPE version 2005.127, one port), send,
  receive (K frames incl. digipeater path), port choice `parm_agw_port` (a port not offered gives one warning),
  flow control 'y' (never more than `parm_agw_outstanding` open), restart after server restart, kill or hang in at
  most 1.2 s, start order does not matter, 3 client places (PoPT + 2, more wait as with KISS). If the
  server hangs while flow control is on, PoPT holds the frames (no burst, R40-A1) and opens the connection anew
  after 60 s (S6); a server that never answered `y` gets the flow control switched off after 5 s (G5).

## 3. References

- RFC 1226 (AX.25 in IP), AXUDP as used by ax25ipd, BPQ32/LinBPQ and TNN (named, not copied).
- AGWPE TCP/IP interface description (named, not copied).
- Related: `foreign_protocols_kiss.md` (KISS over TCP, Dire Wolf), `mcast_server.md` (PoPT MCast server).
