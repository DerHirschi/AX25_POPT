# AX.25 burst guard of T1 on modulo 8 radio links (PRIO 198)

| | |
|---|---|
| Status | spec for PRIO 198 (user decision 2026-12-29, KOORDINATION>AX25-99), to be confirmed by DEV-Koordination before code |
| Version | no version on the wire: only when PoPT sends its poll (RR/RNR with P) changes |
| Owner | DEV-AX25 |
| Code | `ax25/ax25_l3/ax25Connection.py`: `set_T1`, `on_frame_transmitted`, `_t1_block_s`, `_eax_on_air` (new: `_t1_block_wanted`) |
| Layer | AX.25 L2, connected mode, half duplex radio ports |
| Tests | new `tests/test_ax25_poll_burst_guard_p198.py` (test C below); neighbours `*ax25*`, `*timing*`, `*tx_confirm*`, `*t1*` |
| Background | finding `DEV-AX25/berichte/BEFUND_POLL_TIMING_TXD_R82.md`; user warning 2026-12-29: polling too early against a peer that waits out its TXD (BPQ) resets its TXD, and the peer never sends (deadlock on air) |

Example values: MD1ABC (own station), MD2XYZ (peer of the link).

## Kurzfassung (Deutsch)

Sendet PoPT auf Funk einen Block aus mehreren I-Frames, lief T1 bisher ab Übergabe an das Gerät. Bei großem
PacLen × MaxFrame auf langsamem Funk war T1 vorbei, bevor der eigene Block gesendet war. PoPT pollte dann
in die Antwort der Gegenseite hinein. Neu gilt auch bei Modulo 8: T1 läuft frühestens ab, wenn der eigene
Block auf Sendung war und die Gegenseite Zeit für TXD, ihr T2 und ein RR hatte. Das gilt nur auf
Halbduplex-Funk und nur ohne TX-Bestätigung. Mit TX-Bestätigung zählt T1 schon heute ab Sendeende.

## 1. Today

* T1 = max(3 × IRTT, `parm_T1_min`) × jitter, started when the frame is handed to the device
  (`set_T1`). IRTT on radio comes from our own PacLen, TXD and tail only (`calc_irtt`, `_get_rtt`).
* `_t1_block_s` (T1 >= our unacknowledged block + RR + reserve) applies only to modulo 128 on air
  (`_eax_on_air`).
* With TX confirmation (`parm_tx_confirm` 'ptt'/'gpio' and a confirmation arriving) T1 is moved to start at
  our end of transmission (`on_frame_transmitted`).

Failure (finding, 1200 Bd, PacLen 256, MaxFrame 7, factory TXD 30 / tail 15): T1 = 13.6 s, our block alone
~14.7 s on air. The poll leaves right behind our own block while the peer keys up.

## 2. Rule

On a link where all of the following hold:

1. half duplex radio (`_t2_radio()` true: radio port kind, not AXIP, not full duplex, not KISS F-duplex) with
   keying: our Kiss TXD > 0. TXD 0 means no transmitter is keyed (cable, pty, emulation, fast link), as for the
   R50 T2 reserve (`_t2_calc`); there the peer has no TXD to wait out either (added in the build, 2026-12-30),
2. modulo 8 (modulo 128 keeps its rule unchanged),
3. no TX confirmation moves T1 for this frame (`parm_tx_confirm` 'off', or the port has no confirmation
   source; when a confirmation does arrive, `on_frame_transmitted` takes over as today),

every T1 start with unacknowledged I frames (`set_T1`) takes

    t1 = max(t1, now + block)
    block = t2_wait                                 # our own T2 still to run: the port hands the frames
                                                    # only after it (T1 starts when they are queued)
          + n × air(I frame) + our TXD + tail       # our block, n = len(tx_buf_unACK), flags per frame
          + PEER_TXD_S                              # peer keys up
          + max(our T2, PEER_T2_S)                  # peer waits its T2
          + air(RR, no TXD)                         # its answer

with the constants

| name | value | why |
|---|---|---|
| `PEER_TXD_S` | max(our TXD, 0.5 s) | user decision: the peer's TXD is estimated, at least 500 ms |
| `PEER_T2_S` | 3.0 s | AX.25 2.2 default T2 (3 s); a peer with a longer T2 is rare |

* No new port key. A key "TXD of the peer" is proposed for later together with B (measured answer time),
  after the release.
* The guard only lengthens T1, never shortens it. `parm_T1_max` does not cap it (as for EAX: the block is
  a floor of the first T1, not a retry growth).
* Timer recovery is unchanged: the guard applies only to a T1 start that follows handing new I frames
  (`_last_t1_frame()` is an I frame). A poll in timer recovery restarts T1 as today (3 x IRTT, floor, N2
  growth).

## 3. Change of behaviour with factory values

| baud | PacLen / MaxFrame | T1 today | guard | T1 new |
|---|---|---|---|---|
| 1200 | 160 / 3 (factory) | 9.7 s | 4.4 + 0.5 + 3.0 + 0.1 = 8.0 s | 9.7 s (unchanged) |
| 1200 | 256 / 7 | 13.6 s | 14.7 + 0.5 + 3.0 + 0.1 = 18.3 s | 18.3 s |
| 9600 | 160 / 3 (factory) | 3.6 s | 0.95 + 0.5 + 3.0 + 0.0 = 4.5 s | 4.5 s |
| 9600 | 256 / 7 | 4.5 s | 2.3 + 0.5 + 3.0 = 5.8 s | 5.8 s |

So at 1200 Bd factory nothing changes; at 9600 Bd the first T1 after a block grows by about 1 s. This is
intended: a 9600 Bd peer with AX.25 default T2 3 s answers after 3.5 s and was polled at 3.6 s, i.e. just in
time only without its TXD. Retries, N2, `parm_T1_min`, AXIP, modulo 128 and links with TX confirmation are
not touched.

Open point for DEV-Koordination: if no change at all at 9600 Bd is wanted, `PEER_T2_S` could be our T2 (as
in the EAX rule) instead of 3 s. Then test C needs a peer T2 at or below our T2, and a BPQ with a longer
answer time stays unprotected. Recommendation: 3 s as written.

## 4. Test C (mandatory, "T2 timing trap BPQ")

`tests/test_ax25_poll_burst_guard_p198.py`, a link model without real time (patched `time.time`):

* 1200 Bd, PacLen 256, MaxFrame 7, factory TXD 30 / tail 15, modulo 8, `parm_tx_confirm` 'off'.
* Peer: TXD 500 ms, T2 3 s, answers with RR after our block has gone out on air (air time computed like
  `estimate_airtime`).
* Pass: no RR/RNR with P (and no repeated I frame) leaves PoPT before
  end of our block + 0.5 s + 3 s + air(RR). The peer's RR arrives in time; N2 stays 0.
* Counter-check: on the R82 head without the change the test is red (T1 runs out inside our block).
* Further cases: factory 160/3 at 1200 Bd unchanged T1 (bit for bit the same `t1`); modulo 128 unchanged;
  with a TX confirmation the confirmation rule wins; AXIP unchanged; full duplex unchanged.

## 5. Not in scope

* B (measured answer time on radio, `_get_rtt` with RTT samples) after the release.
* PRIO 197 (real full duplex) after the release.
