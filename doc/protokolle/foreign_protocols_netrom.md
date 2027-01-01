# Foreign protocols: NET/ROM family (NET/ROM L3/L4, N+, INP3, NRR, FlexNet, IP over NET/ROM, PID 0x08)

| | |
|---|---|
| Status | compatibility notes (foreign protocols) – draft, content DEV-NetRom (NETROM>DOKU-15), text DEV-Doku; PID 0x08 section from the code (code DEV-AX25, text DEV-Doku); reviewed by DEV-NetRom (NETROM>DOKU-16) |
| Version | wire format as spoken by TheNetNode-CB 1.79cb53 – document 2026-12-21 (based on VER 2.127.43, round 27) |
| Owner | DEV-NetRom |
| Code | `ax25/ax25_netrom/netrom_l3.py` (`NetRomL3`), `ax25/ax25_netrom/codec.py`, `ax25/ax25_netrom/l4.py` (`NetRomL4`), `ax25/ax25_netrom/l4_session.py`, `ax25/ax25_netrom/nrr.py` (`NetRomNRR`), `ax25/ax25_flexnet/flexnet_l3.py`, `core/routing/routing_db.py`, `core/routing/engine.py`, `core/routing/route_check.py`, `core/routing/ip/`, `ax25/ax25_l3/ax25Pid8.py` |
| Layer | NET/ROM L3/L4 and INP3 over AX.25 (I frames PID 0xCF, UI NODES broadcasts); FlexNet (PID 0xCE); IP over NET/ROM |
| Tests | `tests/test_routing_sim.py`, `tests/test_routing_export_self.py`, `tests/test_routing_l4_*.py`, `tests/test_l3_link_events.py`, `tests/test_routing_phase7.py`, `tests/test_routing_recheck_gap.py`, `tests/test_routing_flexnet_gate.py`, `tests/test_routing_ip.py`, `tests/test_routing_ip_shared.py` |

PoPT's own additions and deliberate deviations are described in detail in `netrom_popt_deviations.md`. This file
says per base protocol what PoPT speaks and how far that is tested. Parameter ranges, defaults and advice are in
the parameter reference of the manual.

**Test state overall:** measured against **TheNetNode-CB 1.79cb53 (Linux)** in a test network, links of type I and
N+ over AXIP, and in live operation at a TNN neighbour (no recording). **BPQ32, XRouter, real FlexNet and classic
NET/ROM (N-) are not tested**; "compatible" there means "built from the source, not measured".

## Kurzfassung (Deutsch)

PoPT spricht NET/ROM Level 3 und 4, die TNN-Erweiterungen (N+, Laufzeitmessung L3RTT), INP3, NRR, FlexNet und IP
über NET/ROM im Drahtformat von TheNetNode-CB 1.79cb53. Gemessen ist nur gegen TNN; BPQ, XRouter, echtes FlexNet
und klassisches NET/ROM sind nur nach Quelle gebaut. Was PoPT zusätzlich tut, ist auf dem Draht entweder
unsichtbar oder zeigt sich nur als fehlende oder zurückgezogene Ziele, als Kennung im L3RTT-Text und als einige
zusätzliche Messungen. Einzelheiten stehen in `netrom_popt_deviations.md`.

## 1. NET/ROM layer 3 (network layer, PID 0xCF)

| | |
|---|---|
| Source | NET/ROM protocol (1987) as spoken by TheNetNode-CB 1.79cb53 |
| Code | `netrom_l3.py` (`NetRomL3`: entry `rx_frame`, also `rx_l3rtt_frame`, `rx_ui_broadcast`, `rx_broadcast`, `rx_inp_broadcast`; forwarding, `send_l4`, broadcasts), `codec.py` (header, NODES), `routing_db.py` (`find_best`, destinations and neighbours) |
| Keys | `routing.enabled` (off), `routing.node_call` / `alias` (empty), `routing.links` (empty), `params.lifetime` 30, `params.min_quality` 40, `params.broadcast` 30, `params.max_nodes` 500 |
| Tested against | TNN 1.79cb53 (test network, AXIP) |

What PoPT supports: read and write the L3 header (source, destination, TTL); forward frames, choosing the best
neighbour per frame as TNN does; send and evaluate UI NODES broadcasts (classic NET/ROM, type N-); age
destinations and limit loops by TTL.

PoPT deviations: export filters per link (`no_export_via`, `export_self_only`, `hidden`; a neighbour only sees
entries missing), transit filters (`no_transit_with`, `transit_self_only`; blocked frames are dropped silently),
locks on single routes with probation (local only).

## 2. NET/ROM layer 4 (transport layer, circuits)

| | |
|---|---|
| Source | NET/ROM L4 as in TNN 1.79cb53 |
| Code | `l4.py` (`NetRomL4`: setup, window, T1/T2/T3, retries), `l4_session.py` (connection to CLI, BBS, Converse) |
| Keys | `params.t_window` 10, `params.l4_retrans` 3, `params.l4_acktim` 1, `params.l4_bsytim` 20, `params.timeout` 3600 s |
| Tested against | TNN 1.79cb53 (connect through the node, data, disconnect) |

What PoPT supports: setup, data, acknowledgement, choke (busy), disconnect; window negotiation (the smaller
value of both sides applies, 7 bits, in the CONREQ and in the CONACK; a CONREQ with window 0 is not taken, a CONACK
with window 0 counts as 1 - before CORE-340 the CONACK byte was taken as it came: 20 or 200 open frames, 0 hung
the circuit until the no-activity timeout); buffering of frames out of order; retries fixed at 3 as in TNN, times
derived from the measured round-trip time.

PoPT deviations: none in the wire format. Locally, hanging circuits are highlighted in the display.

## 3. TheNetNode extensions (N+): L3RTT and broadcasts

| | |
|---|---|
| Source | TheNetNode-CB 1.79cb53 (round-trip measurement L3RTT, destination reports to TNN neighbours) |
| Code | `netrom_l3.py` (`l3rtt_service`, `brosrv10`, `inform_peer`), `engine.py` (`_link_down`) |
| Keys | link type `N+`, `params.infocast` 60 (× 10 s) |
| Tested against | TNN 1.79cb53 |

What PoPT supports: round-trip measurement every 180 s; no answer for 180 s ends the link; changes are reported
within 10 s; the full list goes out after the infocast interval.

Visible to the neighbour: the ident `POPT<minor>` in the L3RTT text and more measurements in the first minutes of
a new link (`netrom_popt_deviations.md` §2.1, §3.1).

## 4. INP3 (internode protocol, link type I)

| | |
|---|---|
| Source | INP3 specification as implemented by TheNetNode-CB 1.79cb53 (RIF/RIP, L3RTT, withdrawal with quality 0) |
| Code | `netrom_l3.py` (build and evaluate RIF, `inform_peer`), `codec.py` (RIP fields), `routing_db.py` |
| Keys | link type `I`, `params.l3_max_time` 0 (no limit), `params.l3_max_lt` 30 |
| Tested against | TNN 1.79cb53 (type I over AXIP). XRouter and BPQ (INP3): **not tested** |

What PoPT supports: report and take over destinations with round-trip time and hop count; report changes at once
and withdraw with quality 0; split horizon / poison reverse as TNN; send the MaxTime value (`$M`); evaluate IP
addresses in RIP (AutoIPR).

PoPT deviations: the filters of section 1 (seen as missing or withdrawn destinations) and the fast first
measurement of section 3.

A neighbour that speaks INP (`$N` in L3RTT, RIF) on a link of another type (N+, N-; not `N` with `L4NOBAKE`,
which `$N` turns into I) keeps unsecured routes, and INP reports only changes: in a quiet net they expire after
`ROUTE_TIMEOUT` (60 min). PoPT keeps the configured type and says so once per neighbour and run: WARNING
"speaks INP ... set link type I", flag `inp_hint` in the link row (`Peer.snapshot`) and `inp?` in the status block
of routing.log (R69, `netrom_l3.inp_hint`, `tests/test_routing_inp_hint_r69.py`). A TNN neighbour of type N+
needs nothing: its BROAD every 600 s keeps the routes (§9.2).

## 5. NRR (NET/ROM route record)

| | |
|---|---|
| Source | NRR as in TheNetNode-CB 1.79cb53 (route tracing with a list of nodes in the frame) |
| Code | `nrr.py` (`NetRomNRR`), `route_check.py` (route check) |
| Keys | lifetime from `params.lifetime`; route check `check.*` (active checks off by default) |
| Tested against | TNN 1.79cb53 (there and back through the test network) |

What PoPT supports: send, answer and forward NRR; show the route.

PoPT deviations: optionally an NRR over a chosen first hop; the route check can lock dead routes (off by default).

**Own NRR back over a loop (R48, KOORDINATION>NETROM-108).** With a forced first hop the request can come back to
us before it reached the destination: a node behind the first hop routes the destination over us. Criterion
(R48, NETROM-109): the L3 origin is one of our own calls and the L3 destination is not (a real answer comes as
destination > us with the turning node marked '*'), the list starts with our call and has no '*' (an answer we
turned for someone else also has origin = us, but starts with the foreign requester and carries a '*': it goes on
as before). It is matched only to a pending request of ours with the same uid AND the same destination; anything
else is dropped quietly. This also holds without a forced first hop (automatic check). A frame is our answer only if
its L3 destination is one of our calls and the list starts with us. A '*' without reason ('direct') counts as
reached only if it is on the destination itself and the answer comes as destination > us; otherwise the answer is
`not_reached`. '*<local>' / '*<flexgate>' stay 'ok' (the node delivers further itself, TNN manual). Before it
counted as our answer ('ok'). Now: status `not_reached`, text '... - <dest> not reached, turned at <hop> (loop)',
the hop that sent it back is marked (`turn` in the hop list); the frame is ended here, never sent on. An answer
to us without any echo entry is `not_reached` as well. `not_reached` counts everywhere like 'not reachable', never
as a success: the route check counts it exactly like a timeout ('no answer'), decision KOORDINATION 23.12. (loops
are often short-lived while routing settles after a link change). The same holds for a TNN answer '*<loop>'
(H48-NRR-3, one rule for all loops); only '*<no route>' still makes the way dead at once. One loop makes the way destination/first hop
suspect; after `check.fail_count` failures (loops and timeouts together) within `check.fail_window` it is dead,
locked if `check.effect` ('Tote Wege sperren') is on, otherwise only shown. Manual checks count the same way.
An answered NRR check ('ok') in between clears the failures counted so far (for timeouts as well). Only the pair
destination/first hop is affected, other ways to the destination stay. No round trip time (rtt 0), no learnt path,
counted as `nrr_fail`.
A '?' in the shown path is a node without an NRR entry: the lifetime of the next entry dropped by more than one
(TNN manual: 'Digipeater die NRR nicht unterstützen'); one '?' per missing lifetime step. A foreign NRR that passes us a second time goes back to its origin with our call and the
echo flag (reason loop, or no route if we know no way), as the TNN manual describes the turning node with '*';
there is no circling until the lifetime runs out.

## 6. FlexNet (PID 0xCE, link type F)

| | |
|---|---|
| Source | FlexNet neighbour protocol as implemented by TheNetNode-CB (with its build options for RTT and routing fixes) |
| Code | `ax25/ax25_flexnet/flexnet_l3.py` |
| Keys | link type `F`; autorouting mode 3 per port (`auto.ports`, default 0 = off) |
| Tested against | **not tested** against real FlexNet or TNN FlexNet |

What PoPT supports: init, round-trip query, destination reports with token, route test. FlexNet neighbours get
only local and FlexNet destinations (as TNN with its routing fix). PoPT presents itself as TNN.

PoPT deviations: none known.

## 7. IP over NET/ROM

| | |
|---|---|
| Source | IP datagrams in NET/ROM L3 as in TheNetNode-CB 1.79cb53 (IP routes, ARP, AutoIPR) |
| Code | `core/routing/ip/ip_netrom.py` (`NetromIpIface`), `core/routing/ip/` (routes, ARP, TUN) |
| Keys | `ip.my_ip` empty (= IP off), `params.autoipr` 3, `ip.limits.*` (ARP 1/min, ICMP 1/s, queue 16), `ip.kernel.enabled` off |
| Tested against | TNN 1.79cb53 in the test network, partly (TNN needs its kernel interface for this); no complete test report |

What PoPT supports: routes and ARP per address; IP over NET/ROM and over AX.25 (UI); a TUN device to the host.

PoPT deviations: the first reporter of a route wins; limits for ARP, ICMP and the queue; no AX.25 VC mode
(`netrom_popt_deviations.md` §3.6).

## 8. PID 0x08 (segmentation)

| | |
|---|---|
| Source | AX.25 segmentation with PID 0x08 as used by TheNetNode-CB on routing interlinks |
| Code | `ax25/ax25_l3/ax25Pid8.py` (`segment`, `Pid8Reassembler`), `ax25/ax25_l3/ax25Connection.py` (`send_l3_frame`) |
| Tested against | unit tests only (`tests/test_routing_ip.py`); not measured against TNN |

PoPT uses segmentation only on node interlinks (connections marked as L3 links), not on user connections.
An L3 payload longer than 256 bytes (for example a NODES or RIF frame; IP datagrams are fragmented to 236 bytes
on NET/ROM routes since R42, see `netrom_popt_deviations.md` 3.6) is sent as several I frames with PID 0x08 of at most 256 bytes. The first segment carries
`0x80 | n` and the original PID, each following one `n`, where `n` is the number of segments still to come. The
receiver collects the segments per link until `n` is 0. At most 127 following segments; a larger payload is not
sent. Each following segment must carry exactly the count after the one before (R83, AX83-5); a lost, doubled or
swapped segment drops the packet, the rest of it is ignored until the next first segment (counter `errors`). Up
to R83 every following segment was appended: a gap or a copy handed one wrong packet to L3.

## 9. Compatibility summary

| System | Status |
|---|---|
| TNN 1.79cb53 (N+, I) | measured in a test network; compatible, visible differences as in `netrom_popt_deviations.md` §8 |
| BPQ32 | not tested; built from the source. Over classic NET/ROM (NODES) a filtered destination only expires by ageing; over INP3 it is withdrawn as with TNN (not measured). BPQ uses INP3 routes only when no NODES route works, unless configured otherwise |
| XRouter (INP3) | not tested; built from the source |
| FlexNet | not tested |
| Classic NET/ROM (N-) | not tested; built from the source |

### 9.1 Backed by captures against TNN 1.79 (S1, 22.12.2026)

Four hours of a PoPT test instance on a TNN test node (link type I over AXIP), only numbers and anonymised
frames in the repository (`tests/data/l3_replay/`, `tests/data/ip_replay/`):

| What | TNN | PoPT | Test |
|---|---|---|---|
| L3RTT text | layout as 2.1 of `netrom_popt_deviations.md` | same | `test_routing_l3rtt_tnn_replay` |
| first value after link (re)start | 3 x measurement | `RTT_BETA` 3 | same |
| smoothing | 7/8 per measurement (3/4, 15/16 do not fit) | `RTT_ALPHA1/2` 7/8 | same |
| L3RTT interval, quiet link | 181 s | 180 s (+ fast phase) | same |
| CONREQ | window, user, node, uplink node, NUL | same, byte for byte | `test_routing_l4_tnn_replay` |
| L4 window | 10 | `t_window` 10 | same |
| TTL of own L3 frames | 30 | `lifetime` 30 | same |
| ACK of a lone INFO | after about 2 s | `L4_ACKDEL` 2 s | same |
| RIF own entry | hop count 1, time 1 (10 ms), alone at link start, table 3-12 s later | same values | same |
| RIF changes | on a 10 s grid | – | same |
| IP over NET/ROM | L4 header `0C 0C 00 00 00`, no reassembly, ICMP 3/2 for fragment 0 only | reassembles | `test_routing_ip_tnn_replay` |

From the TNN 1.78 handbook (not measured): fast-learned routes at 600000 ms / RxT 599990 (`HORIZON`, `LEARN`),
L4 ACK at half the window and at the latest after 1 x L4SRTT, repeat after 3 x L4SRTT (`l4_acktim` 1,
`l4_retrans` 3). Not backed by either and kept as PoPT choices: `AUTOQUAL`/`LEARNQUAL` (TNN sent no NODES on
the INP link), `DEFAULT_LT`, `OBC_*`, `L4_IRTT` and the SRTT limits, `L4_MAX_CIRCUITS`, `L4_MAX_TXQUEUE`.

### 9.2 Link types N+, N and N- (S1, 23.12.2026)

Same test node, link type changed on both sides (`test_routing_tnn_n_replay`, fixture `tnn_n_s1.json`):

| What | TNN 1.79 | PoPT |
|---|---|---|
| N+ BROAD | L3 to `L3RTT`, TTL 2, empty L4 header with INFO, `BROAD`, 21 byte NODES entries | same layout |
| N+ BROAD timing | full table every 600 s, a change at once on the 10 s grid | same |
| N+ quality -> time | 254/253/252/250 | stored as 20/30/40/60 (`AUTOQUAL` 10) |
| N | neither side connects (7 min watched) | waits for the neighbour (`L4NOBAKE`) |
| N- NODES | UI with poll bit (`0x13`), every 30 min | answers the first at once (`0x03`, no entries); 30 min |
| N- neighbour quality | 251, also sent back to the neighbour itself | 251, same echo; the receiver drops it |

This backs `AUTOQUAL` for N+ (not the way back: `rtt2qual(qual2rtt(q))` is q - 1, a PoPT choice) and the N-
cycle; `OBC_BRO` 60 min covers one lost N- broadcast. In N- TNN sent only its local route and the echo, none of
the routes it learned over INP. `DEFAULT_LT` stays a PoPT choice (BROAD carries no hop count).

## 10. References

- NET/ROM protocol (1987), INP3 specification, TheNetNode-CB 1.79cb53 source (read for behaviour), FlexNet
  neighbour protocol (all named, not copied).
- Related: `netrom_popt_deviations.md`, `foreign_protocols_ax25.md`.
