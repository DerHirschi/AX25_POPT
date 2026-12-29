# Reach proof of NET/ROM neighbours (Gegenrichtung, PRIO 181, N21/27)

| | |
|---|---|
| Status | Specification for the test watch (DEV-Testwache). User decision 29.12.2026 (KOORDINATION>PRP-123) on the sketch `DEV-PRP/berichte/SKIZZE_N21_GEGENRICHTUNG.md`. Target R82. |
| Version | No version on the wire, no new frame: PoPT changes only which neighbours it counts and what it reports. Every frame stays a standard NET/ROM NODES broadcast or AX.25 frame. The optional probe uses the on-demand link that TNN sets up anyway. Code base `integration/2026-12-29-r81`. |
| Owner | DEV-PRP (specification and code), DEV-AX25 (review of the L2 hook and the shared block with the DAMA slave), DEV-Core (net_admin PROTECT, remote changes), DEV-Security (review) |
| Code | `ax25/reach_proof.py` (shared block: `ReachProof`, `PROOF_FLAGS`, `is_proof_frame`, `path_ok`; also the DAMA slave's proof rule), `core/routing/reach.py` (`RoutingReach`: which links, the effect, the probe), hooks in `ax25/ax25_netrom/netrom_l3.py` (`rx_ui_broadcast`, `rx_broadcast`), `core/routing/engine.py` (`heard_peer`, `_auto_from_nodes`, the `auto_link` event, second tick), `core/routing/routing_db.py` (`getquality`, `find_best`, `export_blocked`, `Peer.snapshot`), `ax25/ax25_ports/ax25Port.py` (`_rx_gate_heard`), `core/routing/config.py` (`routing.reach`) |
| Background | `DEV-AX25/berichte/BERICHT_AX25_ANALYSE.md` 8.11.1 (DAMA slave: "hearing alone never counts"); decisions P181, N21/27 |
| Tests | `tests/test_reach_proof_n21.py` (block), `tests/test_routing_reach_n21.py` (routing); corpus count §7; interop on TEST02/03 §8. Never routing tests over TEST01. |

Example calls: MD1NOD (own node), MD2NBR and MD3OTH (neighbours), MD4NEW (a stranger), MD9FAR (a destination).

## 1. Problem

Over-reach (tropo, sporadic E, HF) lets us hear the NODES broadcast of a far node that never hears us. Until R81:

- a configured N- (THENET) link counted from its first heard broadcast, with `ROUTES <call> QUAL=` or Min-Quality;
- an autorouting neighbour was added from its first NODES broadcast.

Every connect over such a link fails, and its destinations spread through the net with our reports. Links that are measured (INP "I", TNN "T", FlexNet "F", L+) are not affected: a round trip proves both directions.

## 2. What counts as a proof

A neighbour has proved the other direction when one of these happened within `lost_min`:

| Kind | Proof | Where |
|---|---|---|
| `nodes` | its NODES broadcast has an entry whose destination is one of our calls **and** whose best neighbour is one of our calls. The quality does not matter (split horizon or poison reverse may send 0). | `netrom_l3.rx_broadcast` |
| `l2` | an AX.25 frame of it to one of our calls of type UA, DM, I, RR, RNR, REJ or SREJ (it answers or acknowledges us), heard over the link's own path (directly without digis, else over exactly its digis, all repeated). An incoming L2 link of an autorouting neighbour (its first I frame acknowledged our UA) counts the same. | port thread `ax25Port._rx_gate_heard` -> `engine.heard_peer` -> `RoutingReach.rx_l2`; `auto_link` event |
| `probe` | the UA on our own probe (§5) | as `l2` |

Never a proof: hearing its broadcast, an entry "destination us, best neighbour a third node" (it may not hear us at all), a NODES frame sent to our call (it may know the call from its config), UI, SABM, DISC, FRMR, XID, TEST.

TNN (THENETMOD N- bake, AddNodes) names its N- neighbours with themselves as best neighbour, so a TNN neighbour that hears us names us. PoPT's own N- bake (`_send_bake` / `_bake_entries`) does the same, so two PoPT prove each other (test `TestPoptToPopt`). No change on the wire was needed for this.

The corpus (§7) shows that `nodes` alone is not enough for every neighbour: when its best way to us runs over a third node, it names us with that node. For a connected link `l2` closes the gap; for a quiet N- link only `nodes` or the probe remain.

## 3. Settings `routing.reach`

| Key | Factory | Range | Meaning |
|---|---|---|---|
| `mode` | `observe` | off / observe / soft / strict | configured N- links |
| `auto_mode` | `observe` | observe / soft / strict | autorouting neighbours (autorouting itself is the switch, so no 'off') |
| `lost_min` | 90 | 5..1440 | a proof runs out after that many minutes (3 bake intervals of 30 min) |
| `ports` | `{}` | `{port_id: false}` | no reach check on that port; missing = checked (radio, AXIP and TCP alike, user decision 3) |
| `exempt` | `[]` | at most 100 calls | neighbours that never answer (Linux kernel NET/ROM without netromd, old digis): as before |
| `probe` | false | bool | the probe of §5 |

The factory values stay `observe` until the user decides on numbers from the live net (§7: the corpus has no pure N- neighbour). Unknown keys are dropped, a wrong value falls back to the factory value, never an exception (`normalize_reach_cfg`).

GUI (PRP-135, R82): routing window › Configuration › Node and links, button **Neighbour check …** beside the links (`gui/routing/neighbour_dialog.py`, model `reach_model.py`): mode and auto_mode as a choice, `lost_min`, `probe`, `exempt` as a call list and one switch per port, together with the quarantine and the sysop PN of `routing.stability` (ROUTING_STABILITAET.md §7.5/7.6). Saved with the routing settings of the page; an admin writes, local or remote (`net_admin._reach_wider`), operator and viewer read. Before saving, the page asks when a value protects less (the directions of `_reach_wider`). No new tab: the pages have no free height at 1280×720.

Checked links: configured links of type N- (THENET) and every autorouting link; never internal links, never measured links, never a link on a port with `ports[port_id] == false`, never a call in `exempt`.

## 4. Effect without proof

| Mode | Effect while unproven |
|---|---|
| off | none (no state kept for the link) |
| observe | state, reason and changes shown (snapshot `reach_*`, change log), no effect |
| soft | `find_best`: its ways count HORIZON - 1 when another usable way exists, so it is used only without one; `export_blocked`: nothing whose best way runs over it is reported to other neighbours (a reported entry is withdrawn once, as for the other export filters) |
| strict | `getquality` 0, like a disturbed link: `find_best` takes another way, the next reports withdraw it |

The state is decided every 10 s (worker, db.lock held). A proof counts at once; loss comes after the full `lost_min` (no flapping). The routes stay stored and count again with the next proof. Every change of the state goes to the routing change log and the PoPT log at INFO: `link MD2NBR port 0: no answer to us - counts as unreachable`, `link MD2NBR port 0: hears us (reach proof), counts again`.

Start: a checked link gets its state as soon as it exists (`RoutingReach.prime` in `load_config` and for a new auto link), before the first 10 s round, so it never counts as proven by default (fail-closed, found on the test net PRP-127). `prime` writes no log line; the first round logs each unproven link once, a proven one not at all.

AXIP (PRIO 44): while `axip_watch` blocks the AXIP address of a link for finding C (it answers only right after its own transmission; port key `parm_axip_watch_block`, off by default), the link counts as unproven, reason `axip: reachable only after its own transmission`. Its answers come through only while its NAT window is open. The query is the port's `axip_unreachable(ip, call)`; without an AXIP port there is no finding C. When the finding ends, the proof counts again (no new proof needed). Findings A and B take no proof.

Restart: proofs are not stored. A quiet N- link has its first proof with the next bake (up to `broadcast` minutes, 30 by default) or the first L2 answer. With soft or strict it is unproven until then; the probe shortens this.

## 5. Probe (off by default, user decision 2)

With `probe` on, an unproven configured N- link without L2 connection gets at most one probe per `lost_min`: PoPT sets up the on-demand link (`link_manager.connect_on_demand`, the same SABM as for traffic). The UA is the proof (kind `probe`); only the first UA within 120 s of the probe has that kind, a later UA (a link set up for traffic) is `l2`. The link then ends with the L4 timeout like every on-demand link. Never for autorouting links (PoPT never sets up a link to an auto link, live net rule).

## 6. Autorouting

A stranger heard by its NODES broadcast is first only an entry of `ReachProof` (heard). With `auto_mode` strict it becomes an auto link only once it proved the other direction. Its own broadcast counts when it names us; until then the refusal is kept with the reason `no answer to us` (autorouting refusals in GUI and CLI). An incoming L2 link (I frame with PID CF/CE after our UA, `claim_auto_link`) brings the proof with it. `max_km`, `unknown`, `max_links` and `idle_min` apply as before. With observe or soft the stranger is added as before and gets the effect of that mode.

## 6a. Distance (PRIO 46, KOORDINATION>PRP-126)

One distance rule in the block for the autorouting and the DAMA slave: `distance_km(own, its)` (own locator from the station settings, the station's from the UserDB; `None` when one is missing) and `distance_reason(km, max_km, unknown_ok)`: '' passes, `too far` above `max_km` (0 = no limit), `distance unknown` without a locator unless `unknown_ok`.

- Autorouting: `max_km` / `unknown` as before (`auto_route` uses the block's functions; behaviour unchanged).
- DAMA slave criterion 3 (`dama_slave.py`): `dama_max_km` (0, no limit) and `dama_unknown_ok` (on). With these factory values no lookup happens at all, so the DAMA slave behaves as before. The locator is looked up once per master. The port settings fields (schema, protocol page) are not built yet: the expert page is measured tight (R42/R51) and needs the P176 comparison; until then the keys work as hand edits of the port configuration.

## 6b. Test net (PRP-127, TEST02/03, 29.12.2026)

PoPT as pure N- neighbour of two TNN nodes (report `DEV-PRP/berichte/PRP127_TESTNETZ_GEGENRICHTUNG.md`, outside the repo):

- TNN names us with us as best neighbour in every bake after its first (quality 251). The first bake after the link was entered or after a TNN start names nobody, it has not heard us yet. Bake every 30 min.
- First proof 53 and 60 min after the link was entered; after a PoPT restart 22 and 28 min; after a TNN restart a DM to us after 4 s (kind `l2`), named again in the bake after 31 min. The old proof (90 min) bridges that.
- Without user traffic no L2 frame to us in 92 min; with an open L2 link an RR every 3 min (T3).
- Probe: UA after 40 ms, proof about 15 s after the start.

So soft or strict without the probe act up to an hour after a link is entered. The factory value stays `observe`.

## 7. Corpus count (PRP-123, ws, 29.12.2026)

Two live corpora (cb_net_72h, cb_net_tcp24h; anonymised), streamed, counters only:

- NODES senders: 8. Pure N- neighbours (without L3RTT/INP3): **0**. All 8 are measured INP/TNN links and are not checked by this specification.
- All 8 send L2 frames to us and name us at least once with us as best neighbour.
- Bakes that arrive while a proof of at most 90 min exists: with `nodes` and `l2` 8 of 8 at 100 %; with `nodes` alone 4 of 8 over 90 %, the others 7 %, 19 %, 50 %, 74 %. Those name us mostly with a third node as best neighbour.

So the corpus says nothing about configured pure N- links. The factory value stays `observe` until live numbers exist.

## 8. Tests

1. Unit tests with counter-check (`tests/test_reach_proof_n21.py`, `tests/test_routing_reach_n21.py`): every kind of proof, what is no proof, expiry, exempt, port off, measured links never checked, observe / soft / strict, the probe once per `lost_min`, autorouting refused and taken, the port hook, PoPT to PoPT, the settings. Counter-check: without the hooks in `netrom_l3`, `routing_db` and `ax25Port` 12 of them fail; without `prime`, the probe marker and finding C the 5 tests of Teil 2 (`TestTeil2`) fail.
2. Interop on TEST02/03 (never TEST01, never `N <call>`), captured: PoPT as N- neighbour of TEST02 and TEST03 gets its proof within one bake period; a test hook in the test copy drops our frames to TEST03: after its obsolescence TEST03 no longer names us, after `lost_min` the link is unproven (soft: not reported on, strict: quality 0); then back.
3. The DAMA slave takes `PROOF_FLAGS` and `is_proof_frame` from the shared block; its tests (`tests/test_ax25_dama_slave.py`) unchanged.
