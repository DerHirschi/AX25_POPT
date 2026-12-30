# TX lock between Dire Wolf ports and carrier protection

| | |
|---|---|
| Status | Part 1 TX lock (N2): wired up in R83. Part 2 carrier protection (N3): sketch approved (KOORDINATION, 30.12.), built after N2 |
| Owner | DEV-Direwolf |
| Code N2 | `core/ext_process/tx_lock.py` (the lock, pure), `cfg/txlock_cfg.py` (config key, limits), `core/ext_process/core_setup.py` (`apply_txlock`: at the start, before the ports), `core/ext_process/ext_ui_port.py` (`ext.txlock`, `ext.txlock_set`), `gui/settings/port_settings/txlock_model.py` / `txlock_views.py` (dialog), port part in `ax25/ax25_ports/ax25Port.py` (`_radio_out`, `_txlock_hold`, `is_frame_pending`) and `tx_confirm_port.py` (sources) |
| Tests N2 | `tests/test_tx_lock_p182.py`, `tests/test_tx_lock_port_p182.py`, `tests/test_txlock_n2_r83.py`, `tests/test_gui_dw_txlock_fit_r83.py`, P176 `window:dw_txlock` |
| User guide | `doc/direwolf_tx_sperre.md` |
| Sketches | `DEV-Direwolf/planung/SKIZZE_GPIO_STATUS_TXSPERRE.md` (2.x, 7.x), `SKIZZE_N3_DAUERTRAEGER.md` |

## Kurzfassung (Deutsch)

- **TX-Sperre:** Ein Dire-Wolf-Port sendet nicht, solange ein anderer Port seiner Regel sendet oder empfängt.
  PoPT hält die Frames zurück, T1 wartet so lange. Ab Werk gibt es keine Regel, die Sperre ist aus.
- **Einstellen:** Dialog „TX-Sperre …“ auf dem Reiter „Status“ der Dire-Wolf-Port-Einstellungen. Fern über
  `ext.txlock_set` (admin, Audit).
- **Dauerträger-Schutz:** folgt in Teil 2.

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
