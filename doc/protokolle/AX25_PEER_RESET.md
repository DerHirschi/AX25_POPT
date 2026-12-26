# AX.25 peer reset (SABM/SABME on an established link)

| | |
|---|---|
| Status | R53, accepted by DEV-Koordination 2026-12-24 (analysis AX25>KOORDINATION-211 of a live log, 1200 Bd radio port); decisions on the Testwache questions (PRUEF_R53_PEER_RESET_cd0834d2d) 2026-12-24 built in |
| Version | no version on the wire: standard AX.25 frames only (SABM/SABME, UA, I with P, DISC) |
| Owner | DEV-AX25 |
| Code | `ax25/ax25_l3/ax25_L3_StateTab.py` (`DefaultStat._link_reset`); `ax25/ax25_l3/ax25Connection.py` (`AX25Conn.link_reset_by_peer`, `peer_reset_loop`, `_dama_slave_now`, `k_max`, `_send_I`, `_del_unACK_buf`; constants `PEER_RESET_BUNDLE_S`, `PEER_RESET_BUNDLE_MAX_S`, `PEER_RESET_BUNDLES_MAX`) |
| Layer | AX.25 L2, connected mode (states 5-16) |
| Tests | `tests/test_ax25_peer_reset_r53.py`, `tests/test_ax25_sabm_repeat_decide_r53.py`, `tests/test_proto_r53_sabm_repeat.py`, `tests/test_proto_r53_sabm_repeat_bundle.py`, `tests/test_proto_r53_sabm_repeat_decide.py`, `tests/test_proto_r53_sabm_repeat_final.py` |

Example values: MD1ABC (own station), MD5XXX (peer).

## Kurzfassung (Deutsch)

Schickt die Gegenstation auf eine bestehende Verbindung SABM (oder SABME), setzt sie den Link zurück.
PoPT antwortet wie bisher mit UA, setzt die Zähler auf 0 und schickt die unquittierten Rahmen neu.

- **Vorsichtiger Neustart:** Bis zur ersten gültigen Quittung geht nur **ein** I-Frame raus, und zwar mit
  P=1. Vorher hing hinter dem UA das volle Fenster (bis 7 Rahmen, auf 1200 Bd rund 13 s Sendung). Mit P
  antwortet die Gegenstation mit F, und wir sehen, ob sie uns hört. Danach gilt wieder das normale Fenster.
- **SABM-Kopie:** Ein SABM weniger als 3 s nach dem letzten bekommt nur UA, ohne zweiten Reset (Duplikate auf
  AXIP/MCast, verlorener UA). War es doch ein echter Reset der Gegenstation (sie zählt wieder ab 0), zeigt das
  ihr nächster Rahmen (N(R) 0 unterhalb unseres V(A), oder I-Frame mit N(S) 0 statt unseres V(R)); dann wird
  der Reset nachgeholt, ohne zweiten UA, und nichts geht verloren. Als Wiederholung zählt ein SABM nur bis 60 s
  nach dem letzten SABM, der zurückgesetzt hat: eine endlose Kette von SABM unter 3 s endet so trotzdem.
- **DAMA-Slave:** kein P; nach dem Reset ein I-Frame, dann wartet PoPT auf den Poll des Masters.
- **Abbruch:** SABM, die weniger als 30 s auseinander liegen, zählen als ein Versuch („Bündel“). Ein Bündel
  endet spätestens 60 s nach seinem ersten SABM (wer alle 25 s SABM schickt, bildet neue Bündel). Nach 3
  Bündeln, in denen keiner unserer Rahmen quittiert wurde, schickt PoPT beim nächsten SABM statt UA ein
  DISC. Log: „peer resets without progress“. Gezählt wird nur, solange Daten von uns warten; ein Reset
  ohne offene Daten ist kein Fehlschlag. Das gilt auch für NET/ROM- und Routing-Interlinks; der Node baut den
  Link danach selbst neu auf.
- **Abweichung von AX.25 2.2:** nur die Fenstergröße nach dem Reset (k ist eine lokale Größe). Der
  Abbruch ist eine PoPT-Regel wie bei FRMR- und N(R)-Fehler-Resets.

## 1. Purpose

Live case (1200 Bd radio port, version 2.127.65): a peer sent SABM on an established link in bundles of three,
2.4 s apart, every 2 minutes, 140 times in 100 minutes. Each time PoPT answered UA and put its 7 unacknowledged
I frames straight behind it. The peer never acknowledged a frame. Only the disconnect flush limit (300 s
without progress while a disconnect waited) ended it. There was no monitor capture; most likely the peer did
not decode us (one-way path), but a 13 s burst behind every UA can only make it worse.

## 2. Careful restart (deviation from AX.25 2.2: window size only)

On SABM/SABME in states 5-16 (`link_reset_by_peer`), everything stays as in `foreign_protocols_ax25.md` 2
(UA first, counters 0, unacknowledged frames queued again from N(S) 0, own busy kept). In addition:

1. The link is marked for a careful restart. While marked, `k_max()` is 1, whatever MaxFrame, XID window or
   modulus say.
2. Every new I frame sent while marked carries P = 1. The peer answers with F (RR/RNR/REJ or I), AX.25 2.2
   "a poll is answered at the earliest opportunity".
3. The mark goes with the first frame of ours acknowledged by a valid N(R) (`_del_unACK_buf`). From then on
   the normal window applies.
4. T1, polls in timer recovery and N2 are unchanged. A further SABM of the peer marks the link again.
5. DAMA slave (the port has an active DAMA master, `_dama_slave_now`): no P from the slave. The window is 1
   as above, the I frame goes without P; the slave waits for the master's poll as always (DAMA: the master
   polls, a slave never polls). The mark ends in the same way, with the first acknowledgement.

AX.25 2.2 (SDL, SABM in connected and timer recovery) prescribes UA and cleared counters, and says nothing
about how many I frames may follow; the window k is a local value. Linux requeues and sends the full window.
PoPT's deviation is only that after a peer reset the window is 1 until the first acknowledgement.

## 2a. A SABM again within 3 s: UA, no second reset

A SABM(E) on an established link less than `PEER_SABM_REPEAT_S` (3 s) after the last SABM(E) of the peer
(the same kind; also the one that set the link up) is answered with UA (and RNR after it while we are busy,
but not while the repeat is undecided, see below), and nothing else changes: no requeue, no counters to 0, no careful restart, not counted in section 3, no
reset event to NET/ROM (`AX25Conn._sabm_is_repeat`).

- A late copy (AXIP/MCast duplicate): the peer is already in the information transfer state and counts from
  the first SABM. A second reset puts us out of step with it. Before the careful restart this went well by
  chance (the whole window went out again with the same N(S) and data, the peer's old N(R) took it); with
  k = 1 the peer's N(R) lay beyond V(S), the link reset itself and part of the stream came twice (MCast soak,
  10 % loss and duplicates, seeds 17 and 19, found by DEV-Koordination 2026-12-24).
- A repeat because our UA was lost: the peer is still in state 2 and took nothing of ours; our numbers count
  from its first SABM, so they fit once this UA arrives.
- A peer with T1 under 3 s whose SABM bundle comes faster (live: 2.4 s): the further SABMs of the bundle are
  repeats, the first one reset the link already.

A third case looks the same at the SABM: a **real reset** of the peer within 3 s (after its own N(R) error or a
FRMR, R53-REP-1, DEV-Testwache 2026-12-24). The peer then counts from 0 while we keep our numbers: its frames
after the reset are out of sequence for us, and with UA only they were lost without a trace (two PoPT stations:
55 and 92 of 240 blocks; a Linux/TNN-like peer: its first I frame). So the next frame of the peer decides
(`AX25Conn._sabm_repeat_taken`, `_sabm_pending_rx`), before its N(R) is checked:

- Nothing to decide when both numberings are the same: no frame of the peer taken since its SABM (V(R) 0) and
  none of ours acknowledged (V(A) 0; our open frames start at N(S) 0 either way).
- Our side (V(A) was not 0): an N(R) 0 outside V(A)..V(S) - the peer counts from 0: a real reset. Any other
  N(R) in V(A)..V(S): a copy. Another N(R) outside: a copy, the usual N(R) error handling.
- N(R) 0 inside V(A)..V(S), possible only when the window runs over 0 (open 6, 7, 0; modulo 128 alike): it fits
  both. An I frame with N(S) = V(R) (not 0) still shows a copy; otherwise a real reset (R53-REP-3: taken as an
  acknowledgement, frames 6 and 7 were lost without a trace).
- The peer's side (V(R) was not 0), from an I frame: N(S) = V(R) - a copy (it goes on); N(S) 0 - a real reset.
  An S frame with an N(R) that fits both tells nothing: still undecided.
- A real reset is done then as if the SABM had reset the link (section 2 and the requeue), but without a
  second UA (one still waiting stays); the NET/ROM node gets its reset event. Then the frame is taken as
  usual: with V(R) 0 its N(S) 0 fits. The delayed reset is not counted in section 3 (it belongs to the bundle
  of the SABM before, less than 3 s earlier).
- In doubt the reset: a copy taken as a reset costs duplicates - up to one window of ours (k = 7: 7 frames)
  sent again, plus one own reset of the peer when it had sent itself (R53-REP-5, measured by DEV-Testwache);
  nothing is lost and the link heals. A reset taken as a copy loses data silently.
- Busy (R53-REP-7): while undecided no RNR goes out after the UA. Its N(R) would be the old one; a peer that
  reset for real takes it as an N(R) error and resets again - within 3 s again a repeat, again UA + RNR (30 s
  busy: 295 resets of the peer). The RNR follows the decision: with the delayed reset (link_reset_by_peer,
  state 8), or after a copy with the next frame in state 8.
- Our own reset (`link_reset_own`, N(R) error, FRMR) ends the undecided state (R53-REP-6): both sides count from
  the new SABM, a later N(R) 0 of the peer must not reset a second time.
- No time limit (R53-REP-4, decision DEV-Koordination 2026-12-24): only a frame of the peer decides, also its
  answer to our T3 poll. The undecided state never ends as "copy" by time (before: after 60 s; the first I
  frame of a peer that had reset and kept silent was then dropped, our N(R) acknowledged it - lost). A silent
  peer loses nothing meanwhile. The 60 s limit stays for the SABM chain only (below).
- Known limit: when the peer's first frame after a real reset is lost and its next one has N(S) = our V(R) by
  chance (V(A) 0), it is taken as a copy; the frame before it is then missing. That needs a loss and a number
  that matches at the same time.

**The repeat has an end** (R53-REP-2): a SABM counts as a repeat only up to `PEER_RESET_BUNDLE_MAX_S` (60 s)
after the last SABM taken as a reset (also the connect SABM). A peer stuck in its connect loop with SABMs less
than 3 s apart (each one a repeat of the one before) otherwise held the link up for ever (every SABM renews our
poll budget). After 60 s the next SABM resets and counts as a new bundle (section 3.2), the fourth bundle gets
DISC (about 4 minutes; 240 s measured by DEV-Testwache with SABMs 2.4 s apart).

## 3. Give up after resets without progress

1. Counted in `peer_reset_loop` on every SABM, and every SABME that is taken, in states 5-16, before the reset.
   A SABME while EAX.25 is off (`eax_mode` `off`) is ignored as before (`foreign_protocols_ax25.md`) and does
   not count.
2. A SABM less than `PEER_RESET_BUNDLE_S` (30 s) after the previous one belongs to the same bundle (the peer's
   own T1 repeat); only the first SABM of a bundle counts. "The previous one" is the previous SABM taken as a
   reset: repeats (2a) are not counted here and do not move the time either, so the 30 s run from the first
   SABM of the bundle when the others were repeats (R53-REP-Q1). A bundle lasts at most `PEER_RESET_BUNDLE_MAX_S`
   (60 s) from its first SABM: the next SABM after that starts a new bundle even with shorter gaps. A peer that
   sends SABM every 25 s therefore makes a bundle each 75 s and is disconnected at the fourth.
3. Counted only while frames of ours wait (unacknowledged or still to send). On an idle link a reset costs
   nothing and is no failure: not counted. The time of the SABM is noted all the same, so a bundle that began
   on the idle link stays uncounted when data comes during it.
4. The count goes back to 0 when a frame of ours is acknowledged by a valid N(R). An I frame of the peer alone
   is no progress here: it does not show that the peer hears us.
5. When `PEER_RESET_BUNDLES_MAX` (3) bundles were counted and a SABM of a fourth bundle comes: no UA, no reset.
   The I and S frames still waiting are dropped, PoPT sends DISC, starts T1 and goes to state 4 (disconnect
   request). Log WARNING `peer resets without progress`, `l2_end_reason` `failed`,
   `l2_end_cause` `peer resets without progress`.
6. In the live case the link would have ended after about 6 minutes instead of 100.

What the peer does after the DISC (connect again) is its business.

7. NET/ROM and routing interlinks are no exception: after 3 bundles without progress they are disconnected
   as any other link. The node side sees the link go (as after a DISC of the neighbour) and sets it up again
   with its own link manager; L4 circuits over it follow the usual NET/ROM rules.

## 4. Not affected

- RNR courtesy (`AX25_RNR_HOEFLICHKEIT.md` 3.5): ends at the peer reset as before.
- Auto T2 (R50): a SABM does not start T2; the UA goes after a T2 still running from an I frame of the peer,
  as before.
- Own link reset (`link_reset_own`, state 2) answered by UA: not counted, no careful restart (the peer did
  not reset).
- Crossing: our own reset waits in state 2 and the peer's SABM(E) comes instead of the UA: this is taken as a
  reset by the peer (`DefaultStat._link_reset`): UA, careful restart (section 2). It is not counted in
  section 3, which counts in states 5-16 only.

## 5. Tests

`tests/test_ax25_peer_reset_r53.py`: frames sent after a SABM (UA, one I frame with P), the normal window after
the acknowledgement, bundles (three SABMs 2.4 s apart = one), DISC at the fourth bundle, the count back to 0 on
progress, idle link not counted, a SABM every 25 s (bundle limit 60 s), DAMA slave without P, the crossing
in state 2, a late SABM copy (data exact, 2a). Counter-check: the tests fail on the code before R53.
`tests/test_ax25_sabm_repeat_decide_r53.py`: copy or real reset after a repeat (2a; by N(R), by N(S), undecided
S frames, nothing to decide, no time limit, busy, NET/ROM event, a waiting UA). DEV-Testwache
`tests/test_proto_r53_sabm_repeat_decide.py` (real reset grid, N(R) 0 in a window over 0, copies, the undecided
state, the 60 s chain limit, modulo 128). DEV-Testwache:
`tests/test_proto_r53_sabm_repeat.py` (real reset of the peer within 3 s, two PoPT stations and a scripted
peer) and `tests/test_proto_r53_sabm_repeat_bundle.py` (bundles, boundaries, the SABM chain).
`tests/test_proto_r53_sabm_repeat_final.py` (DEV-Testwache final check of 2a: UA only for a SABM within 3 s,
the next frame of the peer decides, N(R) 0 in a window over 0 is a reset, no time limit).
The other `test_proto_r52_*`/`test_proto_r53_*` modules reset the link right after the connect: their helpers
(`make_link`, `up`) let the clock run 3.05 s past the connect SABM first (`settle`), the rule stays on.
