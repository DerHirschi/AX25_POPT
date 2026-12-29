# PoPT APRS digipeater: hop limit for WIDEn-N / TRACEn-N

| | |
|---|---|
| Status | DEV-APRS, R80 (user decision 29.12.2026 via KOORDINATION>APRS-75) |
| Owner | DEV-APRS |
| Code | `ax25aprs/aprs_digi.py` (`capped_hop`, `max_hops`, `DIGI_MAX_HOPS_DEFAULT`, `DIGI_MAX_HOPS_RANGE`, `APRSDigi._process_path`), `cfg/default_config.py` (`digi_max_hops`), `gui/aprs/guiAPRS_Settings/guiAPRS_Settings_Digi.py` (field beside the dupe window), `ax25aprs/aprs_decisions.py` (code `digi_hops_cap`) |
| Layer | AX.25 UI frames, PID 0xF0, APRS path (RF) |
| Tests | `tests/test_aprs_digi_hop_cap_r80.py` (rule, limits 1/2/7, reinit, settings, IGate rate), `tests/test_aprs_replay_r80.py` (replay of a live capture: no copy asks for more hops than the limit) |

## Kurzfassung (Deutsch)

Ein Paket mit `WIDEn-N` bittet die Digis um insgesamt n Sprünge. N gibt an, wie viele davon noch offen sind.
Lange Pfade wie `WIDE7-7` belasten das Netz weit über die eigene Gegend hinaus. Nach dem New-N-Paradigma wiederholt
der PoPT-Digi deshalb ab Werk höchstens 2 Sprünge insgesamt. Längere Anforderungen gibt er gekürzt weiter.
Die Grenze lässt sich in den APRS-Digi-Einstellungen neben dem Duplikat-Zeitfenster auf 1 bis 7 setzen; das geht
auch fern über die Fern-GUI. Für `WIDE1-1` (Fill-In) ändert sich nichts.

## 1. Rule

The settings key is `digi_max_hops` in the area `aprs_digi`, an int from 1 to 7 (default 2). A value outside the
range is clamped, and an unreadable value counts as 2. The rule applies to the first unused element `WIDEn-N`
or `TRACEn-N` (with N > 0) of the path:

- `total` = n (the digit of `WIDEn` / `TRACEn`); without a digit (`WIDE-3`) total = N.
- `used` = total - N (hops already done).
- `used >= limit`: the packet is **not repeated** (decision code `digi_hops_cap`).
- Otherwise our call with H-bit (`MYCALL*`) takes the place of the element. Then `rest` = min(N - 1,
  limit - used - 1) hops remain:
  - `rest = 0`: nothing follows our call.
  - `rest > 0`, total ≤ limit: `WIDEn-rest` (unchanged, as before).
  - `rest > 0`, total > limit: written as `WIDE<used+1+rest>-rest`, so that n - N again equals the hops done for
    the next digi (New-N).

`WIDE1-1` from a direct station (fill-in) and the other rules (dupe check, own call in the path, fill-in only
mode, TRACE without a number) are unchanged and apply before or beside this rule as before.

## 2. Examples (limit 2, own call MD9DIG)

| received path | sent path |
|---|---|
| `WIDE1-1` (direct) | `MD9DIG*` |
| `WIDE2-2` | `MD9DIG*,WIDE2-1` |
| `MD1AAA*,WIDE2-1` | `MD1AAA*,MD9DIG*` |
| `WIDE3-3` | `MD9DIG*,WIDE2-1` |
| `WIDE7-7` | `MD9DIG*,WIDE2-1` |
| `MD1AAA*,WIDE7-6` | `MD1AAA*,MD9DIG*` |
| `MD1AAA*,MD2BBB*,WIDE7-5` | not repeated (`digi_hops_cap`) |
| `TRACE3-3` | `MD9DIG*,TRACE2-1` |

With limit 7 the digi behaves as before R80 (`MD1AAA*,WIDE7-6` → `MD1AAA*,MD9DIG*,WIDE7-5`). With limit 1 it
repeats only the first hop (`WIDE2-2` → `MD9DIG*`).

## 3. IGate rate (same round)

IGate RF→IS sends at most `APRS_IGATE_RATE_LIMIT` (30) lines within any 60 s. Before R80 the check let 31
through (`>` instead of `>=`).
