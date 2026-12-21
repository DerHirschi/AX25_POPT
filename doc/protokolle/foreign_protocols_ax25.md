# Foreign protocols: AX.25 link layer – compatibility and PoPT deviations

| | |
|---|---|
| Status | compatibility notes (foreign protocols) – draft, collecting; deviations reviewed by the owner; compatibility section (EAX.25/XID/SREJ, DAMA, 6PACK, AXIP, KISS, AGWPE) follows |
| Version | document 2026-12-21 (ai-dev round 26, VER 2.127.43) |
| Owner | DEV-AX25 (L2 state machine); DEV-Plan-Protokoll (EAX.25, DAMA, 6PACK) |
| Code | `ax25/ax25_l3/ax25_L3_StateTab.py` (`DefaultStat._rx_SABME`, `_eax_accepted`, `DefaultStat._link_reset`); `ax25/ax25_l3/ax25Connection.py` (`AX25Conn.link_reset_by_peer`) |
| Layer | AX.25 link layer (L2) |
| Tests | `tests/test_ax25_l2_sabm_reset.py` (reset in all connected states, L2/L3); `tests/test_ax25_sabme_dm.py` (DM on connection setup with `off`); `tests/test_ax25_l3_state_tab_golden.py` with `tests/ax25_l3_state_tab_golden.json` (all states, including the silent ignore of L1) |

## Kurzfassung (Deutsch)

AX.25 ist ein fremdes Protokoll (AX.25 2.0 und 2.2);
PoPT folgt ihm. Hier stehen nur die Stellen, an denen PoPT bewusst anders handelt als die Norm, mit Grund und
Code-Stelle. Erster Eintrag: Ein SABME auf einer bestehenden Verbindung bei ausgeschaltetem EAX.25 wird still
ignoriert statt mit DM beantwortet, damit die bestehende Verbindung der Gegenstelle nicht getrennt wird.

## 1. Purpose

Collect the deliberate deviations of PoPT from the AX.25 specification (versions 2.0 and 2.2), so that sysops and
authors of other software know what to expect. The base protocol is foreign and described in its own sources.

## 2. Deviations from AX.25

| # | Situation | AX.25 says | PoPT does | Reason | Code |
|---|---|---|---|---|---|
| L1 | SABME received on an **existing** link while `eax_mode` is `off` (also on every DAMA master port) | A station without modulo 128 answers SABME with DM (a 2.0 station with FRMR) | Ignores the SABME silently; the link stays in its state. The peer repeats up to its N2 and then gives up; PoPT notices via T3/N2 | A DM would end the peer's existing connection, which is harsher than staying silent (project decision, 2026-12-21) | `ax25_L3_StateTab.py` `DefaultStat._rx_SABME` (`_eax_accepted`) |
| L2 | SABM or SABME on an existing link (link reset): unacknowledged I frames | AX.25 2.2 discards them | Queues them again, as Linux does | No data loss for the user after a reset. Side effect: the peer may receive data twice if it already had it before its SABM (the same with Linux) | `ax25Connection.py` `AX25Conn.link_reset_by_peer`, called from `ax25_L3_StateTab.py` `DefaultStat._link_reset` |
| L3 | Link reset while PoPT itself is busy | AX.25 2.2 clears the busy state | Sends RNR right after the UA | The own receive buffer is still full; the peer must not send yet. RNR is allowed at any time by the specification, so only the order differs | `ax25Connection.py` `AX25Conn.link_reset_by_peer`, called from `ax25_L3_StateTab.py` `DefaultStat._link_reset` |

Not a deviation: on connection setup (link free) PoPT answers an SABME with DM when `eax_mode` is `off`, as the
specification says.

## 3. Compatibility

To be completed: EAX.25 (modulo 128), XID, SREJ, DAMA, 6PACK, AXIP, KISS and AGWPE
– source, what PoPT supports, configuration keys, tested against.

## 4. References

- AX.25 Link Access Protocol for Amateur Packet Radio, versions 2.0 and 2.2 (named, not copied).
- Linux AX.25 implementation (behaviour on link reset, named only).

