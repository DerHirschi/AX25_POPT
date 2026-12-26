# Routing stability (Netz-Stabilisierung, PRIO 96)

| | |
|---|---|
| Status | Specification for the test watch (DEV-Testwache). Released by KOORDINATION>CORE-118 (26.12.) in stages. **Stage A (observe) and stage B (hard checks) are specified in full here and come in R68.** Stages C, D and E are only outlined in §6 and get their full text before they are built. Stages A and B built in R68 (`core/routing/stability.py`): counters, hour record, output check (NODES, INP, FlexNet), flood per neighbour, settings. Not yet: the audit columns of §3.5 (they need GUI texts, with stage E). |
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
- **Stufe C bis E** folgen später: Hysterese, Echo-Sperre, Glättung, Abwertung eines auffälligen Nachbarn, Anzeige und der CLI-Befehl `STAB`. Ob C ab Werk an ist, entscheidet der Nutzer nach den Zahlen aus A.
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
| `hyst_pct`, `hyst_min`, `holddown_s`, `report_min_s`, `demote_factor`, `release_quiet`, `quarantine`, `trusted` | see §6 | see §6 | C/D | not in the config yet: they come with their stage (an unknown key is dropped) |

- `routing.flap_damp` stays as it is (own block, default off). This document does not change it.
- The settings take effect at the next routing apply. No PoPT restart is needed.

## 3. Stage A: observe (counters only)

All counters live in memory per neighbour, keyed by (neighbour call with SSID, port id). They are kept per clock hour in the routing hour record (`history.py`, `hours_*.jsonl`, 180 days, as today) under the new key `stability`. Each counter of §3.1 to §3.4 counts frames or entries; it never changes them.

### 3.1 Hour record

```
"stability": {
  "nbr": {"MD2NBA|0": {"tnn64": 0, "p3": 0, "p4": 0, "p5": 0, "out_refused": 0, "flood": 0}},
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
- Logging is **one ERROR line per (neighbour, destination, rule) and clock hour**, naming the rule and the destination. A failed check is a bug in PoPT, not in the network.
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

## 6. Later stages (outline only, full text before they are built)

| Stage | Content | Default (planned) |
|---|---|---|
| C | Hysteresis of the choice (`hyst_pct` 20 %, `hyst_min` 10 = 100 ms), echo hold-down (`holddown_s` 60), smoothing per neighbour and destination (`report_min_s` 60). The return after "unreachable" counts as a flap for the existing flap damping. | User decision after the stage A numbers |
| D | Factor per neighbour in `getquality()` (`demote_factor` 2), fed by the counters of stage A and by the route check; back only after `release_quiet` (60 min); `trusted` neighbours never; quarantine only by hand (`quarantine` off). | stage 1 (display) and 2 on, quarantine off |
| E | `stability` in the routing snapshot; graph filter "suspect only" (DEV-GUI); read-only CLI `STAB` for sysops of neighbour nodes (rights with DEV-Rechte). | – |

Dropped by the coordination (CORE-118): M2 (hold time for new ways) and M6.3 ("slowly better").
