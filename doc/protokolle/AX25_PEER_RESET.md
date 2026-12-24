# AX.25 peer reset (SABM/SABME on an established link)

| | |
|---|---|
| Status | R53, accepted by DEV-Koordination 2026-12-24 (analysis AX25>KOORDINATION-211 of a live log, 1200 Bd radio port) |
| Version | no version on the wire: standard AX.25 frames only (SABM/SABME, UA, I with P, DISC) |
| Owner | DEV-AX25 |
| Code | `ax25/ax25_l3/ax25_L3_StateTab.py` (`DefaultStat._link_reset`); `ax25/ax25_l3/ax25Connection.py` (`AX25Conn.link_reset_by_peer`, `peer_reset_loop`, `k_max`, `_send_I`, `_del_unACK_buf`; constants `PEER_RESET_BUNDLE_S`, `PEER_RESET_BUNDLES_MAX`) |
| Layer | AX.25 L2, connected mode (states 5-16) |
| Tests | `tests/test_ax25_peer_reset_r53.py` |

Example values: MD1ABC (own station), MD5XXX (peer).

## Kurzfassung (Deutsch)

Schickt die Gegenstation auf eine bestehende Verbindung SABM (oder SABME), setzt sie den Link zurück.
PoPT antwortet wie bisher mit UA, setzt die Zähler auf 0 und schickt die unquittierten Rahmen neu.

- **Vorsichtiger Neustart:** Bis zur ersten gültigen Quittung geht nur **ein** I-Frame raus, und zwar mit
  P=1. Vorher hing hinter dem UA das volle Fenster (bis 7 Rahmen, auf 1200 Bd rund 13 s Sendung). Mit P
  antwortet die Gegenstation mit F, und wir sehen, ob sie uns hört. Danach gilt wieder das normale Fenster.
- **Abbruch:** SABM, die weniger als 30 s auseinander liegen, zählen als ein Versuch („Bündel“). Nach 3
  Bündeln, in denen keiner unserer Rahmen quittiert wurde, schickt PoPT beim nächsten SABM statt UA ein
  DISC. Log: „peer resets without progress“. Gezählt wird nur, solange Daten von uns warten.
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

AX.25 2.2 (SDL, SABM in connected and timer recovery) prescribes UA and cleared counters, and says nothing
about how many I frames may follow; the window k is a local value. Linux requeues and sends the full window.
PoPT's deviation is only that after a peer reset the window is 1 until the first acknowledgement.

## 3. Give up after resets without progress

1. Counted in `peer_reset_loop` on every SABM/SABME in states 5-16, before the reset.
2. A SABM less than `PEER_RESET_BUNDLE_S` (30 s) after the previous one belongs to the same bundle (the peer's
   own T1 repeat); only the first SABM of a bundle counts.
3. Counted only while frames of ours wait (unacknowledged or still to send). On an idle link a reset costs
   nothing and is not counted.
4. The count goes back to 0 when a frame of ours is acknowledged by a valid N(R). An I frame of the peer alone
   is no progress here: it does not show that the peer hears us.
5. When `PEER_RESET_BUNDLES_MAX` (3) bundles were counted and a SABM of a fourth bundle comes: no UA, no reset.
   The I and S frames still waiting are dropped, PoPT sends DISC, starts T1 and goes to state 4 (disconnect
   request). Log WARNING `peer resets without progress`, `l2_end_reason` `failed`,
   `l2_end_cause` `peer resets without progress`.
6. In the live case the link would have ended after about 6 minutes instead of 100.

What the peer does after the DISC (connect again) is its business.

## 4. Not affected

- RNR courtesy (`AX25_RNR_HOEFLICHKEIT.md` 3.5): ends at the peer reset as before.
- Auto T2 (R50): a SABM does not start T2; the UA goes after a T2 still running from an I frame of the peer,
  as before.
- Own link reset (`link_reset_own`, state 2): not counted, no careful restart (the peer did not reset).

## 5. Tests

`tests/test_ax25_peer_reset_r53.py`: frames sent after a SABM (UA, one I frame with P), the normal window after
the acknowledgement, bundles (three SABMs 2.4 s apart = one), DISC at the fourth bundle, the count back to 0 on
progress, idle link not counted. Counter-check: the tests fail on the code before R53.
