# 1-Wire: errors per sensor (R83, GCV-24/25)

| Field | Value |
|---|---|
| Status | done 2026-12-31 (R83, class B), DEV-Plan-Automation; findings of DEV-Testwache (TESTWACHE-204) |
| Code | `fnc/one_wire_fnc.py` (`read_1wire`, `read_1wire_milli`, `W1_*`), `automation/sensors.py` (`OneWireSource`, `Reading.reason`, `MISSING`), `core/onewire_ui_port.py` (`notes`), `gui/settings/onewire_model.py` (`state_key`) |
| Tests | `tests/test_onewire_errors_r83.py` (simulated w1 tree in a tmp directory) |

## Rule

Every DS18B20 is read on its own. A sensor that fails gets its own state and reason; the other
sensors are read and stored as before. Nothing raises past `read_1wire`; the log line is throttled
per sensor and reason (`log_throttled`), no traceback.

| Reason | When | Store status |
|---|---|---|
| `eio` | reading `temperature` fails with EIO (the kernel's answer to a CRC error) | `error` |
| `io` | any other OSError (rights, bus gone while reading) | `error` |
| `crc` | `w1_slave` (older kernels, no `temperature` file) says `crc=.. NO` | `error` |
| `bad` | the file holds no number, or the name is no 1-Wire device id | `error` |
| `power_on` | 85.000 °C not confirmed (see below) | `error` |
| `missing` | the device directory is gone from the bus | `missing` |

## 85.000 °C

85.000 °C is the DS18B20 value after power-on or a reset (no conversion ran). It is dropped
(`power_on`) unless the last valid value of the sensor was within 5 °C of 85 °C, or 85.000 comes
3 times in a row (then it is real). Any other value, also 85.062, counts at once. Both readers
(SensorManager and the page `onewire.sensors`) count together.

## Display

- Store (`automation/sensors.py`): value `None`, `status` and `reason`; rules see no value, MQTT
  sends only `ok` values, the statistics column shows `error (eio)`, `missing`.
- Page 1-Wire (local and remote GUI the same, both through `onewire.sensors`): the answer has
  `notes` {device: reason}; the state column shows "Fehler: CRC", "Fehler: Lesen", "Fehler: Wert",
  "85 °C verworfen" or "nicht gefunden" instead of a value (texts in 11 languages). An older core
  sends no `notes`: the page shows "gefunden" as before.
- Text variables `$1wire-<n>`: `n/a` while a sensor has no valid value.

Timing is unchanged: one read per sensor, as before (TESTWACHE-204: at most 13 ms freeze under load).
