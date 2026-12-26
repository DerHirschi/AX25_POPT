# PoPT APRS tracer (PoPT-Tracer)

| | |
|---|---|
| Status | draft, content DEV-APRS (APRS>DOKU-1), text DEV-Doku; reviewed by DEV-APRS (APRS>DOKU-2) |
| Version | no version on the wire; comment format `PoPT-Tracer #<LOC>#<time>#` unchanged since introduction – document 2026-12-21 (`feature/aprs-gui` after c2759536), echo evaluation updated to the tracer model T1 (605c5ae15) |
| Owner | DEV-APRS |
| Code | `ax25aprs/aprs_tracer.py` (`APRSTracer`: build, send, timers, echo evaluation, alarm; `TRACER_MAX_TRACES`, `TRACER_MAX_ALARM_HIST`), `ax25aprs/aprs_tracer_model.py` (`TracerModel`, `tracer_stamp`, `tracer_limits`: beacon runs, echoes, ways; `TRACER_RUNS_MAX`, `TRACER_DAYS`, `TRACER_WAYS_MAX`, `RTT_SAMPLES`, `COPIES_MAX`, `ECHO_WAIT_S`, `STAMP_MAX_AGE_S`), `ax25aprs/aprs_constant.py` (`APRS_SW_ID`, `APRS_TRACER_COMMENT`), `ax25aprs/aprs_station.py` (receive path), `ax25aprs/aprs_runtime.py` (runtime store), `cfg/default_config.py` (`be_tracer_*`, `be_auto_tracer_*`; limits `be_tracer_runs_max`, `be_tracer_keep_days`, `be_tracer_ways_max`) |
| Layer | AX.25 UI frames, PID 0xF0, APRS position report (RF only) |
| Tests | `tests/test_aprs_send_lock.py` (`TestTracerSendLock.test_tracer_beacon`: sent frame), `tests/test_aprs_tracer_model.py` (stamp, digi roles, runs, ways, older beacons, changed locator), `tests/test_proto_aprs_tracer.py` (real paths, hostile data), `tests/test_aprs_s2_tracer_win.py` (tracer window and S2 facade) |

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
- DX alarm: an echo over an RF digi at least `be_tracer_alarm_range` km away raises an alarm and goes into the alarm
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

Echo detection (`APRSTracer.tracer_msg_rx` → `TracerModel.add_echo`, T1, 605c5ae15), all must hold:
- source == `be_tracer_station`;
- the comment holds a tracer stamp by pattern (`tracer_stamp`: `PoPT-Tracer #<up to 12 chars>#<9–11 digits with
  optional decimals>#`). The locator part is not compared, so a changed own locator does not matter;
- the stamp is not more than `STAMP_FUTURE_S` = 60 s in the future and not older than `STAMP_MAX_AGE_S` = 86400 s;
- on RF the path has a used digi (`*`); without it the frame is the own beacon, not an echo.

Echoes of **every known beacon** count, not only of the last one. A stamp of a beacon the model does not know
(sent before a restart) gets a new run in time order, if it is inside the kept days and runs. Echoes on RF and
from APRS-IS (port `I-NET`, q construct or TCPIP/TCPXX in the path) are kept apart (channel `rf` / `is`).

Character set: ASCII in practice (callsign, digits, Maidenhead locator, fixed text); PoPT does not enforce it – the
locator is inserted as configured. No line end; the comment ends with `#`.

## 3. Procedures

```
PoPT (MD1ABC) -> RF   tracer beacon, path WIDE1-1
Digi MD2XYZ   -> RF   the same beacon, path MD2XYZ*,WIDE1*         ; ordinary digipeating
PoPT          <- RF   echo: source and comment match -> entry
```

Evaluation of an echo (`TracerModel.add_echo`, `_copy`, `_count_way`; then `APRSTracer._tracer_add_traced_packet`):
1. The run is found by its stamp. Each run keeps one copy per way and channel; the same path twice (two ports,
   APRS-IS resend) counts once. At most `COPIES_MAX` = 50 copies per run.
2. Run time: `rtt = receive time − stamp`. Both values come from the own clock: the time from sending to hearing
   the echo, independent of the digi's clock.
3. Digis: the used RF digis of the path in order (`path_digis`), with role `digi`, `fillin` or `unknown` (never
   guessed); the part after a q construct is not RF. Over APRS-IS the IGate comes from the q construct
   (`igate_fm_path`).
4. Distance of each digi from the own position (`ais_lat`/`ais_lon`) and the digi position in the APRS node
   table (`node_info`). The way statistics keep the count per day and the last `RTT_SAMPLES` = 50 run times.
5. The old trace table (key `str(path)`, at most 100 echoes per path, at most `TRACER_MAX_TRACES` = 500 paths,
   oldest dropped by `_drop_oldest`) gets the echo too. Locator and distance there come from the user database,
   **read only** (`get_entry(..., add_new=False)`, F3: no new entry); the distance of the last digi from the node
   table wins.
6. Check the alarm (section 5).
7. A run without any echo is `pending` for `ECHO_WAIT_S` = 120 s, then `none`; results `rf`, `is`, `rf+is`.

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
- Model limits (`tracer_limits`, clamped): `be_tracer_runs_max` 200 (`TRACER_RUNS_MAX`, 10–2000),
  `be_tracer_keep_days` 30 (`TRACER_DAYS`, 1–365), `be_tracer_ways_max` 500 (`TRACER_WAYS_MAX`, 10–5000). Older
  runs and ways are dropped (`TracerModel.purge`); new limits apply at once (`set_tracer_limits`).
- Runtime store `data/aprs_runtime.popt`: `be_tracer_traced_packets`, `be_tracer_alarm_hist` and
  `be_tracer_model` (runs, echoes, way statistics; old traces are taken over once if it is empty,
  `import_legacy`). Saved every 300 s if something changed (`APRS_RUNTIME_SYNC_INTERVAL`), and on shutdown.

## 5. Errors and timeouts

| Case | Detection | Reaction | Limit / key |
|---|---|---|---|
| no echo | – | no timeout, no error message; simply no entry | – |
| no stamp, or stamp too old / in the future | `tracer_stamp`, `add_echo` | not an echo | `STAMP_MAX_AGE_S` 86400 s, `STAMP_FUTURE_S` 60 s |
| own locator changed between beacon and echo | stamp read by pattern | echo counts | – |
| no station callsign on the port, or `be_tracer_station` = `NOCALL` | `_tracer_build_pack`, `tracer_sendit` | nothing is sent | – |
| RF echo without used digi, or echo without path | `add_echo`, `_tracer_add_traced_packet` | no entry | – |
| same way of a run twice | `add_echo` | counted once | `COPIES_MAX` 50 per run |
| many echoes on one path (old table) | deque | oldest dropped | 100 per path |
| number of paths (old table) | `_drop_oldest` | oldest path dropped; all can be deleted in the GUI (`tracer_traces_delete`, also clears the model) | `TRACER_MAX_TRACES` 500 |
| runs, ways | `TracerModel.purge` | oldest dropped | `be_tracer_runs_max`, `be_tracer_keep_days`, `be_tracer_ways_max` |
| DX alarm | `be_tracer_alarm_active` set and an **RF digi** of the echo at least `be_tracer_alarm_range` km away (`TracerModel.alarm_check`, decision T6); the IGate of an APRS-IS echo is info only | `set_tracerAlarm(True)`, entry in the alarm history (type 'TRACE', the farthest such digi, `via` = the RF digi before it; key from `get_dx_tx_alarm_his_pack`) | `be_tracer_alarm_active` False, `be_tracer_alarm_range` 50 km |
| alarm history size | `_drop_oldest` | oldest entry dropped | `TRACER_MAX_ALARM_HIST` 2000 |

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

- A format change would have to keep recognising old echoes or drop them deliberately. Echoes are matched by the
  stamp pattern up to `STAMP_MAX_AGE_S` (one day), also across a restart.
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

Received at own time 1798012346.873456 → rtt = 1.75 s, channel `rf`, digi MD2XYZ (role `fillin`, mark WIDE1),
distance from the node table position of MD2XYZ, way `MD2XYZ | RF`; old table key `str(path)` of this echo.

## 10. References

- Code: `ax25aprs/aprs_tracer.py` (`APRSTracer._tracer_build_msg`, `_tracer_build_pack`, `tracer_sendit`,
  `aprs_tracer_tasker`, `_tracer_reset_timer`, `tracer_reset_auto_timer`, `tracer_msg_rx`,
  `_tracer_add_traced_packet`, `_tracer_get_rtt_fm_pack`, `_tracer_check_alarm`, `_tracer_add_alarm_hist`);
  model `ax25aprs/aprs_tracer_model.py` (`TracerModel.add_echo`, `alarm_check`, `purge`, `snapshot`, `restore`,
  `import_legacy`; `tracer_stamp`, `path_digis`, `igate_fm_path`);
  receive path `aprs_station._aprs_process_rx` → `_tracer_msg_rx` → `APRSTracer.tracer_msg_rx`;
  constants `ax25aprs/aprs_constant.py`; configuration `cfg/default_config.py`; runtime store
  `ax25aprs/aprs_runtime.py`.
- Tests: `tests/test_aprs_send_lock.py` `TestTracerSendLock.test_tracer_beacon` (fixes path and the ending
  `%PoPT-Tracer #<LOC>#<time>#`); echo evaluation `tests/test_aprs_tracer_model.py`,
  `tests/test_proto_aprs_tracer.py`; window `tests/test_aprs_s2_tracer_win.py`.
- APRS Protocol Reference 1.0.1: chapter 4 (data in the AX.25 destination and source address fields; generic
  destination `APZxxx` experimental – the tocall) and chapter 8 (position and DF formats – the position format `=`);
  the APRS tocall list (own words, nothing copied).
