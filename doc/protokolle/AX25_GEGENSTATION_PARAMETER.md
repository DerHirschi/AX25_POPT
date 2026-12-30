# AX.25 parameters of the peer, estimated passively

| | |
|---|---|
| Status | specification DEV-Plan-Protokoll (KOORDINATION>PLAN-PROTOKOLL-12, user request 2026-12-22). Built in R43: measuring in the core (DEV-AX25), table and store (DEV-DB/DEV-UserDB), switch `peer_params` and row limit `peer_params_max`; writer thread R48; GUI display in the User DB window, tab Stations, read only (U7-6). Planned (not built): T1 from repeated SABM (3.1 c), the suggestion with `peer_params_apply` (section 6), the display in the node CLI |
| Version | nothing on the wire: PoPT only listens. Stored record version 1 (section 2). Document 2026-12-22, code base `integration/2026-12-22-r42` 7267b406 |
| Owner | DEV-Plan-Protokoll (specification), DEV-AX25 (estimators), DEV-UserDB/DEV-DB (store) |
| Code | `ax25/ax25_l3/peer_params.py` (`LinkMeter` estimators, no Tk, O(1) per frame; outbox `submit`; `PeerParamsWriter`; `enabled`), hooks in `ax25Connection.py` (RX and TX of the link); `sql_db/db_peer_params.py` (table `peer_params`, `PEER_PARAMS_MAX`); `UserDB/peer_params.py` (`PeerParamsStore`, merge, read API), `UserDB/peer_params_model.py` (record semantics, confidence); `gui/UserDB/guiUserDB_peer_params.py` (display); `cfg/db_cfg.py` (keys `peer_params`, `peer_params_max`). Uses what exists: `ax25_l2/ax25dec_enc.py` (`dama_hint`, modulo-128 bit of the source SSID), `ax25_l2/ax25_xid.py` (`decode_xid_info`), `cli/cliStationIdent.py` (station ID, BBS SID) |
| Layer | AX.25 L2, connected mode; observation only |
| Tests | `tests/test_ax25_peer_params.py`, `tests/test_ax25_peer_params_writer_r48.py`, `tests/test_cfg_peer_params_max.py`, `tests/test_cfg_peer_params_switch.py`, `tests/test_core_db_nightjob_peer_params.py`, `tests/test_db_peer_params.py`, `tests/test_db_peer_params_modulo_r47.py`, `tests/test_userdb_peer_params.py`, `tests/test_userdb_peer_params_runtime.py`, `tests/test_userdb_peer_params_view.py`, `tests/test_gui_userdb_peer_params.py`; radio model DEV-Testwache: estimates against the known parameters of model peers (section 10) |

Example values: MD1ABC (own station), MD2XYZ (peer), MD5DIG (digipeater).

## Kurzfassung (Deutsch)

PoPT schätzt die AX.25-Parameter einer Gegenstation, indem es nur mithört. Es sendet dafür keinen einzigen
zusätzlichen Rahmen. Geschätzt werden:

- T1 (FRACK) aus dem Abstand der Wiederholungen bzw. Abfragen der Gegenstation;
- die Antwortzeit (T2 samt TXDelay);
- T3 aus dem Abstand ihrer Leerlauf-Abfragen;
- N2, nur wenn ein Abbruch beobachtet wird;
- MaxFrame und Paclen als beobachtete Untergrenzen (höchste Zahl offener I-Rahmen, größtes I-Feld);
- Modulo 8/128, DAMA und die Software-Kennung.

Jeder Wert wird je Rufzeichen (mit SSID) und Port in einer eigenen Tabelle der PoPT-DB gespeichert, mit Zahl der Beobachtungen, Streuung und Zeitstempel.
Daraus folgt ein Vertrauensmaß: unbekannt, schwach, brauchbar oder sicher. Hat die Gegenstation per XID
Parameter genannt, gelten diese.

Gebaut ab R43; angezeigt im Fenster der Benutzer-DB (Reiter Stationen, nur lesen). Die RNR-Höflichkeit nutzt den
gespeicherten T3 nicht (R52). Noch nicht gebaut: der Vorschlag für eigene Parameter, T1 aus wiederholtem SABM und
die Anzeige im Knoten-CLI. Eigene Parameter ändern sich nie automatisch ohne eigenen Schalter.

Die Messung ist ungenau: Der Kanal, CSMA, Digipeater und die TXDelay verfälschen jeden Abstand. Die Spec legt
deshalb fest, welche Beobachtungen zählen und welche verworfen werden.

## 1. Purpose

- Know how a peer behaves without asking it: no test frames, no XID of our own, no extra air time.
- First use (planned): the RNR courtesy sets our T3 to the peer's T3 while it holds the peer
  (AX25_RNR_HOEFLICHKEIT.md 3.4a). Not used since R52 (decision 1, section 6): the courtesy stretches T3 by its
  own limits instead.
- Later: station info in the GUI; a suggestion for our own parameters on that link (only shown, applied only
  with a switch, section 6).
- Not a goal: exact values. A good order of magnitude with an honest confidence is enough.

## 2. Stored record

One record per **peer call with SSID** and **port** (port id of ours), because one station often runs different
settings on radio and on AXIP (decision DEV-Koordination 2026-12-22, KOORDINATION>PLAN-PROTOKOLL-13). Stored in
an own table of the PoPT database, not as a UserDB field.

| Field | Unit | Meaning |
|---|---|---|
| `ver` | – | record version, 1 |
| `call`, `port` | – | key (call with SSID, port id) |
| `first_seen`, `last_seen` | Unix s | first and last observation of any field |
| `links` | count | links of ours with this peer that fed the record |
| per parameter `t1`, `resp`, `t3`, `n2` | s (n2: count) | `med` (median of the kept samples), `lo`, `hi` (10 % and 90 % of them), `n` (samples), `last` (Unix s) |
| `t1_adaptive` | bool | the T1 samples spread widely and follow the round trip time (section 3.1) |
| `maxframe_min`, `paclen_min` | count, bytes | highest value seen (lower bound, never an upper one) |
| `modulo` | 8 / 128 | from SABM/SABME (or the 0x40 bit of the source SSID) |
| `dama` | bool / unknown | `dama_hint` of frames of the peer |
| `xid` | dict or empty | the values the peer sent in an XID (they win over every estimate) |
| `sw` | text ≤ 40 | software from its station ID `{…}`, BBS SID `[…]` or a known banner |
| `rx_level`, `rx_fec` | 0–999, 0/1 | reception of the peer as heard by us (PRIO 99, `DW_EMPFANGSGUETE.md` 5): audio level and FEC kind (0 = AX.25, 1 = FX.25), samples like the parameters; derived: level `med`/`lo`/`hi`/`n`/`last`, FX.25 share |

- Kept samples per parameter: the last 32 (ring). Median and percentiles over these.
- `rx_level`/`rx_fec` come only in part records (`links` 0, `rx_part()`), at most every 10 min per entry and at
  the end of PoPT; a station heard only in UI frames gets a record with `links` 0. They have no confidence level
  and no summary column. Derived values (median, FX.25 share) are computed, never stored.
- No field holds frame contents, texts of the QSO or position data.

## 3. Estimators

Time base: the receive time of a frame is the moment PoPT gets it from the TNC (end of the frame on the air
plus the TNC's delay). The send time of our frame is the TX confirmation of `parm_tx_confirm` 'ptt' when it is
on, else the moment the frame was given to the TNC (then queue time is in it: such samples are marked and
count half, section 4).

General rules for every time sample:

- **Direct links only** for timers: no digipeater in the path. Via digipeaters every repeat adds the digi's
  queue, its TXDelay and its CSMA wait; such samples are not kept (they still count for `maxframe_min`,
  `paclen_min`, `modulo`, `sw`).
- **Busy channel:** on a radio port (shared channel) a sample is dropped when a third station was heard between
  the two frames that make it (its CSMA wait is in the interval). Every frame the port receives that is not of
  this peer on this link counts, also frames of the same peer on another link; our own frames (TX echo of a TNC,
  our digipeated frames) never count. AXIP, Telnet and other ports without a shared channel: the rule does not
  apply.
- **Our own sending:** a sample is dropped when we sent anything between the two frames that make it, except
  the frame the sample is about.
- **Plausible range** per parameter (section 3.7). Outside: dropped and counted as `rejected`.

### 3.1 T1 (FRACK)

Observable when the peer repeats because it got no answer from us:

- **a) Poll of a busy station.** While we are busy (RNR, any reason) the peer polls us every T1 (AX.25 2.0
  2.4.4.2.2, 2.2 timer recovery). Sample = time between two consecutive polls of the peer (RR/RNR/I with P,
  command), both answered by us with RNR F. This is the best source; the RNR courtesy produces it.
- **b) Repeat after a lost answer.** The peer repeats an I frame (same N(S)) or polls (RR P) while we did not
  answer the first one (we did not receive it: then we cannot measure; or our answer was lost: we sent it,
  so rule "our own sending" drops it). Usable only when we deliberately did not answer: case a.
- **c) Link setup** (planned, not built: `LinkMeter` takes no T1 sample from SABM). Repeated SABM/SABME of the
  peer to us without our UA in between (we were not ready or the UA was lost): time between two SABM.

Many stations adapt T1 to the round trip time (TNN, PoPT, BPQ): the samples then follow the link's RTT.
`t1_adaptive` is set when `hi / lo > 2` over at least 8 samples. Then the median describes the T1 on this
path at its usual load, not a fixed setting.

### 3.2 Response time (T2 with the TNC delay)

- Sample = time from the end of our I frame **without P** (TX confirmation 'ptt' on: exact; else marked) to
  the first frame of the peer that acknowledges it (RR, RNR, REJ or I with that N(R)).
- This is the peer's T2 plus its TXDelay plus its DCD wait plus our receive delay. It is stored as `resp`, not
  called T2.
- Frames with P are not used: they get an immediate answer, not T2.

### 3.3 T3 (inactive link)

- Sample = time from the last frame on this link (of either side) to a poll of the peer (RR or RNR command with
  P) while nothing of the peer was outstanding (its last I frame acknowledged by us) and nothing of ours was
  outstanding.
- Many stations restart T3 on every frame they send or receive; others only on received frames. The rule
  "last frame of either side" is the lower bound of the two. Samples from a link where we sent the last frame
  and the peer received it are kept; they are corrected by nothing.
- PoPT's own courtesy (3.4a of the RNR spec) would use only `med` and only with confidence "usable" or better
  (not used since R52, section 6).

### 3.4 N2

- Only when the peer gives up: it sends DISC or DM or starts a link reset (SABM) after k polls without our
  final. Sample = k (number of its polls since its last frame that got our final).
- Seen from us: a run of at least 3 polls of the peer (command, P) spaced like a timer, with no other frame of the
  peer in between, ended by its DISC, DM or SABM(E) within the next timer interval. The peer repeating its poll
  shows that our answers did not reach it.
- Not a sample: a run in which we answered with RNR (we were busy): the peer got our final and polls a busy
  station; if it then ends the link, that is its own busy limit, not N2. Equally not after our own DISC or DM.
- Rare by nature; most records will have none. Never inferred from a link that just went quiet.

### 3.5 MaxFrame, Paclen

- `maxframe_min` = highest number of I frames of the peer outstanding at one moment: N(S) of its newest I frame
  minus our last N(R) sent, plus one (modulo 8 or 128).
- `paclen_min` = largest info field of an I frame of the peer.
- Both are lower bounds: a peer with little to send never shows its maxima. The display says "at least".
- **Use (C4, user 29.12., KOORDINATION>CORE-237, built R82):** a new **direct** link without XID raises its PacLen
  to the learnt `paclen_min` - only raising, never lowering (a peer that types short lines shows a small value).
  Conditions: the value was seen on at least 2 links (`links`, the "usable" of a bound) within 180 days; at most
  the port's `parm_PacLen_auto_max` (0 = by port kind: radio 236, IP 256, `port_limits.paclen_auto_max`); never
  with a fixed station PacLen or user DB `pac_len`, a DX mode on the port, or a digi path (a digi may have smaller
  buffers; the record keeps no path). XID (`_xid_apply`, min) and the DX cap still win. T1 is computed again for
  the larger frames. After 2 repeats of frames above the own PacLen the link goes back to it for its rest (log
  line). Switch `db_maint_cfg.peer_paclen_auto` (default on, only with `peer_params`). The value comes from the
  store's memory cache (`PeerParamsStore.paclen_learned`, at most 20000, filled at the start by one read of
  `peer_params_paclen_rows` in a thread of its own and by every `put_link`): no DB access in the port thread (R52).
  Corpus check (local anonymised TNN AXIP captures 1 h/3 h, aggregates only): 77 % of the I frames under 32 bytes;
  15 of 18 senders reach 236 or more at their largest, none above 256.

### 3.6 Modulo, DAMA, software, XID

- Modulo 128 when the peer sent SABME or its source SSID has the 0x40 bit cleared (PE1CHL); else 8 once a link
  in modulo 8 was seen.
- DAMA: `dama_hint` (0x20 bit of the source SSID cleared) in frames of the peer.
- Software: the first station ID or SID line of the peer (`{…}` or `[…$]`, as `cliStationIdent` parses it),
  otherwise a known banner text (TNN, BPQ, FBB, OpenBCM) of its first lines. At most 40 characters, no other
  text of the QSO is kept.
- XID: when the peer sends XID (command or response), its decoded parameters go into `xid` and win over every
  estimate of the same parameter; the estimate is kept for comparison.

### 3.7 Plausible ranges

| Parameter | Kept if |
|---|---|
| `t1` | 0.5–300 s |
| `resp` | 0–30 s |
| `t3` | 10–3600 s |
| `n2` | 1–50 |
| `paclen_min` | 1–4096 bytes |
| `maxframe_min` | 1–7 (modulo 8), 1–127 (modulo 128) |

## 4. Confidence

Per parameter:

| Level | Condition |
|---|---|
| unknown | no kept sample |
| weak | 1–2 samples, or all samples marked "queue time in it" |
| usable | at least 3 samples from at least 2 links, `hi / lo` ≤ 3 |
| sure | at least 8 samples from at least 3 links, `hi / lo` ≤ 1.5, or a value from XID |

- Marked samples (no TX confirmation) count half for `n`.
- Ageing: a parameter whose `last` is older than 180 days falls one level (sure → usable → weak). The peer
  may have changed its settings.
- A new sample far outside the kept ones (below `lo / 2` or above `hi × 2`) after the level "usable": the
  record keeps it, and the level is recomputed. No special case; the median follows over 32 samples.

## 5. States, timing, cost

- Measuring runs in the port thread with the link: O(1) per frame (compare, store a time stamp, at most one
  sample). No Tk, no disk access per frame.
- The link keeps its samples in memory and writes them into the record once when the link ends, and at most
  every 10 min on a long link.
- The table is created by DEV-DB; DEV-UserDB provides the read and display API; DEV-AX25 writes from the core,
  bundled (at link end, at most every 10 min), never per frame and never from the port thread directly.
  The port thread only hands the record over (outbox); the writer thread `PeerParamsWriter` (R48) writes it, not
  the core tasker: one write waiting for the DB lock held the tasker up to 2.26 s. Without the writer (not started,
  ended) the core tasker writes as before, at most `DRAIN_MAX` records or 0.2 s per round.
  One writer only (a second start returns the running one); one still busy after its stop's timeout stays
  registered, so the core tasker never writes next to it (Testwache H48-CORE-5). At PoPT exit (R49) the writer
  stops after the step 'ports' (the links ended by DisconnectAll and the closing ports have handed over their
  records) and empties the outbox for at most `EXIT_FLUSH_S` (2 s, a WARNING with the number left otherwise);
  then the core step 'peer_params store' closes the store (UserDB `close_peer_params`), before 'save' and
  'database'. Before, the store closed in 'services' and those records were lost.
- Off switch: setting `peer_params` (default on: it costs nothing on the air). Off: no samples, records stay
  and can be deleted in the station info.

## 6. Use

| User | What | Rule |
|---|---|---|
| RNR courtesy | peer `t3.med` | not used (R52 decision 1: no DB read in the port thread; the courtesy T3 is `max(own T3, rnr_courtesy_max_s + rnr_courtesy_rr_min_s)`, `ax25Connection.py` `_courtesy_t3_stretch`) |
| Station info (GUI, node CLI) | all fields with confidence and "at least" for lower bounds | GUI built (User DB window, tab Stations, read only, `guiUserDB_peer_params.py`, U7-6); node CLI planned (not built) |
| PacLen of a new link (C4) | peer `paclen_min` (links >= 2) | built R82: only raising, section 3.5 |
| Own parameters | a suggestion on the link: e.g. "peer T1 ≈ 4 s, adaptive; peer Paclen ≥ 236" | planned (not built: no suggestion, no switch `peer_params_apply` yet). Shown only. Applied only with the switch `peer_params_apply` (default off), only to this link, only within our own ranges (PORT_LIMITS), never N2 below 3, never T3 below our T1 × 2 |

## 7. Errors, edge cases, limits

- **Digipeated links:** no timer samples (3, general rules). The record still gets bounds and identifiers.
- **Several links to the same peer** at once (other SSIDs of ours, other ports): each feeds the record of its
  port; the record is merged at write time (samples appended, ring of 32).
- **Peer behind a node** (we are connected to MD2XYZ via a NET/ROM node): we see the node's L2, not the
  station's. The record is keyed by the L2 peer call, which is then the node; the end station gets nothing.
- **Our own PoPT stations:** measured like any other.
- **Clock jumps** (system time set): samples use the monotonic clock; `first_seen`/`last_seen` use wall time.
- **Unknown or broken record version:** ignored and rebuilt.
- **Store full:** at most `peer_params_max` records (default 5000, adjustable); the record not seen for the
  longest time (`last_seen`) is evicted first.
- **Clean-up:** records with `last_seen` older than 365 days are deleted when the database is cleaned up.
- **Migration:** additive (new table); no export or import.

## 8. Security and privacy

- Only what the peer sent on the air to us: no new data source. Nothing is sent anywhere; the record is local.
- The record is user data (`data/`): never in commits, test fixtures use example calls only.
- A peer can mislead the estimate by behaving oddly. The worst effect is bounded: the courtesy T3 (bounded by
  section 3.7 and only upwards, never below our own T3) and a suggestion that needs a switch to apply.
- No remote access to the records in R43. A later PRP admin read would use the existing admin rights.

## 9. Compatibility

- PRIO 99: the reception lists are new keys in `data`; table and record version (1) stay. A row of 2.127.88
  reads unchanged and gains the lists on the next write; 2.127.88 reads a new row and drops the lists. A version
  2 would have made older versions ignore and rebuild every record after a downgrade.
- Nothing on the wire changes. Works with every AX.25 peer.
- XID (AX.25 2.2) is only read when the peer sends it; PoPT does not start an XID for this.

## 10. Tests

Unit tests (DEV-AX25), recorded frame sequences with a virtual clock:

1. Busy polls (3.1 a): peer polls every 4 s against our RNR → `t1.med` 4 s, `n` grows; a third station heard
   between two polls → that sample dropped.
2. Adaptive T1: samples 2, 3, 6, 9 s over 8 links → `t1_adaptive` set.
3. Response time with 'ptt' and without (marked, half weight).
4. T3: idle link, peer polls after 180 s → `t3.med` 180; with our frame in between → dropped.
5. N2: peer gives up after 10 polls → `n2` 10; link that just goes quiet → no sample.
6. MaxFrame and Paclen bounds, modulo 8 and 128 wrap.
7. Modulo, DAMA hint, software from `{PoPT-…}`, `[FBB-…$]`, TNN banner; QSO text is not stored.
8. XID values win over estimates.
9. Digipeated link: no timer samples, bounds kept.
10. Confidence levels and ageing; plausible ranges.
11. Cost: one frame handled in O(1), no disk write per frame; write at link end.

Radio model (DEV-Testwache): model peers with known T1 (fixed and adaptive), T2, T3, N2, MaxFrame and Paclen,
on a quiet and a busy channel, direct and via one digipeater. Pass when the median is within ±20 % (T1 fixed,
T3), ±50 % (response time, adaptive T1), the bounds are never above the true value and nothing is estimated via
the digipeater.

No merge without this specification and the tests.
