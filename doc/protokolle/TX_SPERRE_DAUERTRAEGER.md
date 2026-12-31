# TX lock between Dire Wolf ports and carrier protection

| | |
|---|---|
| Status | Part 1 TX lock (N2): wired up in R83. Part 2 carrier protection (N3): built in R83 (sketch approved by KOORDINATION 30.12.) |
| Owner | DEV-Direwolf |
| Code N2 | `core/ext_process/tx_lock.py` (the lock, pure), `cfg/txlock_cfg.py` (config key, limits), `core/ext_process/core_setup.py` (`apply_txlock`: at the start, before the ports), `core/ext_process/ext_ui_port.py` (`ext.txlock`, `ext.txlock_set`), `gui/settings/port_settings/txlock_model.py` / `txlock_views.py` (dialog), port part in `ax25/ax25_ports/ax25Port.py` (`_radio_out`, `_txlock_hold`, `is_frame_pending`) and `tx_confirm_port.py` (sources) |
| Tests N2 | `tests/test_tx_lock_p182.py`, `tests/test_tx_lock_port_p182.py`, `tests/test_txlock_n2_r83.py`, `tests/test_gui_dw_txlock_fit_r83.py`, P176 `window:dw_txlock` |
| User guide | `doc/anleitungen/direwolf_tx_sperre.md` |
| Sketches | `DEV-Direwolf/planung/SKIZZE_GPIO_STATUS_TXSPERRE.md` (2.x, 7.x), `SKIZZE_N3_DAUERTRAEGER.md` |

## Kurzfassung (Deutsch)

- **TX-Sperre:** Ein Dire-Wolf-Port sendet nicht, solange ein anderer Port seiner Regel sendet oder empfängt.
  PoPT hält die Frames zurück, T1 wartet so lange. Ab Werk gibt es keine Regel, die Sperre ist aus.
- **Einstellen:** Dialog „TX-Sperre …“ auf dem Reiter „Status“ der Dire-Wolf-Port-Einstellungen. Fern über
  `ext.txlock_set` (admin, Audit).
- **Dauerträger-Schutz:** Sendet ein Port länger als `parm_carrier_max_s` (ab Werk 60 s) am Stück, liefert PoPT
  nichts mehr und lässt das Gerät die PTT loslassen. 60 s Pause, nach 3 Auslösungen in 10 min Sperre bis zur
  Freigabe (`ext.carrier_release`).

## 1. TX lock (N2)

### 1.1 Config

Main config key `txlock_cfg` (`cfg/txlock_cfg.py`): `{'rules': [rule, ...]}`. A rule:

| Key | Values | Factory |
|---|---|---|
| `ports` | 2–8 different port numbers, each a port with a Dire Wolf instance of PoPT (`parm_ext_instance`) | – |
| `events` | `tx` (the other one's PTT or claim), `rx` (its DCD), `both` | `tx` |
| `direction` | `mutual`; `one_way`: `ports[0]` locks the others and is never locked | `mutual` |
| `hold_ms` | 0–10000: the lock stays this long after the event | 300 |
| `max_ms` | 1000–600000: `rx` longer than this is ignored until it drops once; `tx` stays locked, warning | 60000 |
| `on` | bool: a switched-off rule is kept, it does nothing | `True` |

At most 16 rules. Factory: no rule. No rule switched on means `tx_lock.ACTIVE` is `None`: the TX path of the ports
reads that one name and asks nothing (no lock, no queue).

**Export and import:** `txlock_cfg` is a runtime section (`cfg/schema` `RUNTIME_SECTIONS`, one table for import,
PRP and web). An export leaves it out, an import keeps the local value (as `web.sys.net`), a remote config write
(console `--set-cfg`, PRP field lock, `check_remote_set`) refuses it; remotely only `ext.txlock_set` (admin,
audited) changes it. Reason: the rules name the port numbers of this
computer. Taking it over on import (rules switched off, ports checked) is a follow-up after the release.

### 1.2 When the rules are taken

- At the start: `core_setup.create_ext_process()` calls `apply_txlock()` first, before the manager and the ports.
  A set `check_rules` refuses is not taken (WARNING in the log, the lock stays off). An error never stops the start.
- On a change: `ext.txlock_set` stores, saves soon (`request_save`) and calls `apply_txlock(new)`; no restart.
  A rule change releases the open claims (`TxLock.set_rules`).

### 1.3 Facade

| Name | Kind | Role | Way | Answer / effect |
|---|---|---|---|---|
| `ext.txlock` | query | admin | net | `{'rules', 'ports': [{'id', 'name', 'instance'}], 'active', 'state': {port: TxLock.state()}}` |
| `ext.txlock_set(rules)` | command | admin | net | checked (`check_rules` with the Dire Wolf ports, no unknown key), stored, taken; `JobFailed` with the reasons, nothing changed |

Release for the net: KOORDINATION DW-150 (admin is enough: no `gui.remote_system`, no step-up, no entry in
`core/ui_port/net_admin.py`); DEV-Security reads it again in R84. Rights inventory: `ext.txlock` `Q:admin:net`,
`ext.txlock_set` `C:admin:net`.

**Audit:** every command (S5, client, role, redacted arguments) and besides one line of the security audit
`ext txlock_set` with `by` (the client), `old` and `new` - the rules as short text
(`1,2 tx mutual 300/60000 on; ...`, `none`), no secrets. A refused set writes no such line.

### 1.4 GUI

Button „TX-Sperre …“ on the status tab of a Dire Wolf port (next to „GPIO-Status“), no new tab, no new page. The
dialog asks `ext.txlock` without waiting (`core_link.query_async`) and sends `ext.txlock_set` with
`core_link.call_then`. Without a core it says so and offers nothing to save. The state of a rule is a sign and text
(„Regel aus“); the field „Vorrang hat“ is grey with its text „(nur bei Vorrang)“ while the rule is mutual. Fit:
11 languages × 6 themes, 100 % and +10 %, inside 1280x720 (`tests/test_gui_dw_txlock_fit_r83.py`). The remote GUI
does not show the Dire Wolf groups of the port settings; the net way is the facade.

## 2. Carrier protection (N3)

| | |
|---|---|
| Code | `ax25/ax25_ports/carrier_guard.py` (guard, pure, constants, registry), `ax25/ax25_ports/carrier_port.py` (`CarrierPortMixin`: KISSSerial, KissTCP, SixPackSerial), `ax25/ax25_ports/ax25Port_6PACK.py` (6PACK source and stage 2), `ax25/ax25_l2/ax25_6pack.py` (`SixPackLink.tx_stuck_s`), `core/ext_process/ext_ui_port.py` (`ext.carrier`, `ext.carrier_release`), `gui/settings/port_settings/carrier_model.py` / `carrier_views.py` (state dialog), field `carrier_max` in `protocol_model` / `tab.py` |
| Tests | `tests/test_carrier_n3_r83.py`, `tests/test_gui_carrier_fit_r83.py`, P176 `window:carrier` |
| User guide | `doc/anleitungen/direwolf_dauertraeger.md` |

### 2.1 Setting and constants

`parm_carrier_max_s` per port: factory 60 (also for old configs without the key), 0 = off, else 5–600
(`port_limits.CARRIER_MAX_RANGE`; the settings refuse 1–4, the port counts them as 5). Restart key (port restart).

Constants (KOORDINATION R83: not configurable for now; also in the user guide):

| Constant | Value | Meaning |
|---|---|---|
| `CHECK_S` | 2.0 s | counter-check after each stage |
| `CHECK_S / 2` | 1.0 s | Dire Wolf: SIGKILL after SIGTERM; 6PACK: silence before the resync |
| `PAUSE_S` | 60 s | no delivery after a trip |
| `TRIPS_LOCK` / `TRIPS_WINDOW_S` | 3 / 600 s | the port stays locked until the sysop releases it |

### 2.2 Measuring

Once per port loop round (`_rx`, port thread, beside `_txc_deliver`); no thread of its own. Sources:

- `dw`: own log listener on the port's managed instance (`tx_confirm.parse_line`, anchored lines `PTT n = 0/1` of
  the port's KISS channel), independent of the TX confirmation; the instance state `stopped|exited|crashed|given_up|
  failed` counts as PTT off (`stopping` does not: the process may still key).
- `gpio`: `edge_service.edge_ptt_changes(port, since)` (parm_tx_confirm `gpio`, not when the managed Dire Wolf keys
  the PTT GPIO itself).
- `6pack`: the link's TX_STUCK_S takes the port value (0: TX_STUCK_S = 60 s as bookkeeping only); a new `tx_stuck`
  is the trip. Its reset of `tx_pending` is no PTT off: the end counts only with a TX counter + 1 of the TNC or the
  ring's answer to the resync of stage 2.
- none: no protection, WARNING at the start, state `no_source`.

Trip: PTT on longer than `max_s` in one go (exactly `max_s` does not trip). A PTT off during the pause starts the
count again.

### 2.3 Stages

1. Always: `_cg_hold` drops every frame in `_tx_device` (trip, check, pause, locked): `tx_frame_id` None, the link
   keeps T1. Frames waiting for their TX confirmation get `none`; 6PACK clears its channel queue. A PTT output of
   PoPT (`carrier_guard.PTT_OUTPUTS`, none in R83) is let go.
2. No PTT off within `CHECK_S`: managed own Dire Wolf - `manager.restart(name, timeout=CHECK_S / 2)` in a short
   worker thread (the KISS port loses its connection and reconnects with DeviceReopen); foreign instance: never
   stopped, ERROR; 6PACK: silence (no poll, no LED watchdog) for `CHECK_S / 2`, then `start()`, the port stays open;
   KISS without Dire Wolf of PoPT: ERROR "cannot".
3. No PTT off within `CHECK_S` after stage 2: ERROR, result `failed` (once; not watched again before the pause ends).

A device restart keeps the guard (a pause or lock outlives it).

### 2.4 Facade, rights, audit

| Name | Kind | Role | Way | |
|---|---|---|---|---|
| `ext.carrier` | query | admin | net | `{'ports': [{'id', 'name', 'state', 'max_s', 'source', 'dropped', 'trips', 'pause_s', 'ptt_s', 'last'}], 'limits'}` |
| `ext.carrier_release(port_id)` | command | admin | net | releases a locked port; not locked / no guard: `JobFailed` |

Release for the net and the rights inventory: KOORDINATION R83 N3 (port lock and release into the inventory and the
P176 register); DEV-Security reads it again in R84. Audit: port events (B28 ring, audit window) `carrier_trip`,
`carrier_end`, `carrier_failed`, `carrier_locked`, `carrier_release`; security audit `port carrier_trip|released|
failed|cannot|locked|release` with port, seconds, source, stage, dropped frames, `by` for the release.

### 2.5 Not done (R83)

No GPIO output is switched (no stage 3, sketch 7.1). 6PACK stage 2 is not tried on hardware. A hardware test
follows only after a release (sketch 7.5).
