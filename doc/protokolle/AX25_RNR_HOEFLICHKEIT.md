# AX.25 RNR channel courtesy (Kanalhöflichkeit)

| | |
|---|---|
| Status | for R43, specification DEV-Plan-Protokoll (KOORDINATION>PLAN-PROTOKOLL-11, user request 2026-12-22); sections 3.1, 3.2 and 3.4 confirmed by DEV-Koordination 2026-12-22. Built in R43 (core: busy reasons and courtesy, DEV-AX25; file transfer reason `ft`), reworked in R52 (decisions KOORDINATION 1/2); port fields in the GUI since R53. Since R67 the per-link switch `set_courtesy()` (command `chan.set_courtesy`, section 9) and the counters `courtesy_stats()` (link state row, query `port.courtesy`, section 7) reach the user interface; displays at DEV-GUI. Not now: DX mode and PRP admin fetch (RNR-K1, section 9) |
| Version | no version on the wire: only standard AX.25 S frames (RR, RNR). Document 2026-12-22, code base `integration/2026-12-22-r42` 7267b406 |
| Owner | DEV-Plan-Protokoll (specification), DEV-AX25 (core) |
| Code | `ax25/ax25_l3/rnr_courtesy.py` (courtesy timer, settings `courtesy_cfg`, `COURTESY_INT`/`COURTESY_BOOL`); `ax25/ax25_l3/ax25Connection.py` (`AX25Conn.request_rnr`, `busy_reasons`, `set_busy`, `set_RNR`/`unset_RNR`, `set_courtesy`, `courtesy_active`, `courtesy_stats`, `_courtesy_end`, `_courtesy_t3_stretch`), `ax25/ax25_l3/ax25_L3_StateTab.py` (states 8, 10, 11, 13, 14, 16), `ax25/ax25_ports/ax25Port.py` (foreign-traffic hook); port defaults `cfg/default_config.py` (`parm_rnr_courtesy*`), port fields `gui/settings/port_settings/protocol_model.py` (`EXPERT_RNR`). RNR users: `ax25Digi.py` (`request_rnr(on, 'digi')`, `set_busy('digi', on)`), `ax25_util/pipe_endpoint.py` (`request_rnr(on)`, pipe back-pressure), `ax25_ft/ax25FileTransfer.py` (`set_busy` reason `ft`) and the RNR button `gui/guiMain/frames/guiMain_TabbedSideFrame.py` through the core command `chan.set_rnr` (`core/ui_port/commands.py`, then `set_RNR`/`unset_RNR`) |
| Layer | AX.25 L2, connected mode (information transfer), on shared radio channels |
| Tests | `tests/test_ax25_rnr_courtesy_r43.py`, `tests/test_ax25_rnr_r52.py`, `tests/test_proto_r52_rnr_cfg.py`, `tests/test_proto_r52_rnr_links.py`, `tests/test_proto_r52_rnr_poll.py`, `tests/test_proto_r52_rnr_reasons.py`, `tests/test_proto_r52_rnr_reset.py`, `tests/test_proto_r52_rnr_t3.py`, `tests/test_proto_r52_rnr_timing.py`, `tests/test_ft_rnr_reason.py`, `tests/test_cfg_port_rnr_courtesy.py`; radio model `tests/test_proto_funk_rnr_courtesy.py` (DEV-Testwache, §6.2 method of TX_BESTAETIGUNG: 36 seeds, paired) |

Example values: MD1ABC (own station), MD2XYZ (peer of the link), MD3OTH and MD4OTH (other stations on the channel),
MD5DIG (digipeater).

## Kurzfassung (Deutsch)

Hört PoPT auf dem Funkkanal fremden Verkehr, bittet es die Gegenstation einer Verbindung mit RNR („nicht
empfangsbereit“), eine Weile nicht zu senden. So bekommen die anderen Stationen Luft. Jeder weitere fremde
Rahmen verlängert die Pause, höchstens bis zu einer festen Obergrenze. Danach folgt eine Mindestzeit mit RR,
damit die Gegenstation nicht auflegt. Danach schickt PoPT RR, und die Gegenstation sendet weiter.

- **Fremder Verkehr** ist jeder Rahmen auf demselben Port, der weder von noch an eines unserer Rufzeichen geht
  und nicht von der Gegenstation stammt.
  - Eigene Digi-Wiederholungen zählen nicht.
  - Andere eigene Verbindungen zählen nicht; sonst würden sich zwei eigene Verbindungen gegenseitig abwürgen.
    Als Option (ab Werk aus) dürfen sie mitzählen.
- **Eigenes Senden bleibt unberührt:** Die Höflichkeit hält nur die Gegenstation an, nie uns selbst. T1, N2
  und die TX-Bestätigung laufen weiter wie bisher.
- **T3:** Während der Höflichkeit fragt PoPT nicht selbst nach (T3 wird auf die Höflichkeitsdauer hochgesetzt;
  den T3 der Gegenstation nutzt PoPT seit R52 nicht); danach gilt wieder der eigene Wert.
- **RNR hat heute mehrere Nutzer** (Dateitransfer, Pipe, Digi, GUI-Knopf). Die Verbindung sammelt alle
  Gründe (gebaut R43); RNR gilt, solange mindestens ein Grund besteht. Die Höflichkeit ist nur ein Grund unter mehreren.
- **Aus** unter DAMA, auf AXIP/TCP-Ports, im Vollduplex und ab Werk auf NET/ROM-Interlinks.
- **Gegenstellen:** Nach AX.25 2.0 und 2.2 bricht keine Station eine Verbindung ab, weil die Gegenstation lange
  RNR meldet; jede Antwort RNR mit F setzt den Wiederholungszähler zurück. Für TNN, TheNet, BPQ und alte
  TNC-Firmware ist das nicht aus Handbüchern belegt. Deshalb gibt es die Obergrenze und die RR-Pause, und die
  Testwache prüft es.

## 1. Purpose

- On a shared radio channel a link that moves much data (file, large PRP fetch, log download) takes most of the
  air time. Other stations wait or collide.
- PoPT can pause the **peer's** sending with the standard busy indication (RNR) while it hears other traffic
  on the channel, and let it go on with RR when the channel is quiet again.
- It is a courtesy towards third stations. It does not make our own link faster, and it costs a few S frames
  (section 5.6). It is therefore an option, off by default, except where a mode switches it on (section 9).
- Nothing new goes on the air: only RR and RNR as AX.25 2.0 (2.3.4.2, 2.4.4.7, 2.4.4.8) and 2.2 define them.

## 2. Frame format

No new frame. The courtesy uses:

| Frame | Sent | Meaning here |
|---|---|---|
| RNR response, F as asked, N(R) = V(R) | when the courtesy starts, and as the answer to every I frame or poll while it lasts | "do not send I frames now"; acknowledges everything received so far |
| RR response, N(R) = V(R) | when the courtesy ends and no other busy reason is left | "go on" (2.0 2.4.4.8: RR clears the busy condition) |

- The N(R) of every RNR acknowledges all I frames received in sequence (2.0 2.3.4.2.2). I frames that still
  arrive are taken (section 3.4); nothing is thrown away.
- PoPT does not send RNR or RR as a command with P for the courtesy. A poll costs one more frame on the busy
  channel and is not needed: the peer polls by itself (2.0 2.4.4.2.2).

## 3. Procedures

### 3.1 Busy reasons (one RNR state for every user)

Today four parts of PoPT switch RNR directly, and the last call wins (`request_rnr`: "the last wish wins";
`set_RNR` / `unset_RNR` from file transfer and GUI). With a fifth user that no longer works: the courtesy
ending would release a file transfer that is really full, and the other way round.

**Rule (MUSS for the build):**

- The connection keeps a set of busy reasons. Fixed names: `app` (pipe, app binder), `digi` (managed digi:
  the other side is full), `ft` (file transfer), `user` (GUI button or command), `courtesy` (this document).
- `request_rnr(on, reason='app')` adds or removes one reason from any thread (a port job); `set_busy(reason, on)`
  does it in the port loop. The order of the arguments is that of the code (R52-RNR-1, decision KOORDINATION:
  the code stays, the spec follows); a swapped call (`request_rnr('user', False)`, `set_busy(True, 'ft')`) raises
  `TypeError` instead of setting a reason named 'False' and leaving the link silent in RNR. `set_RNR()` /
  `unset_RNR()` stay for old callers as the reason `user`; the file transfer moves to `ft` (section 9).
- **Threads (R52, decision KOORDINATION 3):** the set of reasons and the S frame buffer are only changed in the
  port thread of the link. `set_busy` called from another thread while the port loop runs (GUI button through
  `set_RNR`) goes there as a port job (`request_rnr`); in the port thread, or with no loop running (tests,
  shutdown), it acts at once.
- The link is busy (RNR) while the set is not empty. RNR goes out when the set becomes non-empty, RR when it
  becomes empty. Adding or removing a reason while others are still set sends nothing.
- Status and log name the reasons that are set.

### 3.2 What counts as foreign traffic

A frame received on the **same port** as the link counts when all of these hold:

1. Its source is none of our own calls (station call, node call, alias, digi calls, with any SSID we answer to).
   Digi calls are those the port repeats for: a digi station, its SSIDs (R46 S1 `digi_ssids`, or the rule
   "SSID = port") and its alias (D5 `digi_alias`, R47 `alias_any_ssid`), decided as for repeating
   (R52-RNR-3).
2. Its destination is none of our own calls. Frames to or from our own other links are ours: our own
   scheduling shares the air between them. Otherwise link A throttles link B and B throttles A, and both
   stall in turn. Option `rnr_courtesy_own` (default off, decision DEV-Koordination 2026-12-22): frames of our
   own **other** links count too (never those of this link). With it on, two courteous links on one port pause
   each other in turn; the upper limit of 3.3 step 4 still holds for each.
3. It is not a frame of the peer of this link, as source or destination (also when it comes through a
   digipeater: the source/destination calls count, not the last hop).
4. It is not our own transmission heard back and not a frame we repeat as a digipeater (a frame whose next
   unrepeated digi entry is one of our calls is ours to repeat: it does not count; once we repeated it, the copy
   heard back is ours too).
5. It is a valid frame (FCS correct, as delivered by the TNC or KISS).
6. UI frames (beacons, APRS, UI of PRP) count only with the setting `rnr_courtesy_ui` (default: no, RNR-K1).

Every counting frame starts or restarts the hold time of every courteous link on that port.

### 3.3 Sequence

Settings in section 7. Times in seconds.

1. **Start.** A counting frame is heard, the link is in information transfer (section 4) and the peer is active:
   it sent an I frame within the last `rnr_courtesy_active_s`. Then:
   - add the reason `courtesy` (section 3.1); the first reason sends RNR as a response, N(R) = V(R);
   - start the hold timer with `rnr_courtesy_hold_s`;
   - note the start time of this busy period, if none is running.
2. **Further foreign frames** restart the hold timer. Nothing is sent.
3. **Hold timer runs out** → remove the reason `courtesy`. If no other reason is left: RR response,
   N(R) = V(R). The peer goes on (section 5.4).
4. **Upper limit.** Is the reason `courtesy` set for `rnr_courtesy_max_s` without a break, it is removed even
   while foreign traffic goes on. Then for at least `rnr_courtesy_rr_min_s` no new courtesy starts on this link.
   Foreign frames in this time are not remembered. After that time the next foreign frame starts anew (step 1).
5. **The peer is not active** (no I frame within `rnr_courtesy_active_s`): no courtesy starts. An RNR to an idle
   peer only adds frames to the busy channel.

Example (hold 10 s, upper limit 120 s, RR at least 10 s):

```
t=0    MD3OTH>MD4OTH heard          MD1ABC>MD2XYZ RNR  (N(R)=V(R))
t=4    MD4OTH>MD3OTH heard          hold timer again 10 s
t=6    MD2XYZ>MD1ABC RR P (T1)      MD1ABC>MD2XYZ RNR F
t=14   hold timer runs out          MD1ABC>MD2XYZ RR
t=15   MD2XYZ>MD1ABC I ...          normal transfer
```

### 3.4 While the courtesy lasts

- **I frames of the peer still arrive** (the RNR was lost, or they were on the air already): an I frame in
  sequence is taken and delivered as usual. The answer is RNR with N(R) = V(R), so the peer stops and has
  nothing to repeat. Throwing it away (2.0 2.4.4.2.2 allows that for a really busy station) would only cost a
  repeat on the busy channel. Out of sequence: as today in the busy states (8, 10, 11, 13): RNR again, no REJ, the frame is not kept; the
  peer repeats it after our RR (accepted deviation of the build 50429b2b, review AX25-46: a REJ would ask for a
  repeat into the busy channel).
- **A poll of the peer** (RR, RNR or I with P): answer RNR with F (2.0 2.4.4.8), N(R) = V(R).
- **Poll and busy change in the same loop (R52-RNR-2):** the RNR at the start or the RR at the end replaces an
  S frame response that still waits; when that one carried F (the answer to a poll), the new frame carries F
  too. Otherwise the poll goes unanswered and the peer polls again after its T1 (N2 + 1).
- **Own sending:** unchanged. The courtesy does not stop our T1, does not touch N2, the TX confirmation or the
  T1 hold, and does not keep our I frames back. CSMA and DAMA decide when we send. Today `set_RNR` stops T1
  (`set_T1(stop=True)`); for the reason `courtesy` that must not happen. MUSS for the build: adding a busy
  reason never stops or restarts T1 while I frames of ours are outstanding.
- **Our own RNR is lost:** the peer goes on sending; each I frame gets RNR again (above).
- **The peer's RNR:** independent. Both busy is state 10 / 13 / 16, as today.

### 3.4a Own T3 while the courtesy lasts (user request 2026-12-22, KOORDINATION>PLAN-PROTOKOLL-12)

- T3 (inactive link timer) makes us poll an idle link (RR/RNR P command). While we hold the peer with RNR the
  link looks idle to us, and every T3 poll would add a poll and its final to the busy channel. The peer polls
  us anyway (its T1 against our busy state), so the link is checked without our T3.
- Rule: when the reason `courtesy` is set, our T3 uses `T3_eff = max(own T3, rnr_courtesy_max_s +
  rnr_courtesy_rr_min_s)`; a running T3 is not shortened: its end becomes `max(current end, now + T3_eff)`.
- No peer T3 (R52, decision KOORDINATION 1: wire it or remove it - removed): the stored estimate
  (AX25_GEGENSTATION_PARAMETER.md) would need a database read in the port thread, and `max_s + rr_min_s`
  (factory 130 s) already covers the longest courtesy period (120 s).
- So no T3 poll of ours falls into a courtesy period. When the reason `courtesy` is removed, T3 goes back to the
  own value: it is restarted with the own T3 from that moment (never earlier than the courtesy end).
- Only T3. T1, N2, T2 and the T1 hold of the TX confirmation stay as they are (3.4).
- T2 (since R50 automatic with a reserve for the peer's keying and a measured burst gap, foreign_protocols_ax25.md
  L11; 1200 Bd factory 2.0 s, at most 2.30 s): the courtesy RNR goes out like every S frame of ours only after T2,
  so it never cuts into a burst of the peer; it starts up to T2 after the peer's last I frame (before R50 about
  1.5 s at 1200 Bd). RNR F and RR F answers to a poll go out at once as before. While holding, the peer sends no
  I frames, so T2 does not run; the RR at the end goes out without delay. The gap measurement of T2 needs two
  I frames in sequence that came faster after a frame of ours than the peer could have answered it; the first
  I frame after the RR at the end of a courtesy normally does not meet that (the peer must key up first), and
  when it does, the measured T2 stays under the cap of L11 like any other measurement.
- A frame of the peer restarts T3 as today; the peer's polls during the courtesy therefore keep T3 from running
  out anyway. The rule matters when the peer does not poll (it has nothing to send any more).
- Other busy reasons (`ft`, `app`, `digi`, `user`) keep today's T3 handling.

### 3.5 End of the link

- DISC, DM, N2 failure (link given up): the link leaves information transfer (state 5-16 to 0, 1, 3, 4) and
  all busy reasons go (R52, decision KOORDINATION 2), the courtesy timer stops, nothing is sent; a request that
  was still waiting for the port loop is dropped.
- Our own link reset (SABM(E) after FRMR, an invalid N(R), or N2 polls answered without final; state 2, the
  session goes on after the UA): like a reset by the peer, only `courtesy` goes. Pipe and file transfer keep
  their own busy flag and ask only on a change; dropping their reason here would leave the peer sending into a
  full buffer for the rest of the link. After the UA the link goes back to the busy state while a reason is set
  (S2: state 8). Is the own reset given up in state 2 (no UA after N2 tries, or a DM/DISC), the link goes
  to state 1 or 0 and all busy reasons go (R52-RNR-4).
  (R52: deviation from decision 2 "also after an own N2 reset", accepted by KOORDINATION 2026-12-24.)
- After a link reset by the peer (the link stays in information transfer), a busy reason that is still set (`ft`, `app`, `digi`, `user`) sends RNR right
  after the UA, as today (foreign_protocols_ax25.md L3). `courtesy` does not: it starts again with the next
  foreign frame.

## 4. States

The courtesy only acts in information transfer: AX.25 L3 states 5 to 16 of PoPT
(`ax25_L3_StateTab.py`; 5 ready, 6 REJ sent, 7 waiting for final, 8 to 16 with busy conditions).

| Courtesy state | Entered | Left |
|---|---|---|
| off | setting off, or not in information transfer, or DAMA / AXIP / full duplex (section 5.1) | setting on and conditions met |
| ready | link in information transfer, setting on | counting frame with an active peer → holding |
| holding (reason `courtesy` set) | counting frame | hold timer out → ready; upper limit → resting; link ends → off |
| resting | upper limit reached | `rnr_courtesy_rr_min_s` passed → ready |

The L2 states 8, 10, 11, 13, 14, 16 (own busy) are entered and left as today, by the set of busy reasons
(section 3.1). The courtesy adds no L2 state.

## 5. Errors, edge cases, limits

### 5.1 Where the courtesy never acts

| Case | Why |
|---|---|
| DAMA (slave or master) | the master grants the air; RNR on top would fight it |
| AXIP, AXUDP, KISS over TCP to a remote TNC emulator, any port without a shared radio channel | there are no third stations on the air to make room for |
| Full duplex port | sending and receiving do not compete |
| Not in information transfer (link setup, DISC, FRMR) | nothing to pause |
| NET/ROM interlinks (links of the routing engine): default off | L3 and L4 timers (L3RTT, NR-F4/F5 L4 T1) wait for L2 progress; a long RNR on an interlink can let them run out. On only with the setting per link, at the sysop's own risk |
| Managed digi, onward link | the digi reason `digi` already steers it; the courtesy applies to the incoming link only if switched on for it |

### 5.2 Upper limit and the peer's patience

- AX.25 2.0 2.4.4.9 and 2.2 (timer recovery): a station that polls a busy peer counts N2 only for polls without
  any final answer. An RNR with F is a final answer. A standard station therefore never drops the link while
  the peer answers with RNR F, however long that takes.
- PoPT as the peer (foreign_protocols_ax25.md, "Peer busy", round 41b): a final RNR sets RC to 0 and PoPT polls
  again after T1. It never drops the link because of a long RNR.
- TNN 1.79, TheNet, BPQ32 and old TNC firmware (TF, TAPR): their manuals in `AGENTS/spezifikationen` do not
  say how they count polls against a busy peer (the TNN manual names only the states "Remote Busy" and
  "Waiting Ack and Remote Busy"). **Not checked.** Some implementations are known to count every poll against
  N2, also with an RNR answer; with N2 10 and T1 5 s such a station would drop a link after about 50 s of RNR.
- Therefore: upper limit `rnr_courtesy_max_s` (default 120 s) and afterwards at least `rnr_courtesy_rr_min_s`
  (default 10 s) without courtesy. The RR in that pause lets the peer send and resets any count it keeps.
- The upper limit is per busy period of the reason `courtesy` only. Other reasons (`ft`, `app`, `digi`,
  `user`) keep their own rules, as today.
- DEV-Testwache checks it (section 10). Until a foreign peer is tested, the changelog and the setting help say:
  "with TNN, TheNet, BPQ or an old TNC as peer not tested; if links drop, lower the upper limit".

### 5.3 Busy channel for a long time (APRS, beacons)

- On a channel with steady UI traffic (APRS every few seconds) the courtesy would hold the peer for the upper
  limit, rest for the minimum RR time and start again: the link runs at about `rr_min / (max + rr_min)` of
  its speed (10 / 130 ≈ 8 %).
- That is what the user asked for, but it must be visible: the status shows the share of time in RNR. Since
  RNR-K1 (5.6) `rnr_courtesy_ui` is off by default, so beacons and APRS do not start the courtesy; its help says
  why (R52: the earlier wording "off on APRS channels" is gone with that default).

### 5.4 Resuming after RR

- The peer may sit in timer recovery (it polled and got RNR F). An RR response without F updates its V(A),
  but it may only go on after its next poll and our RR F, so up to one T1 of the peer after the RR (2.2 SDL,
  timer recovery). This is expected and needs no extra frame.
- PoPT does not send RR P (command) to speed this up (section 2).

### 5.5 Several courteous links on one port

- Every link has its own hold timer and its own upper limit. One counting frame restarts all of them.
- Frames of our own links never count (section 3.2), so courteous links do not pause each other.

### 5.6 Cost

- Start: one RNR. While holding: one RNR F per poll of the peer (one per T1 of the peer, typically 3–10 s),
  plus the peer's poll. End: one RR.
- A courtesy of 10 s with a peer T1 of 5 s costs about 6 S frames. It pays off only when the peer would
  otherwise have sent several I frames into the busy channel; hence the condition "peer active" (3.3 step 5).
- The radio model of DEV-Testwache measures this (section 10); if the S frames cost more air time than they
  save, the defaults change.
- **Result RNR-K1 (DEV-Testwache 2026-12-22, ad229d43, 6 variants × 36 seeds, report
  `DEV-Testwache/berichte/RNR_HOEFLICHKEIT_FUNK_2212.md`):** the S frames of the holding station cost 1004 s of air
  time, the I frames kept out of busy times save 168 s. Where all stations hear each other CSMA already avoids
  those I frames (saving about 0); only with hidden stations is there a saving, still below the cost. Third
  stations gain (overlapped frames about halved with hidden stations, shorter wait), but the link drops to 40–90 %
  of its throughput, and on a channel with APRS the courtesy is active 61–71 % of the time.
- **Decision (DEV-Plan-Protokoll 2026-12-22):**
  1. The courtesy stays an option for the user, off by default. No mode switches it on by itself (section 9: DX
     mode and PRP admin fetches do not use it) until a measurement shows that it saves more than it costs.
  2. Default `rnr_courtesy_ui` = no: beacons and APRS no longer start it (the APRS variants were the most
     expensive: 8.8 s more S frames, 0.2 s saved).
  3. R43, to be measured before any default changes: a start only after `rnr_courtesy_start_n` counting frames
     (proposal 3) within `rnr_courtesy_hold_s`, and a start only on a hint of hidden stations (a foreign frame that
     overlaps a frame of the peer, or an out-of-sequence I frame of the peer). DEV-Testwache measures both with the
     same 36 seeds; the defaults follow the result.
- **Result of the start variants (DEV-Testwache 2026-12-22, e830da41, 36 seeds × 6 channel pictures, 1080 runs):**
  S frames added against I frames saved in busy time: default (ui no) 453 s / 174 s; `start_n` 3: 231 s / 97 s;
  start on a hint of hidden stations: 92 s / 66 s. Only the hidden-hint start in the channel picture with hidden
  stations meets the rule (62 s / 75 s, overlap 11.5 → 8.5 %). The wait of third stations rises in every mode
  (+10 % hidden hint, +46 % default); a transfer takes 2.3 × as long. No losses, no resets.
- **Final decision (DEV-Plan-Protokoll 2026-12-22):** the courtesy stays an opt-in option, off by default; none of
  the start variants is built (neither meets the cost rule in general, and third stations, whom the courtesy is
  meant for, wait longer). RNR-K1 stays an expected failure in the radio model as the record. Reopen only with a
  new idea that lowers the wait of third stations.

### 5.7 Limits of the settings

| Setting | Default | Range | 0 means |
|---|---|---|---|
| `rnr_courtesy` | off | off / on | – |
| `rnr_courtesy_hold_s` | 10 | 2–120 | – |
| `rnr_courtesy_max_s` | 120 | 0–600 | courtesy off (no upper limit is not offered) |
| `rnr_courtesy_rr_min_s` | 10 | 5–120 | – |
| `rnr_courtesy_active_s` | 30 | 5–300 | – |
| `rnr_courtesy_ui` | no (RNR-K1; before: yes) | yes / no | – |
| `rnr_courtesy_own` | no | yes / no | – |

- Port configuration keys carry the prefix `parm_` (`parm_rnr_courtesy_hold_s` …) like every port key; the link
  API (`set_courtesy(**overrides)`) uses the names without it.
- A broken or missing value gives the default; out of range is clipped.
- Old configurations get the defaults (courtesy off).

## 6. Security

- No rights change. RNR and RR are standard frames, as today.
- A third station can trigger the courtesy by sending frames. The worst case is the upper-limit duty cycle of
  section 5.3 on a link that has the courtesy on. That is no worse than a third station simply keeping the
  channel busy. No setting can be changed from the air.
- Remote setting (PRP admin, section 9) uses the existing rights of PRP admin; no new right.
- Config import: `parm_rnr_courtesy` of every port is on the block list of `cfg/cfg_transfer.py` (`port_cfgs`): a
  foreign export never switches the courtesy on; it is switched on only locally.
- Nothing is encrypted; RNR and RR are plain AX.25 frames.

## 7. Settings, log, counters

- Settings per port (defaults for its links) and per link (overrides), names as in 5.7. The port setting is a
  default only: a link's own setting wins.
- Log, per link: INFO when the courtesy starts for the first time on a link and when the upper limit is
  reached (once per busy period); DEBUG for every start and end.
- Counters per link: time in courtesy RNR (s), number of starts, number of upper-limit ends. Shown in the link
  status of the GUI and the node CLI, and in the port statistics as a sum. `courtesy_stats()` (`holding`, `time_s`,
  `starts`, `max_ends`) reaches the user interface (R67, KOORDINATION>CORE-115 2): the channel's state row
  (`chan.state`, field `courtesy`: `active`, `own` True/False/None = the port's setting, and the counters) and the
  query `port.courtesy` (operator, local only): per port since its start the sum of the links that left
  (`AX25Port.del_connections`) and of the live ones (`time_s`, `starts`, `max_ends`, `links` that ever held,
  `holding` now). The display (GUI link status, port statistics) is DEV-GUI's; the node CLI has no link status
  command yet.

## 8. Versions and backward compatibility, FBB, TNN, BPQ

- Nothing new on the wire: every AX.25 station understands RNR and RR (2.0 and 2.2).
- PoPT ↔ PoPT: the PoPT peer handles a long RNR (section 5.2).
- FBB uses a TNC or the kernel stack for L2; behaviour as that L2. TNN, TheNet, BPQ: not checked (5.2).
- Default off: nothing changes for existing installations until the user, the DX mode or a PRP admin fetch
  switches it on.

## 9. Users of the mechanism

| User | How | Owner |
|---|---|---|
| per link | setting `rnr_courtesy` of the link (GUI switch per channel, node CLI). Built in the core (`set_courtesy(on, **overrides)`); command `chan.set_courtesy` (operator, local only, `mode` on/off/port, done in the port loop) since R67; the GUI switch per channel is DEV-GUI's, no node CLI switch yet | DEV-AX25 (core), DEV-GUI |
| DX mode | **not now (RNR-K1, 5.6):** the courtesy costs more air time than it saves; DX mode does not switch it on until a measurement shows a gain. Planned: DX mode on → `rnr_courtesy` on for the links on its port; off → back to the link's own setting | DEV-Plan-Automation, DEV-GUI |
| PRP admin, large fetches (logs, files, data) | **not now (RNR-K1, 5.6)**, as DX mode. Planned: option of the fetch, the serving station switches the courtesy on for the link of that fetch while it lasts | DEV-PRP |
| file transfer | moves its own RNR (receive buffer full) to the reason `ft` of section 3.1; the courtesy is a second, independent reason. FT does not need the courtesy timer | DEV-FileTransfer |
| pipe, app binder | `request_rnr(on)` (reason `app`) | DEV-Core / DEV-AX25 |
| managed digi | `request_rnr(on, 'digi')` | DEV-AX25 |
| GUI RNR button | core command `chan.set_rnr` (`core/ui_port/commands.py`), which calls `set_RNR()` / `unset_RNR()` (reason `user`) | DEV-GUI |

API (core, DEV-AX25): `request_rnr(on, reason)`, `set_busy(reason, on)` (port thread), `busy_reasons()`, `set_courtesy(on)` per link, and the
counters of section 7. Other modules use only these.

## 10. Tests

Unit tests (DEV-AX25):

1. Reasons: `ft` set, `courtesy` set and removed → no RR (ft still set); `ft` removed → RR. And the other way
   round.
2. Foreign frame with active peer → RNR; further frame within hold → no frame, timer restarted; hold out → RR.
3. Frames that do not count: from/to own calls, from/to the peer (also via digi), our digi repeat and its echo,
   UI with `rnr_courtesy_ui` off.
4. Idle peer (no I frame within `active_s`) → no RNR.
5. Upper limit: steady foreign traffic → RR after `max_s`, no RNR for `rr_min_s`, then RNR again.
6. I frame of the peer during the courtesy → delivered, answered RNR with N(R) = V(R).
7. Poll of the peer → RNR F.
8. Own I frames outstanding when the courtesy starts → T1 keeps running, N2 unchanged, our frames go out.
9. DAMA, AXIP port, full duplex, interlink default → nothing happens.
10. Link reset by the peer during the courtesy → no RNR after the UA for `courtesy`; RNR for `ft`.
11. Settings: defaults, range clipping, broken values, `max_s` 0 = off, old configuration.
12. `rnr_courtesy_own`: off → frames of an own other link do not count; on → they count; frames of this link
    never count.
13. T3 during the courtesy: no own T3 poll within a courtesy period; after
    the end T3 runs with the own value from the end; a running T3 is never shortened.

Radio model (DEV-Testwache, §6.2 method of TX_BESTAETIGUNG: 36 seeds, paired):

- Link with file transfer and third stations: air time of the third stations, their waiting time, collisions,
  and the throughput of the link, with and without courtesy.
- Steady UI traffic (APRS model): duty cycle as in 5.3, link not dropped.
- Peer with long RNR: PoPT peer (no drop), and a model peer that counts every poll against N2 (drop without
  the upper limit, no drop with it).
- Cost of S frames (5.6): S frames added against I frames saved into busy times.

No merge without this specification, the unit tests and the radio-model tests (KOORDINATION>PLAN-PROTOKOLL-11).
