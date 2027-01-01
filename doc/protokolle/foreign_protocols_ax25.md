# Foreign protocols: AX.25 link layer, EAX.25 and DAMA – compatibility and PoPT deviations

| | |
|---|---|
| Status | compatibility notes (foreign protocols) – draft; deviations reviewed by DEV-AX25 (AX25>DOKU-3); EAX.25/XID/SREJ and DAMA content DEV-Plan-Protokoll (PLAN-PROTOKOLL>DOKU-5); text DEV-Doku |
| Version | AX.25 2.0 and 2.2 (1998), DAMA as implemented by TheNetNode – document 2026-12-21 (ai-dev round 26, VER 2.127.43; link reset L2/L3 from round 27) |
| Owner | DEV-AX25 (L2 state machine); DEV-Plan-Protokoll (EAX.25, DAMA, 6PACK) |
| Code | `ax25/ax25_l3/ax25_L3_StateTab.py` (`DefaultStat._rx_SABME`, `_rx_SABM`, `_eax_accepted`, `DefaultStat._link_reset`); `ax25/ax25_l3/ax25Connection.py` (`AX25Conn.link_reset_by_peer`, `set_modulo`, sequence counters, `_reseq_store`/`_reseq_drain`, `resend_SREJ`, XID negotiation); `ax25/ax25_l3/eax_config.py` (modes, limits, peer memory, `dama_master_wanted`); `ax25/ax25_l2/ax25_xid.py` (XID codec); `ax25/ax25_l2/ax25dec_enc.py` (2-byte control field, reserved bits); `ax25/ax25_ports/dama_slave.py` (`DamaSlave`, `DamaSlavePortMixin`); `ax25/ax25_ports/dama_master.py` (`DamaMaster`, `DamaMasterPortMixin`, `tx_done`); `ax25/ax25_ports/ax25Port.py` (integration) |
| Layer | AX.25 link layer (L2), DAMA channel access on the port |
| Tests | `tests/test_ax25_l2_sabm_reset.py` (reset in all connected states, L2/L3; round 27); `tests/test_ax25_sabme_dm.py` (DM on connection setup with `off`); `tests/test_ax25_l3_state_tab_golden.py` with `tests/ax25_l3_state_tab_golden.json` (all states, including the silent ignore of L1); `tests/test_ax25_eax_config.py`, `tests/test_ax25_eax_l2.py`, `tests/test_ax25_eax_digi.py`, `tests/test_ax25_eax_passive.py`, `tests/test_ax25_xid_l2.py`, `tests/test_ax25_corpus_3h.py` (XID before the link, replay), `tests/test_eax_port_statistic.py`, `tests/test_eax_prp_mon.py`; `tests/test_ax25_dama_slave.py`, `tests/test_ax25_dama_master.py` |

## Kurzfassung (Deutsch)

AX.25 ist ein fremdes Protokoll (AX.25 2.0 und 2.2);
PoPT folgt ihm. Hier stehen nur die Stellen, an denen PoPT bewusst anders handelt als die Norm, mit Grund und
Code-Stelle. Erster Eintrag: Ein SABME auf einer bestehenden Verbindung bei ausgeschaltetem EAX.25 wird still
ignoriert statt mit DM beantwortet, damit die bestehende Verbindung der Gegenstelle nicht getrennt wird.

EAX.25 (AX.25 2.2 mit Modulo 128) ist je Port in vier Stufen einstellbar; ab Werk nimmt PoPT ein SABME an, ruft
selbst aber mit SABM. XID schickt PoPT (Schalter, ab Werk aus) vor dem eigenen SABME, nie auf einem bestehenden Link; SREJ beantwortet es nur, sendet
es aber selbst nicht. DAMA kann PoPT als Slave und als Master, beides ist ab Werk aus; ein Master gilt für PoPT
erst, wenn er nachweislich mit PoPT gesprochen hat. Gegen TNN, FlexNet, Dire Wolf oder Linux ist nichts davon
gemessen, nur PoPT gegen PoPT in Simulation.

T2 automatisch (Runde 50, L11): Auf Funkports rechnet PoPT die Luftzeit eines vollen Frames mit Bit-Stuffing plus
Reserve für eine neue Tastung der Gegenstelle (TXD, Tail, ein Slot, höchstens 1 s); kommt ein Frame desselben
Bursts erst nach unserem RR, steigt T2 der Verbindung auf das 1,2-Fache der gemessenen Lücke.

## 1. Purpose

Collect the deliberate deviations of PoPT from the AX.25 specification (versions 2.0 and 2.2), so that sysops and
authors of other software know what to expect. The base protocol is foreign and described in its own sources.

## 2. Deviations from AX.25

| # | Situation | AX.25 says | PoPT does | Reason | Code |
|---|---|---|---|---|---|
| L1 | SABME received on an **existing** link while `eax_mode` is `off` (also on every DAMA master port) | A station without modulo 128 answers SABME with DM (a 2.0 station with FRMR) | Ignores the SABME silently; the link stays in its state. The peer repeats up to its N2 and then gives up; PoPT notices via T3/N2 | A DM would end the peer's existing connection, which is harsher than staying silent (project decision, 2026-12-21) | `ax25_L3_StateTab.py` `DefaultStat._rx_SABME` (`_eax_accepted`) |
| L2 | SABM or SABME on an existing link (link reset): unacknowledged I frames | AX.25 2.2 discards them | Queues them again, as Linux does | No data loss for the user after a reset. Side effect: the peer may receive data twice if it already had it before its SABM (the same with Linux) | `ax25Connection.py` `AX25Conn.link_reset_by_peer`, called from `ax25_L3_StateTab.py` `DefaultStat._link_reset` |
| L2 | SABM or SABME on an existing link: I frames after the UA | AX.25 2.2 leaves the window as it is | One I frame with P = 1 until the first acknowledgement; DISC after 3 bundles of SABM without progress | A full window behind the UA kept a slow radio channel busy for seconds while the peer was resetting (R53, `AX25_PEER_RESET.md`) | `ax25Connection.py` `AX25Conn.link_reset_by_peer`, `peer_reset_loop`, `k_max` |
| L3 | Link reset while PoPT itself is busy | AX.25 2.2 clears the busy state | Sends RNR right after the UA | The own receive buffer is still full; the peer must not send yet. RNR is allowed at any time by the specification, so only the order differs | `ax25Connection.py` `AX25Conn.link_reset_by_peer`, called from `ax25_L3_StateTab.py` `DefaultStat._link_reset` |
| L4 | Own I and S frames on a modulo-128 link | AX.25 2.2 does not use bit 0x40 of the source SSID byte for this | Clears bit 0x40 in the source SSID byte | TNN evaluates this bit per frame (extended-sequence-number note commonly used by TNN); with it cleared, TNN reads PoPT's frames as modulo 128 | `ax25dec_enc.py` (`RBIT_EAX`, reserved bits) |
| L5 | XID parameter PI 2 (classes of procedures) | The example in the specification shows `00 20` | Sends `21 00`, as Dire Wolf does. PI 3 follows the specification example `86 A8 02` | The `00 20` example is a known misprint (ABM bit missing, bytes swapped) | `ax25_xid.py` |
| L6 | XID rejected by the peer (FRMR, DM or no answer) | 2.2: XID before SABME; FRMR/DM/timeout -> on without XID | Our XID goes only before the SABME (never on an established link, KOORDINATION>AX25-50 22.12.); FRMR, DM or 3 unanswered tries (at most N2) -> SABME/SABM without XID at once, remembered per callsign (no answer: only once the connect is answered); that station gets no further XID | TNN 1.79 leaves an XID before the link unanswered (live TEST03 22.12.) and went into its frame reject state on an XID after the UA (user report 22.12.: the first input was lost, link reset). TNN cannot recognise PoPT in advance, so the first XID goes out | `ax25Connection.py` (XID negotiation), `eax_config.py` (peer memory) |
| L7 | UA in answer to SABM/SABME/DISC | F equals the P bit of the command | Fixed in round 41: F = P. Up to round 40 UA always carried F = 1 | – | `ax25Connection.py` `AX25Conn.send_UA` |
| L8 | DAMA master port | – | EAX.25 is always `off` on a DAMA master port | With modulo 128 both reserved bits of the SSID byte would be cleared and the DAMA mark would be lost (see section 4) | `eax_config.py` (`dama_master_wanted`) |
| L9 | FRMR again and again on an established link | AX.25 2.0/2.2: FRMR -> link reset, no limit | FRMR after 3 own link resets with no progress in between (none of our frames acknowledged, no I frame of the peer taken) ends the link with DISC; the limit is the port key `parm_frmr_resets_max` (1–20, default 3) | Live TEST03 22.12.: about one reset per second until the path was cut; a peer stuck in its frame reject state is not helped by more resets. Counted without progress, not per minute (AX-FRMR1: on a busy channel a reset cycle took over 20 s and 47 resets ran before a 60 s window caught it) | `ax25Connection.py` `frmr_reset_loop` |
| L10 | I frame on a modulo-128 link that does not fit modulo 128: one control octet, bit 0x40 of the source SSID set (modulo-8 mark), a known PID right after the control octet and none where modulo 128 has its PID; or, when the polled data itself starts with a known PID octet (YAPP/DIDADIT blocks), its N(R) read modulo 128 (PID octet >> 1) is not a valid N(R) of the link (Testwache AX-L10G1) | Not covered: a frame of the wrong modulus is a protocol error (2.2: FRMR/link reset; read modulo 128 it has an invalid N(S) and N(R)) | Takes no data from it and does not evaluate its N(R) or P bit; answers it as a poll with REJ V(R), F = 1 (response). The peer leaves its timer recovery and sends again from V(R), modulo 128 | TNN 1.79cb53 (EAXMODE 1, live TEST02 23.12., capture): in its timer recovery TNN polls with its oldest unacknowledged I frame (P = 1) but builds it modulo 8, `((N(S) << 1) | (N(R) << 5) | P) & 0xFF` (N(S) runs into the N(R) field). Read modulo 128, PoPT answered REJ without F and kept the data under a wrong N(S) (resequencing: wrong data later); TNN polled every T1 and never sent the frame again, the link hung until TNN gave up. A real modulo-128 I frame always has its PID in the third octet, so the check cannot take one from a station that clears the modulo-8 mark on its modulo-128 frames (2.2); with the mark set and a PID outside the known list a real frame could match (its second control octet can look like a known PID, e.g. 0xF0 for N(R) 120, P 0) | `ax25dec_enc.py` (`mod8_i_frame_on_eax`), `ax25Connection.py` (`_frame_for_modulo`, `_answer_mod8_poll`); `tests/test_ax25_eax_mod8_poll.py` |
| L11 | T2 (response delay) on a half-duplex radio port (`cfg.port_kind` 'radio') with `parm_T2_auto` (factory) | 2.2: T2 is a local choice; it must stay shorter than the peer's T1 | T2 = air time of one full I frame with bit stuffing (PacLen + address field, as `port_group.estimate_airtime`) + 50 ms + reserve (own Kiss TXD + Tail + Slot, at most 1.0 s; none with Kiss TXD 0, no slot with persistence 255). Stage 2: an in-sequence I frame of the peer that comes after we handed our answer but too early to be a reaction to it raises T2 of the link to 1.2 x that gap + 50 ms (at most full frame + 1.5 s, and at most so much that our answer is on air 50 ms before a peer T1 of 3 s; never below the stage-1 value). A learned T2 (`parm_T2_learn`) is always the upper limit. While T2 runs the link sends nothing; a poll is answered at once | Up to round 49 T2 had no reserve and no bit stuffing: a peer keying each frame anew (host delivering late, digipeater, persistence) was interrupted by a partial RR (its N(R) is fixed when handed to the TNC, the peer repeats the rest), at 9600 Bd with a short TXD only about 50 ms were left. TNN 1.79 (manual p. 29): 2888 / (Baud / 100) x 10 ms = 2.41 s at 1200 Bd | `ax25Connection.py` `calc_irtt`, `_t2_calc`, `_t2_gap_check`; `ax25Port.py` `_tx_connection_buf` (`t2_note_tx`); `tests/test_ax25_t2_auto_r50.py` |
| L12 | Answers during PoPT's own wait after RX (`parm_TXD`), port switch `parm_rx_wait_bypass` (`off` / `poll` / `ack`, default `off`; PRIO 50) | 2.2: a poll is answered at the earliest opportunity; the specification knows no wait after RX | `poll`: RR/RNR/REJ responses with F = 1 go out before the wait ends; `ack`: also a due acknowledgement RR/RNR. Never I frames, commands, U frames, UI, digi or pipe frames; only on links that are up and after T2; not on DAMA ports, with held port group frames or a device that is not ready | The wait after RX is PoPT's own channel guard; TNN and Linux answer at once. Off by default: on a simplex channel a third station whose burst is still running is not guarded | `ax25Port.py` `_rx_wait_bypass`, `_bypass_frames`, `_tx_bypass_rx_wait`; `port_limits.py` `RX_WAIT_BYPASS_MODES`; `tests/test_ax25_ack_p50.py` |
| L13 | Disconnect wish while data is still to send | – (a local matter) | PoPT first sends the data, then DISC. Without progress (no new low of the bytes still to send) for `DISCO_FLUSH_S` (300 s) it sends DISC anyway, data left; every progress starts the time again | A peer that takes nothing must not hold the link open for ever; a long text on a slow link that runs is not cut (AX25>PRP-3) | `ax25Connection.py` `DISCO_FLUSH_S`, `_wait_for_disco`, `_tx_pending_bytes`; `tests/test_prp_disco_stream.py` |

Not a deviation: on connection setup (link free) PoPT answers an SABME with DM when `eax_mode` is `off`, as the
specification says.

Not a deviation (since round 40): a DM on an established link (all connected states, also waiting for a final or
busy) ends the link without a DISC of PoPT's own, as the AX.25 2.2 SDL says. Before, PoPT sent a DISC first, which
the peer answered with another DM. A TNN capture showed a peer that ends its links with DM every few minutes.

**T1 and its expiry (round 41).** A live capture of an FBB forward (22.12.) showed PoPT repeating I frames and DISC
every 0.2–0.4 s while the peer acknowledged after its T2 (1.5–3 s), and a peer that acknowledges only on a poll
answering every repeated I frame with REJ.
- *Lower limit of T1.* PoPT computes T1 as 3 × the estimated round trip (air time of a block plus answer, larger
  per digi; on AXIP the measured round trip). T1 is never shorter than the port key `parm_T1_min` (ms, default
  3000 = the initial T1 of AX.25 2.2, range 500–30000), on every port type (before: AXIP only, 1.5 s). From the
  4th try on T1 grows with the retry count as before. The same T1 paces SABM and DISC repeats. XID announces it.
- *Expiry with frames outstanding* follows the AX.25 2.2 SDL "timer recovery": PoPT sends RR (RNR while busy)
  as command with P = 1, counts the try and waits for the response with F = 1 (S7 / S11). With F = 1 PoPT takes
  N(R) as acknowledgement and sends again only the frames from N(R) on. Further expiries poll again; after N2
  tries the link is reset (SABM) as before. PoPT polls at most N2 + 1 times (2.2: N2), as every retry count of
  PoPT ends at n2 > N2. Up to round 40 PoPT sent all outstanding I frames again at the first
  expiry, then one at a time four times, and polled only after that. REJ and SREJ are handled as before.
- *Every enquiry is RR P (round 42).* Every T1 expiry in timer recovery polls with RR P (RNR P while busy), as
  2.2 "transmit enquiry"; the open I frames go again after the final, without P. The I frame with P as the second
  enquiry (decision AX25-26 b, built in 3205ba62) is withdrawn before the release: in the radio model
  (funk_cb_2212, 12 seeds, 10 KB) it doubled the I repetitions without TX confirmation (digi/busy channel 379 ->
  891, REJ 99 -> 245, throughput 7.9 -> 7.0 B/s) and cost repetitions with it too (179 against 114). On a busy
  channel the frame mostly still waited at the TNC, or the peer had it already and answered the copy with REJ.
- *Partial acknowledgement and REJ (round 41b, AX.25 2.2).* An RR stops T1 only when nothing is left
  unacknowledged; an N(R) that acknowledges part of the frames restarts T1, the rest waits for T1 and its poll.
  Up to round 41 every RR stopped T1 and the next cron sent all open frames again at once (Testwache AX-D2; a
  TestBBS capture shows a repeat 67 ms after a partial RR). A REJ repeats every open frame from its N(R) at
  once (go back N, AX.25 2.0 2.4.4.6 / 2.2); up to round 41 only the frame N(R), the rest came through the early
  repeat above (AX-S4). The N(R) of an I frame with the wrong N(S) acknowledges as well (2.0 2.3.5.2; AX-S3).
- *RC only with the final (round 41b).* In timer recovery (S7, S11-S13) the retry count goes back to 0 only with
  the response F = 1 to our poll (2.2, TNN manual 2.4.4.9). Up to round 41 every RR did it, and a peer sending
  RR without F was polled for ever.
- *Peer busy (round 41b, AX-S2).* After RNR T1 runs; on expiry PoPT polls (RR P, or RNR P while busy itself,
  S12 / S13). A final RNR means: alive, still busy (RC 0, poll again after T1); a final RR ends the busy state.
  Up to round 41 PoPT waited for T3 (180 s) when the peer's RR got lost. S16 (REJ sent, both busy) polls on T1
  and T3 with RNR P and goes to S13 (R83, AX83-2); up to R83 it polled with RR P - as if we were ready again -
  and went to S11, where the peer's busy state was forgotten.
- *N2 polls without a final* end in a link reset (SABM) that keeps the data: open frames go out again as new
  ones from N(S) 0 after the UA, the user's send buffer stays, no new session (as the reset after FRMR). Up to
  round 41 the UA went through the connect path, which cleared the send buffer (AX-D3).
- *Silent peer: give up after one round (round 42 c1, decision DEV-Plan-Protokoll AX25-28; a PoPT deviation from
  2.2).* The link reset above follows only when the peer sent at least one frame on this link since the
  recovery began (the first poll notes `rx_frame_count`): it lives but answers without F (AX-D3). Not one frame
  of it: PoPT gives up as up to round 41 - one DISC, a message to the user and the link, no second N2 round
  with SABM. 2.2 says 'establish data link' after N2; against a silent station that only doubles the time until
  the user learns the link is gone (DEV-Converse: 500 s instead of 250 s with N2 20).
- *Upper limit of T1 (round 42 c2, decision DEV-Plan-Protokoll AX25-28).* From the 4th try T1 grows to
  T1 x (n2 + 4) / 3; the growth stops at `parm_T1_max` (port parameter, ms, 5000-300000, factory 30000), never
  below the base (3 x SRTT, at least `parm_T1_min`): a slow link is not pushed under its answer time. Order:
  base, growth, limit, random part (AX-HT1), EAX block. The T1 counted from the end of transmission (TX
  confirmation) has the same limit. 2.2 grows without a limit (2^(RC+1) x SRT); the limit is PoPT's choice. With
  c1 and N2 20 a silent peer behind a 1200 Bd digi is given up after about 560 s instead of 1145 / 2291 s.
- *N(R) over frames not sent yet (round 42, decision DEV-Plan-Protokoll AX25-28).* 2.2: N(R) is valid in
  V(A)..V(S), V(S) counting frames sent. PoPT counts V(S) when it builds a frame; an N(R) that would acknowledge
  an I frame still waiting in `tx_buf_2send` (not handed to the port yet) is an invalid N(R): it goes the
  `_nr_error` way (a single one is dropped and acknowledges nothing; NR_ERROR_IN_ROW over NR_ERROR_HOLD_S: link
  reset). Seen in the disturbance fuzz: a late REJ of the last round of the sequence numbers acknowledged frames
  that never went out. A frame already on the air is not covered (modulo 8 cannot tell a late copy from a
  fresh N(R) there).
- *T1 and T3 in the same tick.* When T1 has just polled and changed the state, the T3 check of that tick is left
  out: one poll, not two (up to round 40 also in S6 and S14–S16).
- *T1 stopped is no timeout in the REJ states (R83, AX83-1).* S6, S14 and S15 restart a stopped T1 (nothing
  outstanding) as the REJ recovery timer; S16 starts it as well (its busy poll). Up to R83 the cron took t1 = 0
  in S14 / S15 as expired: a poll at once after the own busy change, S11 / S12 instead of S14 / S16, the REJ
  state lost.
- Code: `ax25Connection.py` `AX25Conn.set_T1`, `t1_min_s`; `ax25_L3_StateTab.py` `DefaultStat._t1_recovery`
  (S5, S8), `DefaultStat.cron`. Tests: `tests/test_ax25_fbb_live_2212.py` (replay of the
  capture).

**T2 automatic (round 50, L11, KOORDINATION>AX25-78).** T2 starts again with every I frame of the peer; while it
runs the link hands nothing to the port (also no data), so T2 has to bridge the gap between two I frames of the
peer's burst as they arrive. That gap does not depend on MaxFrame (T2 starts again per frame); MaxFrame and the
queue of the own TNC belong to T1 (`_t1_block_s`, TX confirmation rule 6).
- *Stage 1 (factory).* `T2 = A + T2_LATENCY_S + min(Kiss_TXD + Kiss_Tail + Kiss_Slot, T2_RESERVE_MAX_S)` with
  A = air time of one full I frame (PacLen + 16 + 7 per digi, +4 bytes and +10 % for flags and bit stuffing),
  `T2_LATENCY_S = 0.05 s`, `T2_RESERVE_MAX_S = 1.0 s`; our own Kiss values stand for the peer's. Examples:
  1200 Bd PacLen 160 factory 2.22 s (up to round 49: 1.62 s; TNN 2.41 s), PacLen 256 2.92 s, 9600 Bd PacLen 256
  TXD 10 Tail 2 Slot 10 0.52 s (0.35 s; TNN 0.30 s). The reserve covers one new keying of the peer (TXD, tail,
  one persistence slot); it is capped so that T2 + our RR on air stays below a peer T1 of 3 s at 1200 Bd factory.
  No reserve with Kiss TXD 0 (no keying: cable, pty, fast link), no slot with persistence 255 (sends at once).
  Cost on a clean channel: every turn-around waits the reserve longer (two-station sim 1200 Bd, 2.7 kB both ways:
  120 -> 156 s, the same frames).
- *Stage 2 (measured gap).* Checked for an I frame of the peer with N(S) = V(R), no P bit, N(S) = previous + 1
  and no other frame of the peer since the previous one, in state 5 or higher: if the port handed frames of this
  link after the previous I frame (`t2_note_tx`) and this frame came sooner than its own air time + our Kiss TXD
  after that, it cannot be a reaction to our answer (that needs our RR on air and the peer's TXD as well) - it is
  the same burst and T2 ran out inside it. T2 of the link becomes `min(T2_CAP, T2_GAP_FACTOR x gap +
  T2_LATENCY_S)`, `T2_GAP_FACTOR = 1.2`, `T2_CAP = max(stage 1, A + T2_CAP_ADD_S)`, `T2_CAP_ADD_S = 1.5 s`. It
  only rises, holds for the life of the link (a new calculation keeps it), one INFO per link and the diag event
  `t2_gap`.
- *Cap (R50-T2-1, Testwache).* `T2_CAP = max(stage 1, min(A + T2_CAP_ADD_S, T2_PEER_T1_S - 2 x T2_LATENCY_S -
  RR on air))`, `T2_PEER_T1_S = 3.0 s`, RR on air = our Kiss TXD + its air time + Kiss Tail. So our answer (T2 +
  latency + RR on air) is on air at least 50 ms before a peer T1 of 3 s; a wait for a busy channel is not counted
  (free channel after the peer's burst). 1200 Bd factory: at most 2.30 s. **If stage 1 alone is already over this
  limit** (e.g. PacLen 256 at 1200 Bd: 2.92 s, or a high own Kiss TXD), T2 stays at stage 1: it is never lowered for
  the peer's T1, and nothing measured goes above it. A peer that sends such frames needs a longer T1 anyway (its
  own burst takes longer); a peer with a shorter T1 is covered by `parm_T2_learn`.
- *Order.* `T2 = min(learned, max(stage 1, measured))`: the learned T2 (PRIO 50 F2, the peer repeats before our
  T2 ran out, so its T1 is shorter) always wins.
- *T1.* IRTT keeps the formula of round 49 (air time without reserve); `_t1_block_s` adds our T2 as the estimate of
  the peer's T2 and so takes the new value (factory 1200 Bd: about 0.6 s more T1 in the data phase).
- *Ports without air (R50-T2-2):* only a port of kind 'radio' (`cfg.port_kind`: KISS serial/TCP, 6PACK, kernel,
  AGWPE, Meshtastic, MeshCore with `parm_port_kind` 'auto' or 'radio') gets the reserve and the measurement. INTERN,
  TELNET, TNC2-EMU and any port set to 'ip' (e.g. a KISS-TCP port that is a node link over IP) keep the formula of
  round 49, like full duplex.
- *Not changed:* AXIP (at most 0.2 s), full duplex (`parm_full_duplex`, `parm_kiss_F_Duplex`: formula of round
  49), manual T2 (`parm_T2_auto` off), the answer to a poll (at once), DAMA slave (answers the master's poll).
- *Planned, not built:* stage 3 - T2 ends early when the channel is free (DCD lines of a managed Dire Wolf, `-d o`),
  port switch `parm_T2_dcd`, off by factory; needs DCD changes from the matcher of TX_BESTAETIGUNG.md (DEV-TNC).
  KISS ACKMODE (0x0C, our own frame sent) is only noted as a further source for TX_BESTAETIGUNG.md (T1, not T2);
  not tested, no TNC with it at hand.
- Tests: `tests/test_ax25_t2_auto_r50.py`.

**N(R) when sent (22.12., KOORDINATION>AX25-50).** N(R) of I, RR, RNR and REJ is V(R) at the moment the frame goes
to the port, not when it was built (fix 665e5dfe: an I frame queued before an RR could carry an older N(R); TNN with
modulo 128 answered FRMR 'invalid N(R)').

**TX confirmation (round 41, stage 1).** Interface for the port (DEV-TNC) and the source (DEV-Direwolf, spec
`doc/protokolle/TX_BESTAETIGUNG.md`): `AX25Conn.on_frame_transmitted(frame_id, t_end, source)`, once per written frame
(`frame.tx_frame_id`, set by the port; the port marks each frame of a link with `frame.tx_conn`). `source` 'ptt':
`t_end` is the real end of transmission (time.time() base). Then T1 counts from there: t_end + 3 x the smoothed
answer time measured from the end of transmission (Karn: no sample from a frame sent more than once; no sample
from an acknowledgement after our poll, as AX.25 2.2 takes SRT only with RC = 0 - also no end time is kept
while the poll is open (S7, S11-S13); one sample per acknowledgement,
from the newest frame it covers; before the first sample the duration set_T1 computed), with the retry growth of set_T1, never below `parm_T1_min` or the EAX
block. Only the frame that started T1 last (the newest queued I frame or command with P) moves it, only while T1
runs, once per start. 'none': nothing changes. T1 only moves, it never stops. Port switch `parm_tx_confirm`:
from round 42 a new KISS port gets 'ptt' (`default_config.PORT_TYPE_DEFAULTS`, together with '-d o' for a new
Dire Wolf instance, DEV-Direwolf); a saved port keeps its value, an old config without the key gets 'off'.
Without a managed instance that writes PTT lines the port has no tracker: today's behaviour. Tests: `tests/test_ax25_tx_confirm_r41.py`.

**T1 held while the frame waits at the TNC (round 42, TX_BESTAETIGUNG.md section 5 rule 6).** When T1 runs out
(`DefaultStat.cron`, before `_t1_fail`) the link asks the port once: `port.is_frame_pending(frame_id)` for its T1
anchor (pull, no polling of its own). True - the frame provably still waits at the TNC (written, not on the air):
T1 again 1 s later (`TX_HOLD_STEP_S`), nothing else (no RC + 1, no poll, no state change; n2, RTT and Karn
untouched). False, None, an error or a port without the method: today's behaviour. Only in the data phase (S5 and
up), only for the anchor, at most 150 s per T1 start (`TX_HOLD_MAX_S`; the tracker's own limit gives 'none'
before). The 'ptt' confirmation ends the hold (T1 from the end of transmission), 'none' ends it at the next check.
No switch of its own: the port has a tracker only with `parm_tx_confirm` 'ptt' (new KISS ports from round 42) and
an instance writing PTT lines.
AX.25 2.2 has no such hold; T1 there counts from handing the frame to the physical layer, which a KISS TNC with its
own queue does not report. Code: `ax25Connection.py` `AX25Conn.t1_hold`, `ax25_L3_StateTab.py`
`DefaultStat._t1_held`. Tests: `tests/test_ax25_tx_confirm_r41.py` `TestHoldWhileAtTheTnc`.

**Unexpected UA and SABM collision (round 41b).** A UA in the data phase (S5-S16) is ignored (logged at INFO),
as Linux does. This is a deviation: AX.25 2.0 (2.4.6) and the 2.2 SDL (DL-ERROR C, then "establish data link") set
the link up again. PoPT does not, because copies of a UA are real on AXIP: up to round 41 a late UA copy made PoPT
call again (SABM) and the next copy took the link as a new session and cleared the user's send buffer (Testwache
AX-D3; decision DEV-Koordination). Two SABM that cross (both call at once): PoPT answers the peer's SABM with UA and
takes the link at once (2.0 2.4.3.5.2; the 2.2 SDL stays in "awaiting connection" until the UA to its own SABM -
the same result, the peer has our UA); the peer's UA to ours then comes in S5 and is ignored. Up to round 41 PoPT took the link without a UA (AX-S1).
SABM and SABME that cross (R83, AX83-3): modulo 8, the smaller one both can do. The side that sent SABME answers
the peer's SABM with UA and runs modulo 8; the side that sent SABM leaves the peer's SABME unanswered and waits
for the UA to its SABM. Two SABME that cross: UA, modulo 128 on both sides. Up to R83 each side took the other's
command with its own modulus (one side 8, the other 128): the link was up on both sides, nothing passed. Code: `ax25_L3_StateTab.py` `DefaultStat._rx_UA`,
`S2Aufbau._rx_SABM`, `DefaultStat._ack_stop_t1`, `_busy_poll`, `_n2_reset`; `ax25Connection.py`
`process_I_frame`. Tests: `tests/test_proto_ax25_spec20.py`, `tests/test_proto_ax25_disturb.py` (DEV-Testwache),
`tests/test_ax25_r41b.py`.

**First data of the caller (round 41c, L12).** The UA to our SABM/SABME stops T1 on every link (AX.25 2.2 SDL
"awaiting connection": UA -> stop T1, start T3), and the first I frame goes right after it. Up to round 41b only a
routing link stopped T1 (U-6a); every other caller waited in S5 for T1 of the SABM before its first I frame (about
7 s at 1200 Bd direct, up to 15 s via a digi; Dire Wolf measurement 22.12.). The same for the UA to our own link
reset. Decision DEV-Koordination 22.12. Code: `ax25_L3_StateTab.py` `S2Aufbau._rx_UA`. Tests:
`tests/test_ax25_r41c.py` (radio channel model, direct and via a repeater),
`tests/test_node_conn_matrix_ctext_hold.py` `TestRoutingCallerFirstFrame`.

**T1 jitter (R42, AX-HT1).** Every T1 start (the first one and every retry) is T1 x (1 + U(0, J)),
J = `parm_T1_jitter` / 100 (port parameter in percent, 0-50, factory 30, 0 = off). The factor is applied on top of
3 x SRTT, the floor `parm_T1_min` and the retry growth, so the floor still holds; the EAX block stays a lower limit;
the TX confirmation (rule 2 via `_t1_dur`, rule 6) uses the same value; RTT and Karn are not touched (the random part
is no sample). On a free channel T1 does not run out, so the addition only costs time when there is a loss (on
average +15 % of one T1). Reason: two stations that do not hear each other (hidden behind a digi) and start at once
stay in step without it: both count the same deterministic T1 from the same event (the digi's repeat) and collide at
the digi, polls included. After every final n2 is 0 again, so a jitter on retries only lets each round start in step
again (node e2e model, PoPT digi in L2 mode, 32 seeds: 11 get through without it; retries only 25 %: 31, median
275 s; every start 30 %: 32, median 76 s, max 177 s). AX.25 2.2 gives T1 = 2 x SRT; the random part is PoPT's own
choice of the time value, nothing changes on the wire but the moment. TNN randomises only the channel access
(persistence, slot time). Source: `random.Random` per link, seeded with the CRC of the call pair (different at both
ends; tests can set `_t1_rng`); the global generator is not used. Decision DEV-Plan-Protokoll (PLAN-PROTOKOLL>AX25-26).
Code: `ax25Connection.py` `t1_jitter`, `AX25Conn._t1_jitter_draw`, `set_T1`. Tests: `tests/test_ax25_ht1.py`.

**Managed digi: the onward setup gives up first (round 42, decision DEV-Plan-Protokoll AX25-29).** The managed
digi sets up its onward link with at most max(3, N2 // 2) SABM; the port's N2 comes back once the link is up
(like B1 `link_max_sabm` for routing links). PoPT's choice: the digi has to give up before a caller with the same
N2, or its DM to the caller (S10, `digi_dm_on_fail`) never arrives. Up to round 41 it came only because the
caller's SABM gaps grew past `last_rx_fail_sec` (60 s); with `parm_T1_max` they stay under it, both sides ran
the full N2 and the caller ended first. Code: `ax25Digi.py` `_limit_setup_n2`. Test:
`tests/test_ax25_digi_sim.py` `test_digi_gives_up_before_the_caller`.

**Digi: which SSIDs are ours (round 46 S1, DEV-NetRom BEFUND_DIGI_L2_R46 B1).** A digi station without SSID
(`digi_cfg` key `MD2DIG`) used to match every SSID of its call: with the rule 'SSID = port' a caller via `MD2DIG-7`
without port 7 got a DM from PoPT, with port 7 (or the rules MH/RX) PoPT digipeated next to another device of the
sysop that uses that SSID. TNN 1.79 (test net T5) ignores another SSID of its node call completely. Now a via call
with SSID 1-15 that matches only the base call is ours if the SSID is in `digi_ssids` (list, default empty) or, with
an empty list, if a port with that number exists; otherwise nothing happens (no DM, no digipeat, L2 and L3 digi,
any TX port rule), counted as `foreign_ssid` in `digi_snapshot()`. The station call itself (SSID 0), a station
entered with SSID and the alias (exact) stay as before. Tests: `tests/test_ax25_digi_r46.py`.

**Digi: ports, path, load (round 46 S2-S5, same Befund B2-B5).**
- S2: `digi_cfg` key `station_ports_only` (default off). On: the digi works only on ports where its station is entered
  (`get_stationCalls_fm_port`: the call as entered, or any SSID of a station without SSID; for an alias its station);
  otherwise nothing happens, counted as `other_port`. A failing lookup counts as "not on this port".
- S3: `UI_short_via` default off (also when the key is missing): a UI through the managed digi keeps the digis
  already repeated in its path, like the simple digi, AX.25 and TNN 1.79 (T8). A stored True still shortens.
- S4: `short_via_calls` is gone (defaults, GUI, digi code). It never had an effect: the onward link is built from
  the frame data copied before, and keeps the full path like TNN (T3). A stored value is ignored.
- S5: port key `parm_digi_max_links` (0-100, default 0 = no limit). With that many managed digi links on the port a
  new SABM gets a DM from the digi (return path, H bit up to our entry; only with `digi_dm_on_fail`, like S10),
  counted as `busy`, one INFO line per minute.
  The routing digi (FlexNet path passing) is not limited by it and, since round 47 (F3), not counted either; a digi
  that has ended and waits for the port's cleanup does not count.

**Digi: onward link with an address in use (round 46 L1/L3, DEV-NetRom BEFUND_DIGI_L2_R46 B6).** The address of
a link (calls and path) is its UID. Before the managed digi sets up its onward link (caller as source, target,
path), it looks the address up both ways: on the sending port (rule MH: every port), among the onward links of
the other digis and in the link connections. If it is in use, e.g. the caller connected on to the same target from
the node (that link goes out as `caller via NODE-port` too), the caller gets a DM (`digi_dm_on_fail`, default on;
off: no answer), the port counts `busy` in `digi_snapshot()`, the existing link stays. TNN 1.79 does the same (test
net 23.12.: a second uplink that gives the same downlink gets DM at once, the first link stays). Before, the port
gave the onward link the next free SSID of the caller (`MD1AAA-1`): the target saw another station.
`AX25Port._new_connection` now takes the next free SSID only for a call of our own stations (base call of a
station config); for any other call (digi, connect on from the node, NET/ROM downlink) it refuses. Code:
`ax25Digi.py` `_onward_link_taken` / `_onward_path`, `ax25Port.py` `_is_own_station_call`. Test:
`tests/test_ax25_digi_busy_r46.py`. Round 47 (NETROM-103): the same SABM heard on a second port of one channel
(no port group) while another digi serves that caller address is dropped without an answer, counter `sabm_copy` (F1;
before: DM, the caller's setup through the first port ended). Rule MH: the address is checked on the port of the
target's MH entry (primary port of a group) as the connection manager takes it; no entry: no check (the setup fails
with DM anyway); no MH list: every port (F2). Test: `tests/test_ax25_digi_edges_r46.py`.

**Digi to a station of this instance (round 48, NETROM-106).** Node and box in one instance on one port: a station
connects `C BOX via NODE`, where NODE is our (L2 or L3) digi, the last via, and BOX a station call of this
instance on the receiving port, or the routing alias. The digi no longer sends it on: our own transmission is not heard,
and the L3 digi found the caller's link on its own port (`already on the sending port`, both sides disconnected
every few seconds). The frame gets its H bit and goes to the station like a frame addressed to it; the station's
frames go out via NODE with the H bit set (`conn.digi_call`), as the routing digi does for its node call. Not the
last via: digipeated as before. Counter `local`. TNN: the handbook enters the host call as a fixed link on an
internal port, so reaching it through the node delivers it locally there too. Code: `ax25Port.py`
`_digi_local_delivery`; test: `tests/test_ax25_digi_local_box_r48.py`.

**Digi: TNN behaviour as options (round 47, DEV-NetRom BEFUND_DIGI_L2_R46 6.4).** `digi_cfg.<call>`, all as before by
default, settings tab Digipeater › "Like TNN":
- `downlink_path` (L2): `full` (default) - the onward link takes the caller's path as it is; `entry` (TNN, test net
  23.12. point 2) - the caller's first via, our entry as the caller used it (call or alias) and the rest of the path,
  the digis between them are dropped. Our entry first: only it, no doubling (TNN doubles its node call there; PoPT
  understands that on receive, `repeated_by_us`). The caller's side keeps the caller's path. The address check above
  works on the shortened path: a second uplink whose shortened path equals a running one gets DM (TNN: "link
  already there").
- `collision_ssid` (L3): the onward address is in use - instead of the DM the onward link goes out with our entry
  under the next free SSID 1-15: not the SSID the caller used, no port number, none of `digi_ssids`, no own station
  or digi alias of that base call, and the address with it is free. None free: DM as before. Counter `collision_ssid`. The two
  links of the digi keep their own entry (onward link: the new one, caller's side: the one the caller used), also
  in the link table the link handler takes their frames by.
- `ssid_port_ui_only` (S1b/L4): SSID = port only for UI (TNN). A connect via another SSID of a station call without
  SSID is not ours (silence, counter `foreign_ssid`); a connect via the station call itself takes the sending port
  from the MH list instead of SSID 0.
- `ui_port_ssid` (L5): a UI through the SSID port switch (rule `ssid`, station call) goes out with our entry carrying
  the number of the receiving port as SSID (TNN), so answers to that entry find the way back. Alias and station calls
  with SSID: unchanged.
- `alias_any_ssid` (L6): the alias (`digi_alias`) matches with every SSID (TNN). Not for an alias with the base call
  of its own station: S1 decides those SSIDs.
Code: `ax25Digi.py` `_downlink_vias`, `_collision_vias`, `_pin_digi_calls`, `_ui_entry`; `ax25Port.py`
`_digi_alias_base_map`, `_rx_managed_digi`. Test: `tests/test_ax25_digi_options_r47.py` (each option with a
counter-check of the default).

**Known limit: modulo 8 and delays over one round of the sequence numbers (round 42).** A frame that arrives
later than a whole round of the sequence numbers (8 frames) carries an N(R) that looks fresh; modulo 8 cannot
tell, under 2.0 as under 2.2, and no L2 rule helps reliably. The disturbance fuzz (`test_proto_ax25_disturb`
`test_everything_at_once`: AXIP, 15 % duplicates, delay 1-12 ticks, 10 % loss) gets wrong data in a few cases:
in 600 cases 2 on round 41, 1 with round 42 without the I-frame poll (now withdrawn), 6 with it;
also a late duplicate SABM in the data phase is a legitimate reset of the peer under 2.2 (case 72). The case is
marked as a known limit (DEV-Testwache). Modulo 128 (SABME, section 3) practically removes this class.

**Digipeater path with the same digi twice (round 41).** An outgoing connect over a path that names the same
station twice (call and SSID) is refused (`ax25_l2/ax25_path.py` `duplicate_digi`, `AX25Port.build_new_connection`);
every frame would pass that digi twice. An incoming link with such a path is accepted (the peer chose it) with one
warning in the log; the same digi only right after itself (the TNN pattern below) is logged at DEBUG. Tests: `tests/test_ax25_path_dup_digi_r41.py`.

*Own call twice in a row (round 42, capture 22.12.).* TheNetNode puts its node call twice into the path of an
onward link (`MD1NOD*,MD1NOD*`, both repeated; it is the sender, no digi repeated twice). PoPT answers over the
reversed path with both entries (`MD1NOD,MD1NOD`): TNN finds its link by the address it would send itself
(reversed, H toggled), a shortened path would not match. The MH stores the route as heard; `collapse_adjacent`
gives the path to connect over (`MD1NOD`). As digipeater with its own call twice or more in a row PoPT sets H on
all these entries at once and sends the frame once (before: H on the first one only - nobody repeated the second,
the link never came up). A frame whose next entry to repeat is our call right after our own repeated entry
(`MD2DIG*,MD2DIG`) is our own transmission heard back and is not repeated again (`repeated_by_us`). Our call twice
but not in a row (`MD2DIG,MD4NXT,MD2DIG`) is repeated once per entry, as the path asks. Tests:
`tests/test_ax25_dup_digi_node.py`.

**Link reset (round 27), in detail:** on SABM or SABME on an existing link PoPT resets the link in every connected
state. It sends UA, sets V(S) and V(R) to 0 and sets the modulus by the frame type (SABM: 8, SABME: 128). Then L2
and L3 above apply.

## 3. EAX.25 (modulo 128), XID, SREJ

Sources: AX.25 Link Access Protocol 2.2 (1998), sections on SABME, XID, SREJ and link reset; the
extended-sequence-number note commonly used by TNN; Dire Wolf source (public, read).

### 3.1 What PoPT supports

- **Modulo-128 links.** SABME sets up a link with 7-bit sequence numbers, SABM a link with modulo 8. The control
  field of I and S frames is then 2 bytes long. The window k can be set up to 63; default 32.
- **Four modes per port** (`parm_eax_mode`):
  - `off`: an SABME on connection setup is answered with DM; the peer then falls back to SABM (on an existing
    link see L1).
  - `accept` (default): an incoming SABME is accepted. PoPT itself calls with SABM.
  - `try`: PoPT calls with SABME. On DM, FRMR or no answer it falls back to SABM.
  - `only`: PoPT calls with SABME only.
- **Peer memory.** PoPT remembers for 24 h whether a peer understands SABME, so `try` skips the detour next time.
  The memory is in RAM only (at most 2000 callsigns) and is lost on restart.
- **Airtime instead of window width.** A burst of I frames on air lasts at most `parm_eax_burst_max_s` seconds.
  On slow channels PoPT therefore uses fewer than k frames per burst. T1 follows the duration of the burst.
- **Resequencing, modulo 128 only.** I frames that arrive ahead of the expected one are kept. When the missing
  frame arrives, PoPT delivers all of them together, so the peer only has to repeat what was really lost. With
  modulo 8 there is no resequencing, because "old" and "ahead" cannot be told apart safely.
- **XID.** On a connect PoPT makes with SABME, PoPT sends XID (command, P) before the SABME (switch `parm_eax_xid`,
  off by default; AX.25 2.2 order), never after the UA and never on a link reset (KOORDINATION>AX25-50, 22.12.;
  before: after the UA, which put TNN 1.79 into its frame reject state). T1 paces the tries, at most 3 and never more
  than N2. An XID response is the answer: its values count once the UA came (modulo 128); an answer that offers
  modulo 8 only makes PoPT call with SABM (`eax_mode` `try`). FRMR or DM: PoPT calls at once without XID; no answer:
  after the last try. Negotiated are window, maximum I field length and N2. PoPT takes N2 at most up to its own port
  value. PoPT keeps its T1, because it computes T1 itself. PoPT answers an XID command from the peer on an established
  modulo-128 link (L6 covers only PoPT's own XID). With the switch on, the first connect to a station that does not answer XID (TNN 1.79) waits up
  to 3 × T1 before the SABME; only once per station, after that it is remembered.
- **XID before the link** (round 40, KOORDINATION B5: in a TNN capture two stations asked by XID every 5 s for
  3 h and got no answer). An XID command to a free link is answered with an XID response carrying PoPT's values
  for the modulus the peer offered (F = P). The peer's values count for the link only if it then comes up with
  SABME; after SABM the link keeps its 2.0 values, as with XID on a modulo-8 link. The answering side's first link
  object ends after the answer, so the values wait per port and call for the SABME, at most 120 s
  (`eax_config.XID_SETUP_KEEP_S`), and are taken once. With `eax_mode` `off`, or an
  XID field that does not parse, PoPT answers DM and the peer falls back to SABM. An XID response to a free link
  is ignored. On an established modulo-8 link XID stays ignored (as before). At most one answer (XID or DM) per
  station and port in `parm_eax_xid_answer_s` (default 60 s, 0 = every XID; PLAN-PROTOKOLL SOLL 1): within it
  the XID stays unanswered as before, the peer falls back to SABM on its own; the peer's SABM itself is never
  held back. The time is kept per process, beyond the link object (`eax_config.xid_answer_due`).
- **SREJ.**
  - With modulo 128 PoPT repeats exactly the requested frame on an incoming SREJ. With P/F = 1 the SREJ also
    acknowledges up to N(R)−1.
  - With modulo 8 SREJ is ignored.
  - PoPT **does not offer SREJ in its XID** and never sends SREJ. On its own gaps it sends REJ; thanks to
    resequencing the peer still only repeats what was lost. A poll (I with P) that comes while that REJ still
    waits for T2 is answered by the REJ itself with F (R83, AX83-4). Up to R83 an RR F replaced the waiting REJ:
    on a long burst (T2 restarts with every I frame) the REJ never went out, the peer heard only RR F N(R).
- **Digipeater.** An SABME is passed on like an SABM. Everything after the address field stays byte for byte
  unchanged, so foreign modulo-128 links pass through as well.
- **Display.** Monitor and MH show SABME and EAX; the port statistics count EAX links.

### 3.2 Configuration keys (port)

| Key | Default | Range / meaning |
|---|---|---|
| `parm_eax_mode` | `accept` | `off` / `accept` / `try` / `only` (old values 0–3 are converted) |
| `parm_eax_maxframe` | 32 | window k with modulo 128, 1–63 |
| `parm_eax_fallback_tries` | 2 | `try`: SABME attempts before falling back to SABM, 1–20 |
| `parm_eax_dm_fallback` | on | `try`: DM on SABME → SABM at once |
| `parm_eax_burst_max_s` | 10.0 s | longest I frame burst on air, from 0.5 s |
| `parm_eax_xid` | off | own XID (command, P) **before** the SABME of connects PoPT makes with SABME; never on an established link (section 3.1, L6) |
| `parm_eax_xid_answer_s` | 60 s | XID before the link: at most one answer (XID or DM) per station and port in this time, 0–3600; 0 = every XID |

### 3.3 Compatibility

- **PoPT ↔ PoPT:** tested in simulation with two stations, also with window 32, wrap past 127, losses and
  fallback to 2.0.
- **XID bytes:** checked against the specification example (PI 3) and against the Dire Wolf source (read). Not
  tested against a running peer.
- **TNN 1.79cb53 (EAXMODE 1, EAXMAXF 32):** tested live on the test network (TEST02, 23.12., R43): SABME/UA, window 32 both ways, wrap past 127, RNR from TNN, 5 and 10 % loss with 300 ± 150 ms delay (REJ both ways), data complete and in order; TNN takes about 20 of 32 frames, then RNR. An outage of 45 s showed TNN's modulo-8 poll (deviation L10).
- **Dire Wolf, Linux kernel AX.25, FlexNet:** **not tested.**

## 4. DAMA

Sources: there is no formal specification. The reference is the behaviour of TheNetNode (TNN DAMA behaviour,
public source read). DAMA mark as used by TNN: a master clears bit 0x20 in the SSID byte of the source address.

### 4.1 What PoPT supports

- **Passive detection.** Monitor and MH show frames from DAMA masters (column EAX/DAMA).
- **Slave** (`parm_dama_slave_mode`):
  - On a channel PoPT follows a DAMA master: it sends its own frames only when the master polls the link. A poll
    is a command with P addressed to PoPT; a poll repeated by our own master as digipeater counts as well.
  - Connection setup (SABM) goes out as usual with CSMA channel access. Beacons go out after a poll.
  - A heard master becomes **our** master only if all of these hold:
    1. The master has demonstrably talked to us (UA/DM to us, an I or S frame to us, or a poll). Listening alone
       is never enough.
    2. It has sent at least `parm_dama_min_frames` DAMA frames within `parm_dama_window_s`.
  - If nothing is heard from the master for `parm_dama_lost_s`, PoPT returns to CSMA or to the next master of the
    list. PoPT switches back to a preferred master only after `parm_dama_back_s` without interruption, so it does
    not flip back and forth.
  - While the master is active T1 rests (R83, AX83-6): an expiry while the slave waits for the poll sends no poll
    and uses up no N2. After `parm_dama_lost_s` T1 counts again (CSMA; poll, N2, give up). Up to R83 T1 ran out on
    an idle send buffer, the slave polled into the silence and counted N2 while the master was quiet.
  - Rejected masters are listed with the reason ("heard, not taken: …").
- **Master** (`parm_dama_master`), procedure as in TNN:
  - PoPT polls the users of the channel in turn, in order of arrival, one per step. If PoPT has data for a user,
    it sends that user's I frames with P in the last one; otherwise an RR command with P.
  - A user's slot ends with its F answer or after `parm_dama_tout_s` of silence.
  - **Ageing:** users without data are polled less often, 1, 2 … up to `parm_dama_max_prio` seconds. After
    `parm_dama_idle_after_s` without data in either direction, only every `parm_dama_idle_poll_s`.
  - **N2:** `parm_dama_n2` polls without answer end the link.
  - **Several links per station:** a station gets one link per round (`parm_dama_mc_rotation`).
  - **New links:** every `parm_dama_pause_every_s` the channel stays free briefly so new stations can send their
    SABM.
  - **Self-pollers:** users that poll on their own are counted and disconnected if configured
    (`parm_dama_max_poll_violations`).
  - **End of transmission:** on 6PACK ports PoPT knows the real end of its own transmission, because the TNC
    reports it (see `foreign_protocols_6pack.md`). On other ports PoPT estimates it from bytes, baud rate, TXD and
    tail.
  - **Statistics:** round time and share of channel time spent on empty polls.

### 4.2 Deliberate deviations

- **Both off by default.** The automatic slave is off, because a foreign "master" could otherwise silence PoPT.
  The master is off, because it controls every station on the channel; it is meant only when the users of the
  channel agree.
- **Protection against overreach (slave).** A master must demonstrably be reachable in both directions. TNN has no
  such check.
- **Port groups: not released yet.** Planned is the DAMA state per channel (port group) instead of per port. On
  group members the slave is not released yet; the diagnostics show the reason ("port group (not checked yet)").
- **Master and EAX.** On a master port EAX.25 is always off (L8). With modulo 128 the slaves would not recognise
  the polls as DAMA.
- **Links via PoPT as digipeater** are polled by the master but not DAMA-marked; they belong to the sender, not to
  PoPT.
- **Ageing, idle pause and self-poller counting** follow TNN; the numbers are separate PoPT keys. TNN halves N2 on
  DAMA ports, PoPT uses the configured value.
- **A configuration import cannot switch DAMA on.** `parm_dama_master` and `parm_dama_slave_mode` are on the
  import block list: an import can only switch them off, never on.
- **Not available yet:** a distance criterion for the slave (later via locator) and a cluster of several masters
  (sketch only, awaiting approval).

### 4.3 Configuration keys (port)

| Key | Default | Range / meaning |
|---|---|---|
| `parm_dama_slave_mode` | `off` | `off` / `fixed` (only masters from the list) / `auto` (the list first, then unknown masters that meet all criteria) |
| `parm_dama_masters` | empty | callsigns with SSID, the first one is preferred (example `MD1ABC-2`) |
| `parm_dama_min_frames` | 3 | 1–100 |
| `parm_dama_window_s` | 60 s | 5–3600 |
| `parm_dama_lost_s` | 120 s | 10–3600 |
| `parm_dama_back_s` | 300 s | 0–86400 |
| `parm_dama_master` | off | master operation |
| `parm_dama_tout_s` | 1.0 s | silence after a poll (TNN "DAMA-Tout" 100) |
| `parm_dama_max_prio` | 15 s | longest poll interval for a quiet user |
| `parm_dama_idle_after_s` / `parm_dama_idle_poll_s` | 600 s / 60 s | idle state |
| `parm_dama_pause_every_s` | 30 s | free slot for new links (0 = none) |
| `parm_dama_n2` | 10 | polls without answer until disconnect |
| `parm_dama_max_poll_violations` | 0 | 0 = count only |
| `parm_dama_mc_rotation` | on | one link per station and round |

The limits of the master keys are in `dama_master.RANGES`, those of the slave keys in `dama_slave.RANGES`; the
configuration schema reads them from there.

### 4.4 Compatibility

- **PoPT ↔ PoPT:** tested in simulation, one master with several slaves, also with master loss, digipeater path,
  self-pollers and end of transmission via 6PACK.
- **TNN DAMA, FlexNet DAMA:** **not tested.** The behaviour is rebuilt from the TNN source (read). Planned in the
  test network, on air only after approval by the user.

## 5. Related transports

KISS and Dire Wolf: `foreign_protocols_kiss.md`; 6PACK: `foreign_protocols_6pack.md`; AXIP and AGWPE:
`foreign_protocols_axip_agwpe.md`.

## 6. References

- AX.25 Link Access Protocol for Amateur Packet Radio, versions 2.0 and 2.2 (1998) (named, not copied).
- Extended-sequence-number note commonly used by TNN (bit 0x40 in the source SSID byte).
- Linux AX.25 implementation (behaviour on link reset, named only).
- Dire Wolf source (public, read): link layer and XID.
- TheNetNode (TNN) DAMA behaviour (public source, read).
