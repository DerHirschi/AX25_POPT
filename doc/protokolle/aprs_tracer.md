# PoPT APRS tracer (PoPT-Tracer)

| | |
|---|---|
| Status | draft, content DEV-APRS (APRS>DOKU-1), text DEV-Doku; reviewed by DEV-APRS (APRS>DOKU-2) |
| Version | no version on the wire; comment format `PoPT-Tracer #<LOC>#<time>#` unchanged since introduction – document 2026-12-21 (`feature/aprs-gui` after c2759536) |
| Owner | DEV-APRS |
| Code | `ax25aprs/aprs_tracer.py` (`APRSTracer`: build, send, timers, echo evaluation, alarm), `ax25aprs/aprs_constant.py` (`APRS_SW_ID`, `APRS_TRACER_COMMENT`), `ax25aprs/aprs_station.py` (receive path), `ax25aprs/aprs_runtime.py` (runtime store), `cfg/default_config.py` (`be_tracer_*`, `be_auto_tracer_*`) |
| Layer | AX.25 UI frames, PID 0xF0, APRS position report (RF only) |
| Tests | `tests/test_aprs_send_lock.py` (`TestTracerSendLock.test_tracer_beacon`: sent frame); no test for the echo evaluation yet |

## Kurzfassung (Deutsch)

Der PoPT-Tracer ist eine APRS-Positionsbake mit einer Kennung im Kommentar. PoPT sendet sie in festen Abständen
über Funk und hört dann, über welche Digis die eigene Bake zurückkommt („Echo“). Für jeden Weg werden Laufzeit,
letzter Digi und dessen Entfernung festgehalten; ein weit entfernter Digi kann einen DX-Alarm auslösen.
Es gibt keine Gegenstelle, die antwortet: Normale APRS-Digis geben die Bake weiter, nur der Sender wertet sie aus.
Damit arbeitet der Tracer mit jedem APRS-Digi zusammen; mit FBB, TNN und BPQ hat er nichts zu tun, außer mit
deren APRS-Digi-Funktion. Ab Werk ist der Tracer aus, das Bakenrufzeichen steht auf `NOCALL` (dann wird nichts
gesendet). Der Sysop stellt Port, Stationsrufzeichen, Pfad und Intervall in den APRS-Einstellungen ein.

## 1. Purpose

- Check radio propagation and digi coverage: which digis reach the own station, over which path, with which run
  time.
- DX alarm: an echo from a digi at least `be_tracer_alarm_range` km away raises an alarm and goes into the alarm
  history.
- Auto tracer: a DX alarm from the MH list switches the tracer on for a limited time (section 4).

Peers: there is **no answering peer**. Ordinary APRS digis repeat the beacon like any position report; only the
sender evaluates the echo. PoPT-own is only the comment with identifier, locator and time stamp. Frame and
position format are standard APRS (APRS 1.0.1: chapter 8 for the position format `=`, position without time stamp,
with messaging; chapter 4 for the tocall).

## 2. Frame format

Code: `APRSTracer._tracer_build_pack`, `_tracer_build_msg`. One UI frame (AX.25, PID 0xF0), shown in the usual
APRS text notation:

```
<be_tracer_station>>APZPOP,<be_tracer_via…>,WIDEn-n:=<lat>/<lon>%PoPT-Tracer #<LOC>#<unix_time>#
```

| Part | Content | Code |
|---|---|---|
| Source | `be_tracer_station`; must be a station callsign of port `be_tracer_port`, otherwise nothing is sent | `_tracer_build_pack` |
| Destination (tocall) | experimental identifier `APZPOP` (`APRS_SW_ID`; APRS 1.0.1, chapter 4: `APZxxx` experimental); an official identifier is a pending user decision | `aprs_constant.APRS_SW_ID` |
| Path | first the entries of `be_tracer_via` (list), then `WIDEn-n` with n = `be_tracer_wide` (default 1 → `WIDE1-1`) | `_tracer_build_pack` |
| Type character | `=` position without time stamp, station is message capable | `_tracer_build_msg` |
| Position | `lat`/`lon` from `ais_lat`/`ais_lon`, uncompressed APRS format (`decimal_degrees_to_aprs`); symbol table `/`, symbol code `%` | `_tracer_build_msg` |
| Comment | `PoPT-Tracer #<LOC>#<unix_time>#` (`APRS_TRACER_COMMENT` = `PoPT-Tracer`) | `_tracer_build_msg` |
| `<LOC>` | own Maidenhead locator (`ais_loc`, e.g. `JO31SM`) | `aprs_station.ais_loc` |
| `<unix_time>` | send time as Python `time.time()`: a **floating point number with decimals** (e.g. `1798012345.123456`) | `_tracer_build_msg` |

Echo detection (`APRSTracer.tracer_msg_rx`), both conditions must hold:
- source == `be_tracer_station`;
- the comment is **identical, character by character, to the last sent comment**. Older tracer beacons are no
  longer matched once a new one has been sent.

Character set: ASCII in practice (callsign, digits, Maidenhead locator, fixed text); PoPT does not enforce it – the
locator is inserted as configured. No line end; the comment ends with `#`.

## 3. Procedures

```
PoPT (MD1ABC) -> RF   tracer beacon, path WIDE1-1
Digi MD2XYZ   -> RF   the same beacon, path MD2XYZ*,WIDE1*         ; ordinary digipeating
PoPT          <- RF   echo: source and comment match -> entry
```

Evaluation of an echo (`_tracer_add_traced_packet`):
1. Key is the path of the echo as text (`str(path)`). An echo without path gives no entry. At most 100 echoes are
   kept per path (deque).
2. Run time: `rtt = receive time − <unix_time> from the comment`. Both values come from the own clock: the time
   from sending to hearing the echo, independent of the digi's clock. If the time stamp cannot be read, the value
   is 0 and the echo is dropped.
3. Digi: `via` (third party / IGate), otherwise the last path entry marked `*` (`aprs_dec.get_last_digi_fm_path`).
   Without a digi there is no entry.
4. Locator and distance of the digi come from the user database (a missing entry is created).
5. Check the alarm (section 5), then store the entry.

Other stations do not evaluate the beacon; for them it is a normal position report.

## 4. States

Keys in `aprs_ais` (`cfg/default_config.py`). Timing: `APRSTracer.aprs_tracer_tasker`, run by the APRS tasker of
the station.

| State | Meaning | Key, default |
|---|---|---|
| tracer permanently on | sends every `be_tracer_interval` minutes | `be_tracer_active` False, `be_tracer_interval` 5 |
| auto tracer on | same interval, but only up to `be_auto_tracer_duration` minutes after the last DX alarm | `be_auto_tracer_active` False, `be_auto_tracer_duration` 60 |
| off | nothing is sent | – |

- After each transmission the interval timer restarts (`_tracer_reset_timer`).
- A DX alarm of the MH list restarts the auto tracer (`core/core_api.set_dxAlarm` →
  `tracer_reset_auto_timer(last_dx_alarm)`). While the permanent tracer is on, the auto tracer cannot be switched
  on (`tracer_auto_tracer_set`).
- Further keys: `be_tracer_port` 0, `be_tracer_station` 'NOCALL', `be_tracer_via` [], `be_tracer_wide` 1.
- Runtime store `data/aprs_runtime.popt`: `be_tracer_traced_packets` and `be_tracer_alarm_hist`. Saved every
  300 s if something changed (`APRS_RUNTIME_SYNC_INTERVAL`), and on shutdown.

## 5. Errors and timeouts

| Case | Detection | Reaction | Limit / key |
|---|---|---|---|
| no echo | – | no timeout, no error message; simply no entry | – |
| time stamp not readable | `_tracer_get_rtt_fm_pack` returns 0 | echo dropped | – |
| own locator changed between beacon and echo | the comment is cut with the current locator, time stamp not readable | echo dropped | – |
| no station callsign on the port, or `be_tracer_station` = `NOCALL` | `_tracer_build_pack`, `tracer_sendit` | nothing is sent | – |
| echo without path or without digi | `_tracer_add_traced_packet` | no entry | – |
| many echoes on one path | deque | oldest dropped | 100 per path |
| number of paths | – | not limited; can be deleted in the GUI (`tracer_traces_delete`) | – |
| DX alarm | `be_tracer_alarm_active` set and digi distance ≥ `be_tracer_alarm_range` | `set_tracerAlarm(True)`, entry in the alarm history (type 'TRACE', key from `get_dx_tx_alarm_his_pack`) | `be_tracer_alarm_active` False, `be_tracer_alarm_range` 50 km |

## 6. Security

- No authentication (amateur radio, clear text). An echo can only be forged by someone who heard the beacon,
  because the comment contains the time stamp. The result would be a wrong entry or a wrong alarm; nothing is
  sent in response.
- Locator and position are in the beacon anyway. The time stamp reveals the sender's clock.
- Channel use: the tracer occupies the channel regularly. Off by default, and the default path is short
  (`WIDE1-1`).

## 7. Versions

| Version | PoPT version | Change | Compatible with |
|---|---|---|---|
| – (no version on the wire) | since introduction | format `PoPT-Tracer #LOC#time#`, tocall `APZPOP` | any APRS digi |

- A format change would have to keep recognising old echoes or drop them deliberately. Because only the own, last
  sent comment is compared, this affects only the running session.
- Tocall: `APZPOP` is an experimental identifier (the `APZ` range is meant for experimental software; APRS 1.0.1,
  chapter 4: `APZxxx` experimental). Whether
  PoPT applies for an official identifier is a pending user decision; a change of the tocall would be a new row
  here.

## 8. Compatibility with FBB, TNN and BPQ

| System | Status | Notes |
|---|---|---|
| APRS digis of any kind (also a PoPT digi) | compatible | they repeat the beacon as a normal position; they need not know the tracer |
| TNN (TheNetNode) | compatible (APRS digi function only) | the beacon is a normal APRS position |
| BPQ | compatible (APRS digi function only) | as above |
| FBB | not affected | FBB has no APRS |
| other APRS software | compatible | shows the beacon as a station with symbol `/%` and the comment; in the APRS symbol table `/%` stands for "DX cluster", so foreign software shows the tracer with the DX cluster symbol |

Note: a digi that changes the comment (rare; some software shortens it) prevents the echo detection. Tocall
`APZPOP`: see section 7.

## 9. Examples

Beacon of MD1ABC (position and locator invented):

```
MD1ABC>APZPOP,WIDE1-1:=5130.00N/00730.00E%PoPT-Tracer #JO31SM#1798012345.123456#
```

Echo heard via digi MD2XYZ:

```
MD1ABC>APZPOP,MD2XYZ*,WIDE1*:=5130.00N/00730.00E%PoPT-Tracer #JO31SM#1798012345.123456#
```

Received at own time 1798012346.873456 → rtt = 1.75 s, digi MD2XYZ, locator and distance from the user database,
key `str(path)` of this echo.

## 10. References

- Code: `ax25aprs/aprs_tracer.py` (`APRSTracer._tracer_build_msg`, `_tracer_build_pack`, `tracer_sendit`,
  `aprs_tracer_tasker`, `_tracer_reset_timer`, `tracer_reset_auto_timer`, `tracer_msg_rx`,
  `_tracer_add_traced_packet`, `_tracer_get_rtt_fm_pack`, `_tracer_check_alarm`, `_tracer_add_alarm_hist`);
  receive path `aprs_station._aprs_process_rx` → `_tracer_msg_rx` → `APRSTracer.tracer_msg_rx`;
  constants `ax25aprs/aprs_constant.py`; configuration `cfg/default_config.py`; runtime store
  `ax25aprs/aprs_runtime.py`.
- Tests: `tests/test_aprs_send_lock.py` `TestTracerSendLock.test_tracer_beacon` (fixes path and the ending
  `%PoPT-Tracer #<LOC>#<time>#`). A test for the echo evaluation is offered by DEV-APRS.
- APRS Protocol Reference 1.0.1: chapter 4 (data in the AX.25 destination and source address fields; generic
  destination `APZxxx` experimental – the tocall) and chapter 8 (position and DF formats – the position format `=`);
  the APRS tocall list (own words, nothing copied).
