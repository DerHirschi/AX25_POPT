# Routing stability (Netz-Stabilisierung, PRIO 96)

| | |
|---|---|
| Status | Specification for the test watch (DEV-Testwache). Released by KOORDINATION>CORE-118 (26.12.) in stages. Stages A–E are built. A and B in R68 (`core/routing/stability.py`): counters, hour record, output check (NODES, INP, FlexNet), flood per neighbour, settings. C (§6) and D (§7) in R68. E (§9): display in the routing window (`gui/routing/stab_model.py`, filter "suspects only" in `gui/routing/tab_network.py`), the audit columns of §3.5 (`core/routing/route_stat_provider.py`), remote setting (`net_admin._stability_wider`, R80) and the read-only CLI command `STAB` (N107 b, R71). Quarantine (sketch M5 stage 3, off by default, §7.5) built in R82 (audit B15). The PN to the own sysop (sketch F5, off by default, §7.6) built in R82 (`core/routing/stab_pn.py`). An automatic FlexNet route test does not exist in PoPT (§7.4). |
| Version | No version on the wire: PoPT changes only its own choice of the best way and what it reports. Every frame stays a standard NET/ROM NODES, INP3 RIF, L3RTT or FlexNet frame. Code base `integration/2026-12-26-r66`. |
| Owner | DEV-Core (specification and core; DEV-NetRom is inactive), DEV-Config part (schema `routing.stability`), DEV-Security (review of §4), DEV-GUI and DEV-Rechte (stage E) |
| Code | `core/routing/stability.py` (counters, `out_check`, `Stability.out_ok` / `allow_new`, `rx_report`, settings); hooks in `ax25/ax25_netrom/netrom_l3.py` (receiving NODES/INP3, `inform_peer` before encoding), `ax25/ax25_netrom/codec.py` (L3RTT numbers), `ax25/ax25_flexnet/flexnet_l3.py`, `core/routing/routing_db.py` (`add_route`), `core/routing/history.py` (hour record), `core/routing/config.py` (`routing.stability`) |
| Background | Sketch `planung/ROUTEN_AUDIT/SKIZZE_NETZ_STABILISIERUNG.md` (r38). Comparison with today's code and the remaining plan: `DEV-Core/berichte/SKIZZE_PRIO96_NETZ_STABILISIERUNG_REST.md`. TNN is checked only against its handbook and our own captures, never its source code. |
| Tests | `tests/test_proto_routing_stability_ab_tw.py` (DEV-Testwache, 31), `tests/test_routing_stability_r68.py` (Core); replay with the anonymised corpus of the coordination (`tests/l3_replay.py` with a clock, see §5). Never routing tests over TEST01. |

Example calls: MD1NOD (own node), MD2NBA and MD3NBB (neighbours), MD4DST to MD9DST (destinations).

## Kurzfassung (Deutsch)

PoPT bekommt eine Netz-Stabilisierung in Stufen:
- **Stufe A, beobachten:** zählt verdächtige Werte je Nachbar (64-Bit-Spur, fast unmögliche Laufzeiten, große Sprünge) und Wegwechsel je Ziel und Stunde. An der Wegwahl ändert sich nichts.
- **Stufe B, hart, ab Werk an:** Zwei Regeln greifen.
  - Kein Eintrag mit unmöglichen Werten verlässt PoPT (Ausgangsprüfung).
  - Ein einzelner Nachbar kann die Zieltabelle nicht fluten: höchstens 200 neue Ziele je Stunde.
- **Stufe C bis E** sind gebaut: Hysterese, Echo-Sperre, Glättung, Abwertung eines auffälligen Nachbarn (nur im Modus `active`), Anzeige im Routing-Fenster und der CLI-Befehl `STAB`. Ab Werk steht der Modus auf `observe`.
- **Quarantäne (Skizze M5 Stufe 3, Audit B15, §7.5):** gebaut, ab Werk aus. Ein Nachbar in Quarantäne zählt nur ohne anderen Weg, was er meldet, wird nie weitergemeldet; automatisch nur mit Schalter und `active`, von Hand in jeder Betriebsart außer `off`.
- **PN an den eigenen Sysop (Skizze F5, Audit B15, §7.6):** ab Werk aus. Höchstens eine PN je Nachbar und Tag, wenn er automatisch abgewertet wird oder in Quarantäne geht; lokal über die BBS, nie geforwardet. Einen automatischen FlexNet-Routentest gibt es in PoPT nicht, also auch keinen Schalter dafür.
- **Unverändert:**
  - Die Flap-Dämpfung bleibt wie gebaut und ab Werk aus.
  - Ein Verlust wirkt immer sofort.

## 1. Principles

1. **Local only.** Every rule changes only (a) whether PoPT takes a received value into its table, (b) which way PoPT chooses, (c) what PoPT reports. No new field, no new frame, no change to the format of NODES, INP3 or FlexNet frames.
2. **A loss acts at once.** A way that goes (quality 0, TT ≥ HORIZON, link down, lock) is never held back by a rule of this document.
3. **Counting never acts.** Stage A has no effect on the table, the choice or the reports. A test may compare the routing table and every sent frame with and without stage A: they must be identical.
4. **Fail closed for what we send, fail open for what we count.** An error inside a check of §4 drops the entry it checked; it never sends the entry unchecked. An error inside a counter of §3 loses the count; it never drops a frame or an entry.
5. **No personal data.** Counters and log lines name only node calls, aliases and the neighbour's port number. They never hold a user call from an L4 circuit, an IP address or text content.

## 2. Settings: `routing.stability`

A new block of the routing config, normalized like `routing.flap_damp` (unknown keys dropped, out of range → default, never an exception). Schema and `param_doc` entry by DEV-Config. Default values:

| Key | Default | Range | Stage | Meaning |
|---|---|---|---|---|
| `mode` | `observe` | `off` / `observe` / `active` | all | `off`: neither A nor B. `observe`: A and B. `active`: A, B and (later) C/D. |
| `new_dest_max` | 200 | 10…5000 | B | new destinations taken from one neighbour per clock hour (§4.2) |
| `min_hop_tt` | 2 | 1…50 | A | lowest plausible INP3 transport time per hop, in units of 10 ms (§3.3) |
| `jump_factor` | 8 | 2…100 | A | a report that is this many times better than the last one over the same neighbour is a jump (§3.4) |
| `hyst_pct` | 20 | 0…100 | C | a challenger must be this many percent better than the current best way (§6.1) |
| `hyst_min` | 10 | 0…1000 | C | ... and at least this much better, in units of 10 ms (§6.1) |
| `echo_hold_s` | 60 | 0…300 | C | echo hold-down after the loss of the best way, in s; 0 = off (§6.2) |
| `report_min_s` | 60 | 0…3600 | C | an improvement over the same neighbour and destination is taken at most this often, in s; 0 = off (§6.3) |
| `demote_factor` | 2 | 1…16 | D | ways over a demoted neighbour count this many times worse; 1 = off (§7.1) |
| `demote_hits` | 20 | 1…10000 | D | suspect counts (tnn64 + p3 + p4 + p5) of one neighbour in one clock hour that demote it (§7.1) |
| `release_quiet` | 60 | 1…1440 | D | minutes below `demote_hits` before a demoted neighbour is released (§7.2) |
| `trusted` | `[]` | up to 100 calls | D | neighbours that are never demoted (§7.1) |

Stages C and D act only with `mode` `active`. With `observe` they keep no state, except what the counters of §6.2 need (loss time per destination); switching to `active` starts them fresh.

- `routing.flap_damp` stays as it is (own block, default off). This document does not change it.
- The settings take effect at the next routing apply. No PoPT restart is needed.

## 3. Stage A: observe (counters only)

All counters live in memory per neighbour, keyed by (neighbour call with SSID, port id). They are kept per clock hour in the routing hour record (`history.py`, `hours_*.jsonl`, 180 days, as today) under the new key `stability`. Each counter of §3.1 to §3.4 counts frames or entries; it never changes them.

### 3.1 Hour record

```
"stability": {
  "nbr": {"MD2NBA|0": {"tnn64": 0, "p3": 0, "p4": 0, "p5": 0, "out_refused": 0, "flood": 0,
                       "hold_unreach": 0, "hold_s": 0}},
  "flips": {"MD4DST": 3, "...rest": 17},
  "mode": "observe"
}
```
- `nbr` holds only neighbours with at least one count that is not zero.
- `flips` holds the 50 destinations with the most changes of the best way in the hour. The rest is summed under `"...rest"`, a key that is never a call.
- A change of the best way is a change of the neighbour that `find_best` returns for a destination, as seen by `BestTracker` (once a minute). This includes a change from or to "no way".

### 3.2 P1: trace of a negative 32-bit value (`tnn64`)

Checked on every received L3RTT frame, on the numbers that `codec` reads from its text: tic, srtt, rtt and `$M` (maxtime).

A number counts when it is **outside 0…2 147 483 647**, or **inside 4 294 967 000…4 294 967 295**. One count per frame, however many of its numbers hit.

The handling of the frame stays as today:
- the measurement only with matching ident, tic and rttstart;
- `_range`;
- `$M` ≤ 0 or > HORIZON means no limit (556da8c0).

### 3.3 P3 and P4: nearly impossible INP3 transport times

Checked on every entry of a received INP3 RIF. TT is the transport time in units of 10 ms.

- **P3 (`p3`):** TT = 1 for a destination that is not the neighbour itself, or for any entry with hops ≥ 2.
- **P4 (`p4`):** TT < hops × `min_hop_tt`, only for 2 ≤ hops < 10. Hops 10 and 11 are the usual "unknown" value (finding LB5) and never count. P3 has priority: an entry that hits P3 does not also count as P4.
- An entry with TT ≥ HORIZON or hops > `l3_max_lt` is an unreachable report (LB6) and counts in neither.

### 3.4 P5: jump (`p5`)

Checked whenever a received report (NODES quality turned into a time, INP3 TT, FlexNet time) updates an existing way to the same destination over the same neighbour.

- It counts when the new time is better than the old one by more than `jump_factor`: `new * jump_factor < old`. Both values are as stored in `routing_db`, before our own link time is added.
- The first report of a way, and the first report after the way was unreachable, never count.

### 3.5 Where the counts are shown

- The neighbour table `suspect_neighbours` of the routes audit (`route_stat_provider.py`) gets the columns `tnn64`, `p3`, `p4`, `p5`, `out_refused` and `flood`, summed over the chosen period.
- `ROUTING FLAP` and the routing window are unchanged in stage A. The full display comes with stage E.

## 4. Stage B: hard checks (default on)

Stage B acts when `mode` is `observe` or `active`; with `off` it is skipped.

### 4.1 Output check of our own reports (M7.1)

Every entry that PoPT is about to send to a neighbour is checked just before it is encoded, after every existing filter (`inform_peer` change filter, split horizon, export filters). This covers NODES broadcast entries, INP3 RIF entries and FlexNet destination entries.

An entry is sent only when **all** of these hold:
- **NODES:** quality is a whole number 0…255.
- **INP3:** TT is a whole number 0…HORIZON (60000); hops is a whole number 0…`l3_max_lt`.
- **FlexNet:** the time is a whole number 0…HORIZON; `ssid_low ≤ ssid_high`, both 0…15.
- **All protocols:**
  - The destination call can be sent by the AX.25 rule: `Call.validate(sending=True)`, 1–6 characters, SSID 0–15 (CORE-114).
  - The alias, when the entry has one, is at most 6 characters of the NET/ROM alias set: no control characters, no `:`.
  - The destination is not the neighbour the entry goes to. Our own node is reported only by its own entry, never as a learned way.

When an entry fails:
- That entry is **not sent**. The rest of the frame goes out. A frame left empty is not sent at all.
- The counter `out_refused` of the receiving neighbour is incremented.
- Logging (KOORDINATION, CORE-56 (b)): most refusals come from foreign data passed on (a call, alias or value learned from a neighbour's NODES, INP3 or FlexNet report, or a destination that is the receiving neighbour). They give **one WARNING per (receiving neighbour, rule) and clock hour**, with the first refused destination as an example. When the hour closes, or with the next line of that pair, the count of further refusals of the same pair in that hour is added (`... and N more`). No line per destination.
- **ERROR** only for `check failed` (an exception inside the check): that is a bug in PoPT. One ERROR per (receiving neighbour, exception type) and clock hour.
- The set of pairs already logged is bounded; when it is full, one note per hour says that further refusals are only counted (`out_refused`).
- Test: 10000 refused entries of foreign data from a few neighbours give a handful of WARNING lines and no ERROR.
- An exception inside the check counts as a failure of that entry (principle 4).

### 4.2 Table flood per neighbour (P8)

A **new destination** is a destination that has no way over this neighbour in `routing_db` yet. For each neighbour PoPT counts the new destinations it takes from it in the current clock hour.

- Up to `new_dest_max` new destinations per hour are taken as today.
- Beyond that, further new destinations from **this** neighbour are dropped for the rest of the clock hour, and each counts `flood`.
- Updates of ways that already exist over this neighbour, and every unreachable report, are **always** taken. A loss still acts at once (principle 2).
- Logging is one WARNING per neighbour and hour when its limit is reached: neighbour, limit, hour.
- Other neighbours are not affected.
- The global limit `params.max_nodes` stays as it is and is checked after P8.

## 5. Tests (for DEV-Testwache)

**Stage A**
- One test per rule P1, P3, P4 and P5: a value that hits, one that does not, and each boundary. P1 at 2 147 483 647 / 2 147 483 648 and 4 294 966 999 / 4 294 967 000. P4 at hops 9 and hops 10.
- Principle 3: the same input with `mode` `observe` and with counting cut out gives the same table and the same sent frames.
- `flips` and the top 50 with `"...rest"`.
- No user call, IP address or text in the hour record: the test searches the JSON for them.

**Stage B**
- One bad entry each for quality 256, TT 60001, hops `l3_max_lt` + 1, a 7-character destination, SSID 16, alias with `:` and destination = receiving neighbour. Each time that one entry is missing from the sent frame, the others are there, `out_refused` is 1, and there is exactly one ERROR line per hour.
- A frame left empty is not sent.
- P8: with `new_dest_max` = 10, the 11th new destination from MD2NBA in the same hour is dropped and counted. An update of an existing way and an unreachable report still pass. MD3NBB is not affected. The next clock hour takes new destinations again.
- `mode` `off`: neither A nor B.

**Replay** (`tests/l3_replay.py`, with a clock fed per frame, to be added): the corpus of the coordination runs through stage A and B without an exception. The counts are reported as the baseline for stage C.

## 6. Stage C: damping the choice (mode `active`)

All three rules change only which way PoPT chooses (and therefore what it reports). They never hold back a loss: when the current best way becomes unusable - quality 0 or ≥ HORIZON, link down, lock, link fault, flap damping that makes it unusable - the next usable way is taken at once (principle 2). The state lives in memory per destination; it is dropped when the destination is dropped and when `mode` leaves `active`.

### 6.1 Hysteresis (M1)

PoPT remembers the current best neighbour of each destination (the neighbour `find_best` returned last time, per option mask).

- While that way is usable, another way replaces it only when it is **both** at least `hyst_pct` percent better **and** at least `hyst_min` better: `new * 100 <= cur * (100 - hyst_pct)` and `cur - new >= hyst_min`. Both values as `find_best` compares them (with link quality, penalty and flap factor).
- Otherwise the current way stays the best one, even if another way is slightly better.
- If there is no current way (first choice, after a loss, after a restart), the best value wins as today.
- `notthis`, `port_ok` and the option mask are applied first; a remembered way that they exclude counts as not usable for that call.

### 6.2 Echo hold-down (P11)

When the best way to a destination is lost (it was usable and becomes unusable), a hold-down of `echo_hold_s` starts for that destination.

- During the hold-down, only ways that were already usable **before** the loss and have not improved since then may be chosen. A way that is new, or reachable again, or better than before the loss, is ignored for the choice.
- If no such way exists, the destination is unreachable for the rest of the hold-down. This is wanted: the "new" way is most often our own route echoed back (count to infinity).
- **Exceptions** (KOORDINATION>CORE-128):
  - A destination that is itself a direct neighbour (our own link, L/L+, internal link) is never held down.
  - A way over a neighbour whose link came up only during the hold-down may be chosen at once, if that neighbour reports the destination directly (hops 1) and it is not the neighbour over which the way was lost.
- The ways themselves are stored as reported; only the choice ignores them. After `echo_hold_s` the choice is normal again (with §6.1 from scratch).
- `echo_hold_s` 0 switches the rule off.
- **Counted in `observe` too** (stage A): for each clock hour and neighbour over which the way was lost, how often the hold-down would have made a destination unreachable (`hold_unreach`) and for how many seconds in total (`hold_s`). In `observe` nothing is held; only these two counters run, in the hour record (§3.1) beside the others. They are the numbers for the decision on `active` by default.

### 6.3 Smoothing of improvements (M1b)

Per (neighbour, destination): an **improvement** of an existing usable way is taken at most once per `report_min_s`. A further improvement within that time is not stored; the next report after the time is taken.

- A worsening and a loss are always taken at once.
- The first report of a way, and the first one after it was unreachable, are always taken.
- `report_min_s` 0 switches the rule off.
- A report that is not stored still counts as a report of the way: its timeout and its time of the last report are renewed, only the quality stays the stored one. So a way that a neighbour keeps reporting slightly better never times out, also when `report_min_s` reaches the route timeout (60 min with THENETMOD, `report_min_s` up to 3600 s).

### 6.4 Return after "unreachable" counts as a flap

The existing flap damping (`routing.flap_damp`, own switch, default off) counts a way of a neighbour that comes back within its window after an unreachable report like a link flap. Nothing changes while `flap_damp.on` is off.

### 6.5 Effect on what PoPT reports (INP3 RIF, NODES)

Stage C changes no frame and no field (principle 1); it changes only which way is chosen, and our reports always
carry the chosen way (KOORDINATION>PRP-111, R80):

- **INP3 RIF:** the entry of a destination carries the transport time and hop count of the chosen way, as without
  stage C. With the hysteresis (6.1) that is the held way, also while another way is up to `hyst_pct` percent (or
  less than `hyst_min`) better; the neighbours then see our time of the held way, not the slightly better one.
  - A neighbour sees a new hop count / a jump in the time only when our choice really changes, so a destination
    that flips between two ways of almost the same time no longer flips in our reports either.
  - The time of the held way still follows its own reports; the smoothing (6.3) limits how often an improvement
    of it is taken (and so reported), a worsening is reported at once.
  - A loss is reported at once as always (principle 2): the next usable way, or unreachable (HORIZON) for the
    rest of an echo hold-down (6.2).
- **NODES:** the same for the quality of the chosen way and its best neighbour field.
- **mode `observe` (default) and `off`:** no difference to a PoPT without stage C; every sent frame is the same
  (compare as in §5).
- Measured on the replay corpus (PRIO 178, `tests/routing_replay_p178.py`, 72 h, real link times): see §6.6.

### 6.6 Measured on the replay corpus (PRIO 178, R80)

`tests/routing_replay_p178.py` over `cb_net_72h` (1.17 million frames, ~60 h, real link times from the station's
own L3RTT probes), changes of the best neighbour per destination (checked once a minute), the table the same in
every row (162 nodes, 2200 ways):

| `routing.stability` | changes | most of one destination |
|---|---|---|
| `observe` (default) | 12451 | 778 |
| `active` (all of stage C and D, defaults) | 5102 (-59 %) | 471 |
| `active`, only 6.1 (`echo_hold_s` 0, `report_min_s` 0, `demote_factor` 1), `hyst_pct` 20 | 4850 (-61 %) | 402 |
| the same with `hyst_pct` 10 | 5706 (-54 %) | 491 |

The live station itself (its own INP3 reports in the capture) changes the hop count of the top destinations about
as often as the replay with `observe` (KOORDINATION>PRP-111): the flapping is the live network's, not the replay's.

## 7. Stage D: neighbour factor (mode `active`)

### 7.1 Demotion (M5 stage 2)

- A neighbour is **demoted** when its suspect counts in one clock hour (`tnn64 + p3 + p4 + p5` of stage A) reach `demote_hits`.
- While demoted, every way over it counts `demote_factor` times worse in the choice (`getquality`), at most HORIZON - 1. A way over it never becomes unreachable by the factor, and an unreachable way never becomes reachable.
- Like the flap damping, the factor applies only to a destination that has another usable way. A way that is the only one stays unchanged.
- Our own reports carry the chosen value, so a way over a demoted neighbour is reported with the factor (M6.2).
- Neighbours in `trusted`, local links (L/L+) and internal links are never demoted.
- One WARNING when a neighbour is demoted and one INFO when it is released: neighbour, port, counts.
- `demote_factor` 1 switches the rule off.
- A station that sends under the call of a good neighbour (radio) keeps that neighbour demoted as long as it goes on; the WARNING names neighbour and port, and the sysop can put it into `trusted` (Security, CORE-58).

### 7.2 Release

A demoted neighbour is released when for `release_quiet` minutes no clock hour reached `demote_hits` (checked once a minute). The release is the only way back; a new demotion starts the time again.

### 7.3 Not in this stage

The route check (`route_check.py`) keeps its own states (suspect, dead, probation); feeding them into the factor is not planned. The quarantine (sketch M5 stage 3, user decision F2) is §7.5 (audit B15). The PN to the own sysop (F5) is §7.6 (audit B15).

### 7.4 FlexNet route test

Parameter N107 asked for "an automatic FlexNet route test, off by default". PoPT has no automatic FlexNet route test: it never sends one by itself, it only shows the last route test it saw, if any (sketch §3.2). So there is nothing to switch off and no setting for it (KOORDINATION, audit B15). Should one be built later, it comes off by default.

### 7.5 Quarantine (sketch M5 stage 3, audit B15, R82)

User decision F2: offered, off by default, automatic only with its switch, also by hand.

- **Keys** (`routing.stability`): `quarantine` (switch, `false` by default), `quarantine_hits` (40, 1..10000), `quarantine_calls` (calls, at most 100, normalized like `trusted`).
- **Automatic:** only with `quarantine` on and mode `active`. A neighbour whose suspect counts of one clock hour (`tnn64+p3+p4+p5`, as in 7.1) reach `quarantine_hits` goes into quarantine. Never `trusted`, L, L+ or internal links.
- **By hand:** a neighbour in `quarantine_calls` is in quarantine in every mode but `off`, also without the switch; never an internal link.
- **Effect:**
  - Choice: its ways count `QUARANTINE_FACTOR` (= HORIZON) times worse, so only where no other way exists (`find_best`, as 7.1; capped at HORIZON-1). An only way stays usable.
  - Export: what it reports is never reported on. Internal links still see all. The filter acts on three ways, and they differ (CORE>PRP-20):
    - INP3 / unicast (`netrom_l3.py`, export loop with `Peer.export_blocked`): a way already reported is withdrawn once with quality 0, then nothing.
    - NODES broadcast (`_send_bake`): the entry is only left out. NODES knows no withdrawal, so the way ages out at the neighbour by its own obsolescence (OBSINIT there, a count of NODES broadcasts; for a N- neighbour of TNN `OBC_INI` = 60 min, `core/routing/constants.py`). Our broadcast interval is the param `broadcast` (30).
    - FlexNet (`flexnet_l3.py`): reported 0 once, then nothing.
  - The link itself, its measurement and the L2 stay; the counting goes on.
- **Release** (automatic only): after `release_quiet` minutes below `quarantine_hits`, checked once a minute. The neighbour is then still demoted until its own release (7.2). The switch off ends every automatic quarantine at once. A change of `quarantine_calls` acts at once (the new config marks the neighbours).
- **Restart:** an automatic quarantine lives in memory only, like the counters of stages A and C. After a restart of PoPT the counting starts anew. Only `quarantine_calls` (by hand, in the config) stays. So nothing sticks for good by itself (CORE>PRP-20).
- **Lag:** the export filter reads `peer.stab_quarantine`, set at the start (`load_config`) and once a minute. A new automatic quarantine acts on the choice at once and on the export within 60 s.
- **Logs:** one WARNING into an automatic quarantine, at most once per neighbour and clock hour (`log_throttled`, so a neighbour going in and out does not fill the log); one INFO out. Snapshot (9.1): `quarantined` per neighbour row (automatic or by hand); the keys of the snapshot itself stay those of 9.1. CLI `STAB`: state `quarantine`.
- **Rights (9.4):** weaker is the switch off, a call taken out of `quarantine_calls`, or a larger `quarantine_hits` (`net_admin._stability_wider`, step-up from the net). A call added is stronger.
- **Why off by default:** a part of the net behind the neighbour can lose its ways over us. Only a sysop who knows the neighbour switches it on.
- **Tests:** `tests/test_routing_stab_quarantine_b15.py` (config, unit, choice in the replay engine, INP3 export (withdrawn with 0), NODES broadcast (left out) and FlexNet export in the three-node sim, net_admin, STAB; counter-check: without the export hooks the export tests are red).

### 7.6 PN to the own sysop (sketch F5, audit B15, R82)

User decision F5: at most one PN per neighbour and day, off by default.

- **Key** (`routing.stability`): `sysop_pn` (switch, `false` by default).
- **When:** a neighbour is demoted automatically (7.1) or goes into an automatic quarantine (7.5). So only in mode `active`, never for `trusted`, L, L+ or internal links. Nothing for the quarantine by hand (the sysop set it), nothing at a release.
- **At most one PN per neighbour call and 24 h**, whatever the cause and the port. The day is counted in memory: after a restart of PoPT a neighbour can get one more PN (at most one per start). A demotion and a quarantine before the PN went out give one PN, the stronger state named. After a PN about a demotion the sysop hears nothing more that day (F5: one a day); that PN says so (CORE>PRP-22 KANN).
- **Way** (DEV-BBS, BBS>PRP-3): the stability module only notes the event (call, port, cause, hits; at most 50 waiting, more are dropped with one throttled WARNING). The minute task of the routing worker hands them to `popt.get_bbs().queue_system_pn(bbs.sysop_call(), topic, text)`: thread safe, local only, never forwarded. No BBS, no sysop call, a full queue or an error: nothing is sent, one throttled INFO; the event is not kept.
- **Text:** in the station's language (the 11 GUI languages, `cfg/string_tab_routing.py`). Topic in Latin-1 upper case, English for all: `ROUTING: <CALL> DEMOTED` or `ROUTING: <CALL> QUARANTINE`. Text: the neighbour, the port number, the suspect count of the hour and the threshold, what it changes (7.1 or 7.5), where to look (CLI `STAB <call>`, routing window), how to stop it (`trusted`, the switch). Only node calls and numbers: no user call, no address. The neighbour call comes from the net: it is normalized first (upper case, only `A-Z 0-9 -`, at most 9 characters, CORE>PRP-22). A call that is not valid gives no PN, one throttled INFO.
- **Lag:** at most 60 s after the event.
- **Rights (9.4):** `sysop_pn` is written by an admin, local or remote, like the other keys of the dialog. Neither direction is a step-up (user 29.12., SECURITY>PRP-107: no new step-up rules, warning and audit protect): `net_admin._stability_wider` keeps it as a known key, not as wider, and the GUI does not ask before saving it (`stab_model.weaker`). Every change gets its audit entry (9.4).
- **Tests:** once per call and day across both causes and ports; nothing when off, in `observe`, for trusted / L / internal, for the quarantine by hand; no BBS / no sysop / full queue: nothing, no exception; the text in all 11 languages within 79 characters a line; a broken call (control characters, 20 characters) gives no PN.

## 8. Tests for stages C and D (for DEV-Testwache)

- **6.1:** cur 300, challenger 240 (20 % and 60): switch; 241: no switch; cur 40, challenger 31 (more than 20 % but 9 < `hyst_min`): no switch; current way lost: switch at once to any usable way.
- **6.2:** best lost, a way learned new within `echo_hold_s`: not chosen, destination unreachable; a way usable before the loss and unchanged: chosen at once; after `echo_hold_s`: the new way is chosen. `echo_hold_s` 0: no hold-down; 301: default 60.
- **6.2 exceptions:** the destination is a direct neighbour (L, L+, internal, own link): never held down. A neighbour whose link comes up during the hold-down and reports the destination with hops 1: chosen at once; the same neighbour as the lost way, or hops 2: held down.
- **6.2 in `observe`:** nothing is held (choice as without stage C), but `hold_unreach` and `hold_s` count per hour and neighbour of the lost way: one count per destination that would have been unreachable, the seconds until a way would have been allowed again (at most `echo_hold_s`).
- **6.3:** improvements 800 → 600 → 400 within `report_min_s`: 600 is stored, 400 is not; a worsening and a loss in between are stored at once; after `report_min_s` the next improvement is stored.
- **7.1/7.2:** `demote_hits` reached: ways over that neighbour count `demote_factor` times worse, only where another way exists; a trusted neighbour is not demoted; after `release_quiet` minutes without reaching the threshold: released; one WARNING and one INFO.
- **mode:** with `observe`, choice and table are exactly as without stage C/D (compare as in §5).
- **Principle 2** for all of them: a loss of the best way switches over at once whenever another usable way is allowed.

## 9. Stage E: display and rights (text for DEV-GUI and DEV-Rechte; built, see the status row)

Only display and rights; nothing of stages A-D changes. Layout rule of the project: no sub-tabs, no scrolling of the window at 1280×720 (long lists scroll inside their table only).

### 9.1 Data (DEV-Core)

- The routing snapshot gets a key `stability`: `{"mode", "nbr": {"CALL|port": {tnn64, p3, p4, p5, out_refused, flood, hold_unreach, hold_s, demoted}}, "held": n, "demoted": n}` for the running clock hour. `demoted` per neighbour is `true`/`false`; `held` is the number of destinations in an echo hold-down right now (in `observe`: that would be). Only neighbours with a count or a demotion are listed, at most `NBR_MAX`.
- Read through the existing local query of the routing snapshot (UI port, read-only). No new remote command.

### 9.2 Routing window (DEV-GUI)

- **One status line** above the neighbour table, no new tab: `Stability: <mode> · demoted <n> · held <n> · refused this hour <n>`. Clicking it opens nothing; the values are a summary of 9.1. To keep the height at 720 px the links table shows 11 rows instead of 12 (DEV-GUI, GUI>KOORDINATION-388).
- **Neighbour table:** one more column `Stab` with a short text per neighbour: empty when all counts are 0; else the sum of the suspect counts (`tnn64+p3+p4+p5`), with the suffix `↓` while demoted. The tooltip lists the single counters, `out_refused`, `flood`, `hold_unreach` and `hold_s` of the hour.
- **Graph filter** "suspect only": a checkbox with a short text (long text in its tooltip) in the existing switch row; shows only ways over neighbours with a suspect count or a demotion. Off by default. If the all-languages fit test fails, it moves to the second row (view/filter).
- **Settings** (Lücken-Audit, KOORDINATION): the routing settings of the window get fields for `routing.stability.mode` (choice) and `trusted` (list of calls), shown to all, editable by an admin, local or remote (R80, SECURITY>PRP-102: `stab_model.can_edit`), operator and viewer read; saved through the routing settings like `flap_damp`, so every change gets its audit entry (9.4). The other keys stay in the parameter list (`param_doc`). Audit B15 (R82, PRP-135): `quarantine` (7.5), `quarantine_hits`, `quarantine_calls` and `sysop_pn` (7.6) are in the dialog **Neighbour check …** (Configuration › Node and links, with `routing.reach`), not in the stability box and not on the route audit page: with all 6 themes of the fit rule neither had the height (an 11th number on the route audit page was 17–33 px too high at 1280×720 in awdark/awlight).
- Texts in all languages of the GUI (DEV-GUI, translated like the rest).

### 9.3 Route audit (§3.5)

- The table `suspect_neighbours` of the route audit (`route_stat_provider.py`) gets the columns `tnn64`, `p3`, `p4`, `p5`, `out_refused`, `flood`, `hold_unreach` and `hold_s`, summed over the chosen period from the hour records (`record['stability']`), and `demoted_h` (hours with a demotion). Hours before R68 have no record: shown as `–`, not as 0.
- The query (route provider, export, CLI table) has all nine columns. The audit **window** shows four of them, so that it fits 1280×720 (nine would be about 1325 px): `Susp.` (tnn64+p3+p4+p5, the single values in the cell tooltip), `Refused/Flood` (out_refused/flood), `Held n/s` (hold_unreach/hold_s) and `demoted_h` (DEV-GUI, GUI>KOORDINATION-388).

### 9.4 Rights (DEV-Rechte)

| What | viewer | operator | admin |
|---|---|---|---|
| status line, `Stab` column, audit columns, graph filter | see | see | see |
| `routing.stability.*` (mode, echo_hold_s, all other keys, trusted) | see | see | see and change |

- Changing: the routing settings (`routing.config_apply` / `cfg.*` of the area `routing`), by an **admin, local or
  remote** (remote GUI over the mirror, R80; KOORDINATION>PRP-114, user line N172 "a remote admin may do all a local
  one may"; SECURITY>PRP-102). This replaces the R68 rule "no remote way changes `routing.stability`".
  - operator and viewer, local or remote: read only (the fields are read only, `cfg.patch` is admin).
  - **No REMOTE_SYSTEM:** it is no access to the computer, its files or programs.
  - **Weaker** (protects less): the mode lower (`active` → `observe` → `off`), a call added to `trusted`, a smaller
    `min_hop_tt`, `hyst_pct`, `hyst_min`, `echo_hold_s`, `report_min_s`, `demote_factor` or `release_quiet`, a larger
    `new_dest_max`, `jump_factor` or `demote_hits`. From the net it goes the way of every routing widening
    (`net_admin.routing_widened`): step-up after `gui.step_up` ('switch'), a notice at the core, the audit.
    In the dialog, local and remote alike, saving asks first and names the weaker keys; cancel is the default.
  - **Stronger** (the other direction, e.g. `observe` → `active`, a larger hysteresis): no step-up, no question.
  - The area must be read before it is written (otherwise StaleVersion), as for every area.
  - Default unchanged: mode `observe` (stage C and D off), as the user wants it.
  - The PRP remote admin and the system web keep only reading (9.1) until they get their own text.
  - **Precondition (SECURITY>PRP-103 MUSS):** `routing.config_apply` from the net is checked by `routing_widened`
    against the STORED config (not the client's `base`), like `cfg.patch`, and `_stability_wider` knows the
    directions above - DEV-Core 97553d956 (`fix/core-r80-routing-apply`). On R79 neither holds (no rule for
    `routing.config_apply`; the stage C/D values counted as known keys, a smaller one passed unchecked). The
    remote fields open only together with that core change.
- **Audit:** every change of `routing.stability` writes one audit entry: who, key, old value, new value. The values are settings, no secrets; for `trusted` the entry names the calls added and removed. `trusted` is compared as a set of calls (upper case, no blanks): another order or case is no change and gives no entry.
- **Who** (Security CORE-59, KOORDINATION): a UI command of a logged-in user (local GUI with role login, `gui_role`): `CALL (role)`; the local GUI without a login: `local`; a CLI command (routing CLI, console): `console`; anything else (internal, automatic, a way outside these): `system`.
  **TODO (S4 / N172, KOORDINATION 26.12.):** with the remote ways a logged-in user gets the origin as a prefix:
  `net:CALL (role)` or `prp:CALL (role)`, in one step with this section and the `cfg` `area_set` audit
  (core/ui_port/actor.who_of). `local` stays without `(admin)`; `console` and `system` stay. Nothing changes before.
- A read-only CLI command `STAB` (sysops of neighbour nodes) was not part of this stage; it came with its own text with DEV-Rechte (N107 b, R71: `cli/cli_commands/cli_cmd_routing.py`, `core/routing/stab_report.py`).

### 9.5 Tests (for DEV-Testwache)

- Snapshot: the `stability` key has the fields of 9.1 and follows the counters; with `mode` `off` it is `{}`.
- GUI: status line and column against a frozen snapshot (mapping, not a live dict); 1280×720 without scroll bar with the links table at 11 rows; filter off by default and in the all-languages fit test; the audit window with its four columns fits 1280×720.
- Query: the route provider's neighbour table has all nine columns of 9.3.
- Audit: sums over two hours with records and one before R68 (`–`).
- Rights: viewer and operator cannot write `routing.stability.*` (refused, nothing changed); admin can, locally only.
- One test per remote way: PRP remote admin, remote GUI and system web each try to write `routing.stability.mode` and `routing.stability.trusted`: refused, nothing changed, nothing in the audit as a change.
- Audit: an admin change (local or remote) of `mode` and of `trusted` gives one entry each, with who, old and new (for `trusted`: added and removed calls).

Dropped by the coordination (CORE-118): M2 (hold time for new ways) and M6.3 ("slowly better").
