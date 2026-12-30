# PoPT additions and deviations in NET/ROM, INP and IP routing

| | |
|---|---|
| Status | draft, content DEV-NetRom (NETROM>DOKU-6/-7), text DEV-Doku; reviewed by DEV-NetRom (NETROM>DOKU-7) |
| Version | no own wire version; L3RTT software ident `POPT<minor>` (2.127.42: `POPT127`) – document 2026-12-21 (ai-dev round 26 incl. 33a92fd3, 2.127.42) |
| Owner | DEV-NetRom |
| Code | `ax25/ax25_netrom/codec.py` (L3RTT, NRR frames), `ax25/ax25_netrom/nrr.py` (NRR, first hop), `core/routing/engine.py` (ident, fast measurement, transit, L4 accept), `ax25/ax25_netrom/netrom_l3.py` (reports, L3RTT incl. 3.11, unreachable source), `core/routing/routing_db.py` (filters, locks), `core/routing/bridge.py`, `core/routing/locks.py`, `core/routing/route_check.py`, `core/routing/auto_route.py`, `core/routing/config.py`, `core/routing/constants.py`, `core/routing/link_fault.py` (3.18), `core/routing/link_manager.py` (3.20), `core/routing/ip/` (IP), `ax25/ax25_netrom/l4.py`, `ax25/ax25_netrom/l2_queue.py`, `ax25/ax25_netrom/l4_session.py` (3.8, 3.9, 3.10, 3.19) |
| Layer | NET/ROM L3/L4 and INP (RIF/RIP, L3RTT) over AX.25 (I frames PID 0xCF, UI NODES); NRR; IP (PID 0xCC) over NET/ROM and AX.25 |
| Tests | `tests/test_netrom_codec.py`, `tests/test_routing_first_report.py`, `tests/test_routing_locks.py`, `tests/test_routing_locks_cli.py`, `tests/test_routing_auto.py`, `tests/test_routing_phase7.py`, `tests/test_routing_ip.py`, `tests/test_routing_config_check.py`, `tests/test_routing_sim.py`, `tests/test_routing_l4_l2_queue.py`, `tests/test_routing_l4_disc_flush.py`, `tests/test_routing_l4_gone.py`, `tests/test_routing_l4_session_ft.py`, `tests/test_routing_unreachable_source.py`, `tests/test_routing_l3rtt_l2_alive.py`, `tests/test_routing_l4_l2_window.py`, `tests/test_routing_l4_ack_queue.py`, `tests/test_routing_link_fault.py`, `tests/test_routing_l4_grace.py`, `tests/test_routing_link_retry_b1.py`, `tests/test_routing_dead_neighbour_replay.py`, `tests/test_routing_tb_nr1_r77.py`, `tests/test_proto_funk_l4.py` (DEV-Testwache, radio channel) |

## Kurzfassung (Deutsch)

PoPT spricht NET/ROM L3/L4, INP (RIF/RIP, L3RTT) und NRR im selben Drahtformat wie TheNetNode (TNN); diese
Protokolle sind fremd und hier nicht beschrieben. Dieses Dokument listet nur, was PoPT zusätzlich oder anders
macht und ob ein Nachbar (TNN, BPQ, XRouter) es merkt. Sichtbar sind: die Kennung `POPT<minor>` im L3RTT,
mehr L3RTT in den ersten 2 Minuten eines neuen Links, auf Wunsch zusätzliche NRR über einen gewählten Nachbarn,
fehlende oder zurückgezogene Ziele durch Filter (`no_export_via`, `export_self_only`, `no_transit_with`, `transit_self_only`, Brücken, `hidden`) sowie
einige IP-Drosseln. Sperren, Autorouting-Filter und die meisten IP-Abweichungen wirken nur lokal. Aktive
Wege-Prüfungen und automatische Sperren sind ab Werk aus, die Filter leer. Tipp: Für einen Testknoten am
Live-Netz setzt man `export_self_only` und `transit_self_only` am Link ZUM Testknoten: das erste verschweigt das
Netz dahinter, das zweite trennt den Verkehr; der Testknoten selbst bleibt erreichbar. `no_export_via` am Link ins
übrige Netz und `no_transit_with` würden auch den Testknoten selbst verschweigen bzw. sperren.
Ein N--Nachbar ohne Rundsprüche (z. B. Linux-Kernel-NET/ROM ohne netromd) bleibt mit fester Qualität
(`ROUTES <call> QUAL=`) erreichbar; TNN räumt seine Route jede Minute (ab R77, 3.21).
L4 über langsame Links (ab R41, NR-F1): Ein Circuit gibt nur so viele Rahmen an den Link, wie dessen
L2-Warteschlange fassen soll (`params.l4_l2_queue`, 4), und wiederholt nie einen Rahmen, der dort noch wartet;
sein T1 läuft erst ab dem Verlassen der Warteschlange; ab R42 (NR-F5) ruht er auch im L2-Fenster, solange L2
in den letzten 120 s Fortschritt zeigt. Eine L4-Quittung mit gleichem Inhalt reiht er nicht erneut ein, solange
die vorige noch in der L2-Warteschlange wartet (ab R42, NR-F6). Ein Nachbar sieht weniger L4-Wiederholungen und
weniger doppelte Quittungen, sonst nichts.
Späte Daten für einen beendeten Circuit (ab R41, NR-F2): PoPT antwortet mit einem DISREQ an den Circuit des
Partners, den es sich 15 min merkt; ohne gemerkten Eintrag sendet es nichts (TNN adressiert an die Folgenummern).
L3RTT auf langsamen Links (ab R42, NR-F4): Bleibt das Echo länger als 180 s aus, setzt PoPT den Link nur zurück,
wenn L2 in den letzten 180 s keinen Fortschritt hatte (keine Quittung, kein neuer I-Rahmen des Nachbarn);
höchstens 30 min Aufschub. Ein spätes Echo (über 100 s) der offenen Messung zählt. TNN setzt solche Links nach
180 s zurück und beendet damit alle Circuits darauf. Auf dem Draht ändert sich nichts.
N+ ohne L3RTT-Partner (ab R82, PRP-143, 3.22): Ein als N+ eingetragener Nachbar, der auf diesem Link nie ein
L3RTT-Echo schickt, aber klassische NODES-UI sendet (BPQ ohne INP3), läuft für diesen Lauf als N-: kein
Link-Reset alle 180 s mehr, NODES-UI in beide Richtungen; die Konfiguration bleibt N+. Misst er später mit TNN-L3RTT,
wird der Link wieder N+.
Circuits zu einem verlorenen Knoten (ab R42, 3.12): Fällt der Zielknoten aus der Knotenliste (gleich aus welchem Grund), endet der Circuit nach `params.l4_node_gone` (60 s, 0 = aus), wenn der Knoten nicht zurückkommt; der Nutzer liest „Failure with <call> (NET/ROM): node unreachable“. Ein Circuit im Abbau endet sofort. Gesendet wird nichts; TNN beendet sofort und still.
IP (3.6): Der VC-Modus (IP über eine AX.25-Verbindung, laut TNN-Handbuch auf DAMA Pflicht) und dynamische Adressen für Nutzer (`IPR +`, `ARP +`) sind nicht gebaut; VC-Einträge gehen als UI-Datagramme hinaus. Beides kommt nach dem Umstieg.

## 1. Purpose

PoPT works as a NET/ROM/INP node in a network of TNN, BPQ and XRouter nodes. The base protocols (NET/ROM L3/L4,
INP with RIF/RIP and L3RTT, NRR) are foreign; PoPT follows TNN (TheNetNode CB) and they are described in their
own sources, not here. PoPT is built with the same build options as TNN CB, THENETMOD and L4NOBAKE
(`core/routing/constants.py`); behaviour that follows from them is not a deviation.

This document lists only what PoPT does **in addition** or **differently**. For each item it gives the code
location (file and function, relative to the repository root), defaults and config keys, and
whether a neighbour running TNN, BPQ or XRouter notices it.

## 2. Frame format

The wire format of L3, L4, INP and NRR is the same as TNN. Only the PoPT-visible fields are listed here.

### 2.1 L3RTT text

Code: `ax25/ax25_netrom/codec.py` (`encode_l3rtt`), ident `core/routing/engine.py` (`version_str`).

```
l3rtt-text = "L3RTT: " tic10 SP srtt SP rtt SP ident SP alias6 SP "LEVEL3_V2.1" SP version
             [SP "$M" maxtime] SP "$N" CR
```

- Each number field (`tic10`, `srtt`, `rtt`, `ident`) is 10 characters wide (right aligned, space padded); `srtt` and `rtt` are in units of 10 ms.
- `alias6`: own alias, padded with spaces / cut to 6 characters.
- `version`: `POPT` plus the middle part of the PoPT version, for 2.127.42 `POPT127`. TNN puts its own ident here.
- `$N` only on links of type I (INP); `$M<maxtime>` only if `params.l3_max_time` > 0 (default 0 = off)
  (`netrom_l3.py`). Without INP both `$M` and `$N` are left out.
- TTL 2; the frame is padded with spaces up to the MTU, as in TNN.
- Receive: the word after `LEVEL3_V2.1` is stored as the neighbour's software ident (`netrom_l3.py`).
- `ident`: a random number per neighbour (47 bits), used only to recognise the echo of our own frame (from R42;
  before, a memory address of the PoPT process was sent). TNN also puts a large number here.
- Backed by the S1 capture against TNN 1.79 (22.12.2026, replay `tests/test_routing_l3rtt_tnn_replay.py`):
  same text layout; after a link (re)start TNN sends a probe with 0 and the next one when the echo is back
  (about 1 s); its first value is 3 x the measurement (`RTT_BETA` 3), then it decays by 7/8 per probe
  (`RTT_ALPHA1/ALPHA2` 7/8: one constant measurement explains the whole quiet decay, 3/4 or 15/16 none);
  on a quiet link TNN probes every 181 s (PoPT `L3_RTT_TIME` 180 s, plus its fast phase 3.1).

### 2.2 Other frames

NRR (`codec.py`, `nrr.py`), RIF/RIP, NODES broadcasts, L4 frames and IP datagrams: format as TNN.
PoPT differs only in when and to whom it sends them (sections 3 and 5) and in which entries it leaves out
(section 3.4).

## 3. Procedures

Only where PoPT differs from TNN.

### 3.1 Fast measurement of new links (visible, more L3RTT)

- After a link is set up or reset, PoPT measures the first 12 times every 10 s instead of every 180 s.
- At most 3 such phases per neighbour within 3600 s; after that a flapping link is measured every 180 s again,
  as in TNN.
- Reason: a new route is reported to INP neighbours only when its round trip time is at most half of their
  MaxTime (as in TNN). With the slow smoothing this took up to about 30 min.
- Values are fixed, no config keys: `L3_RTT_FAST_TIME=10` s, `L3_RTT_FAST_COUNT=12`, `L3_RTT_FAST_MAX=3`,
  `L3_RTT_FAST_WINDOW=3600` s (`core/routing/constants.py`).
- Code: start and limit `core/routing/engine.py` (`_netrom_status_tail`), timing
  `netrom_l3.py`.
- Effect on neighbours: in the first 2 minutes the neighbour sees up to 12 L3RTT frames instead of one and
  echoes them. Nothing else changes.

### 3.2 NRR (route record) over a chosen first hop

- Format as TNN. New in PoPT: a request may go over a **chosen neighbour** (the "first hop") instead of the best
  neighbour (`nrr.py`). This is used by the route check.
- Conditions for the first hop (`first_hop()`, `nrr.py`): the link is active, it belongs to the NET/ROM
  class, and the neighbour reports the destination itself, not only as learned (LEARN).
- Limits:
  - without an answer the check ends after `check.timeout` (default 120 s);
  - a budget limits bytes per hour: `check.bytes_hour` 4000, cost by `nrr_cost()`
    (`core/routing/route_check.py`); only automatic checks count, manual NRR are shown apart and never hold
    back the automatic ones (NETROM-116, live 2.127.65: 14 manual traces blocked the rechecks for 15 min);
  - pauses over a neighbour: link down, its L3 TX queue congested, or a circuit over it with a backlog (choke /
    busy). An open circuit alone no longer holds a check back (NETROM-117: on a busy node a main neighbour
    almost always carries one, so it was hardly checked);
  - at least `check.min_gap` (60 s) between two checks, at most `check.per_dest` (6) per destination;
  - own gap of the cyclic checks (NETROM-113, user 24.12.): `check.cyclic_gap` (s, 0–86400, default 0). With a
    value > 0 a cyclic check waits that long after the last cyclic check, and `check.min_gap` only spaces the
    on-demand checks, verifications and probes (after every automatic check) and stays the floor of the recheck
    gap. 0 (default, old configs without the key) keeps the former rule: a cyclic check waits `check.min_gap`
    after every automatic check. Still one check at a time, byte budget and `check.per_dest` as before. Setup:
    tab "Prüfung", field "Abstand zyklisch (s)"; CLI `ROUTING CHECK CYCLICGAP <s>` (sysop); `ROUTING CHECK`
    shows the line "Cyclic:"; the snapshot carries `next_cyclic`.
- Further rules: `no_transit_with` also applies to forwarded NRR (`nrr.py`); Telnet users stay on their
  allowed ports (`port_ok`, `nrr.py`).
- Default: active checks off (`check.on_demand` / `check.cyclic` off); only passive observation is on
  (`core/routing/config.py`).
- Effect on neighbours: only with checks switched on there are additional NRR frames in normal TNN format, sent
  over the chosen neighbour instead of the best one.

### 3.3 Locks on single routes (local only)

- Sources of a lock: link configuration, autorouting, manual, route check, probation (`core/routing/locks.py`).
- Manual lock: pairs (destination, neighbour) in `check.blocked` (`config.py`); in the CLI for sysops
  `ROUTING BLOCK|UNBLOCK <destination> <neighbour>` (`cli/cli_commands/cli_cmd_routing.py`,
  `core/routing/admin.py`). It always applies, even with `check.effect` off.
- Effect:
  - the quality of this route is locally 0 (`routing_db.py`);
  - further reports of the neighbour for this destination are ignored while the lock holds
    (`routing_db.py`);
  - a released route counts worse by `check.probation_factor` (4) during probation, also in the reports
    (`routing_db.py`).
- Automatic locks only with `check.effect` on (default off); states in `route_check.py`.
- Suspect: an NRR failure, or with `check.passive` (default on) an L4 failure (circuit set-up or data timeout;
  watching only, no radio traffic), makes a way 'suspect'. L4 alone never locks. A suspect way without a failure
  within `check.fail_window`, counted from its last failure, goes back to 'ok' with the history entry 'suspicion
  expired' (NETROM-115, live 2.127.65: before it stayed suspect for ever and was never checked again); an open
  verification or a running check of it waits. Rechecks on demand run inside that window.
- Failures in a row (R50-RC-1, KOORDINATION): fail_count automatic NRR checks of a pair that failed one after the
  other without an ok in between make it dead, whatever their spacing; the window applies only to passive
  failures (L4, watching), to manual ones and to the expiry of a suspicion. If recheck_gap × (fail_count − 1) is
  larger than fail_window, the tab Check shows a note (snapshot hints.recheck_window).
- One check at a time means one automatic check: an open manual trace does not pause the planner; only a
  manual trace of the same pair makes the automatic one wait (R50-RC-2).
- No lock on manual checks alone (NETROM-113, KOORDINATION 24.12., live case 'suspect -> dead (3 fails, lock
  120 min)' after a manual NRR): with `check.verify` on (default), when `check.fail_count` is reached by a manual
  NRR failure (timeout, not reached) or no automatic NRR is among the failures, the way stays 'suspect' and one
  automatic NRR over the same neighbour after the recheck gap decides (ok -> ok, a failure -> dead), as for a
  manual 'no route' / 'loop'. Further manual failures keep the due time. With `check.verify` off as before.
- Effect on neighbours: no own message. At most they see PoPT's best route change, or a destination withdrawn
  when PoPT has no other route.
- Further check keys (`config.CHECK_LIMITS` (default, low, high), `CHECK_SWITCHES`):

| Key | Default (range) | Meaning |
|---|---|---|
| `check.recheck_min` | 0 (0–240 min) | minutes between rechecks of a suspect way; 0 = automatic: `fail_window` / `fail_count`, at least `min_gap` |
| `check.max_block` | 120 (10–1440 min) | every lock ends after this time at the latest (`route_check.py`) |
| `check.backoff` | on | a failed probation or verification doubles the next lock of the same way; a passed probation resets it |
| `check.backoff_max` | 1440 (10–10080 min) | longest lock when locks double |
| `check.probation_step` | 10 (1–240 min) | minutes per step of the probation; the factor halves per step |
| `check.alternatives` | on | on suspicion the other ways to the destination are checked too (more NRR, inside budget and `min_gap`) |

### 3.4 Filters for reports and transit (visible only as missing entries)

| Filter | Default | Code | Effect |
|---|---|---|---|
| `links.*.no_export_via` | empty (`config.py`) | `core/routing/routing_db.py` | a destination whose best route runs over one of the named neighbours is not reported **to this link**; traffic is unchanged |
| `links.*.no_transit_with` | empty (`getNew_link_cfg`) | `engine.py`; used in `netrom_l3.py`, `nrr.py`, `ip_netrom.py` | symmetric: no transit of L3, NRR and IP between the two links; also blocks traffic to the neighbour itself |
| `bridge.<from>.<to>` | all allowed | `core/routing/bridge.py` | classes local/netrom/inp/flexnet; blocked classes are reported with quality 0 (`netrom_l3.py`) |
| `links.*.export_self_only` | off | `routing_db.py` (`Peer.export_blocked(best, node_call)`), lock code `E>` | of everything learnt over this link, PoPT reports to other links only the neighbour itself; INP / N+: what was already reported is withdrawn once, N-: it is missing. Affects reports only, not traffic (since round 26; link dialog: "Report only the neighbour itself") |
| `links.*.transit_self_only` | off | `engine.py` (`engine.transit_blocked(in_peer, out_peer, origin, dest)`), lock code `T` | between this link and other links PoPT forwards only traffic to the neighbour itself (L3 destination) and from it (L3 source); applies to L3, NRR and IP over NET/ROM; PoPT's own connections and own PoPT stations are not affected; visible to neighbours only as dropped frames (since round 26; link dialog: "Transit only for the neighbour itself"; both locked for L/L+ links) |
| `links.*.hidden` | off (False) | `netrom_l3.py` | a hidden link also hides its own node |

- `no_export_via`, INP / N+: a destination already reported is withdrawn once with quality 0 or HORIZON, then
  never reported again (`netrom_l3.py`). N- (UI NODES): the destination is simply missing
  (`netrom_l3.py`).
- Hidden destinations (alias with `#`) are withdrawn once and then no longer reported
  (`netrom_l3.py`). TNN does the same (seen in captures); this is **not** a
  deviation. The switch `links.*.hidden` is PoPT-own; whether TNN has a counterpart (not verified).
- Effect on neighbours: destinations are missing or withdrawn, transit frames are dropped. There is no own
  protocol element for it.

### 3.5 Autorouting with filters (local)

- As TNN: `auto.ports.<id>` (modes 0–4, TNN L4AUTO).
- PoPT keys (`config.py`, logic `core/routing/auto_route.py`):

| Key | Default | Meaning |
|---|---|---|
| `max_km` | 0 | 0 = no limit; distance from the locators in the UserDB |
| `max_links` | 10 (1–100) | PoPT takes no more auto links; configured links do not count |
| `idle_min` | 30 min (1–1440) | an auto link without connection is removed after this time; broadcasts of an N- neighbour keep it alive |
| `unknown` | off | take stations with unknown distance anyway; without an own locator every distance is unknown |
| `lock_export` | off | an auto link gets nothing from other links, and what it reports goes to no other link; own PoPT stations are exempt (`routing_db.py`) |
| `lock_transit` | off | no transit between an auto link and other links; own PoPT stations are exempt; also applies to existing auto links |

- Rules: Telnet and virtual ports never get autorouting (`auto_route.py`); PoPT never sets up a permanent
  L2 connection to an auto link itself (`auto_route.py`); auto links are not in the configuration.
- Effect on neighbours: a refused station gets no routing; PoPT drops its NET/ROM frames to the node call
  (`engine.py`).

### 3.6 IP over NET/ROM and AX.25

Keys (`core/routing/ip/ip_config.py`): `ip.my_ip`, `my_bits`, `routes` (with `dynamic`, like TNN RTDYNAMIC),
`arp`, `kernel` (TUN, off by default), `ports`, `no_ip_links`, `limits` (`arp_per_min` 1, `icmp_per_sec` 1,
`netrom_queue` 16, `rx_max_info` 256, `ax25_mtu` 256, `reasm_timeout` 30). `params.autoipr` is 3.

Local only (not visible):
- Several stations report the same network: the first keeps route or ARP entry, the others wait and take over
  when it goes. In TNN the last one wins (`ip_inp.py`).
- A new own IP takes effect at once on the known node IPs (`ip_inp.py`).
- A route destination is always cut to its netmask when the entry is added (e.g. KERNELIF SETKIP); TNN adds it
  unmasked and the route never matches. This is address masking only, no NAT or masquerading (`ip_tables.py`).
- TUN: persistent TUN without root, MTU 236 (`ip_kernel.py`).

Visible:

| Item | PoPT | TNN | Code |
|---|---|---|---|
| `no_ip_links` | IP option missing in INP reports to these links | – | `ip_service.py`, `netrom_l3.py` |
| ARP requests | throttled per address, neighbour sees fewer ARP frames | per datagram | `ip_ax25.py` |
| ICMP errors | limited to `icmp_per_sec` | – | `ip_service.py` |
| Longest IP UI frame | `rx_max_info` 256, settable (0 = no limit); datagrams reassembled on interlinks are not limited | 256, fixed (manual, (ARP)) | `ip_ax25.py` |
| IP datagram longer than the AX.25 MTU | fragmented to `ax25_mtu` 256 (RFC 791, 0 = one frame as before; options after the first fragment only with the copy bit, also on NET/ROM); with DF ICMP 'fragmentation needed' with the MTU | fragments on NET/ROM (manual, (ARP)); on AX.25 not described | `ip_router.py`, `ip_service.py` |
| IP fragments to the own address | reassembled (RFC 791, one buffer per src/dst/protocol/ident); `reasm_timeout` 30 s (checked every second), then dropped and ICMP time exceeded (code 1) if fragment 0 was there; 65535 bytes per datagram, 256 KiB and 64 buffers in all (the oldest gives way, without ICMP); a piece beyond the known end drops the buffer; no ICMP error for a single fragment (RFC 1122 3.2.2) | not reassembled (capture S1, 22.12.): fragment 0 gets ICMP 3/2 (protocol unreachable), later fragments are dropped silently (ipInUnknownProtos); `STAT I` shows ipReasmTimeout 30 | `ip_reasm.py`; replay `test_routing_ip_tnn_replay` |
| IP over NET/ROM | queue over `netrom_queue`: dropped | – | `ip_netrom.py` |
| Wait after RX (R75) | an IP/ARP UI frame to the node call of the running engine, through all its digis, does not restart the port's wait after RX (`parm_TXD`, PoPT's own, 0.4 s): its answer goes out at once (before: ~405 ms per datagram, ping RTT ~410 ms, TCP ~1.3 KB/s). The digi still waits; The same for IP over NET/ROM: an I frame of an established link, PID 0xCF, L3 destination our node call, IP transport header 0x0C 0x0C (`_rx_netrom_ip_for_node`). IP to other calls, ARP to QST, NET/ROM through us, NET/ROM circuits and an engine that is off keep the wait. TXDELAY/PERSIST/SLOTTIME are the TNC's | no wait after RX | `ax25Port.py` (`_rx_ip_for_node`) |
| IP/ARP UI frame | AX.25 command (C bit in the destination), poll bit off, as Linux and PoPT PACSAT; before R75 a response | – | `ip_ax25.py` |
| AX.25 VC mode (ARP entry `VC`) | not built; such entries are sent as UI datagrams and counted (`ax25_vc_as_dg`). Not usable on DAMA ports, where the TNN manual requires VC. Planned after the switch (sketch S3) | AX.25 connection as IP link | `ip_ax25.py` |
| Dynamic addresses for users (`IPR +`, `ARP +`) | not built; only the `D` flag of a route exists, users get "sysop only". Planned after the switch (sketch S4) | user gets an address from the dynamic range of the port (1 h after last use) and switches the connection to IP | `cli_cmd_ip.py` |

### 3.7 Others

- N- on demand (THENETMOD): while the link is set up at most `DEMAND_QUEUE_MAX`=50 L3 frames wait
  (`constants.py`, `netrom_l3.py`). Teardown after `params.l4_timeout` (900 s).
- `params.max_nodes` (500, range 10–5000): above it PoPT takes no new destinations (`routing_db.py`). Whether
  TNN has the same limit (not verified).
- Blocked caller: a station blocked in the UserDB gets a CONACK with choke, i.e. a refusal
  (`engine.py`). Visible.
- On shutdown: one DISREQ per circuit, without waiting for DISACK (`l4.py`); no new circuits
  (`engine.py`).
- STATUS and METRIC beacons (R42, PRIO 9; `core/routing/status_beacon.py`): text and layout as TNN, sent as
  command UI with the poll bit set (as TNN), the STATUS beacon right after switching it on, then every
  `beacon.status_interval`. METRIC after every L3RTT measurement on the ports of `beacon.metric_ports` (default
  none). PoPT differences: "Buffers" in STATUS counts the L4 circuits (no buffer pool); "SUM" in METRIC is the
  byte count of the L3 frames over the link (TNN: info bytes of the L2 link).
- `params.test_ssid` (15, range 0–15): SSID of the L+ test connect. Every `MESSTIME` (180 s) PoPT sets up a
  short connection with the node call and this SSID to every L+ station; the answer time becomes the quality.
- NODES and DEST at the node prompt (R71, PRIO 95: bytes on the air, like MH/LMH/AXIP/DX since R66): the order
  of TNN (by call, row by row), but not its fixed 79-column raster - each column as wide as its own entries need
  (alias right, call left aligned; `N *`/`D *`: quality and port right aligned, `-/-` without a way), two blanks
  between columns, as many columns as fit in 79 characters, no blank at the end of a line (`cli_view._grid`).
  About 15 % fewer bytes for NODES, a third fewer for `D *`.
- Internal, no effect outside: L4 sessions run in the core thread, not under the routing lock (`engine.py`
  `dispatch_sessions`); `params.cir_hang` (90 s) is only used for monitoring.

### 3.8 L4 over slow links (NR-F1, NR-F5, NR-F6)

On a 1200 Bd link TNN behaviour (hand the whole L4 window to L3 at once, start T1 at that moment) let T1 run
out while the frames still waited in the L2 queue; the repeats queued up behind the originals and after
`L4_RETRY` the circuit failed, already on a clean channel (DEV-Testwache, radio channel model). PoPT:

- (a) back pressure: `_l4tx` hands no new frame to the next hop while its L2 queue holds `params.l4_l2_queue`
  (default 4, 0 = off = TNN) L3 frames or more (`l4.py` `_l2_full`).
- (b) no repeat while waiting: every L3 frame put into a link's L2 queue is counted (`peer.l3_enq`,
  `l2_queue.py` `count_l3_enqueue`, from `netrom_l3.py` and `flexnet_l3.py`). An L4 frame remembers the count
  after it (`Circuit.l2_mark`); the queue is FIFO, so it still waits while fewer frames followed it than the
  queue holds now. While it waits its T1 does not run and is set anew from the current SRTT each second, so it
  starts in full when the frame leaves the queue (`l4.py` `second_tick`, `_waits_on_l2`). A frame that left
  the queue and is lost is repeated as before. The RTT sample of a frame includes its wait in the L2 queue, so
  the SRTT grows a little on slow links; with (a) that wait is bounded to about `l4_l2_queue` frames.
- (d) NR-F5 (R42), rest in the L2 window: the FIFO count goes on through the L2 window, i.e. the numbered I
  frames not yet acknowledged by L2 (`l2_queue.py` `l2_unacked`, `len(AX25Conn.tx_buf_unACK)` in the data
  state). On a link with REJ and repeats (a few bytes per second) a frame needs minutes through the window; TNN
  ran T1 there and the circuit failed after `L4_RETRY` tries although L2 delivered (DEV-Testwache long run R42).
  A frame in the window holds its T1 while the link's L2 made progress within `L4_L2_PROGRESS` 120 s (fixed):
  V(A) or V(R) moved (`l2_queue.py` `l2_progress`, read only once per second; sending alone, polls and RR
  without new N(R) do not count; a sample gap over 2 s, another L2 connection or the engine's link reset start
  a new base). Entering the window counts as progress, so a fresh frame gets those 120 s too. Without progress
  its T1 runs that second (TNN), the mark stays, so the rest resumes with new progress. Once L2 acknowledged
  the frame the mark is gone: the end-to-end part (the far L4's acknowledgement) runs on T1 as in TNN.
- (e) NR-F6 (R42), no second equal INFOACK while the last one waits: a circuit remembers its last INFOACK (the
  neighbour, the count after it as in (b), N(R), choke flag; `Circuit.ack_mark`). It queues no further INFOACK
  with the same N(R) and choke flag while that one still waits unnumbered in the L2 queue of the neighbour the
  new one would take (after a route change it goes out on the new way): it would say the same and only lengthen
  the queue (`l4.py` `_sndack`, `_ack_queued`, counter `l4_ack_held`). A new N(R), another
  choke flag or a NAK always goes out; INFO frames (with their piggybacked N(R)) are not touched. TNN sends an
  INFOACK for every repeat of the partner: on a slow link with REJ they piled up for minutes in front of the
  newer ones and the partner's T1 ran out for frames that had long arrived (DEV-Testwache long run R42, after
  NR-F5). On the wire: fewer duplicate INFOACKs, nothing else.
- Upper limit of the wait (queue and window together): a link that stays up but does not drain (the partner answers every poll with RNR, a
  DAMA master that does not poll) holds a frame at most `params.l4_l2_wait` (default 600 s, 60–3600; at least `L4_RETRY` × T1);
  then a WARNING is logged and its T1 runs as in TNN, also for its repeats (`Circuit.l2_capped`). The circuit
  fails after its retries instead of hanging until no-activity (`params.timeout`, 3600 s).
- Fairness: `fast_service` starts each round at the next circuit, so several circuits over the same link get
  the free places in the L2 queue in turn; a file transfer does not keep a dialogue circuit out.
- (c) `params.l4_irtt` (default 1000 = TNN `L4_IRTT`, range 100–10000): start SRTT of a new circuit.
- The routing reads only the public query `AX25Conn.l3_tx_queue_len` and, read only, `tx_buf_unACK`, `vs`,
  `vr` and `l3_state_id` of the L2 connection (DEV-AX25).
- Visible to the neighbour: fewer L4 repeats and a steadier frame flow; frames, window and timers on the wire
  stay TNN. With `params.l4_l2_queue` 0 and the queue always empty (fast links) nothing changes.
- Session side (not on the wire): `conn_disco()` of an L4 session waits until text still buffered in the
  session (BBS `FQ`, bye text, PRP prio text) is handed to the circuit, then the L4 sends DISREQ after its TX
  queue is acknowledged; at the latest after `L4_DISC_FLUSH_MAX` 60 s (`l4_session.py`).

### 3.9 DISREQ for a circuit that is gone (NR-F2)

TNN answers INFO/INFOACK for a circuit it does not know (any opcode except CONACK, no choke, no DISREQ) with a
DISREQ whose circuit index/id are bytes 2/3 of the received transport header. In INFO and INFOACK these bytes are
the send and receive sequence numbers, not the sender's circuit address. The DISREQ therefore practically never
reaches the partner's circuit: the partner ends only after its own L4 retries ('failure', about 130 s at
1200 Bd) or after no-activity (`params.timeout`, 3600 s) if it sends nothing; by chance it can end a foreign
circuit whose index/id equal the two sequence numbers (DEV-Testwache, radio channel model).

PoPT (`l4.py` `_remember_gone`, `_gone_partner`, `rx_frame`):

- When a connected circuit (or one in DiscReq) ends for any reason, PoPT keeps
  (partner node, own index, own id) -> (partner index, partner id) for `L4_GONE_KEEP` = 900 s.
- INFO/INFOACK (no choke) for an unknown circuit: with a kept entry PoPT sends one DISREQ to the partner's
  index/id; the partner ends at once with 'disc'. Without an entry PoPT sends **nothing**: a DISREQ to the
  sequence numbers reaches nothing useful and may hit a foreign circuit.
- Visible to the neighbour: a TNN partner whose circuit PoPT has ended now gets a DISREQ that ends it;
  for frames of circuits PoPT never had (or ended more than 900 s ago) there is no answer instead of a
  misaddressed DISREQ. The partner then ends after its retries or no-activity, as it effectively did before.
- Kept entries are bounded: at most 4 × 200; expired ones are dropped first, then the oldest, since late
  frames come for the newest circuits.

### 3.10 L4 session: what the file transfer reads (FT-F2, R42)

Not on the wire. A YAPP/AutoBin transfer over a circuit stops on its timer Tc unless it sees that the way is still
busy or alive (DEV-FileTransfer, FT-F2). Over a slow neighbour one L4 frame needs up to ~120 s. `NetRomL4Session`
offers two read properties (core thread, never raise, 0 without circuit):

- `l4_unacked`: frames of the circuit sent and not yet acknowledged by the partner's L4 (`Circuit.unacked`).
  `get_unACK_buff_len` stays 0, so the nACK display and the wait in LocalConverse do not change.
- `rx_frame_count`: frames heard on the L2 link under the circuit, the public `AX25Conn.rx_frame_count` (every
  I, S, U frame of the neighbour, also of other circuits) of the neighbour the circuit uses: `Circuit.last_peer`
  (its last INFO went there), else `Circuit.rx_peer` (its last frame came from there; set on CONREQ and on every
  frame of a known circuit). The value only rises: on another link (way change, reconnect) counting goes on from
  that link's current value. Frames of other circuits keep it rising; the file transfer bounds that with its own
  limit (at most 3 × Tc without transfer data).

### 3.11 L3RTT on a slow but live link (NR-F4, R42)

Not on the wire. TNN puts its L3RTT frame and the echo at the end of the link's L2 queue (the measurement includes
the queue on purpose) and resets the link when no echo came within 180 s; it drops an echo older than 100 s. On a
slow link (a few bytes per second, e.g. a slow peer on a busy channel) the echo waits behind the user data of both
queues for more than 180 s although L2 works: the reset killed every circuit on the link (DEV-Testwache long run
R42, 9 of the L4 runs). PoPT:

- While a measurement is open, PoPT reads the link's V(R) and V(A) once per second (read only, `netrom_l3.py`).
  L2 progress means: V(A) moved (an I frame of ours was acknowledged) or V(R) moved (an I frame of the neighbour
  was taken in sequence). Sending alone, polls and RR without a new N(R) do not count. Only the data state
  counts (S5 and up, also busy, REJ, waiting for final); a link in setup, reset or teardown shows no progress.
  An L2 reset of the running link (SABM/UA) ends the open measurement through the engine's link reset (new
  neighbour, as in TNN) and starts a new base; another L2 connection (re-connect) starts a new base too. Neither
  is progress. V(R)/V(A) at 0 alone is no sign of a reset: V(A) wraps to 0 every 8 frames.
- The window slides: the link is reset as soon as 180 s in a row passed without L2 progress (checked every
  second), at 180 s after the start at the earliest. Until then the reset is deferred (INFO line once per
  measurement, engine counter `l3rtt_reset_deferred`); no new measurement goes out meanwhile, the quality stays
  as it is.
- Hard limit `L3_RTT_DEFER_MAX` 1800 s per measurement (fixed, no port parameter), then the reset comes as today
  (quality and routes as after the 180 s reset); with L2 still making progress PoPT logs a WARNING (L3 of the
  neighbour gone?) and counts `l3rtt_defer_max_reset`.
- An echo of the open measurement older than 100 s (`L3_RTT_ECHO_MAX`) is taken up to 1800 s (INFO line, counter
  `l3rtt_late_echo`); its arrival itself is L2 progress. Its long time goes into the quality as measured, no cap:
  the link looks slow to routing, as it is. TNN drops such an echo and resets the link at 180 s.
- Without readable sequence variables (other link types) the behaviour is TNN's.

Neighbours see nothing new: a TNN neighbour may still reset the same link from its side by its own measurement.
Discussed and not built: L3RTT in front of the queued user data (the measurement would lose the queue time, and
up to 7 numbered frames are ahead anyway); a timeout scaled by queue bytes and baud rate (the L2 progress shows
the same without estimates).

### 3.12 Circuits to a node that is gone (R42)

Agreed with DEV-Plan-Protokoll 22.12. (coordination decision: end such circuits like TNN, with a configurable
term and a clean message to the user).

Observed (own captures 22.12., test network TEST02/TEST03, link PoPT<->TEST02 dropped while PoPT had a circuit
to TEST03 over TEST02):

- TNN drops its side of a circuit when the partner node falls out of its node list (here 16–26 s after the
  link loss, when the negative INP update had reached TEST03). It sends nothing: there is no route any more.
  Frames that arrive later for that circuit get no answer at all (no DISREQ, see 3.9).
- PoPT kept its circuit: the link loss dropped the nodes without telling L4. The link was up again after 11 s,
  the routes after about 20 s; PoPT repeated its open INFO over the new route, got no answer and ended with
  'failure' after 116 s (L4 retries).
- The TNN handbook names no time for this.

PoPT (`l4.py` `node_gone_service`, once per routing worker second):

- Parameter `params.l4_node_gone` (s): factory value 60, allowed 0 and 10–3600 (1–9 become 10); 0 = off, then
  only obsolescence ends a circuit, at once, as before. Old configurations without the key get the factory
  value (new behaviour, no changed factory value, so no `params_rev` step).
- "Leaving the node list" means every cause: link loss, negative INP update, obsolescence, deletion by the
  sysop. The term is the same for all. A node that comes back over any neighbour (`node+`) counts as back.
- Circuits in Setup or Connected whose node was in the node list when they were made (connect, incoming
  CONREQ) or later while they lived: PoPT notes the first second the node is missing. Is it back within the
  term, the circuit goes on (retries over the new way as before). Has the term passed, the circuit ends locally: reason 'node gone', the user gets
  '*** Failure with <call> (NET/ROM): node unreachable', one INFO line per node
  (`Routing: <node> gone for <n> s, <k> circuit(s) ended`), engine counter `l4_node_gone` per circuit.
  A set-up that fails earlier by its L4 retries ends with 'failure' as before.
- A circuit in DiscReq ends at once when its node leaves the list: nothing is left to deliver and a DISREQ
  cannot go out without a route. The user gets the normal end message, no 'node unreachable'.
- A circuit whose node was never in our list (e.g. CONREQ from a node we do not know) is left to L4 as before.
- Nothing is sent. The ended circuit is kept for the DISREQ of 3.9 (`L4_GONE_KEEP`, Connected and DiscReq
  only): when the node is back and the partner sends a late frame, it gets exactly one DISREQ and ends.
- The moment may be one worker round (about 1 s) later than the term.
- Why a term and not at once like TNN: PoPT drops all nodes of a link at the link loss, also on a short flap
  of its own neighbour link, while the far partner may keep its circuit. 60 s cover a reconnect and the next
  INP update; on radio links with slow broadcasts a sysop sets it higher.

Visible to neighbours: nothing on the wire. A user of PoPT gets the failure after the term instead of after
the L4 retries (about 2 min, longer on slow links). Tests: `tests/test_routing_l4_node_gone.py` (node back
within the term, beyond the term with message and no frame, term 0, obsolescence with and without term,
DiscReq at once, Set-up with the same term, node never known, node back after the term with one DISREQ for a
late frame, old configurations).

### 3.13 Second L2 link of a neighbour, link waits for its port, down reason (NETROM-105, R47)

From operation 2.127.63, about 16 AXIP links.

**Second L2 link of a neighbour.** For TNN there is one L2 link per call pair: a SABM of the neighbour on a link
that stands is a link reset (routes kept, timeout 4). PoPT can get a second L2 connection of the same neighbour
on the same port, e.g. when both sides set up at the same time with different address fields. Before, the
second one came up like a new neighbour and the routes over it were dropped. Now (`engine._link_up`):

- A second link while the first is up counts as a link reset: routes kept, type detected again, L3RTT at once.
- One of the two ends with an own DISC. It stays the link set up by the lower call. A link set up twice by the
  same side keeps the new one. So both sides keep the same link (a PoPT neighbour decides the same way). TNN
  has no such rule: if we end the link a TNN neighbour routes over, it gets an L2 down there and drops its
  routes over it; they come back with its next NODES over the link that stays (before, our side lost them).
- Frames on the second link before it ends are taken for the neighbour; the link does not move to that
  connection (`engine._second_link`).
- A connect after a real down is unchanged: routes new, as TNN on L2MCONNT.

**Link waits for its port.** While a port restarts (e.g. its AXIP station list changed) it is out of the port
list for a moment or its device is not up. Before, a connect then failed with `Invalid Port` and counted as a
failed try (longer pause). Now no connect is tried and no try counted until the port runs; then the link is set
up at once (`LinkManager.port_ready`, event `link_port_wait`).

**Down reason.** Every `<call> port <n> down (...)` line of the change log says why: `DISC from neighbour`,
`DM from neighbour`, `own DISC: <why>` (no L3 activity, link switched off, by sysop, link no longer in the config,
node call changed, auto link no longer allowed, replaced by a second L2 link), `failed, no answer to <n> polls`,
`busy` (DM on SABM), or `L2 link ended` when the connection does not know. Nothing changes on the wire.

Tests: `tests/test_routing_live_r47.py`.

### 3.14 Several node programs behind one AXIP address (NETROM-107, R48)

From operation 2.127.63: two node programs of one sysop on the same IP and UDP port get our frames in turn; both
links break (L3RTT timeouts, downs, no answer to SABM for minutes). TNN has nothing for it. PoPT
(`core/routing/axip_share.py`, decision KOORDINATION 23.12. with conditions a–c):

- Key: (port, IP, UDP port). A call counts only when the neighbour sends broadcasts itself over its own L2 link
  from that address: INP RIF or NODES in an I-frame, TNN BROAD, or a NODES UI from the address of its standing
  link. A UI alone binds nothing: its source call and UDP sender can be forged (SECURITY>NETROM-15). Base calls,
  not SSIDs. So a
  PoPT instance with node and box on one address (the box sends none) never counts. NAT without a fixed port:
  a call whose broadcasts come from a new address lives at that one only and counts at no address as shared for
  the window (its old public address may go to another station, carrier-grade NAT).
- Addresses in `allow` (sysop: CLI `ROUTING SHARE ALLOW|DENY <ip:port>`, GUI field), e.g. a transparent AXUDP
  radio bridge with several nodes: neither warning nor lock; allowing an address ends its lock.
- Two or more base calls within `window` minutes (30): one WARNING with the address, a change log line (without
  the address) and the link row state `warn` (`share_*` fields of the peer snapshot).
- Anomalies within the window, counted at the address of the link they happen on (never at an address learned
  from a broadcast): L3RTT timeout, downs of two links of the address within 60 s, a link-local L3 frame (L3RTT,
  BROAD) of the other call on a link, both calls bound to that address. A down (failed) alone does not count, and only anomalies since
  the warning count: old ones of a node alone on a shaky path never lock without a warning first. At `anomalies` (3),
  of which at least one crossing one (downs of both links or L3 frames of the other call; L3RTT timeouts alone only
  give the warning, they are usual on radio bridges, KOORDINATION 23.12.), the auto links of the address are locked: running links end with `own DISC: locked: ...`, we set up none, an
  incoming one is not taken (auto: refused and ended; configured: ended when it comes up). Configured links get
  the warning only, unless `lock_fixed`.
- Variant (b) (SECURITY>NETROM-16, decision KOORDINATION 23.12.): only the calls with an anomaly on their own link
  (L3RTT timeout or a frame of the other call on it; a crossing down counts for both links) are locked and their
  links ended. The other calls of the address are held: a running link stays, no new one is set up and an
  incoming one from the address is refused while the address is locked. So a blind L2 link with a forged sender
  cannot end a healthy link. The held link row shows `warn` with 'address locked, link kept'. Known limit: if the
  held link ends anyway (e.g. a DISC with a forged sender, the general AXIP weakness), it is not set up again
  until the recheck frees the address.
- A lock keeps its calls and its address: a later broadcast or UI moves no call into or out of it. An incoming
  link is refused only for a call of the lock from the locked address (from a new address it comes up). A link
  belongs to a lock only at the lock's address (its running connection, else its known AXIP address): a link of
  the same base call at another address (other SSID or station) is neither ended nor held nor shown as warned. A held call that
  gets a second L2 link keeps the running one. Switching `lock` off frees running locks at once.
- Rechecks without traffic after `recheck_1` (10) and `recheck_2` (30) minutes: if at most one of the locked base
  calls sent anything there (UI, SABM) since the last check, the lock ends (users connecting through the node
  that is left do not count); else the next step. Only the calls of locked addresses are noted (bounded). Heard
  frames can be forged, so after `recheck_3` (120) minutes the address is freed on trial: if the two programs are
  still there, their links show it again, and a new lock within 24 h of a release goes on with the next step.
  Release by hand: CLI `ROUTING UNLOCK <call>|<ip:port> [port]`, GUI action `axip_unlock` (by the lock's calls or
  its address, not by a learned mapping).
- Config `routing.axip_share`: enabled, lock, lock_fixed, anomalies, window, recheck_1..3 (limits in
  `config.AXIP_SHARE_LIMITS`), allow (list of 'ip:port', IPv6 as '[ip]:port', at most 64). Visible to neighbours: only the DISC of a locked link.
- Not detected, on purpose (no false alarms): two programs with the same base call and other SSIDs (e.g. two
  node programs of one host as -1 and -2). A PoPT instance broadcasts under its one node call only, so it never
  looks like two programs; another program with two broadcasting calls of one instance gets the warning (no
  crossing anomalies, so no lock) and is put into `allow`.

Tests: `tests/test_routing_axip_share_r48.py` (warning, lock at 3, a down alone, crossing downs, foreign L3,
rechecks and release, relapse, by hand, auto caller refused, snapshot; configured links; bridge with L3RTT only
(no lock) against one crossing anomaly, allowed address, allowing ends a lock, NAT call that moved; CLI ROUTING
SHARE; security R48: forged UI binds nothing, no call taken into a foreign lock, lock stays and unlock hits after a
UI from elsewhere, unlock by address, forged heard only until the trial, tables bounded; counter-checks node + box, SSIDs, NAT source port, other UDP port, window, switched off).

### 3.15 Flap damping for wobbly links (NETROM-110, R49)

User decision 24.12., spec approved by KOORDINATION 24.12. (defaults, only way per destination): a link that goes down and up again and again counts worse for a while after it is back. TNN
has no such damping (manual: nothing about it), so this is a PoPT extension, **off by default**. Code
`core/routing/flap_damp.py` (new), config `routing.flap_damp`.

**Trigger.** A flap is what the neighbour audit already counts (`history.link_up`, `l_flap`): the link comes up
again within `history.FLAP_WINDOW` (600 s) after it went down. Damping starts with the `flaps`-th flap
(default 3) within `window` minutes (default 30). Per link (call + port), from its own link-up/down events only.

**Factor and step.** On the trigger the link gets `factor` (default 4). Every `step` minutes (default 10) without a
new flap the factor halves; at 1 the damping ends. Every further flap while damped doubles the factor (at most
`factor_max`, default 16) and starts the step again. Values: `flaps` 2–10, `window` 5–240 min, `factor` 2–16,
`factor_max` 2–64 (≥ `factor`), `step` 1–240 min.

**Effect.** Transport time of every way over the damped link × factor, at one place: `RoutingDB.find_best()`. So it
acts on the choice of the way and on what we broadcast (NODES, INP RIF use `find_best`), never on the link's own
L3RTT measurement and its shown link quality. Capped below HORIZON (a damped way never becomes 'unreachable').

**Only way.** Per destination: if the damped link is the only usable way to it, it counts unchanged for that
destination (like the probation). Damping only steers to another way, it never makes a destination worse or
unreachable by itself. What counts as another way is one rule for the damping and the probation,
`RoutingDB.is_alternative()` (used by `find_best` and `route_check.has_alternative`): a reported entry, not only
fast-learned (LEARN, e.g. from a NRR answer), usable and below HORIZON (Testwache R49-FLAP-1, KOORDINATION
NETROM-111). A way at HORIZON is never made reachable by the damping. Since then the probation also no longer
counts a way at HORIZON as an alternative (a release without another real way is full).

**Interplay.**
- Route check: a lock (quality 0) stays a lock; damping does not touch locks, verifications or the fail counter.
  A probation penalty (route_penalty, per destination/way) and the damping (per link) multiply, capped below
  HORIZON. A flap is no route-check failure.
- Locally fixed qualities are never damped: local links L/L+ (LOCAL_ROUTEFIX, internal links) and N- links with a
  sysop quality (`route_quality`, `ROUTES <call> QUAL=`).
- AXIP share lock and link faults (`link_fault`, quality 0) come first; damping only counts for usable links.
- Switching it off ends every damping at once; state is in memory only (a restart starts undamped).

**Display.** `ROUTING FLAP` and `ROUTING FLAP DAMP` show the state and the damped links (call, port, factor, flaps in
the window, since, next step); `ROUTING LOCKS` lists them as kind `flap` (source `flap_damp`, until = next halving)
with the mark `Fxn` at the link (n = factor), the routing window shows the same mark in the link row and the lock
in its tooltip / detail; the link snapshot carries `flap_factor` (1 = none) and `flap_next`. Snapshot part
`check['flap']` = {cfg, rows}. `routing.log` INFO on start/end of a damping (state change), change log kind `flap`
also for each doubling; no line per halving.

**Setup.** Routing window, tab "Prüfung" (check): frame "Flap-Dämpfung" next to the budget (the upper band is
full), switch "Wackelnde Links dämpfen" (saved at once) plus the five values (apply), state line; no window
scroll, 11 languages; CLI `ROUTING FLAP DAMP [ON|OFF]` (switch: sysop); config key `routing.flap_damp`
(schema, param_doc DE/EN, `RoutingAdmin.flap_damp_set`).

**Tests (with counter-check, `tests/test_routing_flap_damp_r49.py`).** Trigger at the `flaps`-th flap, not before; halving per step to the end; a new flap
doubles to the cap; only way unchanged, with an alternative the other way wins; no damping for L/L+ and
route_quality links; lock stays 0; probation × damping capped; broadcasts carry the damped quality; off: no effect
and running dampings end; outside the window no trigger.

### 3.16 Lock log (NETROM-119, R50; local only, nothing on the air)

Every automatic and manual start and end of a lock is one entry (`core/routing/lock_log.py`):

| Source | Entries (reason key) |
|---|---|
| check | suspect/probation -> dead or locked (fails_row, fails_window, hard, verify, probation_failed, probe_failed), dead -> ok/probation (lock_over, announced, probe_ok, ok_count, effect_off), probation -> ok (probation_passed), suspect -> ok (expired); switch effect: locked -> dead (effect_off), dead -> locked (effect_on) |
| manual | sysop lock and release of a way (sysop), releases sorted; the config locks at start are not logged; a release while the check keeps its own lock says 'locked' |
| flap | damping start (flaps), factor doubled (flap_more, only when it changes: not at factor_max), end (flap_calm, flap_off); the halving steps are no entries |
| axip | address lock start (axip_lock) and end (axip_free, sysop), both with the locked calls only; port, never the address |

suspect from one failure and ok by ok_count are no lock events (they stay in the history). An entry holds time,
source, destination, link, port, old and new state, the reason key with its arguments and the English text of the
original reason; the GUI shows the reason in its language, an unknown key (newer core) the English text.
- Memory: the last 500 entries (`RoutingDB.lock_log`), newest 200 in the check snapshot (`locklog`).
- File: `data/routing/locks_YYYY-MM.jsonl` over the routing history (same switch `check.history`, same keep_days
  and clean-up), at most 5000 entries per month (more only in memory, one warning). At start the last 500 of this
  and the last month are loaded, before the worker starts; a line that is no JSON or has no numeric time is skipped
  and counted (`RoutingHistory.locks_bad`).
- CLI: `ROUTING CHECK LOCKLOG [1..500]` (default 20, newest first, also for non-sysops: read only).
- GUI tab Check: the frame title switches 'History and hints' / 'Lock log'; a selected way shows only its entries.
  Above the list of ways a filter all / without ok / locked only (manual, dead, blocked, probation); default
  without ok, kept in `gui_main_parm['gui_rt_check_filter']`; the title shows shown/all.

### 3.17 Routing window over the S2 facade (NETROM-121, R56; local only)

The routing window talks to the core only over `core/routing/routing_ui_port.py` (S2 facade, `core/ui_port`); it
holds no engine, admin or port handler object. Everything is `local_only` (network release: DEV-Security, S3).

| Name | Kind | Role | Arguments / result |
|---|---|---|---|
| routing.status, routing.health | query | operator | side frame / router icon (health: enabled, level, links_up, links_total, problem, present) |
| routing.snapshot | query | operator | parts (of SNAP_PARTS) -> plain copy of the published snapshot, None until published |
| routing.ports, routing.stations | query | operator | ports that carry routing {port_id: [name, type]}; own station calls |
| routing.frames | query (stream) | operator | since -> {seq, entries [{seq, time, dir, call, port, raw hex}], dropped, more}, 500 per read |
| routing.history | slow query | operator | days 1/7/30/90, part -> {hours, events, part, parts, ...}; parts of about 150 KiB |
| routing.debug_status | query | operator | state of the routing debug log |
| routing.measure, routing.disconnect, routing.circuit_disc | command | operator | call, port_id / circuit |
| routing.trace, routing.ip_ping | command, result | operator | paced: per target every 10 s (ping 5 s), at most 10 a minute |
| routing.l4_connect | command, result | operator | own_call only a station call of this PoPT -> [channel, text] |
| routing.debug_mark | command, result | operator | text, by (node call or GUI) -> the written line |
| routing.axip_unlock, routing.check_set, routing.flap_damp_set, routing.debug_set, routing.check_block, routing.link_set, routing.link_put, routing.link_delete, routing.peer_l4para, routing.config_apply, routing.audit_set | command (setters slow, with result) | admin | every value checked by range (CHECK_LIMITS, FLAP_DAMP_LIMITS, DEBUG_LIMITS, route audit LIMITS), switches only bool, calls by call_ok, unknown keys refused; config_apply answers {ok false, problems} for a draft with errors |
| routing.debug_bundle | command, result | admin | note (100), anonymize -> path of the ZIP; the place is fixed (PoPT log folder), no path from the window |

Before a network release (S4) these points must be settled: the snapshot parts `auto` (cfg ports, ctext_hold) and
`traffic` (ports, by_port, series ports) use int keys (port ids). The local client keeps them; real JSON turns them
into strings, so the window's lookups by an int port id would miss. Either the facade sends these maps as lists of
pairs or the remote client turns the keys back. `routing.frames` sends the frames as hex (sensitive traffic of the
node: operator role, local only).

### 3.18 Link disturbed (PRIO 64 A1, R39; visible to neighbours)

Not in TNN. A neighbour whose L2 link does not get frames through counts as quality 0 before L3RTT (180 s) or the
L2 retries end the link (`core/routing/link_fault.py`, `LinkFault`, 6c8e2307f).

- Switch `params.link_fault` (0 = off, the default; range 0–1).
- Signals (read in the routing worker): the port device is down (`device_up()` false); the L2 connection has
  `n2` ≥ `FAULT_N2` (3 T1 expiries in a row); the oldest unacknowledged I frame has not moved for
  `FAULT_UNACK_S` (60 s).
- Effect: quality 0 in `getquality()`. `find_best` takes another way, and the next reports (CHANGES, INP) carry
  the disturbed neighbour with quality 0: **visible to neighbours**. No own message, the link is not ended; L2
  retries and L3RTT go on.
- Good again only after `FAULT_CLEAR_S` (60 s) without any signal (at most one on/off per minute). Change log
  lines `<call> port <n> disturbed: <reason>` / `no longer disturbed`.
- Tests: `tests/test_routing_link_fault.py`.

### 3.19 L4 retry grace on a route change (PRIO 64 A2, R39; nothing new on the wire)

Not in TNN. `ax25/ax25_netrom/l4.py` `_retry_grace` (b7bfebe01), checked once per second for a connected
circuit with open frames:

- When the best neighbour to the circuit's node is no longer the one its open frames first went to (old way
  failed or a better one came up), and at least one frame was already repeated: the retry counters of all open
  frames go to 0, they are sent again on the new way at the next second, and the running RTT measurement is
  dropped. Change log line `route <old>><new>, retries reset`.
- At most once per `L4_GRACE_GAP` (60 s) per circuit, so a flapping route cannot keep a dead circuit alive.
- TNN ends such a circuit after L4-Retrans tries. A neighbour sees only the repeated frames on the new way.
- Tests: `tests/test_routing_l4_grace.py`.

### 3.20 Dead neighbour: reconnect pauses (B1, R39)

A routing link we call that is down is called less often (`core/routing/link_manager.py` `retry_pause`,
`longest_pause`, `heard`; dddaab32a). Parameters (`core/routing/constants.py` `DEFAULT_PARAMS`; new configs and
unset values only, saved values stay; config revision 1 changed the old defaults, `PARAMS_REV_CHANGES`):

| Key | Default (range) | Meaning |
|---|---|---|
| `params.link_sabm` | 3 (0–20) | SABM per connect try; 0 = N2 of the port (before R42: 5) |
| `params.link_tries_fast` | 6 (1–50) | failed tries in a row with the short pause: 30 s doubling up to 600 s (`RECONNECT_MIN`, `RECONNECT_MAX`) |
| `params.link_pause_max` | 0 (0 or 120–7200 s) | after that the pause keeps doubling up to this; 0 = by the port type: IP ports `LINK_PAUSE_IP` 300 s, radio and others `LINK_PAUSE_RADIO` 900 s (before R42: 1800) |

- The pause is never longer than the longest pause, also in the first tries.
- A frame heard from the neighbour while its link is down ends the pause; the next try follows at the next
  second and the count starts again (`heard`).
- On the wire: fewer SABM to a dead neighbour (TNN calls one about every 2 minutes).
- Tests: `tests/test_routing_link_retry_b1.py`, `tests/test_routing_dead_neighbour_replay.py`.

### 3.21 Silent N- neighbour with a fixed quality (TB-NR-1, R77; nothing new on the wire)

Seen in the test network: a Linux kernel NET/ROM node without netromd sends no NODES broadcasts. As a N- link
with `ROUTES <call> QUAL=200` (`routing.route_quality`) PoPT lost the route to it every minute while the L2 link
stood (`clear: routes via <call> dropped`, `node-`), and IP over NET/ROM to it was dropped
(`netrom_unreachable`).

TNN does the same: the fixed quality only comes with a first broadcast, and `OBSinitTimer` drops all routes of a
N- segment whose broadcast lifetime (`obscnt`, `OBC_BRO`) has run out, the route to the neighbour itself
included. PoPT deviates (63a4336dd, `ax25/ax25_netrom/netrom_l3.py` `_rtt_due`, `obs_tick`;
`core/routing/routing_db.py` `clear_peer(keep=)`):

- The fixed quality applies at the link up, with the route to the neighbour itself (`fixed_quality_up`, called
  from `core/routing/engine.py` link up and from `_rtt_due`), not only after a first UI broadcast. It needs no
  measurement: a link on demand (`constatus` 1, the default) is never measured, and the kernel answers none
  (field test R77: 63a4336dd waited for a measurement, `netrom_unreachable` from the first second). Before, the
  link stayed at quality 0 and `getquality()` made the neighbour unreachable.
- `obs_tick` keeps the route to the neighbour itself when a fixed quality is set, and renews it every minute
  (TW-R77-1): it never runs out with `ROUTE_TIMEOUT`, also on a link on demand, which gets no measurement.
  Before, it ran out after 60 minutes without a broadcast.

Limits:

- Only with a fixed quality (`ROUTES <call> QUAL=n`). Without it, the TNN behaviour is unchanged: quality only
  with a broadcast, all routes go after `OBC_BRO` minutes without one.
- Only the route to the neighbour itself stays. Destinations it reported earlier still age out with
  `obs_tick`, as in TNN.
- A link down still drops the routes as before (`core/routing/engine.py` `_link_down`).
- Link type `N` (without `-`) to such a node stays unreachable without broadcasts: PoPT measures a `N` link with
  L3RTT frames, which the Linux kernel does not answer, so its quality stays 0. Use `N-` with `QUAL=` for it.
- Neighbours see no difference: no frame is added or changed. Our NODES broadcasts to a N- neighbour still
  carry entries only while `obscnt` runs.
- Tests: `tests/test_routing_tb_nr1_r77.py`.

### 3.22 N+ link to a neighbour without L3RTT (PRP-143, R82; visible to the neighbour)

Seen in the interop test R82 against LinBPQ 6.0.26.7 without INP3 (`ROUTES` without `INP3=1`), link type N+ on
our side: BPQ does not echo L3RTT frames and sends classic NODES UI broadcasts. The neighbour's type stayed
unknown (`N`, TNN detects N+ only from an L3RTT frame with `LEVEL3_V2.1`), so with `L4NOBAKE` it got no
broadcast of any kind and never learnt us, and every measurement ran out: a link reset every 180 s, or after
the 3.11 deferral while L2 moved (capture: DISC/SABM every 3 to 4 minutes, our L3RTT never back).

TNN behaves the same (it only knows N+ from a measurement). PoPT deviates
(`ax25/ax25_netrom/netrom_l3.py` `_no_l3rtt_partner`, called from `l3rtt_service` when a measurement is overdue):

- Condition: configured N+ (`soll_typ` TNN), current type still unknown (`N`), no echo of our L3RTT on this link
  since its link up (`peer.rtt_echoes` 0, reset by the engine's link-up tail), and a classic NODES UI broadcast of
  the neighbour within `OBC_BRO` minutes (`peer.ui_nodes_t`, set in `rx_ui_broadcast`).
- Then the link works as N- for this run: no link reset, the measurement ends; quality from the L2 times as for
  every N- link (`_rtt_due`), `obscnt` starts at `OBC_BRO`, so the next minute broadcast (`broadcast_bake`)
  carries our nodes. The type stays N- over a link reset (only INP/TNN fall back to `N` there).
- Log: one warning per neighbour and port (`configured N+ but sends no L3RTT echo and classic NODES broadcasts:
  works as N- now`), routing log `type`, counter `l3rtt_no_partner_nminus`. The config keeps N+: the sysop sets
  `N-` there, or INP3 on the neighbour (then the link is detected as I, unchanged).
- Back to N+: an L3RTT frame of the neighbour with `LEVEL3_V2.1` (it now measures, TNN) makes the link N+ again,
  as a `N` link is upgraded (`rx_l3rtt_frame`).

Not changed:

- A neighbour that echoed once on this link (a TNN whose L3 went away) and one that sends no NODES UI at all are
  reset after 180 s (3.11) as before.
- Configured `N` and `N-` links: unchanged (`N` gets no L3RTT under `L4NOBAKE`; UI NODES of a `N` neighbour make it
  N- as TNN-CB's THENETMOD does).

Answer to a NODES UI addressed to the neighbour (interop R82 finding L2): on the first UI broadcast of a N-
neighbour (`obscnt` 0, after `OBC_BRO` minutes of silence or a new link) PoPT answers at once with a NODES header
addressed to the neighbour's call instead of `NODES` (`rx_ui_broadcast`), so the link becomes usable before the
next minute broadcast; on AXIP ports the minute broadcast of a N- neighbour goes to its call too (`_send_bake`).
BPQ takes both. Which address TNN uses is to be shown from the TNN manual and captures (open, interop finding K1).
The AX.25 response bit on these UI frames is PoPT's default for every UI frame it sends (`send_UI_frame`
`cmd_poll=(False, False)`), not special to NODES.

Tests: `tests/test_routing_nplus_no_l3rtt_prp143.py` (the course of the capture with made-up calls).

Live L2 of a neighbour without an echo (PRP-145, R82): the TestBBS check of the above still showed a DISC exactly
180 s after the link set-up, right after the line "link reset deferred: L2 still makes progress", until the first
NODES of LinBPQ arrived (with a NODES interval of 30-60 min a DISC/SABM every 3 min until then). On the quiet link
the only L2 progress (NR-F4: V(A) or V(R) moved) was the acknowledgement of our first L3RTT frame; at the timeout it
was just under 180 s old (deferred), one second later older (reset, without a line of its own). LinBPQ answered our
polls all the time. Now:

- Until the neighbour's first echo on this link (`rtt_echoes` 0) every frame of it on the link counts as live L2
  (`rx_frame_count` of the L2 connection, poll answers included). The deferral then holds up to `L3_RTT_DEFER_MAX`.
- K7 (interop Xnet, R82): this holds also after the neighbour's first echo; the strict NR-F4 rule (only V(A) /
  V(R) count) is gone. Xnet answered our poll at once (RR F) and was reset 1 s later. A reset for a missing echo
  now comes only when the neighbour's L2 stands still (no frame of it for `L3_RTT_TIMEOUT`, or our I frames stay
  unacknowledged that long - its answers without a new N(R) then do not count); a neighbour that
  echoed and whose L3 stays silent while its L2 answers is still reset at `L3_RTT_DEFER_MAX` (L3 gone, WARNING),
  never made N-.
- K7, echo in its own tick: Xnet reflects an L3RTT frame within 2 ms. An echo handled in the 10 ms tick of its
  send was dropped (the check wanted a later tick); the measurement stayed open, no new one went out, and 180 s
  later the link was reset. Now such an echo counts (measured 2 ticks, the minimum). Only PoPT's own frames are
  checked this way (ident, tic), nothing changes on the wire.
- A reset after a logged deferral logs "deferral ends: no L2 progress ..., link reset" (stat
  `l3rtt_deferred_reset`), so the log and the DISC agree.

- Fallback without a NODES of its own (decided by the coordination, PRP-313): a neighbour configured N+ that has
  never echoed on this link and whose L2 lived up to `L3_RTT_DEFER_MAX` works as N- for this run instead of a reset
  (LinBPQ with a NODES interval of 60 min: no NODES of it in the first 30 min). Same warning as above (reason "its L2
  lived ..."), stat `l3rtt_no_partner_l2_nminus`, the config keeps N+. Never for a neighbour that has echoed on the
  link: it is reset at `L3_RTT_DEFER_MAX` as before. A later L3RTT echo (LEVEL3_V2.1) makes it N+ again, as above.

Tests: `tests/test_routing_l3rtt_poll_alive_prp145.py`, `tests/test_routing_l3rtt_xnet_k7.py` (K7).

### 3.23 DISREQ when a circuit gives up (K2, R82; visible to the partner)

Seen in the interop test R82 against (X)NET: an INFO of ours stayed unanswered; PoPT repeated it and then ended the
circuit without a frame to the partner (`ax25/ax25_netrom/l4.py` `second_tick`, `_end(cir, 'failure')`). The
partner kept its circuit (Xnet: sessions "con" via us) until it sent something itself and got the late-frame
DISREQ of 3.9.

Now (`_give_up`): after the last of `L4_RETRY` tries PoPT sends one DISREQ to the partner's circuit, without
waiting for its DISACK (the way may be dead; like the DISREQ at shutdown), then the circuit ends as before
('failure' for the user, the partner address is kept for 3.9). If the DISREQ cannot be sent, a warning is logged
and the circuit ends anyway. Counter `l4_fail_disreq`.

Not changed: the number of tries and T1; a circuit in set-up (no partner address yet) ends without a frame; the
DISREQ repeats of a disconnect we started (`DISC_REQUEST`) stay as they are.

TNN does not (capture of the interop island R82, TNN 1.79 as the circuit's origin, the way back blocked): every
INFO goes three times (1 + 2 repeats, 30 s apart, window 10), then TNN drops the circuit without a DISREQ and sends
nothing more to the partner; Xnet kept that circuit half open. The DISREQ here is a deliberate deviation from TNN
(coordination, K2): it clears the half-open circuit at the partner as soon as the way carries again, instead of
leaving it until the partner sends something itself. A DISREQ for a circuit the partner no longer knows is answered
or ignored by every implementation in the interop runs (3.9).

Tests: `tests/test_routing_l4_fail_disreq_k2.py`.

### 3.24 Switch "broadcast to NODES" per neighbour (K1, R82; visible to the neighbour)

Seen in the interop test R82: PoPT sends the NODES broadcasts of a N- neighbour as UI frames addressed to the
neighbour's call (minute broadcast `_send_bake`, and the immediate answer to its first broadcast in
`rx_ui_broadcast`). LinBPQ and (X)NET take that; Linux netromd evaluates only frames to `NODES` and never learnt
PoPT (`/proc/net/nr_nodes` empty, reach "no answer to us").

The factory behaviour stays as it is (no change against the live network). Which address TNN uses is to be shown
by captures (asked of DEV-TestBBS). New, per link: `links[].bcast_nodes` (dialog "Edit link", checkbox
"Broadcast to NODES" beside "Hidden", with an info symbol; only active for type N- and N; factory off):

- On: the minute broadcast and the immediate answer to this neighbour go to `NODES` instead of its call. AXIP: per
  neighbour with its own address, destination `NODES`. KISS and other ports: still one broadcast per port; it goes
  to `NODES` once a N- neighbour on the port has the switch (one frame reaches every neighbour there).
- Other link types store no switch (`normalize_link` drops it), so nothing changes for N+, I, L or F links.
- The field goes with the link entry over the existing ways (local dialog, `routing.link_put` of the remote GUI,
  admin `link_update`); no new setting outside the link entry.

Not part of this section: when the first broadcast after a start or a port rebuild comes (today after the
`broadcast` interval). That follows the captures.

Tests: `tests/test_routing_bcast_nodes_k1.py`.

### 3.25 New link only after the old one has ended (PRP-317, R82; visible to the neighbour)

Found in the routing hunt (two real instances over AXIP, fault proxy in between, CPU load): after a runtime change
of a link (type N+ / N-, any config reload that rebuilds the peer) the old L2 link was still ending - its DISC not
answered yet under loss and load - when the link manager connected again. The port then took the next free SSID
(own station call, R46 L1), and the new link ran as `<node>-1 > <neighbour>`. The neighbour does not know that call
as its link: it took the connect as a user connect to its node CLI. Its own connects under the right call were ended
here as a "second L2 link, the old one stays", every 30 s, for minutes (in the hunt up to about 4 min), while our
side showed the link as up.

Now (`link_manager.old_link_ending`):

- Before a connect try the link manager looks for an L2 link between our node call and the neighbour's call in the
  port that is not the peer's own link (either direction). While there is one, the link waits a second at a time;
  no try is counted, no pause starts.
- `_connect` checks it again in the core thread; if the old link came back meanwhile, the try is taken back
  (`link_port_wait`).
- A connection under another SSID (a user connect) does not hold the link.
- At most `OLD_LINK_WAIT_S` (120 s; AX.25 ends an unanswered DISC long before): then the link tries as before,
  with the warning "the old L2 link did not end within 120 s".
- Never under another SSID (coordination): a connection the port sets up under another call than the node call
  is ended at once (`link_manager.wrong_ssid`, warning "set it up as ... instead of ..."); it counts as a failed
  try, so the next one follows after the usual pause, not every second.
- The L+ test connect (our call with the test SSID, `local_measure.connect`) has the same lock: while its last test
  connect is still in the port this round is skipped (`setup_failed`, no change of the reach), and a connection
  under another SSID is ended at once.
- Not affected: downlinks of users (their own call, R46 L1 never changes it), NODES answers (UI frames). Auto
  links run through the same link manager. Whether the port should choose another SSID for node links at all is
  a question for the port side (DEV-AX25, R83).

Tests: `tests/test_routing_relink_old_link_prp317.py`.

### 3.26 Routing link reset: routes back and DISC at once (K8, R82; visible to the neighbour)

Found in the TestBBS check with a silent Xnet: "deferral ends: no L2 progress for 180 s, link reset" was logged at
11:25:38, but the DISC came at 11:30:59. L3 frames of the link still waited (611 bytes), and the reset only asked L2
for an orderly end, which waits up to `DISCO_FLUSH_S` (300 s) without progress. The neighbour stayed up with its
routes and nodes all that time: routing over a dead link. Against LinBPQ without waiting data the DISC came at once.

Now a routing link reset (L3RTT timeout, also at the end of a deferral and at `L3_RTT_DEFER_MAX`;
`link_manager.reset`):

- The routes, the quality and the nodes over the neighbour go at once: the link's down handling runs in the same
  second (down line "own DISC: L3RTT timeout"); the later end of the old L2 connection changes nothing.
- L2 ends the link at once: when data waits, the second `conn_disco()` (hard end) sends the DISC now and drops the
  waiting frames. Without waiting data one DISC as before - nothing changes on the wire. A silent neighbour that
  does not answer the DISC is no longer the routing's matter (its routes are gone already).
- The new link waits until the old connection has left the port (3.25).
- L4 circuits over the link: the nodes behind it leave the table with the routes, the circuits end after
  `l4_node_gone` (3.12, default 60 s) unless the node is reachable over another neighbour, and the user session is
  told (`node_gone`). No DISREQ: no route is left to carry it. Before, they ran on into the dead link until the DISC.
- Only the routing link of the reset is ended hard; other connections on the port (user connects) and every
  disconnect by a user stay as they are.
- Other ends (by sysop, link removed from the config, N- without L3 activity, port mode) stay orderly: user data
  still goes out, the routes go when L2 reports the end.
- Log: INFO "link <call> port <n> reset (L3RTT timeout): <n> route(s) withdrawn at once, L2 link ended now", and
  with data waiting "hard L2 end of the reset routing link, <n> frame(s) / <n> bytes dropped".

Tests: `tests/test_routing_l3rtt_reset_k8.py`.

## 4. States

Same as TNN. PoPT-own state exists only for the fast measurement (count and phases per neighbour,
`engine.py`), the locks (`locks.py`, `route_check.py`) and the route check budget
(`route_check.py`); none of it appears on the wire.

## 5. Errors and timeouts

| Case | Reaction | Timer / limit (default, config key) |
|---|---|---|
| L3RTT fast phase | 12 measurements every 10 s, then 180 s | `L3_RTT_FAST_TIME`, `L3_RTT_FAST_COUNT` (fixed) |
| link flapping | at most 3 fast phases per 3600 s, then 180 s | `L3_RTT_FAST_MAX`, `L3_RTT_FAST_WINDOW` (fixed) |
| NRR without answer | check ends | `check.timeout` 120 s |
| NRR volume | budget per hour | `check.bytes_hour` 4000, `check.min_gap` 60 s, `check.cyclic_gap` 0 s (= min_gap), `check.per_dest` 6 |
| too many destinations | no new destinations | `params.max_nodes` 500 (10–5000) |
| N- link being set up | at most 50 L3 frames wait | `DEMAND_QUEUE_MAX` (fixed) |
| N- link idle | teardown | `params.l4_timeout` 900 s |
| IP over NET/ROM queue full | datagram dropped | `ip.limits.netrom_queue` 16 |
| ARP | throttled per address | `ip.limits.arp_per_min` 1 |
| ICMP errors | limited | `ip.limits.icmp_per_sec` 1 |
| IP datagram in one UI frame longer than the limit | dropped, counter `ax25_rx_too_long` | `ip.limits.rx_max_info` 256 (0–4096, 0 = off) |
| IP datagram longer than the AX.25 MTU | fragmented; DF: ICMP 'fragmentation needed', counter `ipFragFails` | `ip.limits.ax25_mtu` 256 (0–4096, 0 = off, min. 68) |
| Fragments to the own address | reassembled; missing parts: dropped after the time, counter `ipReasmFails` | `ip.limits.reasm_timeout` 30 (5–255 s) |
| blocked caller (UserDB) | CONACK with choke | – |
| frames from a refused auto station to the node call | dropped | – |
| L2 queue of the next hop full | circuit holds new frames in the L4 | `params.l4_l2_queue` 4 (0–50, 0 = off) |
| L4 frame still in the L2 queue | its T1 does not run, no repeat | – |
| L4 frame in the L2 window, not acknowledged by L2 (3.8 d) | its T1 does not run while L2 made progress within 120 s (or the frame entered the window then) | `L4_L2_PROGRESS` 120 s (fixed), `params.l4_l2_wait` for queue and window together |
| INFOACK due while the last equal one (same N(R), choke) still waits in the L2 queue (3.8 e) | not queued again, counter `l4_ack_held`; a new N(R), choke change or NAK goes out | – |
| start SRTT of a circuit | T1 = max(30, (SRTT/100+1) × L4-Retrans) | `params.l4_irtt` 1000 (100–10000) |
| L4 frame waits in a link's L2 queue that does not drain | its T1 runs after 600 s at the latest | `params.l4_l2_wait` 600 (60–3600) |
| L4 session disconnects with text buffered | DISREQ after the text, at the latest 60 s | `L4_DISC_FLUSH_MAX` (fixed) |
| INFO/INFOACK for a circuit that is gone | DISREQ to the kept partner address, else nothing | `L4_GONE_KEEP` 900 s (fixed) |
| L3RTT echo missing after 180 s, L2 made progress within the last 180 s (3.11) | reset deferred, checked every second; reset 180 s after the last L2 progress, at the latest after 1800 s (WARNING); counters `l3rtt_reset_deferred`, `l3rtt_defer_max_reset` | `L3_RTT_TIMEOUT` 180 s, `L3_RTT_DEFER_MAX` 1800 s (fixed) |
| L3RTT echo of the open measurement older than 100 s (3.11) | taken (TNN: dropped) up to 1800 s | `L3_RTT_ECHO_MAX` 100 s, `L3_RTT_DEFER_MAX` (fixed) |
| L3 frame for our L4 from a node without datagram route (no way back) | dropped before L4 (all L4 opcodes, also INFO/ACK of a running circuit), no circuit, no session; counter `l3_unreachable_source`, DEBUG line at most once per minute and node. Same as TNN (its L3 receive, 'unreachable source node'; not in the TNN manual), no deviation: the caller repeats its CONREQ after T3; a circuit whose way back breaks ends by its L4 timers. Not affected: L3RTT, IP over NET/ROM, transit | – |

## 6. Security

- NET/ROM/INP itself has no authentication; PoPT adds none on the wire.
- The fast-phase limit (3 per 3600 s) also protects against a forged neighbour call forcing permanent fast
  measurement (`constants.py`).
- Active route checks and automatic locks are off by default; manual locks and `ROUTING BLOCK|UNBLOCK` are for
  sysops only.
- Test node on the live network: set `export_self_only` and `transit_self_only` on the link TO the test node: the
  first hides the network behind it, the second separates the traffic; the test node itself stays reachable in both
  directions. `no_export_via` on the link into the rest of the network would also hide the test node itself, and
  `no_transit_with` would also block it, because it blocks links, not destinations.
- Limit of both transit filters: a user who connects to PoPT and from there onwards is not transit.
- Stations blocked in the UserDB are refused at L4.
- The L3RTT `ident` (2.1) is random per neighbour, no memory address of the process goes on the air (from R42).
- A link to one of our own calls (node call, any station or port call with exact SSID) or to the own alias is a
  config error (`config_check.validate`, GUI, CLI `LINKS +`, console): it would make a loop, and over AXIP it
  would bind our call to a foreign address (from R42).
- IP: TUN off by default; route destinations are always cut to their netmask (no NAT, no masquerading).

## 7. Versions

| Version | PoPT version | Change | Compatible with |
|---|---|---|---|
| `POPT127` (L3RTT ident) | 2.127.42 | state described here | TNN, XRouter, BPQ (see section 8) |
| `POPT127` | R41 | 3.8: L4 back pressure and no repeat while waiting on L2 (NR-F1) | TNN, XRouter, BPQ: only fewer repeats |
| `POPT127` | R41 | 3.9: DISREQ for a gone circuit to the kept partner address, else none (NR-F2) | TNN, XRouter, BPQ |
| – | R42 | 3.10: L4 session read properties for the file transfer (FT-F2), not on the wire | – |
| `POPT127` | R42 | 5: L3 frame for our L4 from a node without route back is dropped, as TNN does (closes a gap: before, L4 accepted the CONREQ and answered into the void) | TNN, XRouter, BPQ |
| `POPT127` | R42 | 3.11: no link reset for a missing L3RTT echo while L2 makes progress; late echo taken (NR-F4) | TNN, XRouter, BPQ: not on the wire |
| `POPT127` | R42 | 3.8 (d): L4 T1 also rests in the L2 window while L2 makes progress (NR-F5) | TNN, XRouter, BPQ: only fewer repeats |
| `POPT127` | R42 | 3.8 (e): no second equal INFOACK while the last one waits in the L2 queue (NR-F6) | TNN, XRouter, BPQ: only fewer duplicate acks |
| – | R42 | 3.12: circuits to a node gone from the node list end after `params.l4_node_gone` (60 s), DiscReq at once | TNN, XRouter, BPQ: not on the wire |
| – | R42 | 3.6: IP datagrams in one UI frame longer than `ip.limits.rx_max_info` (256) are dropped, like TNN | TNN: same; others: PoPT drops their longer IP UI frames as TNN does |
| – | R42 | 3.6: IP over AX.25 fragmented to `ip.limits.ax25_mtu` (256), DF: ICMP 'fragmentation needed' (IP-RX1) | TNN, others: get fragments of at most 256 bytes; the end station reassembles |
| – | R42 | 3.6: IP fragments to the own address are reassembled (IP-RX2); before, each one got ICMP 'protocol unreachable' | TNN, others: pings and datagrams over 256 bytes to PoPT are answered |
| `POPT127` | R42 | 2.1: L3RTT `ident` random per neighbour instead of a memory address | TNN, XRouter, BPQ: echo the frame unchanged, nothing changes |
| `POPT127` | R82 | 3.26: a routing link reset takes the routes back and sends the DISC at once, waiting L3 frames dropped (K8) | all: no routing over a dead link for up to 5 min |
| `POPT127` | R82 | 3.25: a new link waits for the old L2 link of the neighbour to end, no connect under another SSID (PRP-317) | all: no half-open link after a link change |
| `POPT127` | R82 | 3.24: switch per N- / N link: NODES broadcasts to `NODES` instead of the neighbour's call (K1, factory off) | Linux netromd: learns PoPT with the switch on; others unchanged |
| `POPT127` | R82 | 3.23: one DISREQ to the partner when a circuit gives up after `L4_RETRY` tries (K2) | TNN, XRouter, BPQ, Xnet: the partner ends its circuit at once |
| `POPT127` | R82 | 3.22: N+ link without L3RTT echo but with classic NODES UI works as N- (no reset every 180 s) | BPQ without INP3: now learns us; TNN, XRouter: echo, unchanged |

The L3RTT ident follows the PoPT minor version (`POPT` + middle part of the version string). Neighbours echo the
L3RTT frame unchanged, so a new ident does not affect the measurement.

## 8. Compatibility with FBB, TNN and BPQ

| System | Status | Notes |
|---|---|---|
| TNN (N+, I) | fully compatible | visible only: ident `POPT<minor>` in L3RTT (2.1), more L3RTT in the first minutes (3.1), optional extra NRR (3.2) |
| BPQ (classic NET/ROM, N-, no measurement) | compatible | a link set N+ by mistake works as N- (3.22); L3RTT and INP play no role; filters (3.4) visible as missing entries; classic NET/ROM cannot withdraw, so a filtered destination only expires there by ageing |
| XRouter (INP) | compatible, as TNN | ident in L3RTT and fast measurement visible |
| FBB | not affected | no NET/ROM node |

Whether and where a neighbour shows the `POPT<minor>` ident is up to that system (not verified).

NODES display of INP nodes (interop R82, K6): TNN writes the call of an INP node in lowercase as soon as its RIF
carried options besides the alias (seen with XRouter: options 16, 17, 23, 18, 20 - `XRT5:md5xrt`), and in uppercase
while only the alias is known (`XRT5:MD5XRT`); nothing lowercase is on the wire. PoPT shows them the same way
(`cli_view._putnod`); the call is stored, keyed and passed on in uppercase, so there are no double entries.

Deliberate deviations from TNN: fast measurement of new links (faster first report to INP neighbours); NRR over
a chosen first hop; filters `no_export_via`, `export_self_only`, `no_transit_with`, `transit_self_only`, `bridge`, `hidden`; locks with probation;
the route to a silent N- neighbour with a fixed quality stays (3.21); one DISREQ when an L4 circuit gives up (3.23);
autorouting filters; IP: first reporter wins, ARP per address, ICMP and queue limits, no AX.25 VC mode.

## 9. Examples

L3RTT text from MD1NOD (alias `MUST1`, INP link, `params.l3_max_time` 0), as in section 2.1:

```
L3RTT:      12345        120        110          7 MUST1  LEVEL3_V2.1 POPT127 $N<CR>
```

Filter: PoPT MD1NOD has a link to MD2NOD (rest of the network) and to MD3NOD (test network). With
`no_export_via` (MD3NOD) set on the MD2NOD link, MD2NOD gets no report of destinations whose best route runs over
MD3NOD; an INP neighbour MD2NOD sees them withdrawn once, a N- neighbour simply does not see them.

Manual lock (sysop, CLI):

```
ROUTING BLOCK MD4NOD MD3NOD        ; route to MD4NOD via MD3NOD: quality 0, reports ignored
ROUTING UNBLOCK MD4NOD MD3NOD      ; released, probation factor 4
```

## 10. References

- Code: `AX25_POPT/core/routing/`, `AX25_POPT/ax25/ax25_netrom/`; tests: see header.
- Content: DEV-NetRom, internal contribution.
- TheNetNode handbook 1.78 and 1.79cb (only reference since 2026-12-22, user rule: no TNN source code), own
  captures from the test network (TEST02/03).
